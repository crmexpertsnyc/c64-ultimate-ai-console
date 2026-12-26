"""Starting a game straight from the stick in the C64: the stick is only read, and the game stays out of the library."""

import time

import pytest
from helpers import make_d64, make_t64
from test_places import _copy
from test_stick import _put, _run
from test_storage import PRG, _game, _sim, _volume

from app.models.db import Game


@pytest.fixture
def c(app_client):
    with app_client(HARDWARE_WRITES=True) as client:
        client.box = client.app.state.container
        yield client


def _list(c, files):
    _put(c, files)
    _run(c, _volume(c)["id"])


def _title(c, name):
    return next(t for t in c.get("/api/stick/titles").json()["items"] if t["title"] == name)


def _play(c, name):
    r = c.post(f"/api/stick/titles/{_title(c, name)['id']}/play")
    assert r.status_code == 200, r.text
    end = time.monotonic() + 15
    while c.box.launcher.current_job():
        assert time.monotonic() < end
        time.sleep(0.02)
    got = c.get("/api/current-session").json()
    assert got["job"]["status"] == "done", got["job"]
    return got


def test_a_disk_game_starts_and_the_stick_stays_as_it_was(c, monkeypatch):
    small = b"\x01\x08" + b"\xea" * 20
    real, how = c.box.device.drives.mount_device_path, []

    async def mount(drive, path, mode):
        how.append((drive, path, mode))
        await real(drive, path, mode)
    monkeypatch.setattr(c.box.device.drives, "mount_device_path", mount)
    _list(c, {"/Usb0/Games/Moss Garden.d64": make_d64("MOSS", [("----------", b"\x00\x00"), ("MOSS", small)])})
    before = (dict(_sim(c).files), set(_sim(c).folders))
    got = _play(c, "Moss Garden")
    s = got["session"]
    assert (s["title"], s["gameId"], got["job"]["gameId"]) == ("Moss Garden", None, None)
    assert s["disks"][0]["path"] == "/Usb0/Games/Moss Garden.d64" and s["inserted"] == "confirmed"
    assert how == [("a", "/Usb0/Games/Moss Garden.d64", "readonly")]
    assert any('LOAD"MOSS"' in x["name"] for x in got["job"]["steps"]), got["job"]["steps"]
    assert (_sim(c).files, _sim(c).folders) == before
    with c.box.sf() as db:
        assert db.query(Game).count() == 0


def test_disks_and_sides_can_be_changed(c):
    names = [f"Atlas Run (Disk {d} Side {s}).d64" for d in (1, 2) for s in "AB"]
    _list(c, {f"/Usb0/Atlas/{n}": make_d64(n[:9]) for n in names})
    s = _play(c, "Atlas Run")["session"]
    assert s["diskCount"] == 4 and [(d["disk"], d["side"]) for d in s["disks"]] == [(1, "A"), (1, "B"), (2, "A"), (2, "B")]
    assert c.post("/api/session/disk/3").json()["currentDisk"] == 3
    assert _sim(c).drives["a"]["image_file"] == names[2]


@pytest.mark.parametrize(("name", "data"), [
    ("Birch.prg", PRG), ("Birch.crt", b"C64 CARTRIDGE   " + bytes(100)), ("Birch.t64", make_t64("BIRCH"))])
def test_programs_cartridges_and_tapes(c, name, data):
    _list(c, {f"/Usb0/{name}": data})
    assert _play(c, "Birch")["session"]["title"] == "Birch"


def test_the_same_game_in_the_app_is_the_one_that_starts(c, tmp_path):
    gid = _game(c, tmp_path, "Alpha.prg", PRG, "Alpha")
    _copy(c, gid, _volume(c))
    _run(c, _volume(c)["id"])
    assert _play(c, "Alpha")["session"]["gameId"] == gid


def test_copying_waits_and_nothing_else_mistakes_it_for_a_library_game(c):
    _list(c, {"/Usb0/Moss.prg": PRG, "/Usb0/Fern.prg": PRG + b"1"})
    _play(c, "Moss")
    assert "Moss" in c.get("/api/stick").json()["inUse"]
    r = c.post("/api/device/progress", json={"force": True})
    assert r.status_code == 200 and r.json()["gameId"] is None
    shot = c.post("/api/screenshots")
    assert shot.status_code in (200, 409)
    assert c.post("/api/command", json={"text": "what am I playing"}).status_code == 200
    _play(c, "Fern")                                                    # one after another
    c.post("/api/device/reset")
    assert c.get("/api/stick").json()["inUse"] is None and c.get("/api/current-session").json()["session"]["title"] is None


def test_what_cant_be_started_says_why_and_sends_nothing(c):
    _list(c, {"/Usb0/Moss.prg": PRG, "/Usb0/Tape.tap": b"C64-TAPE-RAW" + bytes(30)})
    moss, tape = _title(c, "Moss"), _title(c, "Tape")
    assert moss["canPlay"] and not tape["canPlay"]
    url = "/api/stick/titles/{}/play"
    assert "TAP" in c.post(url.format(tape["id"])).json()["detail"]
    assert c.post(url.format(moss["id"]), headers={"X-C64-Source": "mcp"}).status_code == 403
    assert c.post(url.format(9999)).status_code == 400
    _sim(c).files["/Usb0/Moss.prg"] = PRG + b"changed"
    assert "changed" in c.post(url.format(moss["id"])).json()["detail"]
    del _sim(c).files["/Usb0/Moss.prg"]
    assert "not there any more" in c.post(url.format(moss["id"])).json()["detail"]
    assert c.get("/api/current-session").json()["job"] is None
