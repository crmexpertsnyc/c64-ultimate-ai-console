"""The program for the C64 itself (feature matrix L). It runs here on a 6502 with stand-ins for the ROM routines."""

import asyncio
import hashlib
import time
from datetime import UTC, datetime, timedelta

import pytest

from app.library import c64client
from app.library.asm6502 import run
from app.library.c64client import BOX, BOX_SIZE, ClientError, build, read_box
from app.models.db import Game, Media
from app.models.native import PairedDevice

UP, DOWN, LEFT, RIGHT, RETURN, DEL, F1, F3, F5, F7, Q = 145, 17, 157, 29, 13, 20, 133, 134, 135, 136, 81
GAMES = [{"title": f"Game {n:02}", "line1": f"Maker {n}, 1987", "line2": "2 PLAYERS", "favorite": n in (3, 7)} for n in range(40)]


class C64:
    """Runs the program with a list of key presses; a function in the list may touch the memory instead."""

    def __init__(self, prg, keys):
        self.mem, self.keys = bytearray(65536), list(keys)
        at = prg[0] | prg[1] << 8
        self.mem[at : at + len(prg) - 2] = prg[2:]
        self.mem[0xDC00], self.mem[0xD020], self.mem[0xD021], self.mem[0x0286] = 0x7F, 254, 246, 14
        self.out = run(self.mem, 2061, 5_000_000, {0xFFD2: self.chrout, 0xFFE4: self.getin})

    def chrout(self, a):
        if a == 147:
            self.mem[0x0400:0x07E8] = b" " * 1000
        return a

    def getin(self, _a):
        self.mem[0xA2] = (self.mem[0xA2] + 1) & 255
        self.mem[0xA1] = (self.mem[0xA1] + 1) & 255
        if not self.keys:
            return None
        k = self.keys.pop(0)
        if callable(k):
            return k(self.mem) or 0
        return k

    def rows(self):
        def ch(v):
            v &= 0x7F
            return chr(v + 64) if v < 32 else chr(v)

        return ["".join(ch(v) for v in self.mem[0x0400 + r * 40 : 0x0428 + r * 40]).strip() for r in range(25)]

    def chosen(self):
        return next((self.rows()[r] for r in range(3, 21) if self.mem[0x0402 + r * 40] & 0x80), None)


KEY = bytes(range(1, 9))


def see(*keys, games=GAMES, recent=(5, 2), key=KEY):
    return C64(build(games, list(recent), "24.12.2026", key), keys)


def test_the_same_list_gives_the_same_file_and_it_fits():
    a, b = build(GAMES, [1], "X"), build(GAMES, [1], "X")
    assert a == b and hashlib.sha256(a).digest() == hashlib.sha256(b).digest()
    full = build(GAMES * 6 + GAMES[:10], list(range(20)), "X")
    assert c64client.budget(full)["end"] < 0x9FFF and c64client.budget(full)["code"] < 4096
    with pytest.raises(ClientError):
        build(GAMES * 7, [], "X")
    assert c64client.plain("Déjà “Vu”\n{x}", 32).rstrip(b" \0") == b"DEJA VU X"


def test_lists_pages_and_choosing():
    c = see()
    assert "YOUR FAVORITES" in c.rows()[0] and c.rows()[1] == "24.12.2026" and c.rows()[3:6] == ["GAME 03", "GAME 07", ""]
    assert see(F3).rows()[3:5] == ["GAME 05", "GAME 02"]  # the last one played is on top
    assert see(F5, DOWN, DOWN, UP).chosen() == "GAME 01"
    assert see(F5, RIGHT).chosen() == "GAME 18" and see(F5, RIGHT).rows()[3] == "GAME 18"
    assert see(F5, RIGHT, RIGHT, RIGHT).chosen() == "GAME 39" and see(F5, RIGHT, LEFT).chosen() == "GAME 00"
    assert see(F5, UP).chosen() == "GAME 00"
    assert "NOTHING HERE" in see(F3, recent=()).rows()[5] and see(F3, DOWN, RETURN, recent=()).out["stopped"] == "ended"


def test_search_details_and_back_to_basic():
    assert see(F7, *b"ME 1", RETURN).rows()[3:5] == ["GAME 10", "GAME 11"]
    assert see(F7, *b"39X", DEL, RETURN).rows()[3:5] == ["GAME 39", ""]
    d = see(F5, DOWN, RETURN)
    assert (d.rows()[3], d.rows()[6], d.rows()[8]) == ("GAME 01", "MAKER 1, 1987", "2 PLAYERS")
    assert see(F5, DOWN, RETURN, DEL).chosen() == "GAME 01"
    end = see(F5, Q)
    assert end.out["stopped"] == "rts" and end.mem[0xD020] == 254 and end.mem[0xD021] == 246 and end.mem[0x0286] == 14
    assert read_box(end.mem[BOX : BOX + BOX_SIZE]) is None


def test_joystick():
    def stick(bits):
        def push(mem):
            mem[0xDC00] = 0x7F & ~bits

        return push

    c = see(F5, stick(2), stick(0), stick(2), stick(0), stick(16), stick(0))
    assert c.rows()[3] == "GAME 02" and c.rows()[12].startswith("RETURN OR FIRE")


def test_asking_leaves_a_note_and_says_when_nobody_answers():
    note = {}

    def look(mem):
        note.update(read_box(mem[BOX : BOX + BOX_SIZE]))

    c = see(F1, DOWN, RETURN, RETURN, look)
    assert note["asks"] and note["game"] == 7 and note["key"] == KEY and "ASKING" in c.rows()[18]
    c = see(F1, DOWN, RETURN, RETURN, *[0] * 40)
    assert "NO ANSWER" in c.rows()[18] and not read_box(c.mem[BOX : BOX + BOX_SIZE])["asks"]
    c = see(F1, RETURN, RETURN, key=None)  # a copy that is only for looking
    assert "ONLY FOR LOOKING" in c.rows()[18] and not read_box(c.mem[BOX : BOX + BOX_SIZE])["asks"]


def test_a_damaged_note_is_no_request():
    good = bytearray(see(F1, RETURN, RETURN, lambda m: None).mem[BOX : BOX + BOX_SIZE])
    assert read_box(good)["asks"]
    good[16] ^= 1
    assert read_box(good) is None and read_box(b"") is None and read_box(bytes(18)) is None


# ------------------------------------------------------------------ the console's side
def _setup(c, monkeypatch):
    cont = c.app.state.container
    with cont.sf() as s:
        for n in range(3):
            s.add(
                Game(
                    group_key=f"g{n}",
                    title=f"Made Up {n}",
                    normalized_title=f"made up {n}",
                    format="prg",
                    favorite=n == 1,
                    media=[Media(path=f"C:/none/{n}.prg", format="prg")],
                )
            )
        s.commit()
        ids = {g.title: g.id for g in s.query(Game)}
    started = []

    class Job:
        id = "j"

    async def launch(gid, **kw):
        started.append((gid, kw["source"]))
        return Job()

    monkeypatch.setattr(cont.launcher, "launch", launch)
    return cont, ids, started


def ask(cont, prg, *keys):
    """Runs the copy, and puts its note into the memory of the simulated C64."""
    c = C64(prg, [*keys, lambda m: None])
    cont.device.simulator.mem[BOX : BOX + BOX_SIZE] = c.mem[BOX : BOX + BOX_SIZE]


def test_a_paired_copy_starts_a_game_once(app_client, monkeypatch):
    with app_client() as c:
        cont, ids, started = _setup(c, monkeypatch)
        native = cont.native
        r = c.post("/api/c64-program/file", json={"name": "Living room"})
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
        ask(cont, r.content, RETURN, RETURN)
        assert c.portal.call(native.look) is None and started == []  # not waiting: nothing is read
        c.post("/api/c64-program/wait", json={"on": True})
        got = c.portal.call(native.look)
        assert got["started"] and started == [(ids["Made Up 1"], "c64")]
        assert c.portal.call(native.look) is None and len(started) == 1  # the same note doesn't count twice
        listed = c.get("/api/c64-program").json()
        assert listed["copies"][0]["uses"] == 1 and listed["waiting"]
        assert c.post("/api/c64-program/wait", json={"on": False}).json()["waiting"] is False


def test_stopped_expired_unknown_and_fast_requests_are_refused(app_client, monkeypatch):
    with app_client() as c:
        cont, ids, started = _setup(c, monkeypatch)
        native = cont.native
        c.portal.call(native.listen)
        native._task and c.portal.call(native._task.cancel)  # only this test looks

        def look(prg, *keys):
            ask(cont, prg, *keys)
            return c.portal.call(native.look)

        a = native.make("A")
        c.delete(f"/api/c64-program/{a['id']}")
        assert look(a["prg"], RETURN, RETURN)["why"] == "stopped"
        b = native.make("B")
        with cont.sf() as s:
            s.get(PairedDevice, b["id"]).expires_at = datetime.now(UTC) - timedelta(minutes=1)
            s.commit()
        assert look(b["prg"], RETURN, RETURN)["why"] == "expired"
        assert look(build(GAMES, [], "X", bytes(8)), RETURN, RETURN)["why"] == "unknown copy"
        d = native.make("D")
        native.last_start = time.monotonic()
        assert look(d["prg"], RETURN, RETURN)["why"] == "too fast"
        native.last_start = 0.0
        with cont.sf() as s:
            s.get(PairedDevice, d["id"]).last_number = None
            s.get(PairedDevice, d["id"]).games = []
            s.commit()
        assert look(d["prg"], RETURN, RETURN)["why"] == "not in its list"
        assert started == [] and c.delete("/api/c64-program/999").status_code == 404


def test_starting_it_on_the_c64_and_another_program_ends_the_waiting(app_client, monkeypatch, tmp_path):
    with app_client() as c:
        cont, _ids, _ = _setup(c, monkeypatch)
        r = c.post("/api/c64-program/start", json={"name": "Here", "days": 7})
        assert r.status_code == 200 and r.json()["games"] == 3
        assert c.get("/api/c64-program").json()["waiting"] and not list(cont.settings.data_path.glob("c64client-*"))
        with cont.sf() as s:
            row = s.get(PairedDevice, r.json()["id"])
            assert len(row.key_hash) == 64
        c.portal.call(cont.device.client.run_prg_upload, b"\x01\x08\x00\x00")
        assert not c.get("/api/c64-program").json()["waiting"]
        mcp = {"X-C64-Source": "mcp"}
        for path in ("file", "start", "wait"):
            assert c.post(f"/api/c64-program/{path}", json={}, headers=mcp).status_code == 403


def test_an_empty_library_and_a_missing_c64_say_so(app_client):
    with app_client() as c:
        r = c.post("/api/c64-program/file", json={})
        assert r.status_code == 409 and "no games" in r.json()["detail"]
        c.app.state.container.device.connected = False
        assert "not connected" in c.post("/api/c64-program/start", json={}).json()["detail"]


def test_waiting_ends_with_the_console(app_client, monkeypatch):
    with app_client() as c:
        cont, _ids, _ = _setup(c, monkeypatch)
        c.post("/api/c64-program/wait", json={})
        task = cont.native._task
    assert task.done()
    assert asyncio.iscoroutinefunction(cont.native.stop)
