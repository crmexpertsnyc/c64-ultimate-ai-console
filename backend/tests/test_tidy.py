"""Tidy my games: files are only read, every file is counted once, and different games are never joined."""

from __future__ import annotations

import hashlib
import os
import random
import struct
import time
import zipfile
from collections import Counter

import pytest
from helpers import make_d64, make_t64, petscii_name

from app.services import tidy
from app.services.tidy import exact_key, read_name


def prg(seed: str, size: int = 200) -> bytes:
    return b"\x01\x08" + random.Random(seed).randbytes(size)


def d64(seed: str) -> bytes:
    return make_d64(seed[:16], [("GAME", prg(seed))])


def p00(name: str, program: bytes) -> bytes:
    return b"C64File\0" + petscii_name(name).replace(b"\xa0", b"\0") + b"\0\0" + program


def crt(name: str, seed: str) -> bytes:
    head = b"C64 CARTRIDGE   " + struct.pack(">IHHBB", 0x40, 0x100, 0, 1, 0) + b"\0" * 6
    return head + name.encode().ljust(32, b"\0") + prg(seed)


def scan(folder, region=None, played=()):
    note = Counter()
    files = tidy.read_files(tidy.list_files([str(folder)], note, lambda: False), note, lambda: False, lambda n: None)
    r = tidy.report(files, region, {os.path.normcase(str(p)) for p in played})
    assert sum(r["counts"].values()) == r["files"], "every file is counted exactly once"
    return r | {"notes": note, "by": {g["title"]: g for g in r["games"]}}


def put(folder, **files):
    for name, data in files.items():
        p = folder / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)


def names(v):
    return [os.path.basename(p) for p in v["files"]]


@pytest.mark.parametrize("a,b,same", [
    ("The Last Lantern", "Last Lantern, The", True), ("Brass Lantern II", "brass_lantern_2", True),
    ("Salt & Iron", "Salt 'n Iron", True), ("Comet Yard +4", "Comet Yard", True), ("Comet Yard", "Comet Yard II", False),
    ("Moss Garden", "Moss Gardens", False), ("Star 1", "Star 2", False)])
def test_title_keys(a, b, same):
    assert (exact_key(a) == exact_key(b)) is same


@pytest.mark.parametrize("name,title,number,total", [
    ("Brass Lantern (Disk 1 of 2).d64", "Brass Lantern", 1, 2), ("Brass Lantern (Disk 2)(Side B).d64", "Brass Lantern", 4, None),
    ("brass_lantern_side_b.d64", "Brass Lantern", 2, None), ("Brass Lantern - Disk 1 Side A.d64", "Brass Lantern", 1, None),
    ("Brass Lantern (1987)(Acme)(Side A).d64", "Brass Lantern", 1, None), ("Disk Dash.d64", "Disk Dash", 1, None),
    ("Dark Side.d64", "Dark Side", 1, None), ("Side Arms.d64", "Side Arms", 1, None)])
def test_disk_numbers(name, title, number, total):
    n = read_name(name, r"C:\x")
    assert (n["title"], n["number"], n["total"]) == (title, number, total)


def test_a_generic_name_takes_the_folder_name():
    assert read_name("disk1.d64", r"C:\c64\Brass Lantern")["title"] == "Brass Lantern"
    assert read_name("side b.d64", r"C:\c64\Brass Lantern")["number"] == 2


def test_copies_versions_and_wrappers(tmp_path):
    a = prg("amber")
    put(tmp_path, **{"Amber Caverns.prg": a, "old/amber caverns (1).prg": a, "old/AMBERCAV.P00": p00("AMBER CAVERNS", a),
                     "Amber Caverns.d64": d64("amber disk"), "AMBERCAV.D64": d64("amber disk"), "Moss Garden.prg": prg("moss")})
    r = scan(tmp_path)
    assert set(r["by"]) == {"Amber Caverns", "Moss Garden"}
    g = r["by"]["Amber Caverns"]
    assert [len(v["copies"]) for v in g["versions"]] == [2, 1]
    assert r["counts"] == {"picked": 2, "copies": 2, "versions": 2, "maybe": 0, "unreadable": 0}


def test_disks_belong_together_and_gaps_are_reported(tmp_path):
    put(tmp_path, **{"a/Brass Lantern (Disk 1).d64": d64("b1"), "a/Brass Lantern (Disk 2).d64": make_d64("B2", []),
                     "b/Brass Lantern (Disk 1).d64": d64("b1-other"), "Harbour (Side A).d64": d64("h"),
                     "Tower Disk 1 of 3.d64": d64("t1"), "Tower Disk 3 of 3.d64": d64("t3")})
    r = scan(tmp_path)
    g = r["by"]["Brass Lantern"]
    assert g["state"] == "ready" and names(g["versions"][0]) == ["Brass Lantern (Disk 1).d64", "Brass Lantern (Disk 2).d64"]
    assert g["why"] == "All of its disks are here"
    assert r["by"]["Harbour"]["state"] == "maybe"
    assert r["by"]["Tower"]["why"] == "Disk or side 2 is missing"


def test_pick_order(tmp_path):
    put(tmp_path, **{"Astro (NTSC).d64": d64("n"), "Astro (PAL).d64": d64("p"), "Signal [b].d64": d64("s1"),
                     "Signal.d64": d64("s2"), "Comet (Preview).prg": prg("c1"),
                     "Comet.d64": d64("c2"), "Empty.d64": make_d64("E", []), "Empty.prg": prg("e")})
    for region in ("PAL", "NTSC"):
        g = scan(tmp_path, region)["by"]["Astro"]
        assert names(g["versions"][0]) == [f"Astro ({region}).d64"] and region in g["why"]
    r = scan(tmp_path)
    assert names(r["by"]["Signal"]["versions"][0]) == ["Signal.d64"]
    assert names(r["by"]["Comet"]["versions"][0]) == ["Comet.d64"]
    assert names(r["by"]["Empty"]["versions"][0]) == ["Empty.prg"]
    g = scan(tmp_path, "PAL", [tmp_path / "Astro (NTSC).d64"])["by"]["Astro"]
    assert names(g["versions"][0]) == ["Astro (NTSC).d64"] and "played" in g["why"]


def test_unsure_matches_become_questions_not_merges(tmp_path):
    put(tmp_path, **{"Silver Falcon.prg": prg("1"), "Silver Falcom.prg": prg("2"), "Pinball (1983)(Acme).prg": prg("3"),
                     "Pinball (1989)(Zenith).prg": prg("4"), "Red Fort.prg": prg("5"), "Blue Harbour.prg": prg("5"),
                     "Quest A.d64": d64("6"), "Quest B.d64": make_d64("Q", [])})
    r = scan(tmp_path)
    assert Counter(q["kind"] for q in r["questions"]) == {"alike": 1, "same-title": 1, "names": 1, "disks": 1}
    assert len(r["games"]) == 8


def test_other_words_are_not_questions(tmp_path):
    put(tmp_path, **{f"{t}.prg": prg(t) for t in (
        "Dusty Anchor", "Rusty Anchor", "Castle Hall", "Castle Hill", "Comet Yard 2", "Comet Yard 3")})
    assert scan(tmp_path)["questions"] == []


def test_blank_disks_do_not_join_games(tmp_path):
    put(tmp_path, **{"Brass Lantern.d64": make_d64("X", []), "Moss Garden.d64": make_d64("X", [])})
    r = scan(tmp_path)
    assert len(r["games"]) == 2 and not [q for q in r["questions"] if q["kind"] == "names"]


def test_damaged_and_odd_files(tmp_path):
    put(tmp_path, **{"a.crt": b"nope" * 30, "Zero Hour.prg": b"", "Short.d64": b"\0" * 1000,
                     "backup.p01": b"split archive part", "tape.t64": make_t64(), "tune.sid": b"PSID", "x.rar": b"Rar!",
                     "cart.crt": crt("CART", "c"), "bad.zip": b"PK"})
    r = scan(tmp_path)
    assert r["counts"]["unreadable"] == 2 and r["by"]["Short"]["why"] == "The disk image is cut short"
    assert r["notes"] == {"music": 1, "notOpened": 1, "badZip": 1}


def test_inside_zip_files(tmp_path):
    with zipfile.ZipFile(tmp_path / "Brass Lantern.zip", "w") as z:
        z.writestr("disk1.d64", d64("z1"))
        z.writestr("disk2.d64", d64("z2"))
        z.writestr("../../evil.prg", prg("evil"))
        z.writestr("readme.txt", "hello")
    before = sorted(p.name for p in tmp_path.parent.iterdir())
    r = scan(tmp_path)
    assert len(r["by"]["Brass Lantern"]["versions"][0]["files"]) == 2 and "Evil" in r["by"]
    assert sorted(p.name for p in tmp_path.parent.iterdir()) == before


def test_overlapping_folders_count_once(tmp_path):
    put(tmp_path, **{"sub/Moss Garden.prg": prg("m")})
    assert len(tidy.list_files([str(tmp_path), str(tmp_path / "sub")], Counter(), lambda: False)) == 1


# ---------------------------------------------------------------- a messy collection with a known answer
WORDS_A = (  # noqa: SIM905
           "Amber Brass Comet Dusty Ember Frozen Gilded Harbour Iron Jade Kinetic Lunar Mossy Neon Ochre Pixel Quiet Rusty "
           "Silver Tidal Umber Velvet Winter Xenon Yellow Zephyr Copper Crimson Hollow Marble").split()
WORDS_B = (  # noqa: SIM905
           "Anchor Beacon Caverns Dungeon Engine Fortress Garden Highway Island Journey Kingdom Lantern Maze Nebula Orchard "
           "Pirates Quarry Racer Station Temple Uplands Valley Warden Yard Zone Archive Bridge Circuit Drifter Express").split()


def _messy(root, rnd):
    """Returns path -> the true game, for about 5,000 files."""
    truth, titles = {}, [f"{a} {b}" for a in WORDS_A for b in WORDS_B][:900]
    titles += [f"{t} {n}" for t in titles[::6] for n in ("II", "III")] + [f"The {t} Saga" for t in titles[::9]]
    folders = [root / f"{n:02d} {x}" for n, x in enumerate(["old pc", "downloads", "D64s (new)", "backup of backup", "misc"] * 6)]
    for f in folders:
        f.mkdir()

    def add(folder, name, data, title):
        p = folder / name
        if not p.exists():
            p.write_bytes(data)
            truth[str(p)] = title
    for t in titles:
        two = rnd.random() < .2
        for release in range(rnd.choice([1, 1, 2, 3])):
            base = d64(f"{t}{release}") if release % 2 == 0 else prg(f"{t}{release}")
            ext = ".d64" if release % 2 == 0 else ".prg"
            mark = ["", " (PAL)", " (1987)(Acme)", " [cr ABC]"][rnd.randrange(4)]
            for _ in range(rnd.choice([1, 2, 3, 3])):
                folder = rnd.choice(folders)
                style = rnd.choice([str, str.lower, str.upper, lambda s: s.replace(" ", "_"), lambda s: s + " (1)"])
                if two and ext == ".d64":
                    st = rnd.choice(["{} (Disk {})", "{} - Side {}", "{}_disk{}"])
                    for n in (1, 2):
                        add(folder, st.format(t, n if "isk" in st else "AB"[n - 1]) + mark.replace("(PAL)", "[PAL]") + ext,
                            base if n == 1 else d64(f"{t}{release}-2"), t)
                else:
                    add(folder, style(t) + mark + ext, base, t)
    return truth


def test_five_thousand_messy_files(tmp_path, capsys):
    truth = _messy(tmp_path, random.Random(64))
    state = {p: (os.stat(p).st_mtime_ns, os.stat(p).st_size) for p in truth}
    t0 = time.perf_counter()
    r = scan(tmp_path)
    took = time.perf_counter() - t0
    assert r["files"] == len(truth) > 4500
    wrong, places = [], Counter()
    for g in r["games"]:
        members = {truth[p] for v in g["versions"] for ps in [v["files"], *v["copies"]] for p in ps}
        places.update(members)
        if len(members) > 1:
            wrong.append(members)
    with capsys.disabled():
        print(f"\n  {len(truth)} files, {len(set(truth.values()))} true games, {len(r['games'])} found, "
              f"{len(r['questions'])} questions, {took:.1f} s, {r['counts']}")
    assert wrong == [], "different games were joined"
    assert [t for t, n in places.items() if n > 1] == [], "one game was split"
    assert {p: (os.stat(p).st_mtime_ns, os.stat(p).st_size) for p in truth} == state
    assert sum(len(f) for _, _, f in os.walk(tmp_path)) == len(truth), "nothing was added"
    assert took < 60


# ---------------------------------------------------------------- through the app
def _wait(client):
    for _ in range(200):
        s = client.get("/api/tidy").json()
        if not s["scan"]["running"]:
            return s
        time.sleep(.05)
    raise AssertionError("scan did not finish")


@pytest.fixture
def local(app_client, monkeypatch):
    monkeypatch.setattr("app.api.tidy_api.is_admin", lambda scope, c: True)
    with app_client() as client:
        yield client


def test_scan_through_the_api(local, tmp_path):
    src = tmp_path / "games"
    put(src, **{"Moss Garden.prg": prg("m"), "moss garden (1).prg": prg("m"), "=cmd().prg": prg("x")})
    fp = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in src.iterdir()}
    assert local.post("/api/tidy/scan", json={"folders": [str(src)], "region": "PAL"}).status_code == 200
    s = _wait(local)
    assert s["report"]["games"] == 2 and s["report"]["counts"]["copies"] == 1 and s["scan"]["error"] is None
    rows = local.get("/api/tidy/games", params={"show": "versions"}).json()
    assert rows["total"] == 1 and rows["items"][0]["title"] == "Moss Garden"
    assert local.get("/api/tidy/games", params={"q": "moss"}).json()["total"] == 1
    text = local.get("/api/tidy/report.csv").text
    assert "Moss Garden" in text and "\n=" not in text
    assert local.get("/api/library").json()["total"] == 0, "the library is not touched"
    assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in src.iterdir()} == fp


def test_bad_folders_and_strangers(app_client, local, tmp_path):
    assert local.post("/api/tidy/scan", json={"folders": [str(tmp_path / "nope")]}).status_code == 400
    assert local.post("/api/tidy/scan", json={"folders": ["relative"]}).status_code == 400
    assert local.get("/api/tidy/report.csv").status_code == 404


def test_another_device_cannot_scan(app_client, tmp_path):
    with app_client() as client:
        for call in (client.get("/api/tidy"), client.get("/api/tidy/games"), client.get("/api/tidy/report.csv"),
                     client.post("/api/tidy/scan", json={"folders": [str(tmp_path)]}), client.post("/api/tidy/cancel")):
            assert call.status_code == 403


def test_cancel_keeps_the_last_report(local, tmp_path, monkeypatch):
    src = tmp_path / "games"
    put(src, **{f"Game Number {n}.prg": prg(str(n)) for n in range(30)})
    local.post("/api/tidy/scan", json={"folders": [str(src)]})
    first = _wait(local)["report"]
    real = tidy.inspect
    monkeypatch.setattr(tidy, "inspect", lambda *a: (time.sleep(.05), real(*a))[1])
    local.post("/api/tidy/scan", json={"folders": [str(src)]})
    assert local.post("/api/tidy/scan", json={"folders": [str(src)]}).status_code == 409
    local.post("/api/tidy/cancel")
    assert _wait(local)["report"] == first
