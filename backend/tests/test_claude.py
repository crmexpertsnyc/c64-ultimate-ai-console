"""Claude is the app's AI: defaults, the request it sends, and errors in plain words."""

import httpx
import pytest

from app.ai import providers
from app.ai.providers import AIProviderError, AnthropicProvider, make_provider
from app.config import Settings


@pytest.fixture
def claude(monkeypatch):
    """A Claude provider whose HTTP calls go to `reply`; returns (provider factory, requests seen)."""
    import json
    seen = []
    real = httpx.AsyncClient

    def _make(status=200, body=None, **settings):
        def handler(request):
            seen.append((request, json.loads(request.content) if request.content else None))
            return httpx.Response(status, json=body or {})
        monkeypatch.setattr(providers.httpx, "AsyncClient",
                            lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
        return make_provider(Settings(_env_file=None, AI_API_KEY="test-key", **settings))
    return _make, seen


def test_claude_is_the_default():
    p = make_provider(Settings(_env_file=None))
    assert isinstance(p, AnthropicProvider) and p.model == "claude-opus-5-6"
    assert not p.configured  # until a key is entered


async def test_request_leaves_room_for_thinking(claude):
    make, seen = claude
    p = make(body={"stop_reason": "end_turn", "content": [{"type": "thinking", "thinking": ""},
                                                          {"type": "text", "text": "Hello"}]})
    assert await p.complete("sys", "hi", max_tokens=100) == "Hello"
    request, body = seen[0]
    assert str(request.url) == "https://api.anthropic.com/v1/messages"
    assert body["max_tokens"] > 10000 and body["output_config"] == {"effort": "low"} and body["system"] == "sys"
    assert body["fallbacks"] == "default" and "server-side-fallback" in request.headers["anthropic-beta"]
    assert "temperature" not in body


async def test_haiku_has_no_fallback(claude):
    make, seen = claude
    await make(body={"content": []}, AI_MODEL="claude-haiku-5-5").complete("s", "u")
    assert "fallbacks" not in seen[0][1] and "anthropic-beta" not in seen[0][0].headers


async def test_picture_is_sent(claude):
    make, seen = claude
    p = make(body={"content": [{"type": "text", "text": "{}"}]})
    assert await p.look(b"jpeg", "what is this?") == "{}"
    assert [b["type"] for b in seen[0][1]["messages"][0]["content"]] == ["image", "text"]


@pytest.mark.parametrize(("status", "body", "words"), [
    (401, {"error": {"message": "invalid x-api-key"}}, "did not accept the API key"),
    (400, {"error": {"message": "Your credit balance is too low"}}, "no credit left"),
    (404, {"error": {"message": "model"}}, "can't use the model"),
    (429, {}, "usage limit"),
    (529, {}, "busy"),
    (200, {"stop_reason": "refusal", "content": []}, "declined"),
    (200, {"stop_reason": "max_tokens", "content": []}, "ran out of room"),
])
async def test_problems_in_plain_words(claude, status, body, words):
    make, _ = claude
    with pytest.raises(AIProviderError, match=words):
        await make(status=status, body=body).complete("s", "u")


async def test_ping_checks_key_and_model(claude):
    make, seen = claude
    assert (await make(body={"id": "claude-opus-5-6"}).ping())["ok"]
    assert seen[0][0].url.path == "/v1/models/claude-opus-5-6"
    assert "API key" in (await make(status=401).ping())["detail"]


def test_ask_says_a_claude_key_is_missing(app_client):
    with app_client() as c:
        r = c.post("/api/ask", json={"question": "what is the best game?"})
        assert r.status_code == 409 and "Claude API key" in r.json()["detail"]


@pytest.mark.parametrize(("typed", "model"), [
    ("Opus 5.6", "claude-opus-5-6"), ("Claude Sonnet 5.6", "claude-sonnet-5-6"), ("haiku", "claude-haiku-5-5"),
    ("", "claude-opus-5-6"), ("claude-opus-4-8", "claude-opus-4-8"), ("something else", "something else"),
])
def test_model_names_people_type(typed, model):
    assert Settings(_env_file=None, AI_MODEL=typed).model_dump()["AI_MODEL"] == model


def test_other_providers_keep_their_model_name():
    assert Settings(_env_file=None, AI_PROVIDER="ollama", AI_MODEL="Opus 5.6").AI_MODEL == "Opus 5.6"
