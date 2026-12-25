"""New downloads copied to one approved folder on a simulated C64's stick: when it waits, and what it never touches."""

from __future__ import annotations

import time

import pytest
from test_collect import Shelf, d64, items, on, release, run, soon, wish

from app.models.collect import CollectItem
from app.models.db import Media
from app.models.platform import TransferJob
from app.services.auto_copy import SOURCE

AT = "/Usb0/C64Console/New"


@pytest.fixture
def shelf():
    return Shelf()


@pytest.fixture
def app(app_client, shelf, monkeypatch):
    monkeypatch.setattr("app.api.collect_api.is_admin", lambda scope, c: True)
    with app_client(HARDWARE_WRITES=True) as client:
        c = client.app.state.container
        c.collect.pause, c.collect.copy.POLL = 0, .01
        c.catalog.cover_hook = c.imports.cover_hook = None
        monkeypatch.setattr(c.catalog, "client", lambda: shelf)
        monkeypatch.setattr(c.catalog, "find_for_play", shelf.find)
        monkeypatch.setattr(c.imports, "download", shelf.csdb)
        client.box, client.sim = c, c.device.simulator
        yield client


def pick(app, folder="C64Console/New"):
    place = next(p for p in app.get("/api/collect/c64").json()["places"] if p["folder"] == "C64Console")
    r = app.put("/api/collect/c64", json={"enabled": True, "volumeId": place["volumeId"], "folder": folder})
    assert r.status_code == 200, r.text
    return place["volumeId"]


def go(app):
    """Check now, and wait for the copying after it."""
    run(app)
    return settle(app)


def settle(app):
    for _ in range(500):
        s = app.get("/api/collect").json()
        task = app.box.collect._task, app.box.collect.copy._task
        if not s["c64"]["copying"] and all(t is None or t.done() for t in task):
            return s
        time.sleep(.01)
    raise AssertionError("did not finish")


def one(app, shelf, name="Moss Garden", files=None):
    shelf.game(name, name, files or {"MOSS.D64": d64(name)})
    wish(app, name)


def on_stick(app):
    return {p: d for p, d in app.sim.files.items() if p.startswith("/Usb0/C64Console/")}


def again(app, item_title, **changes):
    with app.box.sf() as s:
        i = s.query(CollectItem).filter_by(title=item_title).one()
        i.meta = {**i.meta, "c64": {**i.meta["c64"], **changes}}
        s.commit()


def answer(app, title, do):
    return app.post(f"/api/collect/activity/{items(app)[title]['id']}/copy", json={"do": do})


def test_off_until_a_folder_is_chosen(app, shelf):
    before = dict(app.sim.files)
    one(app, shelf)
    on(app)
    s = go(app)
    assert items(app)["Moss Garden"]["state"] == "done" and items(app)["Moss Garden"]["c64"] is None
    assert not s["c64"]["enabled"] and app.sim.files == before
    assert app.put("/api/collect/c64", json={"enabled": True}).status_code == 400
    pick(app)                                                 # earlier downloads are not copied afterwards
    assert go(app)["c64"]["waiting"] == 0 and app.sim.files == before


def test_new_downloads_arrive_byte_for_byte(app, shelf):
    disks = {"MOSS_A.D64": d64("moss a"), "MOSS_B.D64": d64("moss b")}
    one(app, shelf, files=disks)
    on(app)
    pick(app)
    s = go(app)
    assert items(app)["Moss Garden"]["c64"] == {"state": "copied", "note": None} and s["c64"]["waiting"] == 0
    assert sorted(on_stick(app).values()) == sorted(disks.values())
    assert all(p.startswith(AT + "/") for p in on_stick(app))
    with app.box.sf() as s:
        assert [j.source for j in s.query(TransferJob)] == [SOURCE]
    before = dict(app.sim.files)
    go(app)
    assert app.sim.files == before


@pytest.mark.parametrize("folder", ["", "Games", "C64Console/../Games", "flash", "C64Console/system"])
def test_only_an_approved_folder(app, folder):
    vid = pick(app)
    assert app.put("/api/collect/c64", json={"enabled": True, "volumeId": vid, "folder": folder}).status_code == 400


def test_only_the_c64s_own_stick_and_only_with_writing_on(app):
    with app.box.sf() as s:
        from app.models.platform import StorageVolume
        here = s.query(StorageVolume).filter_by(interface_id=None).first()
        local = here.id if here else None
    pick(app)
    if local:
        r = app.put("/api/collect/c64", json={"enabled": True, "volumeId": local, "folder": "x"})
        assert r.status_code == 400
    app.box.settings.HARDWARE_WRITES = False
    got = app.get("/api/collect/c64").json()
    assert got["places"] == [] and "off" in got["why"]
    assert app.put("/api/collect/c64", json={"enabled": True}).status_code == 400
    assert app.put("/api/collect/c64", json={"enabled": False}).status_code == 200


def test_waits_while_a_game_runs(app, shelf):
    one(app, shelf)
    on(app)
    pick(app)
    ses = app.box.launcher.session
    ses.game_id, ses.title = 99, "Silver Falcon"
    s = go(app)
    assert s["c64"]["waiting"] == 1 and "Silver Falcon" in s["c64"]["why"] and not on_stick(app)
    ses.game_id = None
    assert go(app)["c64"]["waiting"] == 0 and len(on_stick(app)) == 1


def test_a_game_that_starts_meanwhile_holds_the_rest(app, shelf):
    one(app, shelf, files={"A.D64": d64("a"), "B.D64": d64("b"), "C.D64": d64("c")})
    on(app)
    pick(app)
    p, ses = app.box.platform, app.box.launcher.session
    real = p._copy

    async def copy(item_id, volume_id):
        await real(item_id, volume_id)
        ses.game_id, ses.title = 7, "Moss"
    p._copy = copy
    s = go(app)
    assert len(on_stick(app)) == 1 and s["c64"]["waiting"] == 1 and "Moss" in s["c64"]["why"]
    ses.game_id, p._copy = None, real
    s = go(app)
    assert len(on_stick(app)) == 3 and items(app)["Moss Garden"]["c64"]["state"] == "copied"


def test_switching_off_stops_and_on_again_goes_on(app, shelf):
    one(app, shelf)
    on(app)
    pick(app)
    app.box.launcher.session.game_id = 1
    go(app)
    app.box.launcher.session.game_id = None
    assert app.put("/api/collect/c64", json={"enabled": False}).status_code == 200
    assert go(app)["c64"]["waiting"] == 1 and not on_stick(app)
    app.put("/api/collect/c64", json={"enabled": True})       # the same folder as before
    go(app)
    assert len(on_stick(app)) == 1


def test_another_stick_gets_nothing(app, shelf):
    app.sim.files["/Usb0/Mine/a.prg"] = b"\x01\x08a"
    app.sim.folders |= {"/Usb0/Mine"}
    one(app, shelf)
    on(app)
    pick(app)
    for k in [k for k in app.sim.files if k.startswith("/Usb0/")]:
        del app.sim.files[k]
    app.sim.folders -= {f for f in app.sim.folders if f.startswith("/Usb0/")}
    app.sim.files["/Usb0/Holiday/photo.prg"] = b"\x01\x08b"
    app.sim.folders |= {"/Usb0/Holiday"}
    app.box.platform._seen_at = 0
    before = dict(app.sim.files)
    s = go(app)
    assert s["c64"]["waiting"] == 1 and "not in your C64" in s["c64"]["why"] and app.sim.files == before


def test_nothing_is_replaced_and_the_person_decides(app, shelf):
    app.sim.folders |= {"/Usb0/C64Console", AT}
    app.sim.files[f"{AT}/MOSS.D64"] = b"somebody's own disk"
    app.sim.files[f"{AT}/FALCON.D64"] = b"another own disk"
    one(app, shelf)
    one(app, shelf, "Silver Falcon", {"FALCON.D64": d64("falcon")})
    on(app)
    pick(app)
    s = go(app)
    assert s["c64"]["asks"] == 2 and items(app)["Moss Garden"]["c64"]["state"] == "conflict"
    assert app.sim.files[f"{AT}/MOSS.D64"] == b"somebody's own disk" and len(on_stick(app)) == 2
    assert answer(app, "Moss Garden", "retry").status_code == 404
    r = answer(app, "Moss Garden", "rename")
    assert r.status_code == 200 and r.json()["c64"]["copying"]    # so the page keeps following
    settle(app)
    assert app.sim.files[f"{AT}/MOSS (2).D64"] == d64("Moss Garden")
    assert app.sim.files[f"{AT}/MOSS.D64"] == b"somebody's own disk"
    assert answer(app, "Silver Falcon", "skip").status_code == 200
    s = go(app)
    assert s["c64"]["asks"] == 0 and len(on_stick(app)) == 3


def test_the_same_file_already_there_counts_as_copied(app, shelf):
    app.sim.folders |= {"/Usb0/C64Console", AT}
    app.sim.files[f"{AT}/MOSS.D64"] = d64("Moss Garden")
    one(app, shelf)
    on(app)
    pick(app)
    go(app)
    assert items(app)["Moss Garden"]["c64"]["state"] == "copied" and len(on_stick(app)) == 1


def test_a_cut_off_copy_is_finished_later_and_errors_stop_after_three_tries(app, shelf):
    one(app, shelf)
    on(app)
    vid = pick(app)
    vol = app.box.platform._volumes[vid]
    good, kind = type(vol).write, type(vol)

    async def cut(self, path, data):
        await good(self, path, data[:1000])
    kind.write = cut
    try:
        go(app)
        c = items(app)["Moss Garden"]["c64"]
        assert c["state"] == "waiting" and "Will try again" in c["note"]
        go(app)                                               # not due yet: no second try
        kind.write = good
        again(app, "Moss Garden", next=0)
        go(app)
        assert list(on_stick(app)) == [f"{AT}/MOSS.D64"] and on_stick(app)[f"{AT}/MOSS.D64"] == d64("Moss Garden")
        kind.write = cut
        one(app, shelf, "Silver Falcon", {"FALCON.D64": d64("falcon")})
        soon(app)
        for _ in range(3):
            go(app)
            again(app, "Silver Falcon", next=0)
        assert items(app)["Silver Falcon"]["c64"]["state"] == "failed"
        kind.write = good
        assert answer(app, "Silver Falcon", "retry").status_code == 200
        settle(app)
        assert on_stick(app)[f"{AT}/FALCON.D64"] == d64("falcon")
    finally:
        kind.write = good


def test_a_game_removed_from_the_app_is_not_copied(app, shelf):
    one(app, shelf)
    on(app)
    pick(app)
    app.box.launcher.session.game_id = 1
    go(app)
    with app.box.sf() as s:
        s.query(Media).delete()
        s.commit()
    app.box.launcher.session.game_id = None
    go(app)
    assert items(app)["Moss Garden"]["c64"]["state"] == "skipped" and not on_stick(app)


def test_only_the_files_of_this_download(app, shelf):
    one(app, shelf, files={"A.D64": d64("a")})
    on(app)
    go(app)
    pick(app)
    release(app, 5, "Moss Garden")
    shelf.releases["5"] = ("moss2.d64", d64("newer"))
    app.post("/api/collect/rules", json={"category": "game"})
    go(app)
    assert list(on_stick(app).values()) == [d64("newer")]


async def test_hours_and_the_timetable(app, shelf, monkeypatch):
    one(app, shelf)
    on(app)
    pick(app)
    app.box.launcher.session.game_id = 1
    go(app)
    job = next(j for j in app.get("/api/updates").json()["jobs"] if j["key"] == "auto-copy")
    assert "running" in job["blocked"]
    app.box.launcher.session.game_id = None
    copy = app.box.collect.copy
    assert copy.why_not() is None
    monkeypatch.setattr(app.box.collect, "in_hours", lambda: False)
    assert "outside your hours" in await copy.run() and not on_stick(app)


def test_strangers_have_no_access(app_client):
    with app_client() as c:
        for r in (c.get("/api/collect/c64"), c.put("/api/collect/c64", json={"enabled": False}),
                  c.post("/api/collect/activity/1/copy", json={"do": "skip"})):
            assert r.status_code == 403
