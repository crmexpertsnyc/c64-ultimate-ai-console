"""Save Vault (feature matrix E). Made-up disks, the simulated C64, temporary folders."""

import hashlib
import json
import sqlite3
import zipfile
from pathlib import Path

import pytest
from helpers import make_d64

from app.library.scanner import scan_root
from app.models.db import Game
from app.models.vault import SaveVersion
from app.services import vault as vault_module


def disk(text: str) -> bytes:
    return make_d64("SAVES", [(text[:16], b"\x01\x08" + text.encode())])


@pytest.fixture(autouse=True)
def on_this_computer(monkeypatch):
    monkeypatch.setattr("app.api.bbs_api.is_local", lambda scope: True)


@pytest.fixture
def quest(app_client, tmp_path):
    root = tmp_path / "games"
    root.mkdir()
    (root / "Quest.d64").write_bytes(disk("game"))
    with app_client(HARDWARE_WRITES=True) as c:
        box = c.app.state.container
        box.vault.PAUSE = 0
        with box.sf() as s:
            scan_root(s, root)
            gid = s.query(Game).one().id
        yield c, box, gid, root


def put(c, gid, data, kind="manual", **headers):
    r = c.put(f"/api/games/{gid}/save", content=data, headers={"x-save-kind": kind, **headers})
    assert r.status_code == 200, r.text


def versions(c, gid, kind="state", **kw):
    return [v for v in c.get(f"/api/games/{gid}/vault", **kw).json()["versions"] if v["kind"] == kind]


def test_a_save_by_hand_survives_automatic_ones(quest):
    c, box, gid, _ = quest
    put(c, gid, b"by hand")
    for n in range(20):
        put(c, gid, b"auto %d" % n, "auto")
    put(c, gid, b"auto 19", "auto")  # the same again is no new version
    got = versions(c, gid)
    assert len(got) == 1 + 1 + vault_module.KEEP_AUTO and got[-1]["made"] == "manual" and got[0]["current"]
    r = c.post(f"/api/vault/versions/{got[-1]['id']}/restore").json()
    assert c.get(f"/api/games/{gid}/save").content == b"by hand"
    c.post(f"/api/vault/versions/{r['undo']}/restore")  # and back again
    assert c.get(f"/api/games/{gid}/save").content == b"auto 19"
    files = [p for p in (box.settings.data_path / "vault" / "files").glob("??/*")]
    assert len(files) == len(got)  # nothing twice, nothing left over


def test_saves_from_before_the_vault_are_kept(quest):
    c, box, gid, _ = quest
    folder = box.settings.data_path / "savestates"
    folder.mkdir(exist_ok=True)
    (folder / f"{gid}.prev.state").write_bytes(b"older")
    (folder / f"{gid}.state").write_bytes(b"old")
    (folder / f"{gid}.json").write_text("not json")
    put(c, gid, b"new")
    assert [v["size"] for v in versions(c, gid)] == [3, 3, 5]
    assert c.get(f"/api/games/{gid}/save/info").json()["fits"] is True


def test_starting_fresh_keeps_the_versions(quest):
    c, _, gid, _ = quest
    put(c, gid, b"one")
    c.delete(f"/api/games/{gid}/save")
    assert c.get(f"/api/games/{gid}/save").status_code == 404 and len(versions(c, gid)) == 1


def test_a_save_for_other_files_is_refused(quest):
    c, box, gid, root = quest
    put(c, gid, b"one")
    (root / "Quest.d64").write_bytes(disk("other release"))
    with box.sf() as s:
        scan_root(s, root)
    assert c.get(f"/api/games/{gid}/save/info").json()["fits"] is False
    assert c.get(f"/api/games/{gid}/save").status_code == 409
    assert c.get(f"/api/games/{gid}/save?anyway=true").content == b"one"
    v = versions(c, gid)[0]
    assert v["fits"] is False and c.post(f"/api/vault/versions/{v['id']}/restore").status_code == 409


def test_other_people_and_agents(quest):
    c, _, gid, _ = quest
    put(c, gid, b"mine")
    v = versions(c, gid)[0]["id"]
    pid = c.post("/api/profiles", json={"name": "Two"}).json()["id"]
    two = {"X-C64-Profile": str(pid)}
    assert versions(c, gid, headers=two) == []
    for call in (
        c.get(f"/api/vault/versions/{v}/preview", headers=two),
        c.post(f"/api/vault/versions/{v}/restore", headers=two),
        c.get(f"/api/vault/versions/{v}/file", headers=two),
        c.delete(f"/api/vault/versions/{v}", headers=two),
    ):
        assert call.status_code == 404
    assert c.post(f"/api/vault/versions/{v}/restore", headers={"X-C64-Source": "mcp"}).status_code == 403


def test_damage_and_low_space_keep_the_last_good_save(quest, monkeypatch):
    c, box, gid, _ = quest
    put(c, gid, b"one")
    put(c, gid, b"two")
    old = versions(c, gid)[1]
    box.vault._file(hashlib.sha256(b"one").hexdigest()).write_bytes(b"0ne")
    assert c.post(f"/api/vault/versions/{old['id']}/restore").status_code == 409
    monkeypatch.setattr(box.vault, "free", lambda: 1000)
    assert c.put(f"/api/games/{gid}/save", content=b"three").status_code == 507
    assert c.get(f"/api/games/{gid}/save").content == b"two"


# ---------------------------------------------------------------- real disks
def working(c, gid):
    m = c.get(f"/api/games/{gid}").json()["media"][0]["id"]
    vol = next(v for v in c.get("/api/machines").json()["volumes"] if v["kind"] == "simulator" and v["root"] == "Usb0")["id"]
    return c.post(f"/api/games/{gid}/vault/working-copy", json={"mediaId": m, "volumeId": vol, "folder": "C64Console"})


def test_working_copy_versions_and_restore(quest):
    c, box, gid, root = quest
    original = hashlib.sha256((root / "Quest.d64").read_bytes()).hexdigest()
    made = working(c, gid).json()
    full, sim = f"/Usb0/{made['path']}", box.device.simulator
    assert sim.files[full] == (root / "Quest.d64").read_bytes()
    loc = made["locationId"]
    first = c.post(f"/api/games/{gid}/vault/disks/{loc}", json={"label": "Level 1"}).json()
    sim.files[full] = disk("LEVEL2")  # the game saved
    second = c.post(f"/api/games/{gid}/vault/disks/{loc}", json={}).json()
    assert first["id"] != second["id"] and second["current"]
    look = c.get(f"/api/vault/versions/{first['id']}/preview").json()
    assert look["back"] == ["game"] or look["back"] == ["GAME"], look
    back = c.post(f"/api/vault/versions/{first['id']}/restore").json()
    assert back["path"] != made["path"] and sim.files[f"/Usb0/{back['path']}"] == disk("game")
    assert sim.files[full] == disk("LEVEL2")  # the disk that was there is untouched
    assert hashlib.sha256((root / "Quest.d64").read_bytes()).hexdigest() == original


def test_a_disk_in_a_drive_or_still_changing_is_refused(quest):
    c, box, gid, _ = quest
    made = working(c, gid).json()
    loc, full, sim = made["locationId"], f"/Usb0/{made['path']}", box.device.simulator
    c.post(f"/api/games/{gid}/play", json={"wait": True})
    disks = c.get("/api/current-session").json()["session"]["disks"]
    assert disks[-1]["role"] == "save" and disks[-1]["path"] == full
    c.post(f"/api/session/disk/{disks[-1]['diskNumber']}")
    r = c.post(f"/api/games/{gid}/vault/disks/{loc}", json={})
    assert r.status_code == 409 and "drive A" in str(r.json())
    c.post("/api/session/disk/1?confirm=true")
    real, n = type(sim.files).__getitem__, []

    class Changing(dict):
        def __getitem__(self, k):
            if k == full:
                n.append(1)
                return disk(f"write {len(n)}")
            return real(self, k)

    sim.files = Changing(sim.files)
    r = c.post(f"/api/games/{gid}/vault/disks/{loc}", json={})
    assert r.status_code == 409 and "changed" in str(r.json())
    sim.files = dict(sim.files)
    sim.files[full] = disk("x")[:5000]  # a transfer that stopped halfway
    assert c.post(f"/api/games/{gid}/vault/disks/{loc}", json={}).status_code == 409
    assert versions(c, gid, "disk") == []


def test_ways_to_save_are_honest(quest):
    c, _, gid, _ = quest
    kinds = {k["kind"]: k for k in c.get(f"/api/games/{gid}/vault").json()["kinds"]}
    assert kinds["disk"]["kept"] and not kinds["real"]["kept"]


# ------------------------------------------------------------- synced folder
def test_two_computers_and_a_folder(quest, tmp_path):
    c, box, gid, root = quest
    folder = tmp_path / "cloud"
    assert c.put("/api/vault/sync", json={"folder": str(folder)}).status_code == 409  # must exist
    folder.mkdir()
    assert c.put("/api/vault/sync", json={"folder": str(box.settings.data_path)}).status_code == 409
    put(c, gid, b"base")
    assert not list(folder.iterdir())  # nothing before the choice
    assert c.put("/api/vault/sync", json={"folder": str(folder)}).json()["sent"] == 1
    base = next(folder.glob("*.json"))
    note = json.loads(base.read_text())
    assert not any(str(root)[:12] in str(v) for v in note.values())

    def other(data, parent):
        sha = hashlib.sha256(data).hexdigest()
        (folder / f"{sha}.state").write_bytes(data)
        (folder / f"{sha}.json").write_text(
            json.dumps({**note, "sha256": sha, "size": len(data), "parent": parent, "device": "Laptop"})
        )
        return sha

    newer = other(b"played on the laptop", note["sha256"])
    assert c.post("/api/vault/sync").json()["received"] == 1
    assert c.get(f"/api/games/{gid}/save").content == b"played on the laptop"  # continues from ours

    other(b"laptop went on", newer)
    box.vault._folders_file.unlink()  # offline: we play on here
    put(c, gid, b"played here")
    box.vault._folders_file.write_text(json.dumps({"1": str(folder)}))
    r = c.post("/api/vault/sync").json()
    assert (r["sent"], r["conflicts"]) == (1, 1)
    assert c.get(f"/api/games/{gid}/save").content == b"played here"  # ours stays in use
    assert [v["device"] for v in versions(c, gid) if v["conflict"]] == ["Laptop"]  # theirs is kept too
    again = c.post("/api/vault/sync").json()
    assert (again["sent"], again["received"]) == (0, 0)


def test_the_folder_is_away_or_holds_rubbish(quest, tmp_path):
    c, box, gid, _ = quest
    folder = tmp_path / "cloud"
    folder.mkdir()
    c.put("/api/vault/sync", json={"folder": str(folder)})
    away = folder.rename(tmp_path / "away")
    put(c, gid, b"offline")
    r = c.post("/api/vault/sync").json()
    assert r["sent"] == 0 and r["waiting"] == 1
    away.rename(folder)
    bad = "a" * 64
    (folder / f"{bad}.json").write_text(json.dumps({"sha256": bad, "kind": "state", "format": "../../x", "at": "2026-01-01"}))
    (folder / f"{'b' * 64}.json").write_text("{")
    (folder / "notes.json").write_text("{}")
    r = c.post("/api/vault/sync").json()
    assert r["sent"] == 1 and r["received"] == 0 and len(r["problems"]) == 2


# ------------------------------------------------------------ people, backups
def test_a_new_person_never_gets_old_saves(quest):
    c, box, gid, _ = quest
    one = c.post("/api/profiles", json={"name": "Kim"}).json()["id"]
    put(c, gid, b"kim", **{"X-C64-Profile": str(one)})
    c.delete(f"/api/profiles/{one}")
    two = c.post("/api/profiles", json={"name": "New"}).json()["id"]
    assert two != one and c.get(f"/api/games/{gid}/save/info", headers={"X-C64-Profile": str(two)}).json() == {"exists": False}
    assert c.get("/api/vault").json()["former"] == [{"id": one, "name": "Kim", "versions": 1}]
    assert c.post(f"/api/vault/former/{one}").json() == {"versions": 1}
    assert len(versions(c, gid)) == 1 and c.get(f"/api/games/{gid}/save/info").json() == {"exists": False}


def test_backup_is_checked_and_restored_beside_the_data(app_client, tmp_path, monkeypatch):
    dest = tmp_path / "backups"
    with app_client(BACKUP_DIR=str(dest), BACKUP_KEEP=1) as c:
        box = c.app.state.container
        with box.sf() as s:
            s.add(Game(group_key="t:1", title="One", normalized_title="one", format="crt"))
            s.commit()
        put(c, 1, b"save")
        name = box.backup.run(full=True)["backup"]
        assert c.post(f"/api/backups/{name}/check").json() | {"files": 0} == {
            "ok": True,
            "files": 0,
            "games": 1,
            "saves": 2,
            "listed": True,
        }
        r = c.post(f"/api/backups/{name}/restore").json()
        new = Path(r["folder"])
        assert (new / "savestates" / "1.state").read_bytes() == b"save" and new != box.settings.data_path
        con = sqlite3.connect(new / "c64console.db")
        assert con.execute("select title from games").fetchone() == ("One",)
        con.close()
        assert c.post("/api/backups/..%5Cx.zip/restore").status_code == 404

        with monkeypatch.context() as broken:
            broken.setattr(box.backup, "_verify", lambda p: (_ for _ in ()).throw(OSError("disk error")))
            with pytest.raises(ValueError, match="earlier backups are kept"):
                box.backup.run(full=True)
        assert [p.name for p in dest.iterdir()] == [name]

        raw = bytearray((dest / name).read_bytes())
        with zipfile.ZipFile(dest / name) as z:
            at = z.getinfo("c64console.db").header_offset + 200
        raw[at] ^= 0xFF
        (dest / name).write_bytes(raw)
        assert not c.post(f"/api/backups/{name}/check").json()["ok"]
        assert c.post(f"/api/backups/{name}/restore").status_code == 409


def test_folders_and_restores_need_this_computer(quest, tmp_path, monkeypatch):
    c, _, _, _ = quest
    monkeypatch.setattr("app.api.bbs_api.is_local", lambda scope: False)
    assert c.put("/api/vault/sync", json={"folder": str(tmp_path)}).status_code == 403
    assert c.post("/api/backups/x.zip/restore").status_code == 403
    assert c.post("/api/vault/former/2").status_code == 403


def test_version_rows_belong_to_one_person(quest):
    c, box, gid, _ = quest
    put(c, gid, b"one")
    with box.sf() as s:
        assert {r.profile_id for r in s.query(SaveVersion)} == {1}


def test_ten_disks_in_one_archive(app_client):
    import io

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n in range(1, 13):
            z.writestr(f"Saga{n}.d64", disk(f"disk {n}"))
    with app_client() as c:
        gid = c.post("/api/library/import", params={"filename": "Saga.zip"}, content=buf.getvalue()).json()["gameId"]
        media = sorted(c.get(f"/api/games/{gid}").json()["media"], key=lambda m: m["diskNumber"])
        assert [Path(m["path"]).name for m in media] == [f"Saga{n}.d64" for n in range(1, 13)]
