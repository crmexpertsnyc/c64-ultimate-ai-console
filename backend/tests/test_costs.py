"""🔎 Claude or Brave web search, the model that reads the results, and 💰 what it costs."""

import json
from datetime import date

import httpx
import pytest

from app.ai import costs, providers
from app.ai.providers import AIProviderError, WebSearchOff, make_provider
from app.config import Settings
from app.models.db import init_db
from app.services import ask as ask_mod

PAGE = "https://example.test/new-games"
ANSWER = {"answer": "**Zeta Wing** is new [1].", "games": [], "sources": [{"n": 1, "url": PAGE}, {"n": 2, "url": "https://made.up/x"}]}


def reply(text, stop="end_turn", searches=1, model="claude-opus-5-6", results=((PAGE, "New games"),), cite=None):
    block = {"type": "text", "text": text}
    if cite:
        block["citations"] = [{"type": "web_search_result_location", "url": cite}]
    found = [{"type": "web_search_result", "url": u, "title": t} for u, t in results]
    return {"model": model, "stop_reason": stop, "usage": {"input_tokens": 10000, "output_tokens": 1000,
                                                           "server_tool_use": {"web_search_requests": searches}},
            "content": [*([{"type": "text", "text": "Let me look {that} up."}, {"type": "server_tool_use", "name": "web_search"},
                           {"type": "web_search_tool_result", "content": found}] if results else []), block]}


@pytest.fixture
def claude(monkeypatch):
    """Claude's HTTP replies, one after another; returns the request bodies sent."""
    real, sent = httpx.AsyncClient, []

    def use(*replies):
        queue = list(replies)

        def handler(request):
            sent.append(json.loads(request.content))
            r = queue.pop(0)
            return r if isinstance(r, httpx.Response) else httpx.Response(200, json=r)
        monkeypatch.setattr(providers.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
        return sent
    return use


def turn_on(c, **over):
    cont = c.app.state.container
    cont.config.update({"AI_API_KEY": "test-key", "WEB_SEARCH_ENGINE": "claude", **over})
    cont.provider = make_provider(cont.settings)
    return cont


def test_claude_searches_and_the_cost_is_shown(app_client, claude):
    sent = claude(reply(json.dumps(ANSWER)))
    with app_client() as c:
        turn_on(c, WEB_SEARCH_MAX=2)
        a = c.post("/api/ask", json={"question": "what new games are out?"}).json()
        assert a["answer"].startswith("**Zeta Wing**") and a["searchEngine"] == "claude" and a["webSearch"]
        assert a["sources"] == [{"n": 1, "title": "New games", "url": PAGE}]       # an address it never found is left out
        assert a["cost"]["usd"] == pytest.approx(0.04 + 0.02 + 0.01) and a["cost"]["claudeSearches"] == 1
        assert sent[0]["tools"][0]["max_uses"] == 2 and sent[0]["model"] == "claude-opus-5-6"
        m = c.get("/api/ai/costs").json()
        assert m["month"]["usd"] == pytest.approx(0.07) and m["month"]["claudeCalls"] == 1 and m["engine"] == "claude"


def test_web_answers_can_use_another_model(app_client, claude):
    sent = claude(reply(json.dumps(ANSWER), model="claude-haiku-5-5"))
    with app_client() as c:
        turn_on(c, WEB_SEARCH_MODEL="Haiku")
        a = c.post("/api/ask", json={"question": "what new games are out?"}).json()
        assert sent[0]["model"] == a["model"] == "claude-haiku-5-5"
        assert a["cost"]["usd"] == pytest.approx(0.001 + 0.0005 + 0.01)
        cont = c.app.state.container
        assert cont.ask.answering("off").model == "claude-opus-5-6"                 # only when the web was used


def test_brave_with_its_own_model_and_cost(app_client, claude, monkeypatch):
    async def fake(query, key, count=8, timeout=10):  # noqa: ANN001
        costs.brave_used()
        return [{"title": "New games", "url": PAGE, "description": "Zeta Wing"}]
    monkeypatch.setattr(ask_mod, "brave_search", fake)
    sent = claude(reply(json.dumps({**ANSWER, "sources": [1]}), searches=0, results=(), model="claude-sonnet-5-6"))
    with app_client() as c:
        turn_on(c, WEB_SEARCH_ENGINE="brave", BRAVE_API_KEY="k", WEB_SEARCH_MODEL="claude-sonnet-5-6")
        a = c.post("/api/ask", json={"question": "what new games are out?"}).json()
        assert a["searchEngine"] == "brave" and "tools" not in sent[0] and sent[0]["model"] == "claude-sonnet-5-6"
        assert a["cost"]["searchUsd"] == pytest.approx(0.005) and a["cost"]["usd"] == pytest.approx(0.035)


def test_search_switched_off_in_the_claude_account(app_client, claude):
    off = httpx.Response(400, json={"error": {"message": "Web search is not enabled for this organization."}})
    claude(off, reply('{"answer": "From memory.", "games": []}', searches=0, results=()))
    with app_client() as c:
        turn_on(c)
        a = c.post("/api/ask", json={"question": "what new games are out?"}).json()
        assert a["answer"] == "From memory." and not a["webSearch"] and "switched off" in a["searchNote"]


def test_off_means_off(app_client, claude):
    sent = claude(reply('{"answer": "ok", "games": []}', searches=0, results=()))
    with app_client() as c:
        turn_on(c, ASK_WEB_SEARCH=False)
        assert c.post("/api/ask", json={"question": "who made bruce lee?"}).json()["searchEngine"] is None
        assert "tools" not in sent[0]


def _provider():
    return make_provider(Settings(_env_file=None, AI_API_KEY="k"))


async def test_a_paused_search_is_continued_and_all_of_it_counted(claude):
    paused = reply("", stop="pause_turn")
    sent = claude(paused, reply("Done", cite=PAGE))
    with costs.meter() as spent:
        text, pages, failed = await _provider().research("s", "u")
    assert text == "Done" and failed is None and pages == [{"url": PAGE, "title": "New games", "cited": "yes"}]
    assert sent[1]["messages"][1] == {"role": "assistant", "content": paused["content"]}
    assert spent.to_dict()["claudeSearches"] == 2


async def test_endless_pauses_stop(claude):
    claude(*[reply("", stop="pause_turn")] * 4)
    with pytest.raises(AIProviderError, match="too long"):
        await _provider().research("s", "u")


async def test_search_off_has_its_own_error(claude):
    claude(httpx.Response(400, json={"error": {"message": "web search is not enabled"}}))
    with pytest.raises(WebSearchOff):
        await _provider().research("s", "u")


def test_prices():
    million = {"input_tokens": 1_000_000, "output_tokens": 1_000_000}
    assert costs.claude_usd("claude-opus-5-6", million) == 24
    assert costs.claude_usd("claude-haiku-5-5", {"input_tokens": 50_000}) == pytest.approx(0.005)
    assert costs.claude_usd("claude-haiku-5-5", {"input_tokens": 200_000}) == pytest.approx(0.1)     # long prompts cost more
    assert costs.claude_usd("claude-opus-5-6", {"cache_read_input_tokens": 1_000_000}) == pytest.approx(0.2)
    assert costs.claude_usd("claude-new-9", million) is None
    for model in costs.MODELS:
        assert costs.estimate("off", model) < costs.estimate("brave", model) < costs.estimate("claude", model)


def test_month_starts_again(tmp_path):
    day = [date(2026, 12, 31)]
    ledger = costs.Ledger(init_db(f"sqlite:///{(tmp_path / 'c.db').as_posix()}"), today=lambda: day[0])
    ledger.add("brave", "", searches=1, usd=0.005)
    ledger.add("brave", "", searches=1, usd=0.005)
    ledger.add("claude", "claude-new-9", unpriced=1)
    m = ledger.month()
    assert m["usd"] == pytest.approx(0.01) and m["braveSearches"] == 2 and not m["complete"]
    day[0] = date(2027, 1, 1)
    assert ledger.month()["usd"] == 0 and ledger.month()["since"] == "2026-12-31"


def test_a_model_of_your_own_has_no_cost():
    with costs.meter() as spent:
        pass
    assert spent.to_dict() is None
