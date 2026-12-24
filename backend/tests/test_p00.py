import pytest
from helpers import make_p00
from test_api import _scan, _wait_job

from app.library.media import p00_extract_prg

PRG = b"\x01\x08" + b"\xea" * 30


def test_extract():
    assert p00_extract_prg(make_p00("BRUCE LEE", PRG)) == ("BRUCE LEE", PRG)
    for bad in (b"", b"Rar!" * 20, make_p00("EMPTY", b"")):
        with pytest.raises(ValueError):
            p00_extract_prg(bad)


def _library(tmp_path):
    lib = tmp_path / "C64"
    lib.mkdir()
    (lib / "BOULDERD.P00").write_bytes(make_p00("BOULDER DASH", PRG))
    (lib / "BOULDERD.P01").write_bytes(make_p00("BOULDER DASH II", PRG + b"\x02"))      # another program, not disk 2
    (lib / "Elite (1985)(Firebird).p00").write_bytes(make_p00("ELITE V1/PAL", PRG + b"\x03"))
    (lib / "holiday.p01").write_bytes(b"part one of a split archive" * 3)
    return lib


@pytest.mark.parametrize("profile", ["modern", "legacy"])
def test_scan_names_and_launch(app_client, tmp_path, profile):
    lib = _library(tmp_path)
    with app_client(SIMULATE_PROFILE=profile) as c:
        assert _scan(c, lib)["results"][0]["games_created"] == 3
        games = {g["title"]: g for g in c.get("/api/library").json()["items"]}
        assert set(games) == {"Boulder Dash", "Boulder Dash II", "Elite"}
        assert games["Elite"]["year"] == 1985 and games["Elite"]["publisher"] == "Firebird"
        assert _scan(c, lib)["results"][0]["games_created"] == 0

        sent = []
        client = c.app.state.container.device.client
        original = client.run_prg_upload

        async def spy(data, name="program.prg"):  # noqa: ANN001
            sent.append((data, name))
            return await original(data, name)
        client.run_prg_upload = spy
        r = c.post("/api/command", json={"text": "Play Boulder Dash II"}).json()
        job = _wait_job(c, r["data"]["job"]["id"])
        assert job["status"] == "done" and job["method"] == "p00_extract", job
        assert sent == [(PRG + b"\x02", "BOULDER DASH II.prg")]        # the program only, without the P00 header


def test_browser_emulator_gets_the_program(app_client, tmp_path):
    with app_client() as c:
        _scan(c, _library(tmp_path))
        gid = next(g["id"] for g in c.get("/api/library").json()["items"] if g["title"] == "Boulder Dash")
        f = c.get(f"/api/games/{gid}/emulator").json()["files"][0]
        assert f["name"] == "BOULDERD.prg" and c.get(f["url"]).content == PRG


def test_import_uses_the_real_name_and_refuses_other_files(app_client):
    with app_client() as c:
        call, imports = c.portal.call, c.app.state.container.imports
        gid = call(imports.import_bytes, "BOULDERD.P00", make_p00("BOULDER DASH", PRG))
        assert c.get(f"/api/games/{gid}").json()["title"].lower() == "boulder dash"
        with pytest.raises(Exception, match="not a P00"):
            call(imports.import_bytes, "x.p00", b"nonsense" * 10)
