"""Library identification (feature matrix A): fingerprints, moved files, versions kept apart, groups with undo, sentences."""

import hashlib
import io
import time
import zipfile

import pytest
from helpers import make_d64
from sqlalchemy import select

from app.library.query import parse_search
from app.library.scanner import parse_filename, scan_root
from app.models.db import Game, init_db


def prg(text: str) -> bytes:
    return b"\x01\x08" + text.encode()


def disk(text: str) -> bytes:
    return make_d64(text[:16], [("GAME", prg(text))])


@pytest.fixture
def lib(tmp_path):
    (tmp_path / "lib").mkdir()
    return tmp_path / "lib"


@pytest.fixture
def sf(tmp_path):
    return init_db(f"sqlite:///{(tmp_path / 'db.sqlite').as_posix()}")


def games(sf) -> dict[str, dict]:
    with sf() as s:
        return {
            g.media[0].path.replace("\\", "/").rsplit("/", 1)[-1]: {
                "id": g.id,
                "title": g.title,
                "disks": g.num_disks,
                "fav": g.favorite,
                "plays": g.play_count,
                "missing": any(m.missing for m in g.media),
            }
            for g in s.scalars(select(Game))
            if g.media
        }


def scan(sf, path):
    from app.services.releases import fingerprint_all

    with sf() as s:
        r = scan_root(s, str(path))
    fingerprint_all(sf)
    return r


# ---------------------------------------------------------------- scanning
def test_versions_in_one_folder_are_not_one_game(sf, lib):
    (lib / "Zed (1987)(PAL).d64").write_bytes(disk("ONE"))
    (lib / "Zed (1987)(NTSC).d64").write_bytes(disk("TWO"))
    for n in (1, 2):
        for region in ("PAL", "NTSC"):
            (lib / f"Quest (Disk {n} of 2)({region}).d64").write_bytes(disk(f"Q{n}{region}"))
    scan(sf, lib)
    with sf() as s:
        rows = [
            (g.title, g.num_disks, [m.disk_number for m in g.media], len({("PAL" in m.path) for m in g.media}))
            for g in s.scalars(select(Game).order_by(Game.title))
        ]
    assert rows == [("Quest", 2, [1, 2], 1)] * 2 + [("Zed", 1, [1], 1)] * 2
    before = games(sf)
    scan(sf, lib)
    assert games(sf) == before


def test_renamed_and_moved_files_keep_their_game(sf, lib):
    (lib / "Move Me.prg").write_bytes(prg("MOVE"))
    (lib / "Twin.prg").write_bytes(prg("TWIN"))
    scan(sf, lib)
    with sf() as s:
        g = s.scalar(select(Game).where(Game.title == "Move Me"))
        g.favorite, g.play_count, g.notes, gid = True, 5, "mine", g.id
        s.commit()
    (lib / "sub").mkdir()
    (lib / "Move Me.prg").rename(lib / "sub" / "Other Name.prg")
    r = scan(sf, lib)
    now = games(sf)
    assert r.moved == 1 and r.games_created == 0 and r.missing == 0
    assert now["Other Name.prg"] == {"id": gid, "title": "Move Me", "disks": 1, "fav": True, "plays": 5, "missing": False}
    # a second copy of a file that is still there is a game of its own, not a move
    (lib / "Twin copy.prg").write_bytes(prg("TWIN"))
    assert scan(sf, lib).moved == 0 and len(games(sf)) == 3


def test_a_whole_file_is_hashed_once(sf, lib):
    from app.models.db import Media
    from app.services.releases import fingerprint_all

    (lib / "One.prg").write_bytes(prg("ONE"))
    scan(sf, lib)
    with sf() as s:
        assert s.scalar(select(Media)).info["sha256"] == hashlib.sha256(prg("ONE")).hexdigest()
    assert fingerprint_all(sf) == 0  # unchanged: not read again
    (lib / "One.prg").write_bytes(prg("ONE, CHANGED"))
    scan(sf, lib)
    with sf() as s:
        assert s.scalar(select(Media)).info["sha256"] == hashlib.sha256(prg("ONE, CHANGED")).hexdigest()


def test_same_name_other_contents_is_no_move(sf, lib):
    (lib / "Same.prg").write_bytes(prg("AAAA"))
    scan(sf, lib)
    (lib / "Same.prg").unlink()
    (lib / "sub").mkdir()
    (lib / "sub" / "Same.prg").write_bytes(prg("BBBB"))
    r = scan(sf, lib)
    assert r.moved == 0 and r.games_created == 1 and r.missing == 1


def test_tapes_archives_and_unsupported_files_are_reported(sf, lib):
    (lib / "Tape.tap").write_bytes(b"C64-TAPE-RAW" + bytes(20))
    (lib / "Pack.zip").write_bytes(b"PK")
    (lib / "Flux.nib").write_bytes(b"x")
    r = scan(sf, lib)
    assert games(sf)["Tape.tap"]["title"] == "Tape"
    assert [a.endswith("Pack.zip") for a in r.archives] == [True]
    assert r.unsupported == {".nib": 1}


def test_archive_members_with_the_same_name_are_both_kept(tmp_path):
    from app.services.catalog import extract_playable

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("side1/game.d64", disk("ONE"))
        z.writestr("side2/game.d64", disk("TWO"))
        z.writestr("../../evil.prg", prg("EVIL"))
        z.writestr("inner.zip", b"PK")
    out = tmp_path / "out"
    out.mkdir()
    names = extract_playable(buf.getvalue(), out)
    assert len(names) == 3 and len({hashlib.sha256((out / n).read_bytes()).hexdigest() for n in names}) == 3
    assert {p.parent for p in tmp_path.rglob("*") if p.is_file()} == {out}


# ---------------------------------------------------------------- groups
def _library(c, tmp_path, files: dict[str, bytes]) -> dict[str, int]:
    root = tmp_path / "games"
    root.mkdir(exist_ok=True)
    for name, data in files.items():
        (root / name).write_bytes(data)
    k = c.app.state.container
    with k.sf() as s:
        scan_root(s, str(root))
    k.releases.refresh()
    with k.sf() as s:
        return {m.path.replace("\\", "/").rsplit("/", 1)[-1]: g.id for g in s.scalars(select(Game)) for m in g.media}


FILES = {
    "Orbit (1988)(Acme)(PAL).d64": disk("P"),
    "Orbit (1988)(Acme)(NTSC).d64": disk("N"),
    "Orbit (1988)(Acme)(German).d64": disk("G"),
    "Orbit +3 (1988)(Acme).d64": disk("T"),
    "Orbit (1988)(Acme)[a].d64": disk("A"),
    "Orbit (1988)(Acme)(PAL)[copy].d64": disk("P"),
    "Orbit (1994)(Other).d64": disk("X"),
    "Different.d64": disk("D"),
}


def test_versions_are_named_and_never_mixed(app_client, tmp_path):
    with app_client() as c:
        ids = _library(c, tmp_path, FILES)
        v = c.get(f"/api/games/{ids['Orbit (1988)(Acme)(PAL).d64']}/versions").json()
        kinds = {m["file"]: m["relation"] for m in v["members"]}
        assert kinds["Orbit (1988)(Acme)(German).d64"] == "translation" and kinds["Orbit +3 (1988)(Acme).d64"] == "trainer"
        assert kinds["Orbit (1988)(Acme)[a].d64"] == "dump"
        assert {kinds["Orbit (1988)(Acme)(PAL).d64"], kinds["Orbit (1988)(Acme)(PAL)[copy].d64"]} == {"release", "copy"}
        assert "Orbit (1994)(Other).d64" not in kinds and "Different.d64" not in kinds
        assert all(0 < m["confidence"] <= 100 and m["reason"] for m in v["members"])
        assert next(m for m in v["members"] if m["relation"] == "copy")["confidence"] == 100
        alone = c.get(f"/api/games/{ids['Different.d64']}/versions").json()
        assert len(alone["members"]) == 1


def test_merge_split_prefer_and_undo(app_client, tmp_path):
    with app_client() as c:
        ids = _library(c, tmp_path, FILES)
        a, other = ids["Orbit (1988)(Acme)(PAL).d64"], ids["Orbit (1994)(Other).d64"]

        def members(g):
            return {m["gameId"] for m in c.get(f"/api/games/{g}/versions").json()["members"]}

        before = members(a)
        assert c.post("/api/versions/merge", json={"gameIds": [a, other]}).status_code == 200
        assert members(a) == before | {other}
        c.app.state.container.releases.refresh()  # grouping again respects the person
        assert members(a) == before | {other}
        assert c.post("/api/versions/undo").json()["undone"] == "merge"
        assert members(a) == before and members(other) == {other}
        trainer = ids["Orbit +3 (1988)(Acme).d64"]
        c.post("/api/versions/split", json={"gameId": trainer})
        c.app.state.container.releases.refresh()
        assert members(trainer) == {trainer} and members(a) == before - {trainer}
        c.post("/api/versions/undo")
        assert members(a) == before
        assert c.post(f"/api/games/{trainer}/prefer").status_code == 200
        r = c.post("/api/command", json={"text": "play orbit", "use_ai": False}).json()
        assert r["data"]["job"]["gameId"] == trainer
        c.post("/api/versions/undo")
        assert c.get(f"/api/games/{a}/versions").json()["preferredBy"] == "auto"
        assert c.post("/api/versions/undo").status_code == 409


def test_split_files_that_an_older_version_joined(app_client, tmp_path):
    with app_client() as c:
        ids = _library(c, tmp_path, {"One.d64": disk("1"), "Two.d64": disk("2")})
        k = c.app.state.container
        with k.sf() as s:  # as 0.7.3 stored it
            one, two = s.get(Game, ids["One.d64"]), s.get(Game, ids["Two.d64"])
            moved = two.media[0]
            moved.game = one
            one.num_disks, one.favorite, mid = 2, True, moved.id
            s.flush()
            s.expire(two)
            s.delete(two)
            s.commit()
        assert c.get(f"/api/games/{ids['One.d64']}/versions").json()["mixed"]
        r = c.post("/api/versions/split-files", json={"gameId": ids["One.d64"], "mediaIds": [mid]}).json()
        g = c.get(f"/api/games/{ids['One.d64']}").json()
        assert g["numDisks"] == 1 and g["favorite"] and c.get(f"/api/games/{r['gameId']}").json()["numDisks"] == 1
        c.post("/api/versions/undo")
        assert c.get(f"/api/games/{ids['One.d64']}").json()["numDisks"] == 2
        assert c.get(f"/api/games/{r['gameId']}").status_code == 404


def test_a_field_the_person_emptied_stays_empty(app_client, tmp_path):
    with app_client() as c:
        gid = _library(c, tmp_path, {"One.prg": prg("1")})["One.prg"]
        c.patch(f"/api/games/{gid}", json={"publisher": None, "players": "1-2"})
        c.app.state.container.enrich._apply(gid, {"publisher": "Guess Ltd", "year": 1986, "players": "1"}, [])
        g = c.get(f"/api/games/{gid}").json()
        assert g["publisher"] is None and g["players"] == "1-2" and g["year"] == 1986


# ---------------------------------------------------------------- sentences
@pytest.mark.parametrize(
    "text,want",
    [
        ("two player games", {"multiplayer": True}),
        ("find games for 2 players from 1986", {"multiplayer": True, "year": 1986}),
        ("games without a joystick", {"no_joystick": True}),
        ("show me games I have never played", {"unplayed": True}),
        ("games from the 80s", {"year_from": 1980, "year_to": 1989}),
        ("games between 1984 and 1986", {"year_from": 1984, "year_to": 1986}),
        ("my favorite racing games", {"favorites": True, "genre": "Racing"}),
        ("games that work on this machine", {"compatible": True}),
        ("games like Orbit", {"similar_to": "Orbit"}),
        ("show duplicates", {"duplicates": True}),
    ],
)
def test_sentences_become_filters(text, want):
    assert parse_search(text, genres=["Racing", "Puzzle"]) == want


@pytest.mark.parametrize("text", ["find bruce lee", "find 1942", "two tigers", "play pitstop 2"])
def test_titles_stay_titles(text):
    assert parse_search(text, genres=["Racing"]) is None


def test_sentence_search_without_ai(app_client, tmp_path):
    with app_client() as c:
        ids = _library(c, tmp_path, {"Duo (1986).prg": prg("1"), "Solo (1986).prg": prg("2"), "Old (1983).prg": prg("3")})
        c.patch(f"/api/games/{ids['Duo (1986).prg']}", json={"players": "1-2", "genre": "Sports"})
        c.patch(f"/api/games/{ids['Old (1983).prg']}", json={"genre": "Sports"})
        r = c.post("/api/command", json={"text": "find two player games from 1986", "use_ai": False}).json()
        assert r["ok"] and [g["title"] for g in r["data"]] == ["Duo"] and "1986" in r["message"]
        r = c.get("/api/library/ask", params={"q": "games like Duo"}).json()
        assert [g["title"] for g in r["items"]] == ["Old", "Solo"] and r["items"][0]["why"]
        assert c.get("/api/library", params={"unplayed": True}).json()["total"] == 3


def test_zip_files_of_a_scan_are_added_only_when_asked(app_client, tmp_path):
    root = tmp_path / "zips"
    root.mkdir()
    for name, data in (("Good.zip", {"Good.d64": disk("Z")}), ("Bad.zip", {"readme.txt": b"no game"})):
        with zipfile.ZipFile(root / name, "w") as z:
            for n, d in data.items():
                z.writestr(n, d)
    before = {p.name: p.read_bytes() for p in root.iterdir()}
    with app_client() as c:
        c.post("/api/library/scan", json={"paths": [str(root)]})
        for _ in range(100):
            if not c.get("/api/library/scan").json()["running"] and c.get("/api/library/archives").json()["waiting"]:
                break
            time.sleep(0.05)
        assert c.get("/api/library/archives").json()["waiting"] == 2
        assert c.get("/api/library").json()["total"] == 0
        assert c.post("/api/library/archives").status_code == 200
        for _ in range(100):
            if not (st := c.get("/api/library/archives").json())["running"]:
                break
            time.sleep(0.05)
        assert st["added"] == 1 and st["problems"][0]["file"] == "Bad.zip"
        assert c.post("/api/library/archives").status_code == 409
        assert [g["title"] for g in c.get("/api/library").json()["items"]] == ["Good"]
    assert before == {p.name: p.read_bytes() for p in root.iterdir()}


def test_the_nineties_have_a_year():
    assert parse_filename("Orbit (1994)(Other).d64").year == 1994
