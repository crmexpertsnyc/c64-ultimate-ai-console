"""A site that says "too many requests" is left alone, by everything the console does there by itself."""

import asyncio
import time
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.models.db import NewsItem
from app.services import news as news_mod
from app.services.imports import ImportError_
from app.services.site_rest import LONGEST, REST, SiteRest


def _answer(code, **headers):
    return httpx.Response(code, headers=headers, request=httpx.Request("GET", "https://csdb.dk/x"))


def _error(code, **headers):
    return httpx.HTTPStatusError("no", request=httpx.Request("GET", "https://csdb.dk/x"), response=_answer(code, **headers))


@pytest.fixture
def box(app_client):
    with app_client() as client:
        yield client.app.state.container


def test_the_pause_is_long_and_kept_over_a_restart(tmp_path):
    rest = SiteRest(lambda: tmp_path)
    for other in (_answer(200), _error(404), OSError()):
        assert not rest.refused("csdb", other)
    assert not rest.resting("csdb")
    assert rest.refused("csdb", _error(429))
    again = SiteRest(lambda: tmp_path)
    assert again.resting("csdb") and not again.resting("itch")
    assert abs(again._until["csdb"] - time.time() - REST) < 60


@pytest.mark.parametrize(("asked", "pause"), [("5", REST), (str(2 * REST), 2 * REST), ("99999999", LONGEST), ("soon", REST)])
def test_the_site_can_ask_for_longer_but_not_for_ever(asked, pause):
    rest = SiteRest()
    rest.refused("csdb", _answer(503, **{"retry-after": asked}))
    assert abs(rest._until["csdb"] - time.time() - pause) < 60


def test_a_damaged_file_is_no_problem(tmp_path):
    for text in ("{", "[1]", '{"csdb": "x"}', '{"csdb": null}'):
        (tmp_path / "site-rest.json").write_text(text)
        assert not SiteRest(lambda: tmp_path).resting("csdb")


def _releases(box, **count):
    now = datetime.now(UTC)
    with box.sf() as s:
        s.query(NewsItem).delete()
        for source, n in count.items():
            for i in range(n):
                s.add(NewsItem(guid=f"{source}{i}", source=source, kind="release", title=f"{source} {i}",
                               url=f"https://{source}/{i}", published_at=now - timedelta(days=1)))
        s.commit()


def _pages(box, refuse=(), fail=()):
    asked = []

    async def fetch(url):
        asked.append(url)
        if any(x in url for x in refuse):
            raise _error(429)
        if any(x in url for x in fail):
            raise OSError("no answer")
        return "<html></html>"
    box.news._fetch = fetch
    return asked


def test_popularity_stops_at_the_first_refusal_and_goes_on_elsewhere(box):
    _releases(box, csdb=30, itch=4)
    asked = _pages(box, refuse=("csdb",))
    assert asyncio.run(box.news.update_stats(gap=0)) == 4
    assert len([u for u in asked if "csdb" in u]) == 1 and len([u for u in asked if "itch" in u]) == 4
    asked.clear()
    assert asyncio.run(box.news.update_stats(gap=0)) == 0 and asked == [], "still resting"


def test_popularity_asks_csdb_for_a_few_pages_at_a_time(box):
    _releases(box, csdb=news_mod.CSDB_PER_RUN + 10)
    asked = _pages(box)
    assert asyncio.run(box.news.update_stats(gap=0)) == news_mod.CSDB_PER_RUN
    assert asyncio.run(box.news.update_stats(gap=0)) == 10 and len(set(asked)) == len(asked)


def test_a_site_that_does_not_answer_is_not_asked_a_hundred_times(box):
    _releases(box, csdb=20)
    asked = _pages(box, fail=("csdb",))
    asyncio.run(box.news.update_stats(gap=0))
    assert len(asked) == news_mod.GIVE_UP and not box.rest.resting("csdb")


def test_there_is_a_wait_after_a_failure_too(box, monkeypatch):
    _releases(box, csdb=3)
    _pages(box, fail=("csdb",))
    waits = []

    async def sleep(s):
        waits.append(s)
    monkeypatch.setattr(news_mod.asyncio, "sleep", sleep)
    asyncio.run(box.news.update_stats(gap=1))
    assert waits == [news_mod.CSDB_SLOWER] * 2


def _refusing(monkeypatch):
    asked = []

    def handler(request):
        asked.append(str(request.url))
        return httpx.Response(429)
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(**{**kw, "transport": httpx.MockTransport(handler)}))
    return asked


def test_a_refused_picture_is_not_remembered_as_missing(box, monkeypatch):
    asked = _refusing(monkeypatch)
    assert asyncio.run(box.screenshots.csdb_art("123")) is None
    assert not list(box.screenshots.art_folder.glob("csdb-123*")) and box.rest.resting("csdb")
    assert asyncio.run(box.screenshots.csdb_art("124")) is None and len(asked) == 1


def test_a_person_is_told_and_may_still_try(box, monkeypatch):
    asked = _refusing(monkeypatch)
    for n in (1, 2):
        with pytest.raises(ImportError_, match="limiting requests"):
            asyncio.run(box.imports.download("https://csdb.dk/release/?id=1"))
        assert len(asked) == n
