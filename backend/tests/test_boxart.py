"""Covers: which picture belongs to a title, and what happens when the collection can't be read."""

import asyncio
import json
import os
import time

import httpx
import pytest

from app.services import boxart
from app.services.boxart import BoxArtService

PNG = b"\x89PNG\r\n\x1a\nart"
FILES = {"Named_Boxarts": ["Ghostbusters (Europe) (Hit Squad) (Budget).png", "Ghostbusters (USA, Europe).png",
                           "Mayhem in Monsterland (Europe).png", "Last Ninja, The (Europe).png"],
         "Named_Titles": ["Only A Title (Europe).png"], "Named_Snaps": ["x.png"]}


@pytest.fixture
def web(monkeypatch):
    """GitHub, made up: the folder listings and the pictures."""
    state = {"down": False, "asked": []}

    def answer(request):
        state["asked"].append(request.url.path)
        if state["down"]:
            return httpx.Response(404)
        last = request.url.path.rpartition("/")[2]
        if request.url.host == "raw.githubusercontent.com":
            return httpx.Response(200, content=PNG) if any(last in f for f in FILES.values()) else httpx.Response(404)
        tree = [{"path": k, "sha": k} for k in FILES] if last == "master" else [{"path": p, "sha": "0"} for p in FILES[last]]
        return httpx.Response(200, json={"tree": tree})
    real = httpx.AsyncClient
    monkeypatch.setattr(boxart.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(answer), **kw))
    return state


def _find(service, title):
    got = asyncio.run(service.art_for(title))
    return got and (got[0], got[1].name)


def test_titles_find_their_picture(web, tmp_path):
    s = BoxArtService(lambda: tmp_path)
    assert _find(s, "Ghostbusters") == ("boxart", "libretro-boxart-ghostbusters-usa-europe.png"), "not the budget box"
    assert _find(s, "Mayhem in Monsterland +5")[1] == "libretro-boxart-mayhem-in-monsterland-europe.png"
    assert _find(s, "Ghostbusters (1984)(Activision)") == _find(s, "Ghostbusters")
    assert _find(s, "The Last Ninja") and _find(s, "Only a Title")[0] == "title"
    assert _find(s, "Nobody Knows This") is None and not s.out_of_reach
    assert sum("git/trees" in p for p in web["asked"]) == 3, "listed once"


def test_a_failure_is_not_remembered_as_no_covers(web, tmp_path, monkeypatch):
    web["down"] = True
    s = BoxArtService(lambda: tmp_path)
    assert _find(s, "Ghostbusters") is None and s.out_of_reach
    asked = len(web["asked"])
    assert _find(s, "Ghostbusters") is None and len(web["asked"]) == asked, "not asked again for every title"
    web["down"] = False
    monkeypatch.setattr(boxart, "RETRY_AFTER", 0)
    assert _find(s, "Ghostbusters") and not s.out_of_reach


def test_an_old_listing_is_better_than_none(web, tmp_path):
    s = BoxArtService(lambda: tmp_path)
    cache = s.folder / "libretro-index.json"
    cache.write_text(json.dumps({"boxart": {"ghostbusters": ["Ghostbusters (USA, Europe).png"]}, "title": {}}), encoding="utf-8")
    os.utime(cache, (time.time() - 30 * 86400,) * 2)
    web["down"] = True
    assert asyncio.run(s.find("Ghostbusters")) == ("boxart", "Ghostbusters (USA, Europe).png")
