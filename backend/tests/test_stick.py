"""The list of the C64's stick: read only, matched with the library. Simulator and a fake FTP server only."""

import time

import pytest
from fake_ftp import FakeFtp
from helpers import make_d64
from sqlalchemy import select
from test_places import _copy, _titles
from test_storage import PRG, _game, _sim, _volume, _wait

from app.models.db import Media
from app.models.platform import MediaLocation
from app.services.sticks import recognize
from app.services.storage import FtpVolume, StorageError


def _put(c, files):
    sim = _sim(c)
    for path, data in files.items():
        parts = path.split("/")
        for i in range(2, len(parts)):
            sim.folders.add("/".join(parts[:i]))
        sim.files[path] = data


def _run(c, vol, what="read", **more):
    r = c.post(f"/api/stick/{what}", json={"volumeId": vol, **more})
    assert r.status_code == 200, r.text
    end = time.monotonic() + 15
    while c.get("/api/stick").json()["job"]["running"]:
        assert time.monotonic() < end
        time.sleep(0.02)
    return c.get("/api/stick").json()


def _match(c, **q):
    return {t["title"]: t["match"] for t in c.get("/api/stick/titles", params=q).json()["items"]}


def disk(tag):
    return tag.encode().ljust(174848, b"\0")


def test_list_match_compare_and_add(app_client, tmp_path):
    with app_client(HARDWARE_WRITES=True) as c:
        same = _game(c, tmp_path, "Alpha.prg", PRG, "Alpha")
        other = _game(c, tmp_path, "Bravo.prg", PRG + b"1", "Bravo")
        version = _game(c, tmp_path, "Charlie.prg", PRG + b"22", "Charlie")
        _put(c, {"/Usb0/Games/Alpha.prg": PRG, "/Usb0/Games/BRAVO.PRG": PRG + b"9", "/Usb0/Games/Charlie.d64": disk("c"),
                 "/Usb0/Games/Delta (Disk 1).d64": disk("d1"), "/Usb0/Games/Delta (Disk 2).d64": disk("d2"),
                 "/Usb0/Echo/disk1.d64": disk("e"), "/Usb0/Music/tune.sid": b"x", "/Usb0/readme.txt": b"x",
                 "/Usb0/System Volume Information/x.prg": b"x"})
        before = (dict(_sim(c).files), set(_sim(c).folders))
        vol = _volume(c)["id"]
        assert c.get("/api/stick").json()["volumes"][0]["list"] is None
        st = _run(c, vol)
        info = st["volumes"][0]["list"]
        assert st["job"]["error"] is None and (info["files"], info["music"], info["other"], info["unread"]) == (6, 1, 1, 0)
        assert _match(c) == {"Alpha": "likely", "Bravo": "likely", "Charlie": "version", "Delta": "new", "Echo": "new"}
        assert info["toCompare"]["files"] == 2 and info["titles"]["new"] == 2
        assert _match(c, show="new", q="delt") == {"Delta": "new"}
        # the labels say how sure they are, and "only in my app" no longer includes them
        assert c.get(f"/api/games/{same}").json()["places"][1]["match"] == "likely"
        assert c.get(f"/api/games/{version}").json()["places"][1]["match"] == "version"
        assert _titles(c, "c64") == ["Alpha", "Bravo", "Charlie"] and _titles(c, "only-app") == []
        got = c.get("/api/library/places").json()["volumes"][0]
        assert got["notInApp"] == 2 and got["listedAt"]
        # comparing reads the files: one is the same, the other only looked like it
        assert _run(c, vol, "compare")["volumes"][0]["list"]["toCompare"]["files"] == 0
        assert _match(c) == {"Alpha": "same", "Bravo": "version", "Charlie": "version", "Delta": "new", "Echo": "new"}
        assert "match" not in c.get(f"/api/games/{same}").json()["places"][1]
        assert c.get(f"/api/games/{same}/locations").json()["locations"][0]["verified"] == "hash"
        _run(c, vol)                                                    # what was learned survives reading again
        assert _match(c)["Bravo"] == "version" and _match(c)["Alpha"] == "same"
        assert c.get(f"/api/games/{other}/locations").json()["locations"] == []
        # both disks become one game
        delta = c.get("/api/stick/titles", params={"q": "Delta"}).json()["items"][0]
        assert delta["files"] == ["Games/Delta (Disk 1).d64", "Games/Delta (Disk 2).d64"]
        gid = c.post(f"/api/stick/titles/{delta['id']}/add").json()["gameId"]
        g = c.get(f"/api/games/{gid}").json()
        assert g["title"] == "Delta" and len(g["media"]) == 2 and _match(c)["Delta"] == "same"
        assert (g["places"][1]["files"], g["places"][1]["of"]) == (2, 2)
        assert c.post(f"/api/stick/titles/{delta['id']}/add").json()["gameId"] == gid
        assert (_sim(c).files, _sim(c).folders) == before               # nothing changed on the stick


def test_same_sized_disks_with_plain_names_are_not_mixed_up(app_client, tmp_path):
    with app_client() as c:
        _game(c, tmp_path, "disk1.d64", disk("a"), "Moss Garden")
        _put(c, {"/Usb0/Silver Falcon/disk1.d64": disk("b")})
        _run(c, _volume(c)["id"])
        assert _match(c) == {"Silver Falcon": "new"}
        _game(c, tmp_path, "sf.d64", disk("c"), "Silver Falcon")        # the library changed: matched again by itself
        assert _match(c) == {"Silver Falcon": "likely"}


def test_copies_taken_off_or_replaced(app_client, tmp_path):
    with app_client(HARDWARE_WRITES=True) as c:
        ids = [_game(c, tmp_path, f"{t}.prg", PRG + t.encode(), t) for t in ("Alpha", "Bravo")]
        usb = _volume(c)
        everything = {"volumeId": usb["id"], "folder": "C64Console", "selection": "all"}
        for i in ids:
            _copy(c, i, usb)
        assert c.post("/api/sync/plan", json=everything).json()["files"] == 0
        files = _sim(c).files
        gone = next(p for p in files if "Alpha" in p)
        data = files.pop(gone)
        _run(c, usb["id"])
        assert _titles(c, "c64") == ["Bravo"] and c.get(f"/api/games/{ids[0]}/locations").json()["locations"] == []
        p = c.app.state.container.platform
        auto = c.portal.call(lambda: p.sync_plan(usb["id"], "C64Console", "all", automatic=True))
        assert auto["files"] == 0                                       # a rule does not put it back; a person can
        assert c.post("/api/sync/plan", json=everything).json()["files"] == 1
        files[gone] = data
        _run(c, usb["id"])
        assert _titles(c, "c64") == ["Alpha", "Bravo"]


def test_save_disks_stay_out_of_the_list(app_client, tmp_path):
    with app_client(HARDWARE_WRITES=True) as c:
        _copy(c, _game(c, tmp_path), _volume(c))
        with c.app.state.container.sf() as s:
            s.scalar(select(MediaLocation)).role = "save"
            s.commit()
        st = _run(c, _volume(c)["id"])
        assert _match(c) == {} and sum(st["volumes"][0]["list"]["titles"].values()) == 0


def test_an_unfinished_list_never_replaces_the_last_one(app_client):
    with app_client() as c:
        _put(c, {f"/Usb0/F{i}/Game {i}.prg": PRG for i in range(8)})
        vol = _volume(c)["id"]
        _run(c, vol)
        assert len(_match(c)) == 8
        stick, p = c.app.state.container.stick, c.app.state.container.platform
        stick.PAUSE = 0.001
        real = p._volumes[vol].list
        calls = []

        async def dies(path):
            calls.append(path)
            if len(calls) > 3:
                raise StorageError("no answer")
            return await real(path)
        p._volumes[vol].list = dies
        assert "stopped answering" in _run(c, vol)["job"]["error"] and len(_match(c)) == 8

        async def odd(path):                                            # one bad folder: the rest is listed, and it is told
            if path == "F3":
                raise StorageError("unreadable")
            return await real(path)
        p._volumes[vol].list = odd
        st = _run(c, vol)
        assert st["job"]["error"] is None and st["volumes"][0]["list"]["unreadFolders"] == ["F3"] and len(_match(c)) == 7


def test_it_stops_for_a_game_and_on_request(app_client):
    with app_client() as c:
        _put(c, {f"/Usb0/F{i}/Game {i}.prg": PRG for i in range(40)})
        vol, box = _volume(c)["id"], c.app.state.container
        box.launcher.session.game_id, box.launcher.session.title = 1, "Moss Garden"
        r = c.post("/api/stick/read", json={"volumeId": vol})
        assert r.status_code == 400 and "Moss Garden" in r.text and not box.stick.job["running"]
        box.launcher.session.game_id = None
        box.stick.PAUSE = 0.05
        for stop in ("game", "person"):
            assert c.post("/api/stick/read", json={"volumeId": vol}).status_code == 200
            assert c.post("/api/stick/read", json={"volumeId": vol}).status_code == 400     # one at a time
            if stop == "game":
                box.launcher.session.game_id = 1
            else:
                c.post("/api/stick/cancel")
            end = time.monotonic() + 5
            while box.stick.job["running"] and time.monotonic() < end:
                time.sleep(0.02)
            box.launcher.session.game_id = None
            assert box.stick.job["error"].startswith("Stopped") and _match(c) == {}


def test_only_people_and_only_the_c64(app_client):
    with app_client() as c:
        vol = _volume(c)["id"]
        for path, body in (("read", {"volumeId": vol}), ("compare", {"volumeId": vol}), ("titles/1/add", {})):
            assert c.post(f"/api/stick/{path}", json=body, headers={"X-C64-Source": "mcp"}).status_code == 403
        local = _volume(c, "local", None)["id"]
        assert c.post("/api/stick/read", json={"volumeId": local}).status_code == 400
        assert c.post("/api/stick/titles/99/add").status_code == 400
        assert not c.app.state.container.stick.job["running"]


def test_lost_library_files_are_not_compared(app_client, tmp_path):
    with app_client() as c:
        gid = _game(c, tmp_path)
        _put(c, {"/Usb0/My Game.prg": PRG})
        with c.app.state.container.sf() as s:
            s.scalar(select(Media)).missing = True
            s.commit()
        vol = _volume(c)["id"]
        assert _run(c, vol)["volumes"][0]["list"]["toCompare"]["files"] == 0
        assert _run(c, vol, "compare")["job"]["error"] is None and _match(c) == {"My Game": "likely"}
        assert _titles(c, "only-c64") and [p["place"] for p in c.get(f"/api/games/{gid}").json()["places"]] == ["c64"]


async def test_ftp_only_ever_reads():
    ftp = FakeFtp()
    ftp.folders |= {"/Usb0", "/Usb0/a"}
    ftp.files["/Usb0/a/x.prg"] = PRG
    try:
        vol = FtpVolume("Usb0", "127.0.0.1", "", [], ftp.port)
        assert [e.name for e in await vol.list("a")] == ["x.prg"] and await vol.read("a/x.prg") == PRG
        assert not {"STOR", "MKD", "DELE", "RNFR", "RNTO", "APPE", "SITE"} & set(ftp.commands)
    finally:
        ftp.close()


@pytest.mark.parametrize("raw,name", [("Pok\xe9mon.d64".encode("latin-1"), "Pokémon.d64"), ("Día.d64".encode(), "Día.d64")])
async def test_one_odd_name_does_not_hide_a_folder(raw, name, monkeypatch):
    vol = FtpVolume("Usb0", "127.0.0.1", "", [])

    async def answer(_):
        return [b"-rw-rw-rw-   1 user ftp  5 Dec 01 12:00 ".decode() + raw.decode("latin-1"),
                "-rw-rw-rw-   1 user ftp  5 Dec 01 12:00 b.prg"]
    monkeypatch.setattr(vol, "_run", answer)
    assert [e.name for e in await vol.list("")] == [name, "b.prg"]


def test_a_large_stick(app_client):
    with app_client() as c:
        _put(c, {f"/Usb0/{i // 200}/Game {i}.prg": b"x" for i in range(12000)})
        t = time.monotonic()
        assert _run(c, _volume(c)["id"])["volumes"][0]["list"]["files"] == 12000
        assert c.get("/api/stick/titles", params={"q": "game 11999"}).json()["total"] == 1
        assert time.monotonic() - t < 12


# ------------------------------------------------------------------ two sticks
def _pull(c):
    """Takes the stick out of the simulated C64 and returns it."""
    sim = _sim(c)
    out = ({p: sim.files.pop(p) for p in list(sim.files) if p.startswith("/Usb0/")},
           {f for f in sim.folders if f.startswith("/Usb0/")})
    sim.folders -= out[1]
    return out


def _insert(c, stick):
    _pull(c)
    _sim(c).files.update(stick[0])
    _sim(c).folders |= stick[1]
    c.post("/api/machines/refresh")


def test_swapped_sticks_are_not_mixed_up(app_client, tmp_path):
    with app_client(HARDWARE_WRITES=True) as c:
        gid = _game(c, tmp_path, "Alpha.prg", PRG, "Alpha")
        first = _volume(c)["id"]
        _copy(c, gid, _volume(c))                                       # an empty stick that gets its first file stays itself
        assert _volume(c)["id"] == first
        _put(c, {"/Usb0/notes.txt": b"mine"})
        _run(c, first)
        assert c.put(f"/api/stick/{first}/name", json={"name": " Test   stick "}).status_code == 200
        a = _pull(c)
        _insert(c, ({"/Usb0/Games/Bravo.prg": PRG, "/Usb0/menu.prg": b"m"}, {"/Usb0/Games"}))
        second = _volume(c)["id"]
        assert second != first and _volume(c)["label"].endswith("Usb0 (stick 2)")
        # the first stick's copy is still known, on a stick that is not connected
        assert c.get(f"/api/games/{gid}").json()["places"][1]["connected"] is False
        _run(c, second)
        assert {v["label"]: v["connected"] for v in c.get("/api/stick").json()["volumes"] if v["list"]} == {
            "Test stick (Usb0)": False, "Simulated C64 – Usb0 (stick 2)": True}
        assert _match(c, volumeId=second) == {"Bravo": "new", "Menu": "new"} and _match(c, volumeId=first) == {"Alpha": "same"}
        assert c.post("/api/stick/read", json={"volumeId": first}).status_code == 400
        b = _pull(c)
        _insert(c, a)
        assert _volume(c)["id"] == first and c.get(f"/api/games/{gid}").json()["places"][1]["connected"] is True
        _insert(c, b)
        assert _volume(c)["id"] == second


def test_a_swap_while_reading_keeps_the_earlier_list(app_client):
    with app_client() as c:
        _put(c, {f"/Usb0/F{i}/Game {i}.prg": PRG for i in range(6)})
        vol = _volume(c)["id"]
        _run(c, vol)
        p = c.app.state.container.platform
        before = _match(c, volumeId=vol)
        real = p._volumes[vol].list

        async def swap(path):
            if path == "F2":
                _pull(c)
                _put(c, {f"/Usb0/G{i}/Other {i}.prg": PRG for i in range(6)})
            return await real(path)
        p._volumes[vol].list = swap
        assert "swapped" in _run(c, vol)["job"]["error"]
        assert _match(c, volumeId=vol) == before and len(before) == 6


def test_a_copy_never_goes_to_a_stick_that_was_just_swapped(app_client, tmp_path):
    with app_client(HARDWARE_WRITES=True) as c:
        gid = _game(c, tmp_path, "Alpha.prg", PRG, "Alpha")
        _put(c, {"/Usb0/mine.txt": b"1"})
        c.post("/api/machines/refresh")
        usb = _volume(c)
        _pull(c)
        _put(c, {"/Usb0/theirs.txt": b"2"})                         # seconds later: the app has not looked again yet
        r = c.post("/api/transfers", json={"volumeId": usb["id"], "folder": "C64Console", "gameIds": [gid]})
        assert _wait(c, r.json()["id"])["state"] != "completed"
        p = c.app.state.container.platform
        with pytest.raises(StorageError, match="not connected"):
            c.portal.call(lambda: p.volume(usb["id"], sure=True))
        with pytest.raises(StorageError):
            c.portal.call(lambda: p.make_folder(usb["id"], "C64Console"))
        assert [f for f in _sim(c).files if f.startswith("/Usb0/")] == ["/Usb0/theirs.txt"]


def test_save_disks_follow_their_own_stick(app_client, tmp_path):
    """Two sticks in one port, the second with a save disk of the same name: nothing is read, written or inserted there."""
    with app_client(HARDWARE_WRITES=True) as c:
        gid = _game(c, tmp_path, "Alpha.d64", make_d64("ALPHA", [("ALPHA", b"\x01\x08x")]), "Alpha")
        box = c.app.state.container
        box.vault.PAUSE = 0
        _put(c, {"/Usb0/first.txt": b"1"})
        c.post("/api/machines/refresh")
        _pull(c)
        _insert(c, ({f"/Usb0/second{i}.txt": b"2" for i in range(3)}, set()))                 # this one is stored as "Usb0#2"
        usb = _volume(c)
        media = c.get(f"/api/games/{gid}").json()["media"][0]["id"]
        made = c.post(f"/api/games/{gid}/vault/working-copy",
                      json={"mediaId": media, "volumeId": usb["id"], "folder": "C64Console"}).json()
        full, url = f"/Usb0/{made['path']}", f"/api/games/{gid}/vault/disks/{made['locationId']}"
        assert full in _sim(c).files
        assert box.platform.locations(gid)[0]["devicePath"] == full     # never the app's own "Usb0#2"
        version = c.post(url, json={}).json()["id"]
        assert c.post(f"/api/games/{gid}/play", json={"wait": True}).json()["status"] == "done"
        save = next(d for d in box.launcher.session.disks if d["role"] == "save")["diskNumber"]
        assert c.post(f"/api/session/disk/{save}").json()["inserted"] == "confirmed"
        assert c.post("/api/session/disk/1?confirm=true").status_code == 200

        mine = _pull(c)
        theirs = {full: make_d64("THEIRS", [("SAVE", b"\x01\x08y")]), **{f"/Usb0/theirs{i}.txt": b"3" for i in range(3)}}
        sent = []
        box.device.client.listeners.append(lambda r: sent.append(r.path))
        for path, body in ((f"/api/session/disk/{save}", {}), (url, {}), (f"/api/vault/versions/{version}/restore", {}),
                           (f"/api/games/{gid}/vault/working-copy",
                            {"mediaId": media, "volumeId": usb["id"], "folder": "C64Console"})):
            _insert(c, mine)
            assert _volume(c)["id"] == usb["id"]
            _pull(c)
            _put(c, theirs)                                             # swapped; the app has not looked again yet
            sent.clear()
            r = c.post(path, json=body)
            assert r.status_code in (400, 404, 409), (path, r.text)
            assert {p: d for p, d in _sim(c).files.items() if p.startswith("/Usb0/")} == theirs
            assert not [p for p in sent if "mount" in p]


T = "Dec 24 04:12"


@pytest.mark.parametrize("now,known,want", [
    ({"USB1": [["games", 0, T], ["a.d64", 5, T]]}, [(1, "USB1", "USB1", [["games", 0, T], ["b.d64", 5, T]])], {"USB1": 1}),
    ({"USB1": [["games", 0, "Dec 24 05:00"]]}, [(1, "USB1", "USB1", [["games", 0, T]])], {}),           # same name, other stick
    ({"USB1": [["games", 0, "Dec 24 2026"]]}, [(1, "USB1", "USB1", [["games", 0, T]])], {"USB1": 1}),   # half a year later
    ({"USB2": [["games", 0, T]]}, [(1, "USB1", "USB1", [["games", 0, T]])], {"USB2": 1}),               # another port
    ({"SD": [["games", 0, T]]}, [(1, "USB1", "USB1", [["games", 0, T]])], {}),
    ({"USB1": [["b", 0, T]], "USB2": [["a", 0, T]]}, [(1, "USB1", "USB1", [["a", 0, T]]), (2, "USB2", "USB2", [["b", 0, T]])],
     {"USB1": 2, "USB2": 1}),                                                                           # both swapped
    ({"USB1": [["a", 0, T]]}, [(1, "USB1", "USB1", None)], {"USB1": 1}),                                # from an older version
    ({"USB1": []}, [(1, "USB1", "USB1", [["a", 0, T]])], {}),
    ({"USB1": []}, [(1, "USB1", "USB1", [])], {"USB1": 1}),
    ({"USB1": [["a", 0, T]], "USB2": [["a", 0, T]]}, [(1, "USB1", "USB1", [["a", 0, T]])], {"USB1": 1}),  # two alike: one each
])
def test_recognizing_a_stick(now, known, want):
    assert recognize(now, known) == want


def test_an_unreadable_top_folder_is_no_new_stick(app_client):
    with app_client() as c:
        _put(c, {"/Usb0/a.prg": PRG})
        c.post("/api/machines/refresh")
        vol = _volume(c)["id"]
        _sim(c).folders.discard("/Usb0")
        c.post("/api/machines/refresh")
        there = {v["id"]: v["available"] for v in c.get("/api/machines").json()["volumes"]}
        assert there[vol] is False
        _sim(c).folders.add("/Usb0")
        c.post("/api/machines/refresh")
        assert _volume(c)["id"] == vol and len([v for v in c.get("/api/machines").json()["volumes"]]) == len(there)


# ------------------------------------------------------------------ the list follows what the app copies
@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr("app.services.stick.StickService.QUIET", 0.05)


def _settled(c, seconds=10):
    end = time.monotonic() + seconds
    while True:
        st = c.get("/api/stick").json()
        if not st["job"]["running"] and not any(v["outdated"] for v in st["volumes"]):
            return st
        assert time.monotonic() < end, st
        time.sleep(0.02)


def test_the_list_is_read_again_after_a_copy(app_client, tmp_path, quick):
    with app_client(HARDWARE_WRITES=True) as c:
        vol = _volume(c)
        _run(c, vol["id"])
        assert _match(c) == {}
        gid = _game(c, tmp_path, "Alpha.prg", PRG, "Alpha")
        _copy(c, gid, vol)
        _settled(c)
        assert _match(c) == {"Alpha": "same"}
        at = _settled(c)["volumes"][0]["list"]["at"]
        _copy(c, gid, vol)                                              # nothing new was written: nothing to read
        time.sleep(0.3)
        assert c.get("/api/stick").json()["volumes"][0]["list"]["at"] == at


def test_a_stick_that_was_never_listed_is_not_read_by_itself(app_client, tmp_path, quick):
    with app_client(HARDWARE_WRITES=True) as c:
        _copy(c, _game(c, tmp_path, "Alpha.prg", PRG, "Alpha"), _volume(c))
        time.sleep(0.3)
        assert c.get("/api/stick").json()["volumes"][0]["list"] is None


def test_reading_again_waits_for_the_game(app_client, tmp_path, quick):
    with app_client(HARDWARE_WRITES=True) as c:
        vol, box = _volume(c), c.app.state.container
        _run(c, vol["id"])
        box.launcher.session.game_id, box.launcher.session.title = 1, "Moss"
        _copy(c, _game(c, tmp_path, "Alpha.prg", PRG, "Alpha"), vol)
        time.sleep(0.3)
        st = c.get("/api/stick").json()
        assert st["volumes"][0]["outdated"] and _match(c) == {}
        box.launcher.session.game_id = None
        assert _settled(c)["job"]["error"] is None and _match(c) == {"Alpha": "same"}


def test_a_game_started_during_the_reading_only_delays_it(app_client, tmp_path, quick, monkeypatch):
    with app_client(HARDWARE_WRITES=True) as c:
        vol, box = _volume(c), c.app.state.container
        _run(c, vol["id"])
        real, n = box.stick._list, []

        async def play(v, path):
            n.append(path)
            if len(n) == 1:
                box.launcher.session.game_id = 1
            return await real(v, path)
        monkeypatch.setattr(box.stick, "_list", play)
        _copy(c, _game(c, tmp_path, "Alpha.prg", PRG, "Alpha"), vol)
        time.sleep(0.4)
        st = c.get("/api/stick").json()
        assert n == [""] and st["volumes"][0]["outdated"] and st["job"]["error"] is None
        box.launcher.session.game_id = None
        _settled(c)
        assert _match(c) == {"Alpha": "same"}


def test_a_stick_that_was_taken_out_is_not_tried_for_ever(app_client, tmp_path, quick, monkeypatch):
    with app_client(HARDWARE_WRITES=True) as c:
        vol, box = _volume(c), c.app.state.container
        _run(c, vol["id"])

        async def out(*a, **k):
            raise StorageError("That storage is not connected right now.")
        monkeypatch.setattr(box.stick, "_volume", out)
        _copy(c, _game(c, tmp_path, "Alpha.prg", PRG, "Alpha"), vol)
        _settled(c)
        assert _match(c) == {}
