"""Automatic downloads with made-up sources: limits, refusals, retries and duplicates; nothing reaches the C64."""

from __future__ import annotations

import io
import os
import time
import zipfile
from datetime import UTC, datetime, timedelta

import pytest
from helpers import make_d64

from app.models.collect import CollectItem, CollectWish
from app.models.db import Game, Media, NewsItem
from app.services import collect as mod
from app.services.assembly64 import Assembly64Error, DownloadedFile
from app.services.collect import MB, Refused, look_inside
from app.services.imports import FileTooLarge, ImportError_


def d64(seed: str, extra: int = 0) -> bytes:
    return make_d64(seed[:16].upper(), [("GAME", b"\x01\x08" + seed.encode() * 20)]) + bytes(extra)


def zipped(**files) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, d in files.items():
            z.writestr(n, d)
    return buf.getvalue()


class Shelf:
    """A made-up online catalog and CSDb."""

    def __init__(self):
        self.games: dict[str, dict] = {}
        self.releases: dict[str, tuple[str, bytes]] = {}
        self.down, self.calls = False, []

    def game(self, gid, name, files, group=None):
        self.games[gid] = {"id": gid, "category": 16, "name": name, "group": group, "year": 1986, "source": "Gamebase64",
                           "kind": "game", "rank": 0, "rating": 0, "files": files}

    # Assembly64Client
    async def entries(self, entry_id, category):
        return [{"id": n, "path": p, "size": len(d)} for n, (p, d) in enumerate(self.games[entry_id]["files"].items())]

    async def download(self, entry_id, category, content_id, fallback_name=""):
        self.calls.append(entry_id)
        if self.down:
            raise Assembly64Error("catalog unreachable: ConnectError")
        name, data = list(self.games[entry_id]["files"].items())[content_id]
        return DownloadedFile(name, data, None)

    async def find(self, title, kind, *a, **k):
        words = title.lower().removeprefix("the ").split()
        return [{k: v for k, v in g.items() if k != "files"} for g in self.games.values() if words[0] in g["name"].lower()]

    async def csdb(self, url, max_bytes):
        self.calls.append(url)
        if self.down:
            raise ImportError_("download failed: ConnectError")
        name, data = self.releases[url.rsplit("=", 1)[1]]
        if len(data) > max_bytes:
            raise FileTooLarge("the file is too large")
        return name, data, url


@pytest.fixture
def shelf():
    return Shelf()


@pytest.fixture
def app(app_client, shelf, monkeypatch):
    monkeypatch.setattr("app.api.collect_api.is_admin", lambda scope, c: True)
    with app_client() as client:
        c = client.app.state.container
        c.collect.pause = 0
        c.catalog.cover_hook = c.imports.cover_hook = None
        monkeypatch.setattr(c.catalog, "client", lambda: shelf)
        monkeypatch.setattr(c.catalog, "find_for_play", shelf.find)
        monkeypatch.setattr(c.imports, "download", shelf.csdb)
        client.box = c
        yield client


def on(app, **changes):
    r = app.patch("/api/collect", json={"enabled": True, "sources": {"catalog": True, "csdb": True}, **changes})
    assert r.status_code == 200, r.text


def run(app):
    r = app.post("/api/collect/run")
    assert r.status_code == 200 and r.json()["running"]
    for _ in range(400):
        s = app.get("/api/collect").json()
        if not s["running"]:
            return s
        time.sleep(.02)
    raise AssertionError("did not finish")


def wish(app, *titles):
    for t in titles:
        assert app.post("/api/collect/wishes", json={"title": t}).status_code == 200


def items(app):
    return {i["title"]: i for i in app.get("/api/collect/activity").json()["items"]}


def soon(app):
    """The waiting time is over."""
    with app.box.sf() as s:
        for row in [*s.query(CollectItem), *s.query(CollectWish)]:
            row.next_at = 0
        s.commit()


def release(app, rid, title, category="game", rtype="C64 Game", author="Nice People", days=0, playable=True):
    with app.box.sf() as s:
        s.add(NewsItem(guid=f"g{rid}", source="csdb", kind="release", category=category, title=title, url="https://csdb.dk/x",
                       author=author, release_type=rtype, csdb_id=str(rid), playable=playable,
                       published_at=datetime.now(UTC) - timedelta(days=days)))
        s.commit()


def test_off_until_switched_on(app, shelf):
    shelf.game("1", "Moss Garden", {"MOSS.D64": d64("moss")})
    wish(app, "Moss Garden")
    assert app.post("/api/collect/run").status_code == 400
    assert app.patch("/api/collect", json={"enabled": True}).status_code == 400          # no source on
    on(app, sources={"csdb": True})
    assert run(app)["wishes"][0]["state"] == "looking" and not shelf.calls               # the catalog is still off
    job = next(j for j in app.get("/api/updates").json()["jobs"] if j["key"] == "auto-collect")
    assert job["blocked"] is None
    app.patch("/api/collect", json={"enabled": False})
    job = next(j for j in app.get("/api/updates").json()["jobs"] if j["key"] == "auto-collect")
    assert "switched off" in job["blocked"]


def test_a_clear_wish_lands_in_the_library_only(app, shelf):
    shelf.game("1", "Moss Garden", {"MOSS_A.D64": d64("moss a"), "MOSS_B.D64": d64("moss b")})
    shelf.game("2", "Moss Garden II", {"MOSS2.D64": d64("moss 2")})
    wish(app, "the moss garden")
    on(app)
    s = run(app)
    w = s["wishes"][0]
    assert w["state"] == "have" and s["usage"]["today"] == 1 and s["last"]["text"] == "1 added"
    with app.box.sf() as db:
        g = db.get(Game, w["gameId"])
        assert g.title == "Moss Garden" and len(g.media) == 2
    assert app.box.launcher.session.game_id is None and app.box.platform.jobs() == []
    n = len(shelf.calls)
    run(app)
    assert len(shelf.calls) == n                                                       # not fetched again


def test_a_game_you_have_is_not_fetched(app, shelf):
    shelf.game("1", "Moss Garden", {"MOSS.D64": d64("moss")})
    with app.box.sf() as s:
        s.add(Game(group_key="x", title="Moss Garden, The", normalized_title="mossgarden", format="d64"))
        s.commit()
    wish(app, "Moss Garden")
    on(app)
    assert run(app)["wishes"][0]["note"] == "Already in your library" and not shelf.calls
    assert app.post("/api/collect/wishes", json={"title": "The Moss Garden"}).status_code == 400


def test_unsure_matches_are_asked(app, shelf):
    shelf.game("1", "Moss Garden Deluxe", {"A.D64": d64("a")})
    shelf.game("2", "Moss Garden II", {"B.D64": d64("b")})
    wish(app, "Moss Garden", "Nowhere To Be Found")
    on(app)
    ws = {w["title"]: w for w in run(app)["wishes"]}
    w = ws["Moss Garden"]
    assert w["state"] == "ask" and len(w["options"]) == 2 and not shelf.calls
    assert ws["Nowhere To Be Found"]["note"] == "Not found yet"
    assert app.post(f"/api/collect/wishes/{w['id']}/choose", json={"key": "a64:16-999"}).status_code == 404
    assert app.post(f"/api/collect/wishes/{w['id']}/choose", json={"key": "a64:16-1"}).status_code == 200
    assert run(app)["states"] == {"done": 1} and shelf.calls == ["1"]


def test_none_of_these(app, shelf):
    shelf.game("1", "Moss Garden Deluxe", {"A.D64": d64("a")})
    wish(app, "Moss Garden")
    on(app)
    w = run(app)["wishes"][0]
    app.post(f"/api/collect/wishes/{w['id']}/choose", json={})
    soon(app)
    assert run(app)["wishes"][0]["state"] == "looking" and not shelf.calls


def test_daily_limits(app, shelf):
    names = ["Amber Yard", "Brass Yard", "Comet Yard", "Dusty Yard"]
    for n, t in enumerate(names):
        shelf.game(str(n), t, {f"{t}.d64": d64(t)})
    wish(app, *names)
    on(app, perDay=2)
    s = run(app)
    assert s["states"] == {"done": 2, "waiting": 2}
    assert "today's limit" in next(i for i in items(app).values() if i["state"] == "waiting")["note"]
    assert run(app)["states"]["done"] == 2
    with app.box.sf() as db:                                # the next day
        for i in db.query(CollectItem).filter(CollectItem.done_at.is_not(None)):
            i.done_at -= 86400
        db.commit()
    assert run(app)["states"] == {"done": 4}


def test_size_limits(app, shelf):
    shelf.game("1", "Amber Yard", {"a.d64": d64("a"), "b.d64": d64("b"), "c.d64": d64("c"), "d.d64": d64("d")})   # 0.67 MB
    shelf.game("2", "Brass Yard", {"b.d64": d64("e"), "c.d64": d64("f"), "x.d64": d64("g")})
    shelf.game("3", "Comet Yard", {f"{n}.d64": d64(str(n)) for n in range(7)})                                   # > 1 MB
    wish(app, "Amber Yard", "Brass Yard", "Comet Yard")
    on(app, mbPerDay=1)
    run(app)
    i = items(app)
    assert i["Amber Yard"]["state"] == "done"
    assert i["Brass Yard"]["state"] == "waiting" and "tomorrow" in i["Brass Yard"]["note"]
    assert i["Comet Yard"]["state"] == "waiting"
    with app.box.sf() as db:
        for x in db.query(CollectItem).filter(CollectItem.done_at.is_not(None)):
            x.done_at -= 86400
        db.query(CollectItem).filter(CollectItem.title == "Brass Yard").delete()
        db.commit()
    run(app)
    assert items(app)["Comet Yard"]["note"] == "It is larger than your limits allow"
    assert app.box.collect.usage()["bytesToday"] < MB


def test_total_space_and_full_disk(app, shelf, monkeypatch):
    shelf.game("1", "Amber Yard", {"a.d64": d64("a")})
    wish(app, "Amber Yard")
    on(app)
    with app.box.sf() as db:
        db.add(CollectItem(key="x", source="csdb", title="Old", why="", state="done", size=1000 * MB, done_at=1.0))
        db.commit()
    run(app)
    assert "space you allowed" in items(app)["Amber Yard"]["note"] and not shelf.calls
    app.patch("/api/collect", json={"mbTotal": 5000})
    monkeypatch.setattr(mod.shutil, "disk_usage", lambda p: type("U", (), {"free": 10 * MB})())
    run(app)
    assert "almost full" in items(app)["Amber Yard"]["note"] and not shelf.calls


def test_bad_files_are_refused_and_the_next_copy_is_tried(app, shelf):
    shelf.game("1", "Amber Yard", {"a.d64": b"\0" * 5000})
    shelf.game("2", "Amber Yard", {"good.d64": d64("a")})
    wish(app, "Amber Yard")
    on(app)
    assert run(app)["states"] == {"refused": 1}
    assert "cut short" in items(app)["Amber Yard"]["note"]
    assert not (app.box.catalog.cache_root / "16-1").exists(), "nothing of it was saved"
    s = run(app)
    assert s["states"] == {"refused": 1, "done": 1} and s["wishes"][0]["state"] == "have"


@pytest.mark.parametrize("files", [
    [("setup.exe", b"MZ")], [("game.zip", zipped(**{"setup.exe": b"MZ", "readme.txt": b"x"}))], [("a.zip", b"PK nonsense")],
    [("a.prg", b"")], [("a.crt", b"nope" * 40)], [("a.d64", make_d64("EMPTY", []))]])
def test_look_inside_refuses(files):
    with pytest.raises(Refused):
        look_inside(files)


def test_look_inside_accepts_only_c64_files():
    got = look_inside([("x.zip", zipped(**{"../../setup.exe": b"MZ", "../evil.d64": d64("a"), "b.d64": make_d64("SIDE B", [])}))])
    assert [f.name for f in got] == ["b.d64", "evil.d64"] or [f.name for f in got] == ["evil.d64", "b.d64"]


def test_failures_stop_after_three_tries(app, shelf):
    shelf.game("1", "Amber Yard", {"a.d64": d64("a")})
    shelf.down = True
    wish(app, "Amber Yard")
    on(app)
    for n in range(5):
        run(app)
        assert len(shelf.calls) == min(n + 1, 3)
        run(app)                                             # too early: not tried again
        assert len(shelf.calls) == min(n + 1, 3)
        soon(app)
    i = items(app)["Amber Yard"]
    assert i["state"] == "failed" and "unreachable" in i["note"]
    shelf.down = False
    app.post(f"/api/collect/activity/{i['id']}/retry")
    assert run(app)["states"] == {"done": 1}


def test_rules_follow_new_releases_but_never_cracks(app, shelf):
    release(app, 1, "Moss Garden")
    release(app, 2, "Shop Game +4", rtype="C64 Crack")
    release(app, 3, "Old One", days=30)
    release(app, 4, "Big Demo", category="demo", rtype="C64 Demo")
    release(app, 5, "Other Maker's Game", author="Someone Else")
    release(app, 6, "Not Playable", playable=False)
    shelf.releases = {str(n): (f"r{n}.d64", d64(f"r{n}")) for n in range(1, 7)}
    app.post("/api/collect/rules", json={"category": "game", "words": "nice"})
    assert app.post("/api/collect/rules", json={"category": "game", "words": "NICE"}).status_code == 400
    on(app)
    assert run(app)["states"] == {"done": 1}
    i = items(app)["Moss Garden"]
    assert i["why"] == "Your rule: new games with “nice”" and i["url"] == "https://csdb.dk/release/?id=1"
    with app.box.sf() as s:
        assert s.query(NewsItem).filter_by(csdb_id="1").one().game_id == i["gameId"]


def test_the_same_file_again_is_not_added_twice(app, shelf):
    release(app, 1, "Moss Garden")
    release(app, 2, "Moss Garden Rerelease")
    shelf.releases = {"1": ("a.d64", d64("moss")), "2": ("b.zip", zipped(**{"moss.d64": d64("moss")}))}
    app.post("/api/collect/rules", json={"category": "game"})
    on(app)
    assert run(app)["states"] == {"done": 1, "owned": 1}
    assert app.get("/api/library").json()["total"] == 1


def test_removing_a_rule_drops_only_what_waits(app, shelf):
    release(app, 1, "Moss Garden")
    release(app, 2, "Fern Garden")
    shelf.releases = {"1": ("a.d64", d64("moss")), "2": ("b.d64", d64("fern"))}
    app.post("/api/collect/rules", json={"category": "game"})
    on(app, perDay=1)
    s = run(app)
    app.delete(f"/api/collect/rules/{s['rules'][0]['id']}")
    assert app.get("/api/collect").json()["states"] == {"done": 1}
    assert app.get("/api/library").json()["total"] == 1


def test_folder_for_bought_games(app, tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "SETTLE", -5)
    box = tmp_path / "bought"
    box.mkdir()
    (box / "Older Game.d64").write_bytes(d64("older"))
    past = time.time() - 3600
    os.utime(box / "Older Game.d64", (past, past))
    time.sleep(.05)
    own = app.box.settings.data_path / "imports"
    for bad in ("relative", str(tmp_path / "nope"), str(tmp_path), str(tmp_path.anchor), str(own)):
        assert app.patch("/api/collect", json={"folder": bad}).status_code == 400, bad
    assert app.patch("/api/collect", json={"sources": {"folder": True}}).status_code == 400
    assert app.patch("/api/collect", json={"enabled": True, "folder": str(box), "sources": {"folder": True}}).status_code == 200
    time.sleep(.05)
    (box / "Moss Garden (Disk 1).d64").write_bytes(d64("m1"))
    (box / "Moss Garden (Disk 2).d64").write_bytes(d64("m2"))
    (box / "Fern (Disk 1).d64").write_bytes(d64("f1"))                    # its other disk may still be coming
    (box / "Bought.zip").write_bytes(zipped(**{"game.d64": d64("b"), "manual.pdf": b"x"}))
    (box / "holiday.zip").write_bytes(zipped(**{"photo.jpg": b"x"}))
    before = {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in box.iterdir()}
    s = run(app)
    got = items(app)
    assert set(got) == {"Moss Garden", "Bought"} and s["states"] == {"done": 2}
    with app.box.sf() as db:
        assert db.query(Media).filter_by(game_id=got["Moss Garden"]["gameId"]).count() == 2
    assert run(app)["states"] == {"done": 2}
    assert {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in box.iterdir()} == before


@pytest.mark.parametrize("now,start,end,open_", [(12, 0, 0, True), (23, 22, 6, True), (3, 22, 6, True), (12, 22, 6, False),
                                                 (9, 8, 10, True), (10, 8, 10, False)])
async def test_hours(app, monkeypatch, now, start, end, open_):
    on(app, hourFrom=start, hourTo=end)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 24, now, 30, tzinfo=tz)
    monkeypatch.setattr(mod, "datetime", Clock)
    assert (await app.box.collect.run_timed() != "outside your hours") is open_


async def test_an_automatic_copy_rule_leaves_downloads_out(app, shelf):
    """An older "copy everything new to my C64" rule is no approval for files nobody looked at."""
    shelf.game("1", "Moss Garden", {"MOSS.D64": d64("moss")})
    wish(app, "Moss Garden")
    on(app)
    run(app)
    app.box.platform.plan = lambda vid, folder, media_ids, **_: _plan(media_ids)
    assert (await app.box.platform.sync_plan(1, "x", "all", automatic=True))["mediaIds"] == []
    assert len((await app.box.platform.sync_plan(1, "x", "all"))["mediaIds"]) == 1


async def _plan(ids):
    return {"files": ids, "blocked": None}


def test_strangers_and_agents_have_no_access(app_client):
    with app_client() as c:
        for r in (c.get("/api/collect"), c.patch("/api/collect", json={"enabled": True}), c.post("/api/collect/run"),
                  c.post("/api/collect/wishes", json={"title": "x y"}), c.post("/api/collect/rules", json={"category": "game"}),
                  c.get("/api/collect/activity"), c.delete("/api/collect/wishes/1"), c.post("/api/collect/activity/1/retry")):
            assert r.status_code == 403
    from pathlib import Path
    assert "collect" not in Path("app/mcp/server.py").read_text(encoding="utf-8").replace("collection", "")


def test_csdb_downloads_wait_while_csdb_asks_for_rest(app, shelf):
    release(app, 7, "Fern Path")
    shelf.releases["7"] = ("fern.prg", b"\x01\x08" + b"fern" * 40)
    on(app)
    assert app.post("/api/collect/rules", json={"category": "game", "words": ""}).status_code == 200
    app.box.rest._until["csdb"] = time.time() + 100
    run(app)
    waiting = items(app)["Fern Path"]
    assert waiting["state"] == "waiting" and "limiting requests" in waiting["note"] and not shelf.calls
    app.box.rest._until.clear()
    run(app)
    assert items(app)["Fern Path"]["state"] == "done" and len(shelf.calls) == 1
