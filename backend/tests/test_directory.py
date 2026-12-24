# ruff: noqa: E501  (sample pages are kept as the sites send them)
"""🧭 Web directory: the sites, their weekly check, the feeds they give What's new, and the shelves of titles to load."""

import json
from datetime import UTC, datetime
from email.utils import format_datetime

import httpx
import pytest

from app.services import directory, sources
from app.services.directory import DirectoryService, find_feed, judge, new_links
from app.services.news import FEEDS, NewsService, hot_topics, parse_pouet, topic_of

NOW = format_datetime(datetime.now(UTC))


def _rss(*titles, link="https://e.example/"):
    items = "".join(f"<item><title>{t}</title><link>{link}{n}</link><guid>{link}{n}</guid><pubDate>{NOW}</pubDate></item>"
                    for n, t in enumerate(titles))
    return f"<rss><channel>{items}</channel></rss>"


def _service(tmp_path, handler):
    return DirectoryService(lambda: tmp_path, lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True))


def test_the_directory_file_is_sound():
    entries = directory.entries()
    assert len(entries) == 316 and all(e["name"] and e["section"] and e["url"].startswith("http") for e in entries)
    keys = [f["source"] for f in directory.feeds()]
    assert len(keys) == len(set(keys)) and not set(keys) & {f["source"] for f in FEEDS}
    assert all(len(k) <= 40 for k in keys)                                    # fits the database column
    known = {f["source"] for f in FEEDS}
    assert all(e["source"] in known for e in entries if "source" in e)


def test_judging_a_site():
    assert judge(200, "<title>Lemon64</title>") == "ok"
    assert judge(403, "") == "blocked" and judge(404, "") == "down" and judge(500, "") == "down"
    assert judge(200, "<title>Best Online Casino 2026</title>") == "taken"
    assert judge(200, "<title>C64 games</title><a>casino</a>") == "ok"         # an advert doesn't make it another site


def test_only_the_sites_own_feed_is_used():
    page = ('<link rel="alternate" type="application/rss+xml" title="Comments" href="/comments/feed/">'
            '<link rel="alternate" type="application/rss+xml" href="https://ads.example/feed">'
            '<link rel="alternate" type="application/rss+xml" href="/feed/">')
    assert find_feed(page, "https://www.site.example/x") == "https://www.site.example/feed/"
    assert find_feed("<p>none</p>", "https://site.example/") is None


def test_new_sites_from_link_lists():
    page = ('<a href="https://new.example/a">A new <b>site</b></a><a href="https://new.example/b">Again</a>'
            '<a href="https://known.example/">Known</a><a href="https://www.facebook.com/x">Facebook</a>'
            '<a href="https://lucky.example/">Casino bonus</a><a href="javascript:alert(1)">Bad link</a>')
    assert new_links(page, "https://list.example/", {"known.example"}, "List") == [
        {"name": "A new site", "url": "https://new.example/a", "via": "List"}]


async def test_weekly_check(tmp_path, monkeypatch):
    sites = [{"section": "C64", "name": "Blog", "url": "https://blog.example/"},
             {"section": "Amiga sites", "name": "Lost", "url": "https://lost.example/",
              "feed": {"source": "lost", "kind": "news", "url": "https://lost.example/feed"}},
             {"section": "C64", "name": "Gone", "url": "https://gone.example/"},
             {"section": "Groups", "name": "Group", "url": "https://www.facebook.com/groups/x/"}]
    monkeypatch.setattr(directory, "entries", lambda: tuple(sites))
    monkeypatch.setattr(directory, "LINK_LISTS", [{"label": "List", "url": "https://list.example/"}])
    asked, online = [], {"on": True}

    def handler(req):
        asked.append(req.url.host)
        if not online["on"]:
            raise httpx.ConnectError("offline")
        pages = {"https://blog.example/": '<link type="application/rss+xml" href="/feed">', "https://blog.example/feed": _rss("Hi"),
                 "https://lost.example/": "<title>Casino</title>", "https://list.example/": '<a href="https://new.example/">New one</a>'}
        body = pages.get(str(req.url))
        return httpx.Response(200, text=body) if body else httpx.Response(404)

    svc = _service(tmp_path, handler)
    assert [f["source"] for f in svc.feeds()] == ["lost"]
    r = await svc.refresh()
    assert (r["checked"], r["found"], r["new"]) == (3, 1, 1) and "www.facebook.com" not in asked
    again = _service(tmp_path, handler)                                        # remembered across restarts
    [feed] = again.feeds()                                                     # the new feed in, the taken-over site out
    assert feed["url"] == "https://blog.example/feed" and feed["filter"] is True
    state = {e["name"]: (e["state"], e["news"]) for e in again.listing()["entries"]}
    assert state == {"Blog": ("ok", True), "Lost": ("taken", False), "Gone": ("down", False), "Group": (None, False), "New one": (None, False)}
    online["on"] = False
    with pytest.raises(RuntimeError):                                          # no internet: nothing is marked as gone
        await again.refresh()
    assert again.listing()["entries"][0]["state"] == "ok"


async def test_daily_shelves_keep_their_last_list(tmp_path, monkeypatch):
    fail = {"demos": False}

    def handler(req):
        q = req.url.params["q"]
        if "_demos" in q and fail["demos"]:
            return httpx.Response(503)
        return httpx.Response(200, json={"response": {"docs": [
            {"identifier": "Pac_1", "title": "Pac-Man", "emulator_ext": "d64", "year": 1983, "creator": ["Atari"]},
            {"identifier": "Pac_2", "title": "Pac-Man", "emulator_ext": "d64"}, {"identifier": "Tar", "title": "Big archive"},
            {"identifier": "Adult_1", "title": "Strip Something", "emulator_ext": "d64"}, {"identifier": "bad id", "title": "X", "emulator_ext": "d64"}]}})

    monkeypatch.setattr(sources, "_client", lambda timeout=12: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    svc = _service(tmp_path, handler)
    assert [s["key"] for s in svc.shelves()["shelves"]] == ["covert"]          # before the first check
    await svc.refresh_shelves()
    first = {s["key"]: [i["id"] for i in s["items"]] for s in svc.shelves()["shelves"]}
    assert first["games"] == ["Pac_1"] and len(first) == 5
    fail["demos"] = True
    r = await svc.refresh_shelves()
    assert r["errors"] == ["✨ Popular demos"]
    assert {s["key"]: [i["id"] for i in s["items"]] for s in svc.shelves()["shelves"]} == first


def test_pouet_downloads_only_from_known_places():
    f = sources.pouet_file
    assert f("https://files.scene.org/view/parties/2008/x08/a.zip") == "https://archive.scene.org/pub/parties/2008/x08/a.zip"
    assert f("http://csdb.dk/getinternalfile.php/1/a.d64") == "https://csdb.dk/getinternalfile.php/1/a.d64"
    assert f("https://csdb.dk/release/?id=5") == "https://csdb.dk/release/?id=5"
    assert f("https://evil.example/a.zip") is None and f("https://csdb.dk/user/?id=1") is None and f("") is None


async def test_loading_from_pouet_and_covert_bitops(monkeypatch):
    def handler(req):
        u = str(req.url)
        if "search/prod" in u:
            return httpx.Response(200, json={"results": {
                "1": {"id": "1", "name": "Edge of Disgrace", "platforms": {"76": {"slug": "commodore64"}}, "releaseDate": "2008-10-15",
                      "download": "https://files.scene.org/view/x/a.zip", "groups": [{"name": "Booze Design"}], "type": "demo"},
                "2": {"id": "2", "name": "Edge of Disgrace", "platforms": {"1": {"slug": "windows"}}}}})
        if "v1/prod/" in u:
            link = "https://files.scene.org/view/x/a.zip" if req.url.params["id"] == "1" else "https://evil.example/a.zip"
            return httpx.Response(200, json={"prod": {"download": link}})
        return httpx.Response(200, content=b"PK data") if req.url.host in ("archive.scene.org", "cadaver.github.io") else httpx.Response(404)

    monkeypatch.setattr(sources, "_client", lambda timeout=12: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    [hit] = (await sources.search_all("Edge of Disgrace"))["results"]
    assert (hit["source"], hit["id"], hit["publisher"], hit["year"], hit["playable"]) == ("pouet", "1", "Booze Design", 2008, True)
    assert (await sources.fetch("pouet", "1"))[:2] == ("a.zip", b"PK data")
    assert (await sources.fetch("covert", "mw4"))[0] == "mw4.zip"
    for source, ident in (("pouet", "2"), ("pouet", "x"), ("covert", "../secret")):
        with pytest.raises(sources.SourceError):
            await sources.fetch(source, ident)
    assert [r["id"] for r in (await sources.search_all("Hessian"))["results"]] == ["hessian_v12"]


def test_topics():
    assert topic_of("A new Amiga 1200 case") == "amiga" and topic_of("Toki for the C64 and Amiga", "amiga") is None
    assert topic_of("New C64 cartridge", "hardware") == "hardware" and topic_of("Something") is None
    hot = hot_topics([("Toki Remastered is out", "a"), ("Toki Remastered longplay", "b"), ("Ghosts 'n Goblins", "a"),
                      ("New C64 Game", "a"), ("New C64 Game", "b")])
    assert [(h["text"], h["sources"]) for h in hot] == [("Toki Remastered", 2)]


POUET = f"""<rss xmlns:pouet="https://www.pouet.net/faq.php#faq12"><channel>
<item><title>Next Level by Performers</title><pouet:title>Next Level</pouet:title><pouet:group>Performers</pouet:group><pouet:type>demo</pouet:type>
<pouet:platform>Commodore 64</pouet:platform><link>https://www.pouet.net/prod.php?which=77</link><pubDate>{NOW}</pubDate></item>
<item><title>Other</title><pouet:platform>Amiga AGA</pouet:platform><link>https://www.pouet.net/prod.php?which=78</link></item></channel></rss>"""


def test_directory_feeds_in_whats_new(app_client, monkeypatch):
    assert [i["guid"] for i in parse_pouet(POUET)] == ["pouet:77"]
    with app_client() as c:
        svc = c.app.state.container.news
        svc.retry_after = 0
        tries = []

        async def fetch(url):
            if "lastprodsreleased" in url:
                return POUET
            if "api.pouet.net" in url:
                return json.dumps({"prod": {"download": "https://files.scene.org/view/x/a.zip"}})
            if "amiga-news.de" in url:
                return _rss("AmigaOS update", "A C64 story", link="https://amiga.example/")
            if "1541ultimate/releases" in url:
                return _rss("v1", "v2", "v3", "v4", link="https://gh.example/")
            if "indieretronews" in url:
                tries.append(url)
                if len(tries) == 1:                                             # a passing server error is tried again
                    req = httpx.Request("GET", url)
                    raise httpx.HTTPStatusError("503", request=req, response=httpx.Response(503, request=req))
                return _rss("Back again", link="https://irn.example/")
            return "<rss><channel></channel></rss>"
        svc._fetch = fetch
        assert not c.portal.call(svc.refresh, svc.all_feeds())["errors"] and len(tries) == 2

        def titles(**kw):
            return {i["title"] for i in c.get("/api/news", params=kw).json()["items"]}
        assert titles(kind="news", category="amiga") == {"AmigaOS update"}
        assert "AmigaOS update" not in titles(kind="news") and {"A C64 story", "Back again"} <= titles(kind="news")
        assert "AmigaOS update" in titles(q="amigaos")                          # a search looks everywhere
        firmware = titles(kind="news", category="hardware")
        assert len(firmware) == 3 and all(t.startswith("Ultimate Firmware GitHub: v") for t in firmware)
        [demo] = c.get("/api/news", params={"kind": "release"}).json()["items"]
        assert demo["playable"] and demo["sourceLabel"] == "Pouet Demoscene"

        async def fake(source, ident):
            assert (source, ident) == ("pouet", "77")
            return "next.prg", b"\x01\x08\x00\x00", "https://www.pouet.net/prod.php?which=77"
        monkeypatch.setattr(sources, "fetch", fake)
        assert c.post(f"/api/news/{demo['id']}/add").json()["gameId"]
        assert c.get("/api/news/topics").json() == {"topics": []}


async def test_youtube_is_read_gently():
    svc = NewsService(None, None)
    feeds = [{"source": f"youtube:{n}", "label": str(n), "kind": "video", "url": str(n)} for n in range(8)]
    asked, working = [], {"on": False}

    async def fetch(url):
        asked.append(url)
        if not working["on"]:
            req = httpx.Request("GET", "https://yt.example/")
            raise httpx.HTTPStatusError("503", request=req, response=httpx.Response(503, request=req))
        return '<feed xmlns="http://www.w3.org/2005/Atom"></feed>'
    svc._fetch = fetch
    _, _, notes = await svc._channels(feeds)
    assert asked == ["0", "1", "2"] and "YouTube" in notes                      # refused three times: it stops
    working["on"] = True
    read, _, notes = await svc._channels(feeds)
    assert asked[3:6] == ["3", "4", "5"] and len(read) == 8 and not notes        # the untried ones go first
    assert (await svc._channels(feeds))[0] == []                                # just read: left alone


def test_everything_refreshes_at_least_weekly(app_client):
    with app_client() as c:
        jobs = {j["key"]: j for j in c.get("/api/updates").json()["jobs"]}
        assert {"news", "news-directory", "directory", "shelves", "game-store"} <= set(jobs)
        assert all(j["everyDefault"] <= 7 * 86400 for j in jobs.values())
        assert len(c.get("/api/directory").json()["entries"]) == 316
        assert c.get("/api/directory/shelves").json()["shelves"][0]["key"] == "covert"
