"""Games on this PC: the right folders are suggested, nothing is opened or added by itself, and only given places are searched."""

from __future__ import annotations

import builtins
import os
import time
from pathlib import Path

import pytest

from app.services import finder
from app.services.finder import Place, Walk, places, suggest

D64 = b"\0" * 174_848
PRG = b"\x01\x08" + b"x" * 300


def put(root, *names, data=None):
    for n in names:
        p = root / n
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if data is not None else D64 if n.endswith(".d64") else PRG)


def find(root, general=(), leave_out=()):
    node = Walk([str(p) for p in leave_out], lambda: False, lambda a, b: None).walk(str(root))
    tops = {str(root), *(str(root / g) for g in general)}
    return {Path(n.path).relative_to(root).as_posix(): len(n.files()) for n in suggest(node, lambda p: p in tops)}


def test_the_folder_that_holds_them_together(tmp_path):
    put(tmp_path, *(f"Stuff/C64/{a}/{a} {i}.d64" for a in ("Alpha", "Bravo") for i in range(3)),
        "Stuff/C64/readme.txt", "Stuff/C64/Alpha/box.jpg")
    assert find(tmp_path) == {"Stuff/C64": 6}


def test_not_the_whole_of_downloads(tmp_path):
    put(tmp_path, *(f"Downloads/C64/G{i}.d64" for i in range(4)), *(f"Downloads/letter{i}.docx" for i in range(3)))
    assert find(tmp_path, ["Downloads"]) == {"Downloads/C64": 4}
    put(tmp_path, *(f"Downloads/Loose{i}.d64" for i in range(3)))
    assert find(tmp_path, ["Downloads"]) == {"Downloads": 7, "Downloads/C64": 4}


def test_a_folder_with_one_game(tmp_path):
    """Downloads often come as one folder a game, with a single disk in it."""
    put(tmp_path, "Downloads/quest/Quest.d64", "Downloads/quest/readme.txt", "Downloads/pair/P1.d64", "Downloads/pair/P2.d64",
        "Downloads/Loose.d64", "Downloads/tool/tool.prg", "Downloads/work/x.d64", "Downloads/work/main.py", "Downloads/a.docx")
    assert find(tmp_path, ["Downloads"]) == {"Downloads/quest": 1, "Downloads/pair": 2}
    put(tmp_path, *(f"Games/{a}/{a}.d64" for a in ("Alpha", "Bravo", "Delta")))
    assert find(tmp_path, ["Downloads"])["Games"] == 3                  # together, when a folder holds them


def test_a_stick_with_other_things_is_not_suggested_whole(tmp_path):
    put(tmp_path, *(f"Old PC/C64/G{i}.d64" for i in range(30)), *(f"Tunes/T{i}.sid" for i in range(9)),
        *(f"Old PC/Taxes/t{i}.xlsx" for i in range(9)))
    assert find(tmp_path) == {"Old PC/C64": 30, "Tunes": 9}
    put(tmp_path, *(f"C64 stuff/Games/G{i}.d64" for i in range(9)), *(f"C64 stuff/Tools/t{i}.exe" for i in range(5)))
    assert find(tmp_path)["C64 stuff/Games"] == 9


def test_other_games_beside_them_are_left_out(tmp_path):
    put(tmp_path, *(f"Games/Shooter/part{i}.dll" for i in range(50)), *(f"Games/Commodore/G{i}.d64" for i in range(5)))
    assert find(tmp_path) == {"Games/Commodore": 5}


def test_things_that_only_look_like_c64_files(tmp_path):
    put(tmp_path, *(f"certs/site{i}.crt" for i in range(9)), data=b"-----BEGIN CERTIFICATE-----" * 60)
    put(tmp_path, *(f"watch/app{i}.prg" for i in range(9)), data=b"\0" * 90_000)
    put(tmp_path, *(f"odd/p{i}.prg" for i in range(4)), "one/single.d64", "one/letter.docx")
    put(tmp_path, *(f"web/node_modules/x/p{i}.d64" for i in range(9)), *(f"Windows/p{i}.d64" for i in range(9)))
    assert find(tmp_path) == {}
    put(tmp_path, "odd/p5.prg")
    assert find(tmp_path) == {"odd": 5}


def test_library_folders_and_links_are_not_searched(tmp_path):
    put(tmp_path, *(f"Library/G{i}.d64" for i in range(4)), *(f"More/M{i}.d64" for i in range(4)))
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(tmp_path / "More"), str(tmp_path / "Link"))
    else:
        (tmp_path / "Link").symlink_to(tmp_path / "More")
    assert find(tmp_path, leave_out=[tmp_path / "Library"]) == {"More": 4}


def test_zips_count_only_where_the_name_says_so(tmp_path):
    put(tmp_path, *(f"Old C64 games/g{i}.zip" for i in range(6)), *(f"Work/w{i}.zip" for i in range(6)))
    assert find(tmp_path) == {"Old C64 games": 0}


@pytest.mark.skipif(os.name != "nt", reason="Windows drives")
def test_network_drives_are_never_searched(monkeypatch):
    kernel = finder.ctypes.windll.kernel32
    system = os.environ["SYSTEMDRIVE"].upper()[0]

    class Fake:
        GetLogicalDrives = staticmethod(kernel.GetLogicalDrives)
        GetDriveTypeW = staticmethod(lambda root: 4)
    assert system in {p.path[0] for p in places()}
    monkeypatch.setattr(finder.ctypes, "windll", type("W", (), {"kernel32": Fake}))
    assert places() == []


@pytest.fixture
def pc(app_client, monkeypatch, tmp_path):
    """The console, on a PC that has one drive with a few folders."""
    drive = tmp_path / "drive"
    put(drive, *(f"Games/C64/G{i}.d64" for i in range(4)), *(f"Tunes/T{i}.sid" for i in range(5)), "Notes/a.docx")
    monkeypatch.setattr(finder, "places", lambda: [Place(str(drive))])
    monkeypatch.setattr("app.api.tidy_api.is_admin", lambda scope, c: True)
    with app_client() as c:
        c.drive = drive
        yield c


def search(c):
    assert c.post("/api/finder/search").status_code == 200
    for _ in range(200):
        r = c.get("/api/finder").json()
        if not r["search"]["running"]:
            return r
        time.sleep(0.02)
    raise AssertionError("still searching")


def wait_scan(c):
    for _ in range(200):
        if not c.get("/api/library/scan").json()["running"]:
            return
        time.sleep(0.02)


def test_nothing_is_opened_or_added_until_yes(pc, monkeypatch):
    before = {p: p.stat().st_mtime_ns for p in pc.drive.rglob("*")}
    real, opened = builtins.open, []
    monkeypatch.setattr(builtins, "open", lambda f, *a, **k: (opened.append(str(f)), real(f, *a, **k))[1])
    r = search(pc)
    monkeypatch.setattr(builtins, "open", real)
    assert not [f for f in opened if f.startswith(str(pc.drive))]
    by = {Path(f["path"]).name: f for f in r["found"]}
    assert set(by) == {"C64", "Tunes"} and by["C64"]["new"] == 4 and by["Tunes"]["music"] == 5 and not by["C64"]["added"]
    assert pc.get("/api/library").json()["total"] == 0
    path = by["C64"]["path"]
    assert pc.post("/api/finder/add", json={"path": path}).status_code == 200
    wait_scan(pc)
    assert pc.get("/api/library").json()["total"] == 4 and before == {p: p.stat().st_mtime_ns for p in pc.drive.rglob("*")}
    assert next(f for f in pc.get("/api/finder").json()["found"] if f["path"] == path)["added"] is True
    assert pc.get("/api/settings").json()["LIBRARY_PATHS"] == path
    # a second search leaves the library's folder out, and knows files that are only a copy of the library's
    put(pc.drive, *(f"Copy/G{i}.d64" for i in range(4)))
    again = {Path(f["path"]).name: f for f in search(pc)["found"]}
    assert set(again) == {"Copy", "Tunes"} and again["Copy"]["new"] == 0


def test_no_to_a_folder_is_remembered(pc):
    path = next(f["path"] for f in search(pc)["found"] if f["path"].endswith("Tunes"))
    pc.post("/api/finder/hide", json={"path": path})
    assert next(f for f in search(pc)["found"] if f["path"] == path)["hidden"] is True
    r = pc.post("/api/finder/hide", json={"path": path, "hidden": False}).json()
    assert not any(f["hidden"] for f in r["found"])


def test_cloud_files_are_not_downloaded_by_surprise(pc, monkeypatch):
    monkeypatch.setattr(finder, "CLOUD_ONLY", 0xFFFFFFFF)               # every file counts as "only in the cloud"
    monkeypatch.setattr(os.stat_result, "st_file_attributes", 0x400000, raising=False) if os.name != "nt" else None
    path = next(f["path"] for f in search(pc)["found"] if f["cloud"] and f["path"].endswith("C64"))
    r = pc.post("/api/finder/add", json={"path": path})
    assert r.status_code == 400 and "only in the cloud" in r.json()["detail"]
    assert pc.get("/api/settings").json()["LIBRARY_PATHS"] == ""
    assert pc.post("/api/finder/add", json={"path": path, "cloudToo": True}).status_code == 200
    wait_scan(pc)


def test_only_found_folders_by_a_person_on_this_pc(pc, tmp_path, monkeypatch):
    search(pc)
    assert pc.post("/api/finder/add", json={"path": str(tmp_path)}).status_code == 400
    assert pc.post("/api/finder/search", headers={"X-C64-Source": "mcp"}).status_code == 403
    monkeypatch.setattr("app.api.tidy_api.is_admin", lambda scope, c: False)
    assert pc.get("/api/finder").status_code == 403 and pc.post("/api/finder/search").status_code == 403


def test_stopping_keeps_the_last_list(pc, monkeypatch):
    first = search(pc)["found"]
    real = finder.Walk.walk
    monkeypatch.setattr(finder.Walk, "walk", lambda self, *a: (time.sleep(0.2), real(self, *a))[1])
    pc.post("/api/finder/search")
    assert pc.post("/api/finder/search").status_code == 409
    pc.post("/api/finder/cancel")
    pc.app.state.container.finder._thread.join(5)
    r = pc.get("/api/finder").json()
    assert r["found"] == first and r["search"]["error"] is None and not r["search"]["running"]
