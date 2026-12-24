"""Where a game is: labels, filters and counts. Simulator and a fake cartridge only."""

import time
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from test_storage import PRG, FakeTeensy, _game, _sim, _volume, _wait

from app.models.db import Game, Media
from app.models.platform import MediaLocation


def _copy(c, gid, vol, **more):
    r = c.post("/api/transfers", json={"volumeId": vol["id"], "folder": "C64Console", "gameIds": [gid], **more})
    assert _wait(c, r.json()["id"])["state"] == "completed"


def _titles(c, place):
    r = c.get("/api/library", params={"place": place}).json()
    assert r["total"] == len(r["items"])
    return [g["title"] for g in r["items"]]


def _gone(c, gid):
    with c.app.state.container.sf() as s:
        for m in s.scalars(select(Media).where(Media.game_id == gid)):
            m.missing = True
        s.commit()


def test_every_place_has_a_label_a_filter_and_a_count(app_client, tmp_path):
    fake = FakeTeensy()
    with app_client(HARDWARE_WRITES=True, TEENSYROM_URL="http://localhost:10213") as c:
        p = c.app.state.container.platform
        p.teensy_transport = httpx.MockTransport(fake)
        c.post("/api/machines/refresh")
        ids = {t: _game(c, tmp_path, f"{t}.prg", PRG + t.encode(), t)
               for t in ("Alpha", "Bravo", "Charlie", "Delta", "Echo")}
        usb, cart = _volume(c), _volume(c, "teensyrom", "SD")
        _copy(c, ids["Bravo"], usb)
        _copy(c, ids["Charlie"], usb)
        _copy(c, ids["Charlie"], cart, allowInterrupt=True)
        _copy(c, ids["Delta"], usb)
        _gone(c, ids["Delta"])
        _gone(c, ids["Echo"])
        want = {"app": ["Alpha", "Bravo", "Charlie"], "c64": ["Bravo", "Charlie", "Delta"], "teensyrom": ["Charlie"],
                "only-app": ["Alpha"], "only-c64": ["Delta"], "only-teensyrom": [], "nowhere": ["Echo"]}
        assert {k: _titles(c, k) for k in want} == want
        got = c.get("/api/library/places").json()
        assert got["counts"] == {k: len(v) for k, v in want.items()}
        assert {(v["place"], v["connected"]) for v in got["volumes"]} == {("c64", True), ("teensyrom", True)}
        labels = {g["title"]: [x["place"] for x in g["places"]] for g in c.get("/api/library").json()["items"]}
        assert labels == {"Alpha": ["app"], "Bravo": ["app", "c64"], "Charlie": ["app", "c64", "teensyrom"],
                          "Delta": ["c64"], "Echo": []}
        assert c.get(f"/api/games/{ids['Charlie']}").json()["places"][1] == {
            "place": "c64", "connected": True, "files": 1, "of": 1}
        assert _titles(c, "c64") and c.get("/api/library", params={"place": "c64", "q": "brav"}).json()["total"] == 1
        # the cartridge is away: its games stay
        p.teensy_transport = httpx.MockTransport(lambda r: httpx.Response(503))
        c.post("/api/machines/refresh")
        assert _titles(c, "teensyrom") == ["Charlie"]
        assert [x["connected"] for x in c.get(f"/api/games/{ids['Charlie']}").json()["places"]] == [True, True, False]


def test_a_c64_that_is_off_keeps_its_games(app_client, tmp_path):
    with app_client(HARDWARE_WRITES=True) as c:
        gid = _game(c, tmp_path)
        _copy(c, gid, _volume(c))
        c.app.state.container.device.connected = False      # nobody looked at the storage since
        assert c.get("/api/library", params={"place": "c64"}).json()["items"][0]["places"][1]["connected"] is False
        assert c.get(f"/api/games/{gid}/locations").json()["locations"][0]["available"] is False
        assert c.get("/api/library/places").json()["counts"]["c64"] == 1


def test_part_of_a_game_is_not_called_the_whole_game(app_client, tmp_path):
    with app_client(HARDWARE_WRITES=True) as c:
        gid = _game(c, tmp_path)
        _copy(c, gid, _volume(c))
        with c.app.state.container.sf() as s:
            s.add(Media(game_id=gid, path=str(tmp_path / "side2.prg"), format="prg", disk_number=2))
            s.commit()
        here, c64 = c.get(f"/api/games/{gid}").json()["places"]
        assert (here["files"], here["of"], c64["files"], c64["of"]) == (2, 2, 1, 2)
        with c.app.state.container.sf() as s:               # added from the stick: which file it is, is unknown
            s.scalar(select(MediaLocation)).media_id = None
            s.commit()
        assert c.get(f"/api/games/{gid}").json()["places"][1]["files"] is None


def test_save_disks_and_empty_libraries(app_client, tmp_path):
    with app_client(HARDWARE_WRITES=True) as c:
        looked = []
        c.app.state.container.platform.refresh = lambda *a, **k: looked.append(1)
        got = c.get("/api/library/places").json()
        assert not looked and got["volumes"] == [] and set(got["counts"].values()) == {0}   # no copies: no device is asked
        del c.app.state.container.platform.refresh
        gid = _game(c, tmp_path)
        _copy(c, gid, _volume(c))
        with c.app.state.container.sf() as s:
            s.scalar(select(MediaLocation)).role = "save"
            s.commit()
        assert _titles(c, "c64") == [] and len(_titles(c, "only-app")) == 1


@pytest.mark.parametrize("bad", ["usb", "", "only-"])
def test_unknown_place_is_refused(app_client, bad):
    with app_client() as c:
        assert c.get("/api/library", params={"place": bad}).status_code == 422


def test_a_large_library_is_quick(app_client):
    with app_client() as c:
        with c.app.state.container.sf() as s:
            for i in range(5000):
                s.add(Game(group_key=f"k{i}", title=f"G{i}", normalized_title=f"g{i}", format="prg",
                           media=[Media(path=f"/x/{i}.prg", format="prg")]))
            s.commit()
        t = time.monotonic()
        assert c.get("/api/library/places").json()["counts"]["only-app"] == 5000
        assert c.get("/api/library", params={"place": "only-app"}).json()["total"] == 5000
        assert time.monotonic() - t < 3


def test_a_lost_file_is_added_back_from_the_c64(app_client, tmp_path):
    folder = tmp_path / "games"
    folder.mkdir()
    (folder / "My Game.prg").write_bytes(PRG)

    def scan(c):
        c.post("/api/library/scan", json={"paths": [str(folder)]})
        end = time.monotonic() + 10
        while c.get("/api/library/scan").json()["running"] and time.monotonic() < end:
            time.sleep(0.02)

    with app_client(HARDWARE_WRITES=True) as c:
        scan(c)
        gid = c.get("/api/library").json()["items"][0]["id"]
        c.post(f"/api/games/{gid}/favorite")
        _copy(c, gid, _volume(c))
        loc = c.get(f"/api/games/{gid}/locations").json()["locations"][0]["id"]
        url = f"/api/locations/{loc}/restore"
        assert c.post(url).status_code == 400                       # nothing is missing
        (folder / "My Game.prg").unlink()
        scan(c)
        assert _titles(c, "only-c64") == ["My Game"]
        assert c.post(url, headers={"X-C64-Source": "mcp"}).status_code == 403
        files = _sim(c).files
        path = next(iter(files))
        files[path] = b"changed"
        assert c.post(url).status_code == 400 and _titles(c, "only-c64") == ["My Game"]
        files[path] = PRG
        assert c.post(url).json() == {"gameId": gid} and files == {path: PRG}
        g = c.get(f"/api/games/{gid}").json()
        assert g["favorite"] and [p["place"] for p in g["places"]] == ["app", "c64"] and len(g["media"]) == 1
        assert Path(g["media"][0]["path"]).read_bytes() == PRG
        (folder / "My Game.prg").write_bytes(PRG)                   # the drive with the original is back
        scan(c)
        assert c.get("/api/library").json()["total"] == 1 and len(c.get(f"/api/games/{gid}").json()["media"]) == 1
        assert _game(c, tmp_path) == gid                            # and importing it again finds the same game
