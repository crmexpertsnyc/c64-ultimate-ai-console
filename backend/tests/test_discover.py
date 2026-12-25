"""Home and discovery (feature matrix G). Made-up items; nothing is fetched."""

from datetime import UTC, date, datetime, timedelta

from app.models.compat import CompatEntry
from app.models.db import Game, GameIssue, Media
from app.services.discover import _history, on_this_day, release_key
from app.services.moment import daily_moment

NOW = datetime.now(UTC)


def item(title, source, author=None, days=1, **kw):
    return {
        "guid": f"{source}:{title}:{author}",
        "source": source,
        "kind": "release",
        "category": "game",
        "title": title,
        "url": f"https://{source}.example/{title}",
        "author": author,
        "published_at": NOW - timedelta(days=days),
        **kw,
    }


def test_one_card_for_the_same_release_from_two_sites(app_client):
    with app_client() as c:
        news = c.app.state.container.news
        news.store_items(
            [
                item("Orbit Runner V1.1 (C64)", "itch", "Nova Games", 3),
                item("Orbit Runner", "csdb", "Nova", 2, playable=True),
                item("Orbit Runner 2", "csdb", "Nova"),
                item("Maze", "itch", "Ann"),
                item("Maze", "csdb", "Bob"),
            ]
        )
        got = c.get("/api/news", params={"kind": "release"}).json()
        cards = {i["title"]: i for i in got["items"]}
        assert len(got["items"]) == 4 and got["counts"]["release"] == 4  # two different games are both named Maze
        assert [a["url"] for a in cards["Orbit Runner"]["alsoAt"]] == ["https://itch.example/Orbit Runner V1.1 (C64)"]
        assert cards["Orbit Runner 2"]["alsoAt"] == [] and release_key("Orbit Runner 2") != release_key("Orbit Runner")
        page = c.get("/api/news", params={"kind": "release", "limit": 2, "offset": 2}).json()["items"]
        assert len(page) == 2


def test_hide_and_show_again_per_person(app_client):
    with app_client() as c:
        c.app.state.container.news.store_items([item("One", "csdb"), item("Two", "itch")])
        titles = lambda **k: {i["title"] for i in c.get("/api/news", **k).json()["items"]}  # noqa: E731
        guid = next(i["guid"] for i in c.get("/api/news").json()["items"] if i["title"] == "One")
        c.post("/api/hidden", json={"kind": "news", "key": guid, "label": "One"})
        c.post("/api/hidden", json={"kind": "news", "key": guid, "label": "One"})
        c.post("/api/hidden", json={"kind": "source", "key": "itch", "label": "itch.io"})
        assert titles() == set() and len(c.get("/api/hidden").json()["items"]) == 2
        pid = c.post("/api/profiles", json={"name": "Two"}).json()["id"]
        assert titles(headers={"X-C64-Profile": str(pid)}) == {"One", "Two"}
        assert c.delete("/api/hidden", params={"kind": "source", "key": "itch"}).json() == {"shown": 1} and titles() == {"Two"}
        assert c.delete("/api/hidden").json() == {"shown": 1} and titles() == {"One", "Two"}


def test_week_and_times_survive_new_items_and_a_restart(app_client):
    with app_client() as c:
        news = c.app.state.container.news
        news.store_items([item("Fresh", "csdb"), item("Old", "csdb", days=20)])
        week = c.get("/api/news/week").json()
        assert [i["title"] for g in week["groups"] for i in g["items"]] == ["Fresh"]
        news.digest = {"headline": "A week", "intro": "", "picks": [], "madeAt": NOW.isoformat()}
        src = news.all_feeds()[0]["source"]
        news.state["checkedAt"] = news.last_ok[src] = (NOW - timedelta(days=4)).isoformat()
        news._keep()
        news.store_items([item("Newer", "csdb")])
        assert news.digest
        again = type(news)(None, news.sf, data_path=news._data_path)
        st = again.status()
        assert again.digest["headline"] == "A week" and st["stale"] and st["checkedAt"]
        feed = next(f for f in st["feeds"] if f["source"] == src)
        assert feed["old"] and feed["lastOk"]
        news._state_file.write_text("{broken")
        assert type(news)(None, news.sf, data_path=news._data_path).digest is None


def test_game_of_the_day_can_be_played_and_says_why(app_client):
    with app_client() as c:
        box = c.app.state.container
        with box.sf() as s:
            for i, (title, cat, missing) in enumerate([("Good", "game", False), ("Demo", "demo", False), ("Gone", "game", True)]):
                s.add(
                    Game(
                        group_key=f"t:{i}",
                        title=title,
                        normalized_title=title.lower(),
                        format="prg",
                        category=cat,
                        media=[Media(path=f"/x/{i}.prg", format="prg", size=1, missing=missing, info={})],
                    )
                )
            s.commit()
        picks = [daily_moment(box, date(2026, 1, 1) + timedelta(days=n))["game"] for n in range(20)]
        assert {p["title"] for p in picks} == {"Good"} and picks[0]["reason"] == "In your library, not played yet"
        c.post("/api/hidden", json={"kind": "game", "key": str(picks[0]["id"])})
        assert "game" not in daily_moment(box, date(2026, 1, 1))


def test_on_this_day_has_dates_and_sources():
    day = on_this_day(date(2026, 4, 29))
    assert day["today"] and day["items"][0]["date"] == "1994-04-29" and day["items"][0]["years"] == 32
    ahead = on_this_day(date(2026, 12, 31))
    assert (
        not ahead["today"]
        and ahead["items"][0]["date"] == "1984-01-13"
        and ahead["inDays"] == 13
        and ahead["items"][0]["years"] == 43
    )
    assert all(e["url"].startswith("https://") and date.fromisoformat(e["date"]) for e in _history())


def test_known_fixes_only_from_what_was_really_tried(app_client):
    with app_client() as c:
        box = c.app.state.container
        with box.sf() as s:
            for i, t in enumerate(["Alpha", "Beta", "Gamma"], 1):
                s.add(
                    Game(
                        id=i,
                        group_key=f"t:{i}",
                        title=t,
                        normalized_title=t.lower(),
                        format="prg",
                        media=[Media(path=f"/x/{i}.prg", format="prg", size=1, info={"sha256": str(i) * 64})],
                    )
                )
            s.add(GameIssue(game_id=1, title="Alpha", category="hang", status="fixed", resolution="Use port 1"))
            need = {"U64 Specific Settings": {"System Mode": "NTSC"}}
            for sha, worked, kind in (
                ("2", False, "hardware"),
                ("2", True, "hardware"),
                ("3", False, "simulator"),
                ("3", True, "simulator"),
            ):
                s.add(
                    CompatEntry(
                        sha256=sha * 64, title="x", title_key="x", kind=kind, worked=worked, settings=need if worked else {}
                    )
                )
            s.commit()
        got = {f["title"]: f["fix"] for f in c.get("/api/home/fixes").json()["items"]}
        assert got == {"Alpha": "Use port 1", "Beta": "Worked with System Mode: NTSC"}
