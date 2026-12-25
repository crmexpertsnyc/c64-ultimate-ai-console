"""The six journeys through several features at once (feature matrix, cross-feature checks). Made-up data, the simulated C64,
temporary folders. No step may reach another computer: conftest refuses every address but this one."""

import asyncio
import hashlib
import io
import json
import sqlite3
import time
import zipfile
from pathlib import Path

import pytest
from helpers import make_d64, make_sid
from test_compat_doctor import DRIVE, U64, _game, _sim, _writes
from test_hardware_studio_agents import MCP, _volume

from app.library import basic
from app.library.scanner import scan_root
from app.services.firmware_watch import update_guide

SOURCES = ({"X-C64-Source": "ui"}, {"X-C64-Source": "voice"}, MCP)


def disk(text: str) -> bytes:
    return make_d64(text[:16], [(text[:16], b"\x01\x08" + text.encode())])


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def scan(c, root) -> None:
    with c.app.state.container.sf() as s:
        scan_root(s, str(root))
    c.app.state.container.releases.refresh()


def library(c) -> dict[str, dict]:
    items = c.get("/api/library?limit=200").json()["items"]
    games = [c.get(f"/api/games/{i['id']}").json() for i in items]
    return {Path(m["path"]).name: g for g in games for m in g["media"] if not m["missing"]}


@pytest.fixture(autouse=True)
def on_this_computer(monkeypatch):
    monkeypatch.setattr("app.api.bbs_api.is_local", lambda scope: True)


# ------------------------------------------------------------------ 1
def test_1_an_older_database_is_upgraded_twice(app_client, make_config, tmp_path):
    root, data = tmp_path / "games", tmp_path / "data"
    root.mkdir()
    (data / "savestates").mkdir(parents=True)
    for name, text in (("orbit.d64", "ORBIT"), ("Quest (Side A).d64", "QUEST A"), ("Quest (Side B).d64", "QUEST B")):
        (root / name).write_bytes(disk(text))
    (data / "savestates" / "41.state").write_bytes(b"browser save")
    settings = make_config().settings
    file = settings.data_path / "c64console.db"
    file.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(file)
    con.executescript((Path(__file__).parent / "baseline" / "db-0.7.3.sql").read_text(encoding="utf-8"))
    then = "2026-11-01 10:00:00"

    def put(table, **row):
        info = con.execute(f"pragma table_info({table})").fetchall()
        for _, col, kind, needed, default, key in info:
            if needed and default is None and not key and col not in row:
                row[col] = {"JSON": "[]", "DATETIME": then, "TEXT": ""}.get(kind, "" if kind.startswith("VARCHAR") else 0)
        con.execute(f"insert into {table} ({','.join(row)}) values ({','.join('?' * len(row))})", list(row.values()))

    base = {"category": "game", "format": "d64", "preferred_launch": "auto", "extra": "{}", "source_root": str(root)}
    put("profiles", id=1, name="Player 1", emoji="x", color="#112233")
    put("games", id=41, group_key="orbit", title="My Own Title", normalized_title="my own title", num_disks=1, favorite=1,
        play_count=9, notes="mine", last_played=then, **base)  # fmt: skip
    put("games", id=42, group_key="quest", title="Quest", normalized_title="quest", num_disks=2, play_count=2, **base)
    for mid, gid, name, n in ((1, 41, "orbit.d64", 1), (2, 42, "Quest (Side A).d64", 1), (3, 42, "Quest (Side B).d64", 2)):
        p = root / name
        put("media", id=mid, game_id=gid, path=str(p), storage="local", format="d64", disk_number=n, size=p.stat().st_size,
            mtime=p.stat().st_mtime, info="{}")  # fmt: skip
    put("playlists", id=5, name="Friday", items=json.dumps([{"title": "My Own Title", "gameId": 41}]))
    con.commit()
    con.close()

    def same(c):
        g = c.get("/api/games/41").json()
        assert (g["title"], g["favorite"], g["playCount"], g["notes"]) == ("My Own Title", True, 9, "mine")
        assert g["lastPlayed"].startswith("2026-11-01")
        q = c.get("/api/games/42").json()
        assert q["playCount"] == 2 and [Path(m["path"]).name[-6:-4] for m in q["media"] if not m["missing"]] == ["A)", "B)"]
        assert c.get("/api/playlists/5").json()["items"][0]["gameId"] == 41
        assert c.get("/api/games/41/save").content == b"browser save"

    with app_client() as c:  # the first start of the new version
        scan(c, root)
        c.app.state.container.releases.refresh()
        same(c)
    with app_client() as c:  # and the second: nothing is done twice
        same(c)
        (root / "orbit.d64").rename(root / "Orbit Runner renamed.d64")
        (root / "a copy.d64").write_bytes(disk("ORBIT"))
        (root / "Orbit (1994)(Other).d64").write_bytes(disk("OTHER ORBIT"))
        for _ in range(2):
            scan(c, root)
        same(c)
        by = library(c)
        assert {"Orbit Runner renamed.d64", "a copy.d64"} & {Path(m["path"]).name for m in c.get("/api/games/41").json()["media"]}
        assert by["Orbit (1994)(Other).d64"]["id"] not in (41, 42)  # another release stays another game
        with c.app.state.container.sf() as s:
            from sqlalchemy import text

            assert s.execute(text("pragma integrity_check")).scalar() == "ok"
            assert s.execute(text("pragma foreign_key_check")).all() == []


# ------------------------------------------------------------------ 2
def test_2_find_play_swap_save_and_restore(app_client, tmp_path):
    root = tmp_path / "games"
    root.mkdir()
    for n in ("Side A", "Side B"):
        (root / f"Duel ({n}).d64").write_bytes(disk(n))
    (root / "Alone.d64").write_bytes(disk("ALONE"))
    before = {p.name: sha(p.read_bytes()) for p in root.iterdir()}
    with app_client(HARDWARE_WRITES=True) as c:
        scan(c, root)
        c.app.state.container.vault.PAUSE = 0
        gid = library(c)["Duel (Side A).d64"]["id"]
        c.patch(f"/api/games/{gid}", json={"players": "2", "joystickPort": 2})
        found = c.get("/api/library/ask?q=two player games").json()
        assert [g["id"] for g in found["items"]] == [gid]
        said = c.post("/api/command", json={"text": "show the controls for Duel"}, headers={"X-C64-Source": "voice"}).json()
        assert said["ok"] and "port: 2" in said["message"]
        n = len(_writes(c))
        assert c.get(f"/api/games/{gid}/preflight").json()["ok"] and len(_writes(c)) == n  # looking starts nothing

        media = c.get(f"/api/games/{gid}").json()["media"][0]["id"]
        volumes = c.get("/api/machines").json()["volumes"]
        vol = next(v for v in volumes if v["kind"] == "simulator" and v["root"] == "Usb0")["id"]
        ask = {"mediaId": media, "volumeId": vol, "folder": "C64Console"}
        made = c.post(f"/api/games/{gid}/vault/working-copy", json=ask).json()
        assert "locationId" in made, made
        assert c.post(f"/api/games/{gid}/play", json={"wait": True}).json()["status"] == "done"
        calls = []
        c.app.state.container.device.client.listeners.append(lambda r: calls.append(r.path))
        s = c.post("/api/session/disk", json={"side": "B"}).json()
        assert s["currentDisk"] == 2 and not [p for p in calls if "reset" in p or "runners" in p]

        url, full, files = f"/api/games/{gid}/vault/disks/{made['locationId']}", f"/Usb0/{made['path']}", _sim(c).files
        first = c.post(url, json={"label": "Round 1"}).json()
        files[full] = disk("ROUND TWO")
        assert c.post(url, json={}).json()["id"] != first["id"]
        folders = set(_sim(c).folders)
    with app_client(HARDWARE_WRITES=True) as c:  # closed and opened again; the simulated stick keeps its files
        _sim(c).files.update(files)
        _sim(c).folders |= folders
        c.post("/api/machines/refresh")
        kept = c.get(f"/api/games/{gid}/vault").json()["versions"]
        assert first["id"] in [v["id"] for v in kept] and len(kept) == 2
        back = c.post(f"/api/vault/versions/{first['id']}/restore").json()
        assert _sim(c).files[f"/Usb0/{back['path']}"] == disk("Side A") and _sim(c).files[full] == disk("ROUND TWO")
        assert c.get(f"/api/games/{gid}").json()["playCount"] == 1
    assert {p.name: sha(p.read_bytes()) for p in root.iterdir()} == before


# ------------------------------------------------------------------ 3
def test_3_black_screen_settings_interrupted_and_put_back(app_client, tmp_path):
    with app_client() as c:
        gid, sim = _game(c, tmp_path), _sim(c)
        want = {U64: {"System Mode": "NTSC", "Joystick Swapper": "Swapped"}, DRIVE: {"Drive Type": "1571"}}
        file = c.get(f"/api/games/{gid}/compat").json()["sha256"]
        c.app.state.container.compat.add(
            sha256=file, title="Orbit", kind="hardware", worked=True, source="t",
            settings={**want, "Network Settings": {"Network Password": "x"}})  # fmt: skip
        n = len(_writes(c))
        d = c.post("/api/doctor", json={"symptom": "black_screen", "gameId": gid}).json()
        assert d["facts"] and d["next"]["text"] and len(_writes(c)) == n
        look = c.get(f"/api/games/{gid}/compat").json()
        assert {x["item"] for x in look["changes"]} == {"System Mode", "Joystick Swapper", "Drive Type"}
        assert "Network Password" not in {x["item"] for x in look["changes"]}  # never a password or network setting
        client = c.app.state.container.device.client
        real, sent = client.config_set, []

        async def dies(category, item, value):
            sent.append(item)
            if len(sent) == 3:
                raise ConnectionError("gone")
            await real(category, item, value)

        client.config_set = dies
        assert c.post(f"/api/games/{gid}/compat/apply", json={"confirm": True}).status_code == 409 and len(sent) == 3
        left = {k: dict(v) for k, v in sim.config.items()}
    with app_client() as c:
        sim = _sim(c)
        sim.config.update({k: dict(v) for k, v in left.items()})
        sim.config[U64]["System Mode"] = "PAL-60"
        assert c.get("/api/compat/session").json()["session"]["needsRestore"]
        r = c.post("/api/compat/session/restore").json()
        assert [x["item"] for x in r["kept"]] == ["System Mode"] and sim.config[U64]["System Mode"] == "PAL-60"
        assert sim.config[U64]["Joystick Swapper"] == "Normal" and sim.config[DRIVE]["Drive Type"] == "1541"


# ------------------------------------------------------------------ 4
def test_4_unknown_game_without_ai_or_internet(app_client, tmp_path):
    root = tmp_path / "games"
    root.mkdir()
    (root / "Zzyx.d64").write_bytes(disk("ZZYX"))
    with app_client() as c:
        scan(c, root)
        gid, box = library(c)["Zzyx.d64"]["id"], c.app.state.container
        look = c.get(f"/api/games/{gid}/compat").json()
        assert look["verdict"] == "unknown" and look["changes"] == [] and look["canPlayAsIs"]
        card = c.get(f"/api/games/{gid}/card").json()
        assert not [a for r in card["rows"] for a in r["answers"] if a["sure"] and r["field"] in ("keys", "pause", "objective")]
        assert c.post(f"/api/games/{gid}/play", json={"wait": True}).json()["status"] == "done"
        box.device.info.firmware_version = "9.9.9"
        assert update_guide("commodore", "9.9.9", "1.2.1")["fileType"] is None  # no file is guessed for it
        for url in ("/api/news", "/api/library", "/api/nfc/cards", "/api/machines", "/api/device/status"):
            assert c.get(url).status_code < 500, url

        async def gone(*_a, **_k):
            raise ConnectionError("gone")

        box.device.client.transport.request = gone  # the C64 stops answering
        r = c.post(f"/api/games/{gid}/play", json={"wait": True})
        assert r.status_code < 500 and (r.status_code >= 400 or r.json()["status"] == "failed")
        why = c.post("/api/command", json={"text": "why won't this game load?", "context": {"selectedGameId": gid}}).json()
        assert why["message"]
        assert c.get(f"/api/games/{gid}").status_code == 200


# ------------------------------------------------------------------ 5
def test_5_one_action_every_way(app_client, tmp_path):
    root = tmp_path / "games"
    root.mkdir()
    (root / "Orbit Runner.d64").write_bytes(disk("ORBIT"))
    with app_client(HARDWARE_WRITES=True) as c:
        scan(c, root)
        gid = library(c)["Orbit Runner.d64"]["id"]
        for headers in SOURCES:
            r = c.post("/api/command", json={"text": "play orbit runner", "use_ai": False}, headers=headers).json()
            assert r["ok"] and r["data"]["job"]["gameId"] == gid
            for _ in range(200):
                if c.get("/api/current-session").json()["job"]["status"] != "running":
                    break
                time.sleep(0.02)
        assert not c.post("/api/command", json={"text": "power off"}, headers=MCP).json()["ok"]
        assert c.post("/api/command", json={"text": "power off"}).json()["needsConfirmation"]

        c.put("/api/auth/password", json={"new": "made-up-pass"})
        signed_in = dict(c.cookies)
        ask = {"kind": "blank_disk", "params": {"volumeId": _volume(c)["id"], "name": "once"}}
        rid = c.post("/api/agent/requests", json=ask, headers=MCP).json()["id"]
        url = f"/api/agent/requests/{rid}/approve"
        assert c.post(url, headers=MCP).status_code == 403
        c.cookies.clear()
        for headers in SOURCES:
            assert c.post(url, headers=headers).status_code in (401, 403)
            assert c.post("/api/command", json={"text": "play orbit runner"}, headers=headers).status_code == 401
        c.cookies.update(signed_in)
        n = len(_sim(c).files)
        assert c.post(url).json()["state"] == "done" and c.post(url).status_code == 400
        assert len(_sim(c).files) == n + 1  # approved twice, made once
        rid = c.post("/api/agent/requests", json={**ask, "params": {**ask["params"], "name": "late"}}, headers=MCP).json()["id"]
        c.app.state.container.agent_requests._all[rid]["expires"] = 1
        assert c.post(f"/api/agent/requests/{rid}/approve").status_code == 400 and len(_sim(c).files) == n + 1

        assert c.post("/api/command", json={"text": "release all"}).json()["ok"]
        report = c.get("/api/doctor/report", params={"gameId": gid}).text
        for private in ("Orbit Runner", str(tmp_path), "sim-host", "made-up-pass"):
            assert private not in report

        zipped = io.BytesIO()
        with zipfile.ZipFile(zipped, "w") as z:
            z.writestr("../../evil.prg", b"\x01\x08x")
            z.writestr("C:/evil.prg", b"\x01\x08x")
            z.writestr("<img src=x onerror=alert(1)>.prg", b"\x01\x08x")
        for body in (zipped.getvalue(), zipped.getvalue()[:60], b"PK\x03\x04rubbish"):
            r = c.post("/api/library/import?filename=a.zip", content=body)
            assert r.status_code in (200, 400), r.text  # brought in safely, or refused in words
        titles = [g["title"] for g in c.get("/api/library?limit=50").json()["items"]]
        assert not [t for t in titles if "/" in t or "\\" in t], titles
        assert all(p.is_relative_to(tmp_path / "data") for p in tmp_path.rglob("evil.prg"))
        assert not (tmp_path / "evil.prg").exists() and not (tmp_path.parent / "evil.prg").exists()


# ------------------------------------------------------------------ 6
def test_6_workshop_music_sharing_and_cards_stay_here(app_client, tmp_path, monkeypatch):
    out = []

    async def outside(self, request, **_k):
        if request.url.host not in ("127.0.0.1", "localhost", "testserver"):
            out.append(request.url.host)
        raise ConnectionError("no internet in tests")

    import httpx

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", outside)
    root = tmp_path / "games"
    root.mkdir()
    (root / "Orbit Runner.d64").write_bytes(disk("ORBIT"))
    (root / "Our Tune.sid").write_bytes(make_sid("Our Tune", "Us", "2026"))
    with app_client(HARDWARE_WRITES=True) as c:
        scan(c, root)
        names = library(c)
        gid, box = names["Orbit Runner.d64"]["id"], c.app.state.container
        # Studio: written, tried here, built
        p = c.post("/api/projects", json={"name": "Hello"}).json()
        c.put(f"/api/projects/{p['id']}", json={"source": '10 PRINT "HI"\n'})
        assert "HI" in c.post("/api/projects/try", json={"source": '10 PRINT "HI"\n', "language": "basic-v2"}).json()["output"]
        assert c.get(f"/api/projects/{p['id']}/build.prg").content == basic.build('10 PRINT "HI"\n')
        # the program for the C64 itself
        prg = c.post("/api/c64-program/file", json={"name": "Desk"})
        assert prg.status_code == 200 and prg.content[:2] == b"\x01\x08"
        # an old disk brought in, and its list
        one = disk("OLD DISK")
        got = c.post(f"/api/archive/import?name=old.d64&size={len(one)}&title=Old", content=one).json()
        assert got["status"] == "complete" and got["sha256"] == sha(one)
        assert c.post("/api/archive/verify", json=c.get("/api/archive/manifest").json()).json()["ok"]
        # music on this console, boards that nobody contacts
        tunes = c.get("/api/jukebox/search", params={"own": True}).json()["tunes"]
        assert [t["title"] for t in tunes] == ["Our Tune"]
        assert asyncio.run(box.bbs.check_due(spacing=0))["checked"] == 0
        # results as a file, there and back
        c.post(f"/api/games/{gid}/compat/result", json={"worked": True})
        doc = c.get("/api/community/share").json()
        assert len(doc["results"]) == 1 and str(tmp_path) not in json.dumps(doc)
        assert c.get("/api/exchange/v1/results").status_code == 404
        # a card nobody made starts nothing
        before = len(_writes(c))
        assert c.post("/api/nfc/tap", json={"text": "SD:Games/x.prg"}).json()["started"] is False and len(_writes(c)) == before
    assert not [h for h in out if h], out
