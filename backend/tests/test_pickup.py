"""Get it on itch.io: a finished download is found, checked, unpacked and added; everything else in Downloads is left alone."""

import io
import time
import zipfile

import pytest
from test_auto_copy import AT, pick
from test_collect import d64, on
from test_storage import PRG

URL = "https://example-dev.itch.io/moss-garden"


def _zip(**files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name.replace("__", "."), data)
    return buf.getvalue()


@pytest.fixture
def app(app_client, tmp_path, monkeypatch):
    folder = tmp_path / "Downloads"
    folder.mkdir()
    monkeypatch.setattr("app.services.pickup.downloads_folder", lambda: folder)
    monkeypatch.setattr("app.api.pickup_api.is_local", lambda scope: True)
    monkeypatch.setattr("app.api.collect_api.is_admin", lambda scope, c: True)
    monkeypatch.setattr("app.services.pickup.PickupService.POLL", 0.02)
    with app_client(HARDWARE_WRITES=True) as c:
        c.box, c.folder = c.app.state.container, folder
        c.sim = c.box.device.simulator
        c.page = '<a class="button buy_btn">Download Now</a>'

        async def fetch(url):
            return c.page
        monkeypatch.setattr(c.box.news, "_fetch", fetch)
        c.box.imports.cover_hook = None
        c.box.collect.copy.POLL = .01
        yield c


def _get(app, title="Moss Garden", url=URL):
    r = app.post("/api/pickup", json={"title": title, "url": url})
    assert r.status_code == 200, r.text


def _until(app, ok, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        waits = app.get("/api/pickup").json()["waits"]
        if ok(waits):
            return waits
        time.sleep(0.02)
    raise AssertionError(app.get("/api/pickup").json())


def _library(app):
    return [g["title"] for g in app.get("/api/library").json()["items"]]


def test_a_zip_is_added_and_unpacked_and_older_files_are_left_alone(app):
    old = app.folder / "Rust Harbor.prg"
    old.write_bytes(PRG)
    (app.folder / "moss_garden").mkdir()                                    # a folder with that name is there already
    (app.folder / "moss_garden" / "mine.txt").write_text("keep")
    _get(app)
    data = _zip(moss__prg=PRG + b"m", manual__txt=b"hello", run__exe=b"MZ")
    (app.folder / "moss_garden.zip.crdownload").write_bytes(data[:50])      # still arriving
    time.sleep(0.15)
    assert app.get("/api/pickup").json()["waits"][0]["state"] == "waiting"
    (app.folder / "moss_garden.zip.crdownload").rename(app.folder / "moss_garden.zip")
    (app.folder / "moss_garden.zip").write_bytes(data)
    w = _until(app, lambda x: x[0]["state"] == "added" and x[0]["folder"])[0]
    game = app.get(f"/api/games/{w['gameId']}").json()
    assert game["title"] == "Moss Garden" and _library(app) == ["Moss Garden"]
    out = app.folder / "moss_garden (2)"
    assert w["folder"] == str(out)
    assert sorted(p.name for p in out.iterdir()) == ["manual.txt", "moss.prg"], "no programs for Windows"
    assert [p.name for p in (app.folder / "moss_garden").iterdir()] == ["mine.txt"] and old.read_bytes() == PRG
    assert (app.folder / "moss_garden.zip").read_bytes() == data, "the download itself stays"


def test_wrong_files_are_explained_and_the_right_one_is_still_picked_up(app):
    _get(app)
    (app.folder / "moss-windows.zip").write_bytes(_zip(run__exe=b"MZ"))
    assert "no C64 file" in _until(app, lambda x: x[0]["note"])[0]["note"]
    (app.folder / "moss.7z").write_bytes(b"7z")
    assert ".7z" in _until(app, lambda x: ".7z" in (x[0]["note"] or ""))[0]["note"]
    (app.folder / "moss.d64").write_bytes(d64("moss"))
    assert _until(app, lambda x: x[0]["state"] == "added")[0]["note"] is None
    _get(app)                                                               # got a second time: said, not added again
    (app.folder / "moss (1).d64").write_bytes(d64("moss"))
    assert "already" in _until(app, lambda x: x[0]["state"] == "added")[0]["note"] and _library(app) == ["Moss Garden"]


def test_each_download_goes_to_the_right_game(app, monkeypatch):
    sites = {"a.prg": "two-dev.itch.io", "b.prg": "example.com"}
    monkeypatch.setattr("app.services.pickup.came_from", lambda p: sites.get(p.name))
    _get(app)
    _get(app, "Iron Vale", "https://two-dev.itch.io/iron-vale")
    (app.folder / "b.prg").write_bytes(PRG + b"b")                          # from another site
    (app.folder / "a.prg").write_bytes(PRG + b"a")                          # the browser says which developer
    _until(app, lambda x: x[1]["state"] == "added")
    _get(app, "Amber Road", "https://three-dev.itch.io/amber-road")
    (app.folder / "amber_road_v1.prg").write_bytes(PRG + b"r")              # the name says which
    _until(app, lambda x: x[2]["state"] == "added")
    _get(app, "Zinc Alley", "https://four-dev.itch.io/zinc")
    (app.folder / "game.prg").write_bytes(PRG + b"g")                       # nothing says which
    waits = _until(app, lambda x: x[3]["note"])
    assert waits[0]["state"] == waits[3]["state"] == "waiting" and sorted(_library(app)) == ["Amber Road", "Iron Vale"]


def test_it_goes_on_to_the_c64_when_copying_is_on(app):
    on(app)
    pick(app)
    _get(app)
    (app.folder / "moss.prg").write_bytes(PRG + b"m")
    _until(app, lambda x: x[0]["c64"] and x[0]["c64"]["state"] == "copied")
    assert any(p.startswith(AT) for p in app.sim.files)


def test_limits(app, monkeypatch):
    assert app.post("/api/pickup", json={"title": "X", "url": "https://example.com/moss"}).status_code == 400
    assert app.post("/api/pickup", json={"title": "X", "url": "javascript:alert(1)//.itch.io/x"}).status_code == 400
    assert app.post("/api/pickup", json={"title": "X", "url": URL}, headers={"X-C64-Source": "mcp"}).status_code == 403
    monkeypatch.setattr("app.services.pickup.WAIT", 0.05)
    _get(app)
    w = _until(app, lambda x: x[0]["state"] == "stopped")[0]
    assert app.delete(f"/api/pickup/{w['id']}").json()["waits"] == []
    monkeypatch.setattr("app.api.pickup_api.is_local", lambda scope: False)
    assert app.get("/api/pickup").json() == {"available": False, "folder": None, "waits": [], "c64Why": None}
    assert app.post("/api/pickup", json={"title": "X", "url": URL}).status_code == 403


def test_a_game_without_a_download_is_said_at_once(app):
    app.page = '<div data-iframe="https://html-classic.itch.zone/html/1/index.html"></div>'
    _get(app)
    assert "no download" in _until(app, lambda x: x[0]["state"] == "stopped")[0]["note"]
    app.page += '<strong class="name">moss.prg</strong><div class="upload_name">'         # both: play there, or download it
    _get(app)
    (app.folder / "moss.prg").write_bytes(PRG)
    _until(app, lambda x: x[0]["state"] == "added")


def test_the_same_download_again_is_not_unpacked_again(app):
    data = _zip(moss__prg=PRG + b"m")
    for name in ("moss.zip", "moss (1).zip"):
        _get(app)
        (app.folder / name).write_bytes(data)
        w = _until(app, lambda x: x[0]["state"] == "added")[0]
    assert "already" in w["note"] and sorted(p.name for p in app.folder.iterdir() if p.is_dir()) == ["moss"]
