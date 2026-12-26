"""Two copies of RetroPilot share a library: both run here with made-up games, connected without a network."""

import hashlib
import io
import json
import time
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient
from helpers import make_d64
from sqlalchemy import select

from app.config import ConfigStore, Settings
from app.main import create_app
from app.models.db import Game, Media, Profile, Rating
from app.models.library_sync import SyncPeer
from app.services import library_sync as mod
from app.services.library_sync import SyncError, best, home_address, merged

AT = "http://127.0.0.1:8064"


def d64(seed: str) -> bytes:
    return make_d64(seed[:16].upper(), [("GAME", b"\x01\x08" + seed.encode() * 20)])


@pytest.fixture
def two(tmp_path, monkeypatch):
    """A here, B there; A's requests go straight into B's app."""
    monkeypatch.setattr("app.api.library_sync_api.is_admin", lambda scope, c: True)
    clients = []
    for n in "ab":
        cfg = ConfigStore(Settings(_env_file=None, DATA_DIR=str(tmp_path / n), SIMULATE_C64=True, CORS_ORIGINS="",
                                   COVER_ART_ONLINE=False, NEWS_MONITOR=False), overrides_file=tmp_path / n / "settings.json")
        clients.append(TestClient(create_app(cfg)))
    with clients[0] as a, clients[1] as b:
        a.box, b.box = a.app.state.container, b.app.state.container
        a.box.library_sync.transport = httpx.ASGITransport(app=b.app, client=("127.0.0.1", 5000))
        yield a, b


def add(app, title, *files):
    async def go():
        return await app.box.imports.add_files([(n, d) for n, d in files], title, "upload")
    return app.portal.call(go)


def connect(a, b):
    r = a.post("/api/sync/connect", json={"url": AT})
    assert r.status_code == 200, r.text
    return r.json()["connected"]


def sync(a, peer):
    assert a.post(f"/api/sync/peers/{peer}/run").status_code == 200
    for _ in range(500):
        s = a.get("/api/sync").json()
        if not s["running"]:
            return next(p for p in s["peers"] if p["id"] == peer)["last"]
        time.sleep(.02)
    raise AssertionError("did not finish")


def titles(app):
    with app.box.sf() as s:
        return sorted(s.scalars(select(Game.title)))


def game(app, title):
    with app.box.sf() as s:
        return s.scalar(select(Game).where(Game.title == title))


def fav(app, title):
    assert app.post(f"/api/games/{game(app, title).id}/favorite").status_code == 200


def test_games_go_both_ways_and_stay_whole(two):
    a, b = two
    add(a, "Moss Garden", ("moss.prg", b"\x01\x08moss"))
    gid = add(b, "Fern Path", ("fern 1.d64", d64("one")), ("fern 2.d64", d64("two")), ("fern.prg", b"\x01\x08fern"))
    with b.box.sf() as s:
        g = s.get(Game, gid)
        g.year, g.publisher, g.joystick_port = 1986, "Nice People", 1
        s.commit()
    peer = connect(a, b)
    assert titles(a) == ["Moss Garden"], "connecting copies nothing"
    p = a.get(f"/api/sync/peers/{peer}/preview").json()
    assert p["get"]["titles"] == ["Fern Path"] and p["put"]["titles"] == ["Moss Garden"] and p["put"]["bytes"] == 6
    last = sync(a, peer)
    assert last["ok"] and last["text"] == "1 game came here, 1 game went there" and not last["problems"]
    assert titles(a) == titles(b) == ["Fern Path", "Moss Garden"]
    got = game(a, "Fern Path")
    assert (got.year, got.publisher, got.joystick_port) == (1986, "Nice People", 1)
    with a.box.sf() as s, b.box.sf() as t:
        def files(x, g):
            return sorted((m.disk_number, m.size) for m in x.scalars(select(Media).where(Media.game_id == g)))
        assert files(s, got.id) == files(t, gid) and len(files(s, got.id)) == 3
    assert sync(a, peer)["text"] == "0 games came here, 0 games went there"
    assert b.box.platform.jobs() == [] and a.box.launcher.session.game_id is None, "nothing is started or sent to a C64"


def test_the_same_game_under_another_name_is_no_duplicate(two):
    a, b = two
    add(a, "Moss Garden", ("moss.prg", b"\x01\x08moss"))
    add(b, "Mossy", ("m.prg", b"\x01\x08moss"))
    assert sync(a, connect(a, b))["text"].startswith("0 games came here, 0 games went there")
    assert titles(a) == ["Moss Garden"] and titles(b) == ["Mossy"]


def test_a_removed_game_stays_away_there_and_stays_here(two):
    a, b = two
    add(a, "Moss Garden", ("moss.prg", b"\x01\x08moss"))
    peer = connect(a, b)
    sync(a, peer)
    with b.box.sf() as s:
        s.delete(s.scalar(select(Game)))
        s.commit()
    assert a.get(f"/api/sync/peers/{peer}/preview").json()["goneThere"]["titles"] == ["Moss Garden"]
    sync(a, peer)
    assert titles(b) == [] and titles(a) == ["Moss Garden"]
    a.patch(f"/api/sync/peers/{peer}", json={"bringBack": True})
    assert a.get(f"/api/sync/peers/{peer}/preview").json()["put"]["count"] == 1


def test_favorites_and_ratings_follow_the_side_that_changed(two):
    a, b = two
    add(a, "Moss Garden", ("moss.prg", b"\x01\x08moss"))
    add(b, "Fern Path", ("fern.prg", b"\x01\x08fern"))
    fav(a, "Moss Garden")
    b.box.taste.rate("Fern Path", 1)
    b.box.taste.rate("Not In Any Library", -1)
    peer = connect(a, b)
    sync(a, peer)
    assert game(b, "Moss Garden").favorite and a.box.taste.rating("Fern Path") == 1
    assert a.box.taste.rating("Not In Any Library") == -1
    fav(b, "Moss Garden")                                 # no longer a favorite there
    fav(b, "Fern Path")
    a.box.taste.rate("Fern Path", 0)
    a.box.taste.rate("Not In Any Library", 1)
    assert "updated" in sync(a, peer)["text"]
    assert not game(a, "Moss Garden").favorite and game(a, "Fern Path").favorite
    assert b.box.taste.rating("Fern Path") == 0 and b.box.taste.rating("Not In Any Library") == 1
    assert "updated" not in sync(a, peer)["text"]


def test_ratings_of_other_people_go_by_name_only(two):
    a, b = two
    with b.box.sf() as s:
        s.add_all([Profile(id=7, name="Kim", emoji="x"), Profile(id=8, name="Only There", emoji="x"),
                   Rating(profile_id=7, title_key="moss", title="Moss", value=1),
                   Rating(profile_id=8, title_key="fern", title="Fern", value=1)])
        s.commit()
    with a.box.sf() as s:
        s.add(Profile(id=3, name="kim", emoji="x"))
        s.commit()
    sync(a, connect(a, b))
    with a.box.sf() as s:
        assert [(r.profile_id, r.title, r.value) for r in s.scalars(select(Rating))] == [(3, "Moss", 1)]


def test_a_code_works_once_and_not_for_long(two, monkeypatch):
    a, b = two
    code = b.post("/api/sync/code").json()["code"]
    pair = {"name": "x", "me": "other"}
    assert b.post("/api/sync/v1/pair", json={**pair, "code": "WRONG"}).status_code == 400
    r = b.post("/api/sync/v1/pair", json={**pair, "code": code.lower().replace("-", " ")})
    assert r.status_code == 200 and len(r.json()["token"]) > 30
    assert b.post("/api/sync/v1/pair", json={**pair, "code": code}).status_code == 400
    code = b.post("/api/sync/code").json()["code"]
    for _ in range(mod.CODE_TRIES):
        b.post("/api/sync/v1/pair", json={**pair, "code": "WRONG"})
    assert b.post("/api/sync/v1/pair", json={**pair, "code": code}).status_code == 400
    code = b.post("/api/sync/code").json()["code"]
    now = time.time()
    monkeypatch.setattr(mod.time, "time", lambda: now + mod.CODE_SECONDS + 1)
    assert b.post("/api/sync/v1/pair", json={**pair, "code": code}).status_code == 400


def test_nobody_gets_in_without_the_key(two):
    a, b = two
    peer = connect(a, b)
    for method, path in (("GET", "library"), ("GET", "games/x"), ("POST", "games"), ("POST", "marks"), ("DELETE", "me")):
        for h in ({}, {"Authorization": "Bearer "}, {"Authorization": "Bearer nonsense"}):
            assert b.request(method, f"/api/sync/v1/{path}", headers=h).status_code == 401, path
    assert "token" not in a.get("/api/sync").text and "token" not in b.get("/api/sync").text
    there = b.get("/api/sync").json()["peers"][0]["id"]
    b.delete(f"/api/sync/peers/{there}")
    last = sync(a, peer)
    assert not last["ok"] and "connect again" in last["text"]


def test_disconnecting_tells_the_other_one_and_keeps_the_games(two):
    a, b = two
    add(a, "Moss Garden", ("moss.prg", b"\x01\x08moss"))
    peer = connect(a, b)
    sync(a, peer)
    assert a.delete(f"/api/sync/peers/{peer}").json()["peers"] == [] == b.get("/api/sync").json()["peers"]
    assert titles(a) == titles(b) == ["Moss Garden"]


def test_only_this_computer_or_a_signed_in_device_decides(app_client):
    with app_client() as app:                              # TestClient is "testclient", not this computer
        for method, path in (("GET", ""), ("GET", "/nearby"), ("POST", "/code"), ("POST", "/connect"), ("POST", "/peers/1/run"),
                             ("GET", "/peers/1/preview"), ("PATCH", "/peers/1"), ("DELETE", "/peers/1")):
            assert app.request(method, f"/api/sync{path}", json={"url": AT}).status_code == 403, path
        assert app.get("/api/sync/v1/hello").json()["name"] == "RetroPilot", "the computer's name is not told to strangers"


def test_with_a_password_the_other_copy_still_gets_in_with_its_key(two):
    from app.auth import hash_password
    a, b = two
    peer = connect(a, b)
    b.box.config.update({"APP_PASSWORD_HASH": hash_password("a long password")})
    a.box.library_sync.transport = httpx.ASGITransport(app=b.app, client=("192.168.1.9", 5000))
    assert b.get("/api/library").status_code == 401
    assert sync(a, peer)["ok"]


async def test_the_library_never_goes_to_the_internet(monkeypatch):
    where = {"home": "192.168.1.20", "tail": "100.101.1.2", "web": "93.184.216.34", "meta": "0.0.0.0"}
    monkeypatch.setattr(mod.socket, "getaddrinfo", lambda h, p, *a: [(0, 0, 0, "", (where.get(h, h), p))])
    assert await home_address("home") == "http://home:8064"
    assert await home_address("http://tail:8074/library") == "http://tail:8074"
    for bad in ("web", "https://web", "meta", "ftp://home", "http://me:pw@home", "http://home:x", ""):
        with pytest.raises(SyncError):
            await home_address(bad)


def parcel(files, **facts):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("game.json", json.dumps({"title": "Moss", "files": [
            {"name": n, "sha": hashlib.sha256(d).hexdigest()} for n, d in files], **facts}))
        for i, (_, d) in enumerate(files):
            z.writestr(str(i), d)
    return buf.getvalue()


def test_parcels_are_checked_before_anything_is_written(two, monkeypatch):
    a, _ = two
    sync_ = a.box.library_sync
    swapped = parcel([("a.prg", b"x")]).replace(hashlib.sha256(b"x").hexdigest().encode(), b"0" * 64)
    bad = [b"no zip", parcel([]), parcel([("a.exe", b"MZ")]), parcel([("a.prg", b"x")], title=" "),
           swapped, parcel([("a.prg", b"x")])[:40]]
    for data in bad:
        with pytest.raises(SyncError):
            sync_.unpack(data)
    names = [n for n, _ in sync_.unpack(parcel([("..\\..\\evil.prg", b"1"), ("/etc/evil.prg", b"2")]))[1]]
    assert names == ["evil.prg", "2-evil.prg"]
    monkeypatch.setattr(mod, "LARGEST", 10)
    with pytest.raises(SyncError, match="too large"):
        sync_.unpack(parcel([("a.prg", bytes(300_000))]))
    assert titles(a) == []


def test_one_bad_game_does_not_stop_the_others(two, monkeypatch):
    a, b = two
    add(b, "Moss Garden", ("moss.prg", b"\x01\x08moss"))
    add(b, "Fern Path", ("fern.prg", b"\x01\x08fern"))
    real = b.box.library_sync.pack
    monkeypatch.setattr(b.box.library_sync, "pack", lambda g: b"broken" if g["title"] == "Moss Garden" else real(g))
    last = sync(a, connect(a, b))
    assert last["ok"] and titles(a) == ["Fern Path"] and "Moss Garden" in last["problems"][0]


def test_the_other_one_is_off_or_something_else(two):
    a, b = two
    peer = connect(a, b)

    def gone(request):
        raise httpx.ConnectError("no")
    a.box.library_sync.transport = httpx.MockTransport(gone)
    assert "Is it running?" in sync(a, peer)["text"]
    assert a.get(f"/api/sync/peers/{peer}/preview").status_code == 400
    for body in ("<html>", "[]", "{}", '{"sync": 1, "people": [], "ratings": {}, "games": [{"title": 1}]}'):
        a.box.library_sync.transport = httpx.MockTransport(lambda r, body=body: httpx.Response(200, text=body))
        assert not sync(a, peer)["ok"]
    a.box.library_sync.transport = httpx.MockTransport(lambda r: httpx.Response(302, headers={"location": "http://93.184.216.34/"}))
    assert not sync(a, peer)["ok"]


def test_by_itself_only_when_switched_on(two):
    a, b = two
    add(b, "Fern Path", ("fern.prg", b"\x01\x08fern"))
    peer, sync_ = connect(a, b), a.box.library_sync
    assert sync_.why_not() and a.portal.call(sync_.run_auto) == "nothing to sync" and titles(a) == []
    a.patch(f"/api/sync/peers/{peer}", json={"auto": True})
    assert sync_.why_not() is None and a.portal.call(sync_.run_auto).startswith("1 game came here")
    with b.box.sf() as s:                                  # the copy that was connected to never starts one
        there = s.scalar(select(SyncPeer.id))
    b.patch(f"/api/sync/peers/{there}", json={"auto": True})
    assert b.box.library_sync.why_not()


def test_itself_is_refused(two):
    a, _ = two
    a.box.library_sync.transport = httpx.ASGITransport(app=a.app, client=("127.0.0.1", 5000))
    r = a.post("/api/sync/connect", json={"url": AT})
    assert r.status_code == 400 and "same" in r.json()["detail"]


def test_deciding():
    assert merged(True, False, None, False) and merged(False, True, None, False)
    assert merged(False, True, True, False) is False and merged(True, False, False, False) is True
    assert merged(1, -1, None, 0, newer_there=True) == -1 and merged(1, -1, None, 0) == 1
    assert merged(1, -1, 0, 0, newer_there=True) == -1
    games = [{"shas": {"a", "blank"}}, {"shas": {"b"}}]
    index = {"a": [0], "blank": [0], "b": [1]}
    assert best({"b"}, games, index) is games[1] and best({"c", "blank"}, games, index) is None
