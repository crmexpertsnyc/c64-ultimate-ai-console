"""Games on several disks (feature matrix D): order, corrections, missing disks, changes without a restart, save disks."""

import pytest
from helpers import make_d64

from app.library.scanner import scan_root
from app.models.db import Game
from app.services.commands import spoken_disk
from app.services.launcher import find_disk, printed


def disk(text: str) -> bytes:
    return make_d64(text[:16], [("GAME", b"\x01\x08" + text.encode())])


@pytest.fixture
def quest(app_client, tmp_path):
    root = tmp_path / "games"
    root.mkdir()
    for n in ("Disk 1 Side A", "Disk 1 Side B", "Disk 2 Side A", "Disk 2 Side B", "Save Disk"):
        (root / f"Quest ({n}).d64").write_bytes(disk(n))
    with app_client() as c:
        box = c.app.state.container
        with box.sf() as s:
            scan_root(s, root)
            gid = s.query(Game).one().id
        yield c, box, gid, root


@pytest.mark.parametrize(
    "label, number, want",
    [
        ("Disk 2 Side B", 4, (2, "B")),
        ("Side B", 2, (1, "B")),
        ("Disk 3", 3, (3, None)),
        (None, 2, (2, None)),
        ("Side 2", 2, (1, "B")),
    ],
)
def test_what_is_printed_on_the_disk(label, number, want):
    assert printed(label, number) == want


def test_find_never_gives_another_disk():
    plain = [{"diskNumber": n, "disk": n, "side": None} for n in (1, 2)]
    assert find_disk(plain, 3, None) is None and find_disk(plain, 2, "B") is None
    assert find_disk(plain, None, "B")["diskNumber"] == 2  # two files, the game says "side B"


def test_sides_are_in_order_and_the_save_disk_never_starts(quest):
    c, box, gid, _ = quest
    r = c.post(f"/api/games/{gid}/play", json={"wait": True}).json()
    assert r["status"] == "done"
    s = c.get("/api/current-session").json()["session"]
    assert [(d["disk"], d["side"]) for d in s["disks"][:4]] == [(1, "A"), (1, "B"), (2, "A"), (2, "B")]
    assert s["currentDisk"] == 1 and s["diskCount"] == 4 and s["missingDisks"] == [] and s["disks"][4]["role"] == "save"
    assert c.post(f"/api/games/{gid}/play", json={"disk": 20, "wait": True}).status_code == 409
    assert c.post(f"/api/games/{gid}/play", json={"disk": 7, "wait": True}).status_code == 409


def test_changing_a_disk_does_not_restart_or_count(quest):
    c, box, gid, _ = quest
    c.post(f"/api/games/{gid}/play", json={"wait": True})
    calls = []
    box.device.client.listeners.append(lambda r: calls.append(r.path))
    plays = c.get(f"/api/games/{gid}").json()["playCount"]
    assert c.post("/api/session/disk", json={"disk": 2}).json()["currentDisk"] == 3
    assert c.post("/api/session/disk", json={"side": "B"}).json()["currentDisk"] == 4
    assert c.post(f"/api/games/{gid}/mount", json={"disk": 2}).json()["session"]["currentDisk"] == 2
    assert c.post("/api/command", json={"text": "insert disk 2 side B"}).json()["ok"]
    s = c.get("/api/current-session").json()["session"]
    assert s["currentDisk"] == 4 and s["inserted"] == "sent"
    assert not [p for p in calls if "reset" in p or "runners" in p or "writemem" in p or "input" in p], calls
    assert c.get(f"/api/games/{gid}").json()["playCount"] == plays
    assert c.post("/api/session/disk", json={"disk": 5}).status_code == 409
    assert c.get("/api/current-session").json()["session"]["currentDisk"] == 4


def test_a_missing_side_is_named(quest):
    c, box, gid, root = quest
    (root / "Quest (Disk 2 Side A).d64").unlink()
    with box.sf() as s:
        scan_root(s, root)
    c.post(f"/api/games/{gid}/play", json={"wait": True})
    s = c.get("/api/current-session").json()["session"]
    assert s["missingDisks"] == [3]
    r = c.post("/api/session/disk", json={"disk": 2, "side": "A"})
    assert r.status_code == 409 and "disk 2 side A" in str(r.json())


def test_corrections_survive_a_scan(quest):
    c, box, gid, root = quest
    media = {m["label"]: m for m in c.get(f"/api/games/{gid}").json()["media"]}
    a, b = media["Disk 1 Side A"]["id"], media["Disk 1 Side B"]["id"]
    g = c.patch(f"/api/games/{gid}/disks/{b}", json={"number": 1, "label": "Boot"}).json()
    assert {m["id"]: m["diskNumber"] for m in g["media"]}[a] == 2
    g = c.patch(f"/api/games/{gid}/disks/{media['Disk 2 Side B']['id']}", json={"number": 4, "save": True}).json()
    assert g["numDisks"] == 3
    f = root / "Quest (Disk 1 Side B).d64"
    f.write_bytes(disk("changed"))
    f.rename(root / "Quest boot.d64")
    with box.sf() as s:
        scan_root(s, root)
        scan_root(s, root)
        s.commit()
    m = {x["id"]: x for x in c.get(f"/api/games/{gid}").json()["media"]}
    assert (m[a]["diskNumber"], m[media["Disk 2 Side B"]["id"]]["info"]["role"]) == (2, "save")
    only = c.patch(f"/api/games/{gid}/disks/999999", json={"number": 1})
    assert only.status_code == 404


def test_a_writable_disk_leaves_the_drive_only_after_a_yes(quest):
    c, box, gid, _ = quest
    box.device.simulator.files["/Usb0/saves/q.d64"] = disk("save")
    box.launcher.save_disks = lambda g: [{"id": 5, "path": "saves/q.d64", "devicePath": "/Usb0/saves/q.d64"}]
    box.launcher.save_path = None  # that disk is made up, so the storage does not know it
    c.post(f"/api/games/{gid}/play", json={"wait": True})
    s = c.post("/api/session/disk/91").json()
    assert s["currentDisk"] == 91 and s["inserted"] == "confirmed"
    assert c.post("/api/session/disk/1").status_code == 409
    assert not c.post("/api/command", json={"text": "insert disk 2"}).json()["ok"]
    assert c.post("/api/session/disk/1?confirm=true").json()["currentDisk"] == 1


def test_the_wrong_disk_in_the_drive_is_an_error(quest):
    c, box, gid, _ = quest
    box.device.simulator.files["/Usb0/saves/q.d64"] = disk("save")
    box.launcher.save_disks = lambda g: [{"id": 5, "path": "saves/q.d64", "devicePath": "/Usb0/saves/q.d64"}]
    box.launcher.save_path = None  # that disk is made up, so the storage does not know it
    c.post(f"/api/games/{gid}/play", json={"wait": True})
    real = box.device.refresh_drives

    async def lies():
        await real()
        for d in box.device.drive_list:
            if d.id == "a":
                d.image_file = "other.d64"

    box.device.refresh_drives = lies
    r = c.post("/api/session/disk/91")
    assert r.status_code == 409 and "other.d64" in str(r.json())
    assert c.get("/api/current-session").json()["session"]["currentDisk"] == 1


@pytest.mark.parametrize(
    "text, disk, want",
    [
        ("insert disk 2 side b", 2, (2, "B", False)),
        ("side b", 2, (None, "B", False)),
        ("put disk two in", 2, (2, None, False)),
        ("disk 3, done saving", 3, (3, None, True)),
        ("other side", None, (1, None, False)),
    ],
)
def test_spoken_disks(text, disk, want):
    assert spoken_disk(text, disk) == want
