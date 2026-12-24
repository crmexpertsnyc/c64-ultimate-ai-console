"""LLM providers. Claude (``anthropic``) is the default and the only one the Settings page offers; the others stay
available through .env. Without a Claude API key the app still works, with the AI features off.

* ``openai`` / ``vllm`` / ``openwebui`` — OpenAI-compatible ``POST {base}/chat/completions``
  (vLLM: ``http://spark:8000/v1``; OpenWebUI: ``http://host:3000/api``)
* ``ollama`` — ``POST {base}/api/chat`` with ``format: json``
* ``anthropic`` — Anthropic Messages API ``POST {base}/v1/messages``

Providers only ever return text; the engine extracts JSON and validates it into an
``Intent``. Nothing a provider returns is executed directly.
"""

from __future__ import annotations

import base64
import json
import logging
import re
from typing import Any

import httpx

from app.ai import costs
from app.config import DEFAULT_CLAUDE_MODEL, Settings

log = logging.getLogger("c64.ai")


class AIProviderError(Exception):
    pass


class WebSearchOff(AIProviderError):
    """The Claude account doesn't allow web search."""


def _text(blocks: list[dict[str, Any]]) -> str:
    return "".join(b.get("text", "") for b in blocks if b.get("type") == "text")


class AIProvider:
    name = "none"

    def __init__(self, settings: Settings):
        self.base_url = settings.AI_BASE_URL.rstrip("/")
        self.model = settings.AI_MODEL
        self._key = settings.AI_API_KEY
        self.timeout = settings.AI_TIMEOUT
        self.max_tokens = settings.AI_MAX_TOKENS
        self.reasoning_effort = settings.AI_REASONING_EFFORT.strip().lower()

    @property
    def configured(self) -> bool:
        return bool(self.model)

    async def complete(self, system: str, user: str, max_tokens: int | None = None,
                       timeout: float | None = None) -> str:  # pragma: no cover - interface
        raise NotImplementedError

    async def ping(self) -> dict[str, Any]:  # pragma: no cover - interface
        raise NotImplementedError

    def describe(self) -> dict[str, Any]:
        local = bool(re.search(r"//(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|[^/.]+(:|/|$))",
                               self.base_url or ""))
        return {"provider": self.name, "model": self.model, "baseUrl": self.base_url, "configured": self.configured,
                "local": local}


class NoProvider(AIProvider):
    name = "none"

    @property
    def configured(self) -> bool:
        return False

    async def complete(self, system: str, user: str, max_tokens: int | None = None,
                       timeout: float | None = None) -> str:
        raise AIProviderError("no AI provider configured")

    async def ping(self) -> dict[str, Any]:
        return {"ok": False, "detail": "AI_PROVIDER=none"}


class OpenAICompatibleProvider(AIProvider):
    name = "openai"

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._key}"} if self._key else {}

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.model)

    async def complete(self, system: str, user: str, max_tokens: int | None = None,
                       timeout: float | None = None) -> str:
        payload = {"model": self.model, "temperature": 0, "max_tokens": max_tokens or self.max_tokens,
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if self.reasoning_effort in ("low", "medium", "high"):
            payload["reasoning_effort"] = self.reasoning_effort
        async with httpx.AsyncClient(timeout=timeout or self.timeout) as client:
            try:
                r = await client.post(f"{self.base_url}/chat/completions", json=payload, headers=self._headers())
            except httpx.HTTPError as exc:
                raise AIProviderError(f"{self.name} unreachable: {type(exc).__name__}") from exc
        if r.status_code != 200:
            raise AIProviderError(f"{self.name} HTTP {r.status_code}: {r.text[:200]}")
        try:
            return r.json()["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, ValueError) as exc:
            raise AIProviderError("unexpected response shape") from exc

    async def ping(self) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=5) as client:
            try:
                r = await client.get(f"{self.base_url}/models", headers=self._headers())
            except httpx.HTTPError as exc:
                return {"ok": False, "detail": f"unreachable: {type(exc).__name__}"}
        if r.status_code != 200:
            return {"ok": False, "detail": f"HTTP {r.status_code}"}
        try:
            models = [m.get("id") for m in r.json().get("data", [])]
        except ValueError:
            models = []
        return {"ok": True, "models": models[:50], "modelAvailable": self.model in models if models else None}


class VLLMProvider(OpenAICompatibleProvider):
    name = "vllm"


class OpenWebUIProvider(OpenAICompatibleProvider):
    name = "openwebui"


class OllamaProvider(AIProvider):
    name = "ollama"

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.model)

    async def complete(self, system: str, user: str, max_tokens: int | None = None,
                       timeout: float | None = None) -> str:
        payload = {"model": self.model, "stream": False, "format": "json", "options": {"temperature": 0},
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        async with httpx.AsyncClient(timeout=timeout or self.timeout) as client:
            try:
                r = await client.post(f"{self.base_url}/api/chat", json=payload)
            except httpx.HTTPError as exc:
                raise AIProviderError(f"ollama unreachable: {type(exc).__name__}") from exc
        if r.status_code != 200:
            raise AIProviderError(f"ollama HTTP {r.status_code}: {r.text[:200]}")
        return (r.json().get("message") or {}).get("content", "")

    async def ping(self) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=5) as client:
            try:
                r = await client.get(f"{self.base_url}/api/tags")
            except httpx.HTTPError as exc:
                return {"ok": False, "detail": f"unreachable: {type(exc).__name__}"}
        models = [m.get("name") for m in r.json().get("models", [])] if r.status_code == 200 else []
        return {"ok": r.status_code == 200, "models": models, "modelAvailable": self.model in models}


class AnthropicProvider(AIProvider):
    """Claude, the app's AI. Current Claude models always think before they answer and that thinking counts toward
    ``max_tokens``, so every request gets THINKING_ROOM on top of what the caller wants for the answer itself."""

    name = "anthropic"
    THINKING_ROOM = 12000
    MIN_TIMEOUT = 120.0

    def __init__(self, settings: Settings):
        super().__init__(settings)
        self.base_url = self.base_url or "https://api.anthropic.com"
        self.model = self.model or DEFAULT_CLAUDE_MODEL

    @property
    def configured(self) -> bool:
        return bool(self._key)

    def _headers(self) -> dict[str, str]:
        return {"x-api-key": self._key, "anthropic-version": "2023-06-01", "content-type": "application/json"}

    async def complete(self, system: str, user: str, max_tokens: int | None = None,
                       timeout: float | None = None) -> str:
        return await self._send(user, system=system, max_tokens=max_tokens, timeout=timeout)

    async def look(self, jpeg: bytes, prompt: str, max_tokens: int = 500) -> str:
        """Answer a prompt about one picture (vision mode)."""
        image = {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(jpeg).decode()}
        return await self._send([{"type": "image", "source": image}, {"type": "text", "text": prompt}],
                                max_tokens=max_tokens)

    async def research(self, system: str, user: str, max_tokens: int | None = None,
                       max_searches: int = 3) -> tuple[str, list[dict[str, str]], str | None]:
        """Answer with Claude's own web search → (answer, pages it found, why a search failed). Cited pages have
        ``cited``. ``allowed_callers`` keeps it to plain searches: predictable cost, and every model can do it."""
        tool = {"type": "web_search_20260318", "name": "web_search", "max_uses": max_searches,
                "allowed_callers": ["direct"]}
        blocks = await self._blocks(user, system=system, max_tokens=max_tokens, timeout=240, tools=[tool])
        pages: dict[str, dict[str, str]] = {}
        failed = None
        last = -1
        for i, b in enumerate(blocks):
            if b.get("type") != "web_search_tool_result":
                continue
            last = i
            found = b.get("content")
            if isinstance(found, dict):
                failed = str(found.get("error_code") or "search failed").replace("_", " ")
            for r in found if isinstance(found, list) else []:
                if r.get("url"):
                    pages.setdefault(r["url"], {"url": r["url"], "title": r.get("title") or r["url"]})
        for b in blocks:
            for cite in b.get("citations") or []:
                if cite.get("url") in pages:
                    pages[cite["url"]]["cited"] = "yes"
        # Text before the last search is Claude saying what it is about to look up.
        return _text(blocks[last + 1:]) or _text(blocks), list(pages.values()), failed

    async def _send(self, content: str | list[dict[str, Any]], *, system: str | None = None,
                    max_tokens: int | None = None, timeout: float | None = None) -> str:
        return _text(await self._blocks(content, system=system, max_tokens=max_tokens, timeout=timeout))

    async def _blocks(self, content: str | list[dict[str, Any]], *, system: str | None = None,
                      max_tokens: int | None = None, timeout: float | None = None,
                      tools: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = [{"role": "user", "content": content}]
        payload: dict[str, Any] = {"model": self.model, "max_tokens": (max_tokens or self.max_tokens) + self.THINKING_ROOM,
                                   "messages": messages}
        headers = self._headers()
        if system:
            payload["system"] = system
        if tools:
            payload["tools"] = tools
        if self.reasoning_effort in ("low", "medium", "high") and not re.match(r"claude-(3|\w+-4)", self.model):
            payload["output_config"] = {"effort": self.reasoning_effort}
        if re.match(r"claude-(opus-5|fable-5|sonnet-5-[56])", self.model):
            # A question Claude's safety filter declines by mistake is retried on another Claude model.
            payload["fallbacks"] = "default"
            headers["anthropic-beta"] = "server-side-fallback-2026-07-01"
        blocks: list[dict[str, Any]] = []
        async with httpx.AsyncClient(timeout=max(timeout or self.timeout, self.MIN_TIMEOUT)) as client:
            for _ in range(4):              # a long web search can pause; sending it back lets Claude finish
                try:
                    r = await client.post(f"{self.base_url}/v1/messages", json=payload, headers=headers)
                except httpx.TimeoutException as exc:
                    raise AIProviderError("Claude took too long to answer — try again") from exc
                except httpx.HTTPError as exc:
                    raise AIProviderError(f"could not reach Claude ({type(exc).__name__}) — "
                                          "check the internet connection") from exc
                if r.status_code != 200:
                    if tools and r.status_code == 400 and re.search(r"web.search", r.text, re.I):
                        raise WebSearchOff("web search is switched off for this Claude account "
                                           "(Claude Console → Settings → Capabilities)")
                    raise AIProviderError(self._problem(r))
                try:
                    data = r.json()
                    costs.claude_used(str(data.get("model") or self.model), data.get("usage"))
                    got = list(data.get("content") or [])
                    blocks += got
                    text = _text(got)
                except (ValueError, AttributeError, TypeError) as exc:
                    raise AIProviderError("unexpected response from Claude") from exc
                if data.get("stop_reason") != "pause_turn":
                    break
                messages.append({"role": "assistant", "content": got})
            else:
                raise AIProviderError("Claude's web search took too long — try a simpler question")
        if data.get("stop_reason") == "refusal":
            raise AIProviderError("Claude declined to answer this one")
        if data.get("stop_reason") == "max_tokens" and not text:
            raise AIProviderError("Claude ran out of room before answering — try a simpler question")
        return blocks

    def _problem(self, r: httpx.Response) -> str:
        """A failed call in words the user can act on."""
        try:
            detail = str((r.json().get("error") or {}).get("message") or "")
        except (ValueError, AttributeError):
            detail = ""
        if "credit balance" in detail.lower():
            return "your Claude API account has no credit left — add some under Billing at platform.claude.com"
        if r.status_code == 401:
            return "Claude did not accept the API key — check it under Settings → AI assistant"
        if r.status_code == 404:
            return f"this API key can't use the model {self.model} — pick another under Settings → AI assistant"
        if r.status_code == 429:
            return "Claude's usage limit was reached — wait a minute and try again"
        if r.status_code >= 500:
            return f"Claude is busy or down right now (HTTP {r.status_code}) — try again shortly"
        return f"Claude HTTP {r.status_code}: {detail[:200]}"

    async def ping(self) -> dict[str, Any]:
        """Free check: the key is accepted and may use the chosen model. It can't see whether there is credit."""
        if not self._key:
            return {"ok": False, "detail": "no Claude API key yet"}
        async with httpx.AsyncClient(timeout=10) as client:
            try:
                r = await client.get(f"{self.base_url}/v1/models/{self.model}", headers=self._headers())
            except httpx.HTTPError as exc:
                return {"ok": False, "detail": f"could not reach Claude ({type(exc).__name__})"}
        if r.status_code != 200:
            return {"ok": False, "detail": self._problem(r)}
        return {"ok": True, "models": [self.model], "modelAvailable": True}


PROVIDERS: dict[str, type[AIProvider]] = {
    "none": NoProvider, "openai": OpenAICompatibleProvider, "vllm": VLLMProvider,
    "openwebui": OpenWebUIProvider, "ollama": OllamaProvider, "anthropic": AnthropicProvider,
}


def make_provider(settings: Settings) -> AIProvider:
    return PROVIDERS.get(settings.AI_PROVIDER, NoProvider)(settings)


def extract_json(text: str) -> dict[str, Any]:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if fence:
        text = fence.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise AIProviderError("model did not return JSON")
    try:
        data = json.loads(text[start:end + 1])
    except ValueError as exc:
        raise AIProviderError("model returned invalid JSON") from exc
    if not isinstance(data, dict):
        raise AIProviderError("model JSON is not an object")
    return data
