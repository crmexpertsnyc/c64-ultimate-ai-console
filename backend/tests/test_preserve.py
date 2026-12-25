"""Old disks (feature matrix I). All images are made here; the reading tool is simulated by changing bytes."""

import pytest
from helpers import make_d64

from app.library import basic
from app.library.media import DiskImage
from app.library.scanner import scan_root
from app.models.db import Game
from app.services import preserve

LIST = '10 REM OUR OWN PROGRAM\n20 PRINT "{clr}HELLO";A$\n30 GOTO 20\n'


def disk():
    return make_d64("MY DISK", [("HELLO", basic.build(LIST)), ("CODE", b"\x00\xc0\xa9\x00\x60")])


def with_errors(data, bad):
    codes = bytearray(b"\x01" * 683)
    places = DiskImage(data, "d64").sectors()
    for at, code in bad.items():
        codes[places.index(at)] = code
    return data + bytes(codes)


def add(c, tmp_path, name, data):
    folder = tmp_path / "lib"
    folder.mkdir(exist_ok=True)
    (folder / name).write_bytes(data)
    with c.app.state.container.sf() as s:
        scan_root(s, str(folder))
        s.commit()
        return next(m.id for g in s.query(Game) for m in g.media if m.path.endswith(name))


def upload(c, reads, **params):
    q = [("name", n) for n, _ in reads] + [("size", len(d)) for _, d in reads] + list(params.items())
    return c.post("/api/archive/import", params=q, content=b"".join(d for _, d in reads))


def test_guide_names_two_drives_with_one_number(app_client):
    with app_client() as c:
        got = c.get("/api/preserve/guide", params={"tool": "c64", "source": 8, "target": 8}).json()
        assert "Two drives have number 8" in got["problems"][0] and "number 9" in got["problems"][0]
        ok = c.get("/api/preserve/guide", params={"tool": "c64", "source": 8, "target": 9, "others": [10]}).json()
        assert ok["problems"] == [] and any("from 8 to 9" in s for s in ok["steps"]) and "write protect" in ok["steps"][0]
        assert c.get("/api/preserve/guide", params={"tool": "c64", "source": 8, "target": 9, "others": [9]}).json()["problems"]
        assert c.get("/api/preserve/guide", params={"tool": "cable", "source": 3}).json()["problems"]
        assert c.get("/api/preserve/guide", params={"tool": "rm"}).status_code == 400


def test_bad_sectors_and_files_on_them_are_shown(app_client, tmp_path):
    clean = disk()
    first = DiskImage(clean, "d64").directory()[0]
    with app_client() as c:
        mid = add(c, tmp_path, "hurt.d64", with_errors(clean, {(first.track, first.sector): 5, (35, 16): 2}))
        got = c.get(f"/api/media/{mid}/look").json()
        assert {(b["track"], b["sector"], b["code"]) for b in got["damage"]["bad"]} == {
            (first.track, first.sector, 5),
            (35, 16, 2),
        }
        assert got["files"][0]["damaged"] and not got["files"][1]["damaged"] and got["damage"]["hasMap"]
        assert "checksum" in next(b["why"] for b in got["damage"]["bad"] if b["code"] == 5)
        plain = c.get(f"/api/media/{add(c, tmp_path, 'fine.d64', clean)}/look").json()
        assert plain["damage"]["bad"] == [] and not plain["damage"]["hasMap"]
        assert c.get(f"/api/media/{add(c, tmp_path, 'short.d64', clean[:-512])}/look").json()["damage"]["missing"] == 2
        assert c.get("/api/media/999/look").status_code == 404


def test_listing_from_a_disk_equals_the_source(app_client, tmp_path):
    with app_client() as c:
        mid = add(c, tmp_path, "one.d64", disk())
        files = c.get(f"/api/media/{mid}/look").json()["files"]
        assert [f["basic"] for f in files] == [True, False]
        got = c.get(f"/api/media/{mid}/listing", params={"index": 0}).json()
        assert got["source"] == LIST and got["exact"] and got["name"] == "HELLO"
        assert "not a BASIC program" in c.get(f"/api/media/{mid}/listing", params={"index": 1}).text
        assert c.get(f"/api/media/{mid}/listing", params={"index": 9}).status_code == 404


def test_two_partial_reads_make_a_whole_one(app_client):
    clean = disk()
    broken = bytearray(clean)
    broken[0:256] = b"\xee" * 256  # 1/0, unreadable the first time
    one, two = with_errors(bytes(broken), {(1, 0): 5}), with_errors(clean, {(35, 1): 4})
    with app_client() as c:
        part = upload(c, [("side1.d64", one)], title="Box 3").json()
        assert part["status"] == "partial" and part["bad"][0]["track"] == 1 and part["gameId"]
        whole = upload(c, [("side1.d64", one), ("again.d64", two)], title="Box 3", tool="Cable").json()
        assert whole["status"] == "complete" and whole["bad"] == [] and [r["bad"] for r in whole["reads"]] == [1, 1]
        box = c.app.state.container.preserve
        kept = sorted((box.root / whole["sha256"][:24]).iterdir())
        assert [k.read_bytes() for k in kept if k.name.startswith("read")] == [one, two]  # the originals, unchanged
        assert next(k for k in kept if k.name == "Box 3.d64").read_bytes() == clean
        short = upload(c, [("cut.d64", clean[: -256 * 20])]).json()
        assert short["status"] == "partial" and len(short["bad"]) == 20
        other = bytearray(clean)
        other[5] ^= 1
        fight = upload(c, [("a.d64", clean), ("b.d64", bytes(other))]).json()
        assert fight["status"] == "partial" and "different data" in fight["bad"][0]["why"]


def test_protected_and_flux_copies_are_told_apart(app_client):
    with app_client() as c:
        g64 = b"GCR-1541" + bytes(500)
        got = upload(c, [("orig.g64", g64)], title="Orig").json()
        assert got["status"] == "raw" and got["kind"]["kind"] == "raw" and got["gameId"]
        nib = upload(c, [("orig.nib", b"MNIB" + bytes(400))]).json()
        assert nib["gameId"] is None and "G64" in nib["kind"]["use"]
        assert upload(c, [("d.scp", b"SCP" + bytes(50))]).json()["kind"]["kind"] == "flux"
        for bad in (
            [("x.g64", b"no")],
            [("a.d64", disk()), ("b.g64", g64)],
            [("a.exe", b"MZ")],
            [("a.d64", b"x" * 999)],
            [("a.d64", b"")],
        ):
            assert upload(c, bad).status_code == 400, bad[0][0]
        lost = c.post("/api/archive/import", params={"name": "a.d64", "size": 500}, content=b"abc")
        assert lost.status_code == 400
        assert upload(c, [("..\\..\\evil.d64", disk())]).status_code == 200
        assert all("evil" not in p.name for p in c.app.state.container.preserve.root.parent.iterdir())


def test_notes_and_photo_stay_after_a_scan(app_client, tmp_path):
    with app_client() as c:
        mid = add(c, tmp_path, "one.d64", disk())
        note = c.put(
            "/api/archive/note", json={"mediaId": mid, "label": "Games 4", "dated": "summer 1987", "note": "From my brother"}
        ).json()
        assert c.post(f"/api/archive/{note['id']}/photo", content=b"<svg>").status_code == 400
        assert c.post(f"/api/archive/{note['id']}/photo", content=b"\xff\xd8\xff" + bytes(20)).status_code == 200
        (tmp_path / "lib" / "one.d64").rename(tmp_path / "lib" / "other name.d64")
        again = next(x for x in [add(c, tmp_path, "other name.d64", disk())])
        seen = c.get(f"/api/media/{again}/look").json()["note"]
        assert seen["label"] == "Games 4" and seen["dated"] == "summer 1987" and seen["photo"]
        assert c.get(f"/api/archive/{note['id']}/photo").content[:3] == b"\xff\xd8\xff"
        assert c.put("/api/archive/note", json={"mediaId": mid}, headers={"X-C64-Source": "mcp"}).status_code == 403


def test_archive_list_finds_a_changed_file(app_client, tmp_path):
    with app_client() as c:
        item = upload(c, [("a.d64", disk())], title="Mine").json()
        mid = add(c, tmp_path, "lib.d64", disk()[:-256] + b"\x07" * 256)
        c.put("/api/archive/note", json={"mediaId": mid, "label": "Library disk"})
        doc = c.get("/api/archive/manifest").json()
        assert len(doc["files"]) == 2 and str(tmp_path) not in str(doc) and doc["files"][0]["sha256"] == item["sha256"]
        assert c.post("/api/archive/verify", json=doc).json()["ok"]
        (tmp_path / "lib" / "lib.d64").write_bytes(disk())  # same size, other content
        got = c.post("/api/archive/verify", json=doc).json()
        assert got["changed"] == ["lib.d64"] and got["same"] == ["Mine.d64"] and not got["ok"]
        (tmp_path / "lib" / "lib.d64").unlink()
        assert c.post("/api/archive/verify", json=doc).json()["missing"] == ["lib.d64"]
        assert c.post("/api/archive/verify", json={"files": []}).status_code == 400
        assert not c.post("/api/archive/verify", json={**doc, "files": [{"name": "x", "sha256": "zz"}, 5]}).json()["ok"]


def test_kept_doubles_stay_away(app_client):
    with app_client() as c:
        with c.app.state.container.sf() as s:
            s.add_all([Game(group_key=f"t:{i}", title="Twin", normalized_title="twin", format="d64") for i in range(2)])
            s.commit()
        pair = c.get("/api/duplicates").json()["titles"][0]
        c.post("/api/hidden", json={"kind": "copies", "key": "t:" + "-".join(str(g["id"]) for g in pair), "label": "Twin"})
        got = c.get("/api/duplicates").json()
        assert got["titles"] == [] and got["kept"] == 1
        c.delete("/api/hidden", params={"kind": "copies"})
        assert len(c.get("/api/duplicates").json()["titles"]) == 1


@pytest.mark.parametrize("fmt,size", [("d64", 174848), ("d64", 196608), ("d71", 349696), ("d81", 819200)])
def test_every_size_has_its_sectors(fmt, size):
    img = DiskImage(bytes(size), fmt)
    places = img.sectors()
    assert len(places) * 256 == size and [img._off(t, s) for t, s in places] == list(range(0, size, 256))
    assert img.damage()["missing"] == 0 and DiskImage(bytes(size) + b"\x01" * len(places), fmt).damage()["hasMap"]
    assert preserve.combine([("a", bytes(size))], fmt)["status"] == "complete"
