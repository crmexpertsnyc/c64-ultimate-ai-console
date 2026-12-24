"""💰 What the AI features cost: list prices, a meter around one answer, and a running total per day.

Every Claude call and every Brave search reports here (``claude_used`` / ``brave_used``). Amounts are estimates from
the list prices below; the Claude Console and the Brave dashboard have the real bill. Models that run elsewhere
(Ollama, vLLM, …) are not counted.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import date
from typing import Any

log = logging.getLogger("c64.costs")

PRICES_AS_OF = "2026-12-23"
# $ per million tokens: input, output, cache read. https://platform.claude.com/docs/en/about-claude/pricing
CLAUDE_PRICES = {
    "claude-opus-5-6": (4.0, 20.0, 0.20), "claude-opus-5-5": (4.0, 20.0, 0.20),
    "claude-sonnet-5-6": (2.0, 10.0, 0.10), "claude-sonnet-5-5": (2.0, 10.0, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-fable-5-2": (8.0, 40.0, 0.20),
    "claude-opus-5": (5.0, 25.0, 0.50), "claude-opus-4-8": (5.0, 25.0, 0.50), "claude-sonnet-5": (2.0, 10.0, 0.20),
}
HAIKU_LONG = (0.50, 2.50, 0.05)             # Haiku 5.5 with a prompt over 100,000 tokens
SEARCH_USD = {"claude": 10 / 1000, "brave": 5 / 1000}
BRAVE_FREE_USD = 5.0                        # Brave's free credit each month
MODELS = ("claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5")
# A typical question: (input tokens, output tokens, searches). "claude" was measured on 2026-12-24 with one search:
# 14,400 in / 1,350 out on Opus 5.6 and 25,700 in / 3,000 out on Haiku 5.5.
TYPICAL = {"off": (500, 1200, 0), "brave": (3000, 1400, 1), "claude": (16000, 1600, 1)}


def claude_usd(model: str, usage: dict[str, Any]) -> float | None:
    """Estimated price of one Claude response, or None when the model's price isn't known."""
    price = CLAUDE_PRICES.get(model)
    if price is None:
        return None
    fresh, write, read = (int(usage.get(k) or 0) for k in
                          ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    if model == "claude-haiku-5-5" and fresh + write + read > 100_000:
        price = HAIKU_LONG
    tokens = fresh * price[0] + write * price[0] * 1.25 + read * price[2] + int(usage.get("output_tokens") or 0) * price[1]
    return tokens / 1e6 + _searches(usage) * SEARCH_USD["claude"]


def _searches(usage: dict[str, Any]) -> int:
    return int((usage.get("server_tool_use") or {}).get("web_search_requests") or 0)


def estimate(engine: str, model: str) -> float | None:
    """About what one question costs with this kind of web search ("off", "brave" or "claude") and model."""
    tokens_in, tokens_out, searches = TYPICAL[engine]
    usd = claude_usd(model, {"input_tokens": tokens_in, "output_tokens": tokens_out})
    return None if usd is None else usd + searches * SEARCH_USD.get(engine, 0)


@dataclass
class Meter:
    """The costs of everything done inside one ``with meter()`` block."""
    claude_tokens_usd: float = 0.0
    claude_searches: int = 0
    brave_searches: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    unpriced: int = 0
    models: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any] | None:
        if not self.models and not self.brave_searches:
            return None                     # a model of your own: nothing is billed here
        search = {"claude": self.claude_searches * SEARCH_USD["claude"], "brave": self.brave_searches * SEARCH_USD["brave"]}
        return {"usd": round(self.claude_tokens_usd + sum(search.values()), 6), "aiUsd": round(self.claude_tokens_usd, 6),
                "searchUsd": round(sum(search.values()), 6), "claudeSearches": self.claude_searches,
                "braveSearches": self.brave_searches, "inputTokens": self.input_tokens,
                "outputTokens": self.output_tokens, "complete": not self.unpriced}


_meter: ContextVar[Meter | None] = ContextVar("ai_cost_meter", default=None)
_ledger: Ledger | None = None


@contextmanager
def meter() -> Iterator[Meter]:
    m = Meter()
    token = _meter.set(m)
    try:
        yield m
    finally:
        _meter.reset(token)


def claude_used(model: str, usage: dict[str, Any] | None) -> None:
    usage = usage or {}
    usd, searches = claude_usd(model, usage), _searches(usage)
    tokens_in = sum(int(usage.get(k) or 0) for k in
                    ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    tokens_out = int(usage.get("output_tokens") or 0)
    if m := _meter.get():
        m.claude_tokens_usd += (usd - searches * SEARCH_USD["claude"]) if usd is not None else 0.0
        m.claude_searches += searches
        m.input_tokens += tokens_in
        m.output_tokens += tokens_out
        m.unpriced += usd is None
        m.models.append(model)
    if _ledger:
        _ledger.add("claude", model, searches=searches, input_tokens=tokens_in, output_tokens=tokens_out,
                    usd=usd if usd is not None else searches * SEARCH_USD["claude"], unpriced=int(usd is None))


def brave_used() -> None:
    if m := _meter.get():
        m.brave_searches += 1
    if _ledger:
        _ledger.add("brave", "", searches=1, usd=SEARCH_USD["brave"])


class Ledger:
    """Totals per day in the console's database."""

    def __init__(self, session_factory, today: Callable[[], date] = date.today):  # noqa: ANN001
        self.sf, self.today = session_factory, today

    def add(self, service: str, model: str, **amounts: float) -> None:
        from app.models.ai_usage import AiUsage
        try:
            with self.sf() as s:
                key = {"day": self.today().isoformat(), "service": service, "model": model[:80]}
                row = s.get(AiUsage, key)
                if row is None:
                    row = AiUsage(**key, calls=0, searches=0, input_tokens=0, output_tokens=0, usd=0.0, unpriced=0)
                    s.add(row)
                row.calls += 1
                for name, value in amounts.items():
                    setattr(row, name, getattr(row, name) + value)
                s.commit()
        except Exception as exc:  # noqa: BLE001 - an answer must not fail because its cost wasn't written down
            log.warning("AI cost not recorded: %s", exc)

    def month(self) -> dict[str, Any]:
        from sqlalchemy import select

        from app.models.ai_usage import AiUsage
        month = self.today().isoformat()[:7]
        out: dict[str, Any] = {"month": month, "usd": 0.0, "claudeUsd": 0.0, "braveUsd": 0.0, "claudeCalls": 0,
                               "claudeSearches": 0, "braveSearches": 0, "todayUsd": 0.0, "complete": True, "since": None}
        with self.sf() as s:
            out["since"] = s.scalar(select(AiUsage.day).order_by(AiUsage.day).limit(1))
            for r in s.scalars(select(AiUsage).where(AiUsage.day.startswith(month))):
                out["usd"] += r.usd
                out[f"{r.service}Usd"] += r.usd
                out[f"{r.service}Searches"] += r.searches
                out["claudeCalls"] += r.calls if r.service == "claude" else 0
                out["todayUsd"] += r.usd if r.day == self.today().isoformat() else 0
                out["complete"] = out["complete"] and not r.unpriced
        return out


def use_ledger(ledger: Ledger | None) -> None:
    global _ledger
    _ledger = ledger
