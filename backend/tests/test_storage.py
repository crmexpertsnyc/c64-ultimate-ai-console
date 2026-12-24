"""Files page: path safety, providers, verified copies, blank disks. Everything runs on the simulator, fakes and tmp_path."""

import asyncio
import ftplib
import json
import os
import time

import httpx
import pytest
from fake_ftp import FakeFtp

from app.services.storage import (
    FtpVolume,
    LocalVolume,
    StorageError,
    TeensyVolume,
    approved_folders,
    clean_path,
    device_name,
    parse_listing,
)
from app.ultimate.client import UltimateConnectionError
from app.ultimate.trom import TeensyError, TeensyRom

PRG = b"\x01\x08" + bytes(range(256)) * 8


@pytest.mark.parametrize("bad", ["../x", "a/../b", "a//b", "./a", "C:/x", "a\\b", "a:b", "x\x00y", "file.txt:hidden", "CON",
                                 "nul.d64", "com1.prg", "name.", " x", "x ", "what?", "a\nb", "\\\\server\\share"])
def test_bad_paths_are_refused(bad):
    with pytest.raises(StorageError):
        clean_path(bad)


def test_paths_with_spaces_and_unicode():
    assert clean_path("/My Games/Día 1.d64/") == "My Games/Día 1.d64"
    with pytest.raises(StorageError):
        clean_path("Día.d64", device=True)
    assert device_name("Día 1: the *best*.d64") == "Dia 1_ the _best_.d64"
    assert device_name("con.prg") == "_con.prg" and len(device_name("x" * 300 + ".d64")) == 100


@pytest.mark.parametrize("bad", ["/Flash/x", "/Usb0", "/Usb0/System", "/Temp/x", "C:/Games", "/Usb0/../Flash",
                                 "/Usb0/x/firmware"])
def test_folders_that_are_never_approved(bad):
    with pytest.raises(StorageError):
        approved_folders(bad)


def test_approved_folders():
    assert approved_folders("/Usb0/C64Console, /SD/Games/New") == ["/Usb0/C64Console", "/SD/Games/New"]


async def test_local_volume_never_replaces_or_escapes(tmp_path):
    vol = LocalVolume(tmp_path / "files")
    await vol.ensure_folder("a b")
    await vol.write("a b/Ünï.prg", b"one")
    with pytest.raises(StorageError):
        await vol.write("a b/Ünï.prg", b"two")
    assert await vol.read("a b/Ünï.prg") == b"one"
    assert [e.name for e in await vol.list("a b")] == ["Ünï.prg"]         # no leftover .part
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("x")
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(outside), str(tmp_path / "files" / "link"))
    else:
        (tmp_path / "files" / "link").symlink_to(outside)
    with pytest.raises(StorageError):
        await vol.read("link/secret.txt")
    assert "link" not in [e.name for e in await vol.list("")]


@pytest.mark.skipif(os.name != "nt", reason="Windows file locks")
async def test_local_volume_reports_a_locked_file(tmp_path):
    import msvcrt
    vol = LocalVolume(tmp_path)
    (tmp_path / "x.prg").write_bytes(b"12345")
    with open(tmp_path / "x.prg", "r+b") as f:
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 5)
        with pytest.raises(PermissionError):
            await vol.read("x.prg")
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 5)


def test_unreadable_listing_is_an_error_not_an_empty_folder():
    assert parse_listing(["total 3", "-rw-rw-rw-   1 user ftp  174848 Dec 01 12:00 my game  2.d64"])[0].name == "my game  2.d64"
    with pytest.raises(StorageError):
        parse_listing(["12-01-26 01:00PM <DIR> x"])


async def test_ftp_volume_only_writes_in_approved_folders():
    ftp = FakeFtp()
    ftp.folders |= {"/Usb0", "/Flash", "/Temp", "/Usb0/Mine"}
    ftp.files["/Usb0/Mine/keep.d64"] = b"keep"
    try:
        assert await FtpVolume.roots("127.0.0.1", "", ftp.port) == ["Usb0"]
        vol = FtpVolume("Usb0", "127.0.0.1", "", ["/Usb0/C64Console"], ftp.port)
        await vol.ensure_folder("C64Console/New")
        await vol.write("C64Console/New/a b.prg", PRG)
        assert ftp.files["/Usb0/C64Console/New/a b.prg"] == PRG == await vol.read("C64Console/New/a b.prg")
        assert (await vol.find("C64Console/New/A B.PRG")).size == len(PRG)
        for path in ("Mine/keep.d64", "C64ConsoleX/a", "C64Console/system/x"):
            with pytest.raises(StorageError):
                await vol.write(path, b"no")
        assert ftp.files["/Usb0/Mine/keep.d64"] == b"keep"
        assert "DELE" not in ftp.commands and "RNFR" not in ftp.commands
        with pytest.raises(FileNotFoundError):
            await vol.read("nothing.prg")
    finally:
        ftp.close()


# ------------------------------------------------------------------ through the API
def _game(c, tmp_path, name="My Game.prg", data=PRG, title=None):
    r = c.post("/api/library/import", params={"filename": name, **({"title": title} if title else {})}, content=data)
    assert r.status_code == 200, r.text
    return r.json()["gameId"]


def _volume(c, kind="simulator", root="Usb0"):
    return next(v for v in c.get("/api/machines").json()["volumes"] if v["kind"] == kind and (root is None or v["root"] == root))


def _wait(c, job_id, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        j = c.get(f"/api/transfers/{job_id}").json()
        if j["state"] not in ("queued", "running"):
            return j
        time.sleep(0.03)
    raise AssertionError(j)


def _sim(c):
    return c.app.state.container.device.simulator


def test_copy_verify_skip_conflict_and_locations(app_client, tmp_path):
    with app_client(HARDWARE_WRITES=True) as c:
        gid, vol = _game(c, tmp_path), _volume(c)["id"]
        body = {"volumeId": vol, "folder": "C64Console", "gameIds": [gid]}
        plan = c.post("/api/transfers/plan", json=body).json()
        assert plan["items"][0]["state"] == "new" and not _sim(c).files          # a plan writes nothing
        job = _wait(c, c.post("/api/transfers", json=body).json()["id"])
        assert job["state"] == "completed" and job["items"][0]["verified"] == "hash"
        path = "/Usb0/" + job["items"][0]["path"]
        assert _sim(c).files[path] == PRG
        assert [x["verified"] for x in c.get(f"/api/games/{gid}/locations").json()["locations"]] == ["hash"]
        again = _wait(c, c.post("/api/transfers", json=body).json()["id"])
        assert again["items"][0]["state"] == "skipped"
        _sim(c).files[path] = b"someone's own file"
        plan = c.post("/api/transfers/plan", json=body).json()["items"][0]
        assert plan["state"] == "conflict" and plan["suggested"].endswith("(2).prg")
        assert c.post("/api/transfers", json=body).status_code == 400
        assert _wait(c, c.post("/api/transfers", json={**body, "rename": True}).json()["id"])["state"] == "completed"
        assert _sim(c).files[path] == b"someone's own file"
        assert c.get("/api/library").json()["total"] == 1                       # copies are not new titles


def test_same_size_but_different_is_never_replaced(app_client, tmp_path):
    with app_client(HARDWARE_WRITES=True) as c:
        gid, vol = _game(c, tmp_path), _volume(c)["id"]
        _sim(c).folders.add("/Usb0/C64Console")
        body = {"volumeId": vol, "folder": "C64Console", "gameIds": [gid]}
        name = c.post("/api/transfers/plan", json=body).json()["items"][0]["path"]
        _sim(c).files["/Usb0/" + name] = other = bytes(len(PRG))
        job = _wait(c, c.post("/api/transfers", json={"volumeId": vol, "folder": "C64Console", "gameIds": [gid]}).json()["id"])
        assert job["state"] == "failed" and "Nothing was changed" in job["items"][0]["error"]
        assert _sim(c).files["/Usb0/" + name] == other
        assert c.get(f"/api/games/{gid}/locations").json()["locations"] == []


def test_writes_are_off_by_default(app_client, tmp_path):
    with app_client() as c:
        gid, vol = _game(c, tmp_path), _volume(c)
        assert vol["writable"] is False
        body = {"volumeId": vol["id"], "folder": "C64Console", "gameIds": [gid]}
        assert "off" in c.post("/api/transfers/plan", json=body).json()["blocked"]
        assert c.post("/api/transfers", json=body).status_code == 400
        assert c.post("/api/disks/plan", json={"volumeId": vol["id"], "folder": "C64Console", "name": "x"}).status_code == 400
        assert c.post("/api/files/folder", json={"volumeId": vol["id"], "path": "C64Console"}).status_code == 400
        assert not _sim(c).files and "/Usb0/C64Console" not in _sim(c).folders
        for bad in ("../Flash", "Other", "", "system"):
            assert c.post("/api/transfers", json={**body, "folder": bad}).status_code == 400


def test_cut_off_copy_is_retried_only_over_our_own_partial_file(app_client, tmp_path, monkeypatch):
    from app.services.storage import SimVolume
    with app_client(HARDWARE_WRITES=True) as c:
        gid, vol = _game(c, tmp_path), _volume(c)["id"]
        real = SimVolume.write

        async def cut(self, path, data):
            await real(self, path, data[:100])
            raise StorageError("connection lost")
        monkeypatch.setattr(SimVolume, "write", cut)
        job = _wait(c, c.post("/api/transfers", json={"volumeId": vol, "folder": "C64Console", "gameIds": [gid]}).json()["id"])
        assert job["state"] == "failed" and c.get(f"/api/games/{gid}/locations").json()["locations"] == []
        monkeypatch.setattr(SimVolume, "write", real)
        c.post(f"/api/transfers/{job['id']}/retry")
        job = _wait(c, job["id"])
        assert job["state"] == "completed" and job["items"][0]["attempts"] == 2
        assert _sim(c).files["/Usb0/" + job["items"][0]["path"]] == PRG
        assert c.post(f"/api/transfers/{job['id']}/retry").status_code == 400


def test_running_copies_wait_for_the_user_after_a_restart(make_config, tmp_path):
    from fastapi.testclient import TestClient

    from app.main import create_app
    from app.models.platform import TransferItem, TransferJob
    cfg = make_config(HARDWARE_WRITES=True)
    with TestClient(create_app(cfg)) as c:
        gid, vol = _game(c, tmp_path), _volume(c)["id"]
        mid = c.get(f"/api/games/{gid}").json()["media"][0]["id"]
        with c.app.state.container.sf() as s:
            s.add(TransferJob(id=9, volume_id=vol, folder="C64Console", state="running"))
            s.flush()
            s.add(TransferItem(job_id=9, name="x.prg", origin={"mediaId": mid}, path="C64Console/x.prg", state="copying"))
            s.commit()
    with TestClient(create_app(cfg)) as c:
        assert c.get("/api/transfers/9").json()["state"] == "interrupted" and not _sim(c).files
        c.post("/api/transfers/9/retry")
        assert _wait(c, 9)["state"] == "completed"


def test_cancel_drops_the_rest(app_client, tmp_path, monkeypatch):
    from app.services.storage import SimVolume
    with app_client(HARDWARE_WRITES=True) as c:
        a, b = _game(c, tmp_path, "one.prg", PRG), _game(c, tmp_path, "two.prg", PRG + b"2")
        vol, real = _volume(c)["id"], SimVolume.write

        async def slow(self, path, data):
            await asyncio.sleep(0.3)
            await real(self, path, data)
        monkeypatch.setattr(SimVolume, "write", slow)
        jid = c.post("/api/transfers", json={"volumeId": vol, "folder": "C64Console", "gameIds": [a, b]}).json()["id"]
        time.sleep(0.1)
        c.post(f"/api/transfers/{jid}/cancel")
        job = _wait(c, jid)
        assert job["state"] == "canceled" and [i["state"] for i in job["items"]] == ["completed", "canceled"]


# ------------------------------------------------------------------ blank disks
@pytest.mark.parametrize("fmt,tracks,size", [("d64", None, 174848), ("d64", 40, 196608), ("d71", None, 349696),
                                             ("d81", None, 819200), ("dnp", 2, 131072)])
def test_blank_disks(app_client, fmt, tracks, size):
    with app_client(HARDWARE_WRITES=True) as c:
        vol = _volume(c)["id"]
        plan = c.post("/api/disks/plan", json={"volumeId": vol, "folder": "C64Console", "name": "My (save) & disk", "format": fmt,
                                               "tracks": tracks, "label": "saves"})
        assert plan.status_code == 200, plan.text
        plan = plan.json()
        assert plan["bytes"] == size and not _sim(c).files
        made = c.post("/api/disks", json={"plan": plan["plan"]}).json()
        assert made["verified"] == ("size" if fmt == "dnp" else "format") and made["mountable"] == (fmt != "dnp")
        assert len(_sim(c).files[f"/Usb0/C64Console/My (save) & disk.{fmt}"]) == size
        assert c.post("/api/disks", json={"plan": plan["plan"]}).status_code == 400            # one use


def test_blank_disk_never_overwrites(app_client):
    with app_client(HARDWARE_WRITES=True) as c:
        vol, body = _volume(c)["id"], {"folder": "C64Console", "name": "x", "format": "d64"}
        first = c.post("/api/disks/plan", json={"volumeId": vol, **body}).json()
        _sim(c).folders.add("/Usb0/C64Console")
        _sim(c).files["/Usb0/C64Console/X.D64"] = b"precious"                                  # appears after the preview
        r = c.post("/api/disks", json={"plan": first["plan"]})
        assert r.status_code == 400 and "Nothing was changed" in r.json()["detail"]
        assert c.post("/api/disks/plan", json={"volumeId": vol, **body}).status_code == 400
        assert _sim(c).files == {"/Usb0/C64Console/X.D64": b"precious"}
        for bad in ({"tracks": 42}, {"format": "d71", "tracks": 35}, {"format": "dnp"}, {"name": "a/b"}, {"label": "x" * 17},
                    {"folder": "Other"}, {"format": "g64"}):
            assert c.post("/api/disks/plan", json={"volumeId": vol, **body, "name": "y", **bad}).status_code in (400, 422), bad


def test_late_answer_is_looked_up_not_repeated(app_client, monkeypatch):
    with app_client(HARDWARE_WRITES=True) as c:
        vol, p = _volume(c)["id"], c.app.state.container.platform
        p.PATIENCE = 0.01
        client, calls = c.app.state.container.device.client, []
        real = client.create_disk

        async def late(*a, **k):
            calls.append(a)
            await real(*a, **k)
            raise UltimateConnectionError("files.create_d64", "timed out")
        monkeypatch.setattr(client, "create_disk", late)
        plan = c.post("/api/disks/plan", json={"volumeId": vol, "folder": "C64Console", "name": "x"}).json()["plan"]
        made = c.post("/api/disks", json={"plan": plan})
        assert made.status_code == 200 and "did not answer" in made.json()["note"] and len(calls) == 1


def test_save_disk_is_private_and_mounts_writable(app_client, tmp_path):
    with app_client(HARDWARE_WRITES=True) as c:
        gid, vol = _game(c, tmp_path), _volume(c)["id"]
        plan = c.post("/api/disks/plan", json={"volumeId": vol, "folder": "C64Console", "name": "save", "gameId": gid}).json()
        loc = c.post("/api/disks", json={"plan": plan["plan"]}).json()["locationId"]
        assert c.get(f"/api/games/{gid}/locations").json()["locations"][0]["role"] == "save"
        other = c.post("/api/profiles", json={"name": "Two", "emoji": "🐱"}).json()["id"]
        hdr = {"X-C64-Profile": str(other)}
        assert c.get(f"/api/games/{gid}/locations", headers=hdr).json()["locations"] == []
        assert c.post(f"/api/locations/{loc}/mount", json={"drive": "a"}, headers=hdr).status_code == 400
        r = c.post(f"/api/locations/{loc}/mount", json={"drive": "a"})
        assert r.status_code == 200 and r.json()["mode"] == "readwrite", r.text
        assert c.post(f"/api/locations/{loc}/mount", json={"drive": "z"}).status_code == 422


# ------------------------------------------------------------------ TeensyROM
class FakeTeensy:
    """The documented part of the TeensyROM service, in memory."""

    def __init__(self, auto_launch=False):
        self.files, self.auto_launch, self.requests, self.jobs = {}, auto_launch, [], {}

    def __call__(self, req: httpx.Request) -> httpx.Response:
        p, q = req.url.path, req.url.params
        self.requests.append((req.method, p, dict(q)))
        if p == "/api/devices/":
            return httpx.Response(200, json={"devices": [{"deviceId": "AB12", "isConnected": True,
                "name": "Cart", "fwVersion": "0.7",
                "sdStorage": {"available": True, "type": "SD"}, "usbStorage": {"available": False, "type": "USB"}}]})
        if p == "/api/settings/file-transfer":
            return httpx.Response(200, json={"fileTransferSettings": {"autoLaunchOnCopyEnabled": self.auto_launch}})
        if p.endswith("/directories"):
            at = q["path"].rstrip("/")
            files = [{"name": f.rpartition("/")[2], "size": len(d)} for f, d in self.files.items() if f.rpartition("/")[0] == at]
            if not files and at:
                return httpx.Response(404, json={"title": "Directory not found"})
            return httpx.Response(200, json={"storageItem": {"directories": [], "files": files, "path": at}})
        if p.endswith("/files/content"):
            return httpx.Response(200, content=self.files[q["path"]])
        if p.endswith("/transfers") and req.method == "POST":
            self.jobs["j1"] = json.loads(req.content)["destinationDirectory"]
            return httpx.Response(200, json={"jobId": "j1", "job": {"state": "Created"}})
        if p == "/api/transfers/j1/files":
            self.files[f"{self.jobs['j1']}/{q['path']}"] = req.content
            return httpx.Response(200, json={})
        if p.startswith("/api/transfers/j1"):
            return httpx.Response(200, json={"job": {"state": "Completed", "filesFailed": 0}})
        if p.endswith("/launch"):
            return httpx.Response(200, json={"message": "ok"})
        return httpx.Response(404, json={"title": "no"})


async def test_teensyrom_refuses_while_auto_launch_is_on():
    fake = FakeTeensy(auto_launch=True)
    vol = TeensyVolume(TeensyRom("http://localhost:10213", httpx.MockTransport(fake)), "AB12", "SD", "Cart")
    with pytest.raises(StorageError, match="auto-launch"):
        await vol.write("C64Console/x.prg", PRG)
    assert not fake.files and all(m == "GET" for m, *_ in fake.requests)
    with pytest.raises(TeensyError):
        await TeensyRom("http://localhost:1", httpx.MockTransport(lambda r: httpx.Response(200, text="<html>"))).version()


def test_acceptance_two_devices_one_library_entry(app_client, tmp_path):
    fake = FakeTeensy()
    with app_client(HARDWARE_WRITES=True, TEENSYROM_URL="http://localhost:10213") as c:
        p = c.app.state.container.platform
        p.teensy_transport = httpx.MockTransport(fake)
        c.post("/api/machines/refresh")
        gid = _game(c, tmp_path)
        cart, usb = _volume(c, "teensyrom", "SD"), _volume(c)
        body = {"folder": "C64Console", "gameIds": [gid]}
        assert _wait(c, c.post("/api/transfers", json={**body, "volumeId": usb["id"]}).json()["id"])["state"] == "completed"
        assert c.post("/api/transfers", json={**body, "volumeId": cart["id"]}).status_code == 400       # may reset the C64
        done = _wait(c, c.post("/api/transfers", json={**body, "volumeId": cart["id"], "allowInterrupt": True}).json()["id"])
        assert done["state"] == "completed", done
        locs = c.get(f"/api/games/{gid}/locations").json()["locations"]
        assert {x["kind"] for x in locs} == {"simulator", "teensyrom"} and c.get("/api/library").json()["total"] == 1
        on_cart = next(x for x in locs if x["kind"] == "teensyrom")
        assert c.post(f"/api/locations/{on_cart['id']}/play").status_code == 200
        assert not any(q.get("fullScan") == "true" for _, _, q in fake.requests)
        # unplugged: the game stays, its copy is only unavailable
        p.teensy_transport = httpx.MockTransport(lambda r: httpx.Response(503))
        c.post("/api/machines/refresh")
        locs = c.get(f"/api/games/{gid}/locations").json()["locations"]
        assert [x["available"] for x in locs if x["kind"] == "teensyrom"] == [False]
        assert c.get(f"/api/games/{gid}").status_code == 200
        p.teensy_transport = httpx.MockTransport(fake)
        c.post("/api/machines/refresh")
        assert len(c.get("/api/machines").json()["machines"]) == 2
        assert _volume(c, "teensyrom", "SD")["id"] == cart["id"]
        c.patch(f"/api/games/{gid}", json={"favorite": True})
        plan = c.post("/api/sync/plan", json={"volumeId": cart["id"], "folder": "C64Console", "selection": "favorites"}).json()
        assert plan["already"] == 1 and plan["files"] == 0
        rule = {"volumeId": cart["id"], "folder": "C64Console", "automatic": True}
        assert c.post("/api/sync/rules", json=rule).status_code == 400


def test_automatic_sync_waits_for_the_game(app_client, tmp_path):
    with app_client(HARDWARE_WRITES=True) as c:
        gid, vol, box = _game(c, tmp_path), _volume(c)["id"], c.app.state.container
        c.patch(f"/api/games/{gid}", json={"favorite": True})
        assert c.post("/api/sync/rules", json={"volumeId": vol, "folder": "C64Console", "automatic": True}).status_code == 200
        box.launcher.session.game_id = gid
        assert c.portal.call(box.platform.run_due_rules) == 0
        box.launcher.session.game_id = None
        assert c.portal.call(box.platform.run_due_rules) == 1
        assert c.portal.call(box.platform.run_due_rules) == 0           # once a day
        assert _wait(c, c.get("/api/transfers").json()["items"][0]["id"])["state"] == "completed"


def test_machine_names_and_cartridge_in_the_c64(app_client):
    with app_client(TEENSYROM_URL="http://localhost:10213") as c:
        c.app.state.container.platform.teensy_transport = httpx.MockTransport(FakeTeensy())
        ms = c.post("/api/machines/refresh").json()["machines"]
        cart = next(i for m in ms for i in m["interfaces"] if i["kind"] == "teensyrom")
        main = next(m for m in ms if m["interfaces"][0]["kind"] == "simulator")
        c.patch(f"/api/machines/{main['id']}", json={"name": "Living room"})
        ms = c.put(f"/api/machines/{main['id']}/interfaces/{cart['id']}").json()["machines"]
        assert len(ms) == 1 and ms[0]["name"] == "Living room" and len(ms[0]["interfaces"]) == 2


def test_sync_when_storage_appears_or_games_arrive(app_client, tmp_path):
    with app_client(HARDWARE_WRITES=True) as c:
        first, vol, pf = _game(c, tmp_path), _volume(c)["id"], c.app.state.container.platform
        run = lambda: c.portal.call(pf.run_due_rules)  # noqa: E731
        for trigger in ("connect", "import"):
            c.post("/api/sync/rules", json={"volumeId": vol, "folder": "C64Console", "selection": "all", "automatic": True,
                                            "trigger": trigger})
        assert first and run() == 2 and run() == 0
        pf._was_there.clear()                       # as if the stick had been out
        assert run() == 1 and run() == 0
        with c.app.state.container.sf() as s:
            from app.models.db import Media
            p = tmp_path / "second.prg"
            p.write_bytes(b"\x01\x08abc")
            s.add(Media(game_id=first, path=str(p), format="prg", disk_number=2, size=5))
            s.commit()
        assert run() == 1 and run() == 0


def test_duplicates_are_only_reported(app_client, tmp_path):
    with app_client(HARDWARE_WRITES=True) as c:
        gid, vol, pf = _game(c, tmp_path), _volume(c)["id"], c.app.state.container.platform
        assert c.get("/api/duplicates").json() == {"files": [], "titles": [], "kept": 0}
        for path in ("C64Console/one.prg", "C64Console/two.prg"):
            pf._remember(vol, path, "copy", 9, "a" * 64, "hash", gid)
        assert c.get("/api/duplicates").json()["files"][0]["paths"] == ["C64Console/one.prg", "C64Console/two.prg"]


def test_drive_plan(app_client, tmp_path):
    from app.models.db import Game, Media

    from .helpers import make_d64
    with app_client(HARDWARE_WRITES=True) as c:
        with c.app.state.container.sf() as s:
            g = Game(group_key="two", title="Two", normalized_title="two", format="d64", num_disks=2)
            s.add(g)
            s.flush()
            for n in (1, 2):
                p = tmp_path / f"two{n}.d64"
                p.write_bytes(make_d64())
                s.add(Media(game_id=g.id, path=str(p), format="d64", disk_number=n, size=174848))
            s.commit()
            gid = g.id
        url = f"/api/games/{gid}/disk-plan"
        plan = c.get(url).json()
        assert plan["disks"] == 2 and plan["driveB"] is None and not plan["ready"]
        assert c.post(url + "/insert").status_code == 400
        assert c.put(url, json={"kind": "disk", "id": 999}).status_code == 400
        second = {"kind": "disk", "id": plan["choices"][1]["id"]}
        assert c.put(url, json=second, headers={"X-C64-Source": "mcp"}).status_code == 403
        assert c.put(url, json=second).json()["ready"]
        assert c.post(url + "/insert").json()["now"]["b"]
        c.post("/api/device/drives/b/mode", json={"mode": "1581"})
        assert "needs a 1541" in c.get(url).json()["problems"][0]
        assert c.put(url, json={}).json()["driveB"] is None


def test_any_stick_or_one_stick():
    from app.services.storage import folders_on
    folders = approved_folders("/USB/C64Console, /USB1/Mine, /SD/New")
    assert folders_on("USB1", folders) == ["C64Console", "Mine"]
    assert folders_on("Usb0", folders) == ["C64Console"]
    assert folders_on("SD", folders) == ["New"]
    with pytest.raises(StorageError):
        approved_folders("/USB")


async def test_an_empty_sd_slot_is_not_storage(monkeypatch):
    """Seen on a C64 Ultimate with firmware 1.2.1: the slot is listed, but opening it answers 550."""
    from app.services.storage import FtpVolume

    class Ftp:
        def cwd(self, path):
            if path == "/SD":
                raise ftplib.error_perm("550 Requested action not taken.")

        def dir(self, take):
            for name in ("SD", "USB1", "Flash"):
                take(f"drwxr-xr-x 1 0 0 0 Jan 01 2026 {name}")

    async def run(self, work):
        return work(Ftp())
    monkeypatch.setattr(FtpVolume, "_run", run)
    assert await FtpVolume.roots("127.0.0.1", "") == ["USB1"]
