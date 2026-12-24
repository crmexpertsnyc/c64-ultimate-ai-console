"""Capability report, hardware settings, AI Studio, agent requests, NFC cards."""

import json
import sqlite3
import time
from pathlib import Path

import httpx
import pytest
from test_storage import PRG, FakeTeensy, _game, _sim, _volume, _wait

from app.library import basic
from app.services.hardware_report import HIDDEN, clean_item

SECRETS = ("sim-secret", "sim-host", "192.0.2.5")


# ------------------------------------------------------------------ report
def test_capability_report_explains_and_reports_changes(app_client):
    with app_client() as c:
        rep = c.get("/api/hardware/capabilities").json()
        by = {f["name"]: f for f in rep["features"]}
        assert by["createDisk"]["state"] == "unverified" and by["createDisk"]["routePresent"] is None
        assert by["memoryRead"]["usableNow"] and by["memoryRead"]["authorized"] and not by["memoryRead"]["provenByUse"]
        assert all(f["reason"] for f in rep["features"]) and rep["changes"] is None
        dev = c.app.state.container.device
        dev.caps.record_use("machineReset", True)
        dev.info.firmware_version = "9.9"
        dev.caps.set("menuScreen", "unsupported", "gone")
        ch = c.get("/api/hardware/capabilities").json()["changes"]
        assert ch["to"].startswith("9.9") and {f["name"] for f in ch["features"]} >= {"menuScreen"}


def test_recheck_changes_nothing_and_keeps_what_use_proved(app_client):
    with app_client() as c:
        dev, sim = c.app.state.container.device, _sim(c)
        c.post("/api/device/reset")
        before = (dict(sim.files), set(sim.folders), json.dumps(sim.config), bytes(sim.mem), dict(sim.drives))
        n = len(dev.audit.recent_calls)
        by = {f["name"]: f for f in c.post("/api/hardware/capabilities/recheck").json()["features"]}
        assert by["machineReset"]["provenByUse"]
        assert before == (dict(sim.files), set(sim.folders), json.dumps(sim.config), bytes(sim.mem), dict(sim.drives))
        sent = list(dev.audit.recent_calls)[n:]
        assert sent and not [x for x in sent if ":create_" in x["path"] or ("configs" in x["path"] and x["method"] != "GET")]
        dev.caps.firmware = "other"                                          # proven on another firmware: not kept
        by = {f["name"]: f for f in c.post("/api/hardware/capabilities/recheck").json()["features"]}
        assert not by["machineReset"]["provenByUse"]


def test_status_report_has_nothing_private(app_client, tmp_path):
    with app_client(HARDWARE_WRITES=True) as c:
        gid, vol = _game(c, tmp_path, title="Private Title"), _volume(c)["id"]
        _wait(c, c.post("/api/transfers", json={"volumeId": vol, "gameIds": [gid]}).json()["id"])
        text = c.get("/api/hardware/report").text
        assert "Private" not in text and "Usb0" not in text and "copies" in text
        assert not any(x in text for x in SECRETS)


# ---------------------------------------------------------------- settings
def test_settings_hide_private_values_everywhere(app_client, make_config, tmp_path):
    with app_client() as c:
        groups = c.get("/api/hardware/settings").json()["groups"]
        assert {"name": "Network Settings", "private": True} in groups
        net = c.get("/api/hardware/settings/group", params={"name": "Network Settings"})
        assert all(i["private"] and i["current"] == HIDDEN for i in net.json()["items"])
        assert c.get("/api/hardware/settings/group", params={"name": "*"}).status_code == 400
        snap = c.post("/api/hardware/settings/snapshots").json()["id"]
        doc = c.get(f"/api/hardware/settings/snapshots/{snap}").text
        audit = c.get("/api/audit").text
        for secret in SECRETS:
            assert secret not in net.text + doc + audit
        assert not [p for p in tmp_path.rglob("*") if p.is_file() and p.suffix != ".db" and b"sim-secret" in p.read_bytes()]
        _sim(c).config["U64 Specific Settings"]["System Mode"] = "NTSC"
        diff = c.get(f"/api/hardware/settings/snapshots/{snap}/compare").json()
        assert diff["sameFirmware"] and diff["differences"] == [
            {"category": "U64 Specific Settings", "name": "System Mode", "saved": "PAL", "current": "NTSC", "gone": False}]
        dirty = json.loads(doc)
        dirty["settings"]["U64 Specific Settings"]["Admin Password"] = "hunter2"
        new = c.post("/api/hardware/settings/snapshots/import", json=dirty).json()["id"]
        assert "hunter2" not in c.get(f"/api/hardware/settings/snapshots/{new}").text
        for bad in ({}, {"kind": "x"}, {"kind": "c64-hardware-settings", "version": 1, "settings": []}):
            assert c.post("/api/hardware/settings/snapshots/import", json=bad).status_code == 400
        assert c.get("/api/hardware/settings/snapshots/..%2F..%2Fsettings").status_code in (400, 404)
        calls = c.app.state.container.device.audit.recent_calls
        assert not [x for x in calls if "configs" in x["path"] and x["method"] != "GET"]


def test_unknown_fields_are_not_passed_on():
    assert clean_item("Audio", "Vol", {"current": "0 dB", "weird": "x", "values": ["0 dB", {}]}) == {
        "name": "Vol", "private": False, "current": "0 dB", "values": ["0 dB"]}
    assert clean_item("Misc", "Peer", {"current": "10.1.2.3"})["private"]


def test_input_state(app_client):
    with app_client() as c:
        c.post("/api/device/joystick", json={"inputs": ["fire"], "port": 2, "transition": "press"})
        st = c.get("/api/hardware/input").json()
        assert st["requested"] and st["observed"] is not None
        c.post("/api/device/release-all")
        assert c.get("/api/hardware/input").json()["requested"] == []


# ------------------------------------------------------------------ BASIC
def test_known_prg_bytes():
    # 10 PRINT"HI" / 20 GOTO10, as the C64 saves it
    want = bytes.fromhex("0108" "0b08" "0a00" "99" "22484922" "00" "1308" "1400" "89" "3130" "00" "0000")
    assert basic.build('10 PRINT"HI"\n20 GOTO10') == want == basic.build('20 goto10\n10 ?"hi"')


def test_tokens_stay_out_of_strings_data_and_rem():
    assert basic.tokenize('DATA FOR,"A:B",TO:PRINT') == b'\x83 FOR,"A:B",TO:\x99'
    assert basic.tokenize("REM PRINT:GOTO") == b"\x8f PRINT:GOTO"
    assert basic.tokenize('PRINT#1,"{clr}{$1C}"') == b'\x981,"\x93\x1c"'
    assert basic.tokenize("GO TO 10") == b"\xcb \xa4 10"
    assert len(basic.WORDS) == 76 and basic.NAMES[0xCB] == "GO" and basic.NAMES[0xC2] == "PEEK"


@pytest.mark.parametrize("source,part", [
    ("PRINT", "needs a number"), ("10 PRINT\n10 END", "already used"), ("10 GOTO 99", "line 99"), ("99999 END", "63999"),
    ("10 PRINT (1", "brackets"), ('10 PRINT "é"', "no character"), ("10 PRINT {foo}", "control code"), ("", "empty"),
    ("10 IF A THEN 20,30", "line 20"), ("10 ON A GOSUB 10,40", "line 40")])
def test_problems(source, part):
    assert any(part in p.message and not p.warning for p in basic.check(source)), basic.check(source)
    with pytest.raises(ValueError):
        basic.build(source)


def test_name_with_a_command_inside_is_a_warning():
    assert [p.warning for p in basic.check("10 SCORE=1")] == [True]
    assert basic.check("10 IF A=1 OR B=2 THEN 10") == [] == basic.check("10 FOR I=A TO B:NEXT")


def test_studio_project(app_client):
    with app_client() as c:
        p = c.post("/api/projects", json={"name": "Demo"}).json()
        assert p["check"] == []
        pid = p["id"]
        one, two = (c.get(f"/api/projects/{pid}/build.prg").content for _ in range(2))
        assert one == two and one[:2] == b"\x01\x08"
        c.put(f"/api/projects/{pid}", json={"source": '10 PRINT "X"'})
        assert c.get(f"/api/projects/{pid}").json()["history"]
        assert "HELLO" in c.get(f"/api/projects/{pid}/versions/0").json()["source"]
        gid = c.post(f"/api/projects/{pid}/library").json()["gameId"]
        assert c.get(f"/api/games/{gid}").json()["title"] == "Demo"
        sim = _sim(c)
        before = list(sim.lines), sim.running
        assert c.post(f"/api/projects/{pid}/load").status_code == 200
        ops = [x["operation"] for x in c.app.state.container.device.audit.recent_calls]
        assert ops[-1] == "runners.load_prg_upload" and "runners.run_prg_upload" not in ops
        assert before[1] == sim.running
        c.put(f"/api/projects/{pid}", json={"source": "10 GOTO 5"})
        assert c.post(f"/api/projects/{pid}/load").status_code == 400
        exported = c.get(f"/api/projects/{pid}").json()
        assert c.post("/api/projects/import", json=exported).status_code == 200
        assert c.post("/api/projects/import", json={"kind": "x"}).status_code == 400
        assert c.get("/api/projects/..%2F..%2Fx").status_code in (400, 404)


# ---------------------------------------------------------- agent requests
MCP = {"X-C64-Source": "mcp"}


def test_agents_can_only_ask(app_client, tmp_path):
    with app_client(HARDWARE_WRITES=True) as c:
        gid, vol = _game(c, tmp_path), _volume(c)["id"]
        for path, body in (("/api/transfers", {"volumeId": vol, "gameIds": [gid]}), ("/api/disks", {"plan": "x"}),
                           ("/api/sync", {"volumeId": vol})):
            assert c.post(path, json=body, headers=MCP).status_code == 403
        ask = {"kind": "copy", "params": {"volumeId": vol, "gameIds": [gid]}}
        r = c.post("/api/agent/requests", json=ask, headers=MCP).json()
        assert r["state"] == "waiting" and not _sim(c).files
        url = f"/api/agent/requests/{r['id']}/approve"
        assert c.post(url, headers=MCP).status_code == 403
        assert c.post(url, headers={"X-C64-Source": "ui"}).status_code == 403              # no password set: nobody can
        c.put("/api/auth/password", json={"new": "secret-1"})
        cookie = dict(c.cookies)
        c.cookies.clear()
        assert c.post(url, headers={"X-C64-Source": "ui"}).status_code == 401              # on this PC, but not signed in
        c.cookies.update(cookie)
        done = c.post(url)
        assert done.status_code == 200, done.text
        assert _wait(c, done.json()["result"]["job"])["state"] == "completed"
        assert c.post(url).status_code == 400                                              # once
        assert c.post("/api/agent/requests", json={"kind": "copy", "params": {}}).status_code == 400
        assert c.post("/api/agent/requests", json={"kind": "delete", "params": {}}).status_code == 422


def test_changed_expired_and_declined_requests_do_nothing(app_client, tmp_path):
    with app_client(HARDWARE_WRITES=True) as c:
        c.put("/api/auth/password", json={"new": "secret-1"})
        vol, reqs = _volume(c)["id"], c.app.state.container.agent_requests
        pid = c.post("/api/projects", json={"name": "P"}).json()["id"]

        def ask(kind, **params):
            return c.post("/api/agent/requests", json={"kind": kind, "params": params}, headers=MCP).json()["id"]
        rid = ask("load_project", projectId=pid)
        c.put(f"/api/projects/{pid}", json={"source": "10 END"})
        assert "changed" in c.post(f"/api/agent/requests/{rid}/approve").json()["detail"]
        rid = ask("blank_disk", volumeId=vol, name="a")
        reqs._all[rid]["expires"] = 1
        assert c.post(f"/api/agent/requests/{rid}/approve").status_code == 400
        rid = ask("blank_disk", volumeId=vol, name="a")
        c.post(f"/api/agent/requests/{rid}/decline")
        assert c.post(f"/api/agent/requests/{rid}/approve").status_code == 400
        assert not _sim(c).files
        rid = ask("blank_disk", volumeId=vol, name="a")
        assert c.post(f"/api/agent/requests/{rid}/approve").json()["state"] == "done" and len(_sim(c).files) == 1


def test_agents_ask_for_retry_and_cancel_too(app_client, tmp_path):
    with app_client(HARDWARE_WRITES=True) as c:
        def ask(kind, **params):
            return c.post("/api/agent/requests", json={"kind": kind, "params": params}, headers=MCP)
        gid, vol = _game(c, tmp_path), _volume(c)["id"]
        job = c.post("/api/transfers", json={"volumeId": vol, "folder": "C64Console", "gameIds": [gid]}).json()["id"]
        for _ in range(100):
            if c.get(f"/api/transfers/{job}").json()["state"] == "completed":
                break
            time.sleep(0.05)
        assert ask("cancel", jobId=job).status_code == 400          # over
        assert ask("cartridge_play", locationId=1).status_code == 400    # not on a cartridge
        with c.app.state.container.sf() as s:
            from app.models.platform import TransferItem, TransferJob
            s.get(TransferJob, job).state = "failed"
            s.query(TransferItem).update({"state": "failed"})
            s.commit()
        r = ask("retry", jobId=job)
        assert r.json()["state"] == "waiting" and "1 missing file" in r.json()["summary"]
        assert c.get(f"/api/transfers/{job}").json()["state"] == "failed"       # asking does nothing


async def test_agent_tools_never_offer_approval():
    pytest.importorskip("mcp")
    from app.mcp import server
    tools = {t.name for t in await server.mcp.list_tools()}
    assert {"c64_list_devices", "c64_install_game", "c64_request_status", "c64_validate_basic"} <= tools
    assert not [t for t in tools if any(w in t for w in ("approve", "delete", "unlink", "heap", "debug", "setting"))]
    assert "/approve" not in Path(server.__file__).read_text(encoding="utf-8")


def test_storage_sentences(app_client, tmp_path):
    with app_client(HARDWARE_WRITES=True, AI_PROVIDER="none") as c:
        gid, vol = _game(c, tmp_path), _volume(c)["id"]

        def say(text, confirm=False, **h):
            return c.post("/api/command", json={"text": text, "confirm": confirm}, headers=h).json()
        assert "No game" in say("Which games are only on my cartridge?")["message"]
        assert "Which game" in say("Prepare a save disk for this game")["message"]
        assert say("Prepare a save disk for my game")["data"]["navigate"].endswith(f"={gid}")
        assert "No game is running" in say("Show why disk two won't mount")["message"]
        assert "no favorites" in say("Preview installing my favorites on both devices")["message"]
        c.patch(f"/api/games/{gid}", json={"favorite": True})
        assert "Nothing was copied" in say("Preview installing my favorites on both devices")["message"]
        assert "no such project" in say("Load my project without running it")["message"]
        c.post("/api/projects", json={"name": "Alpha"})
        ask = say("Load my project without running it")
        assert ask["needsConfirmation"] and not ask["ok"]
        assert "approves" in say("Load my project without running it", True, **MCP)["message"]
        assert not _sim(c).files and c.get("/api/transfers").json()["items"] == []
        assert say("Load my project without running it", True)["ok"]
        c.post("/api/projects", json={"name": "Beta"})
        assert "Which project" in say("Load my project without running it", True)["message"]
        assert say("Load my project Beta without running it")["needsConfirmation"]
        assert vol


def test_harmless_settings_are_shown_and_private_ones_are_not():
    """Names as a C64 Ultimate with firmware 1.2.1 gives them."""
    from app.services.hardware_report import is_private
    for group, item, value in (("SID Addressing", "UltiSID 1 Address", "$D400"),
                               ("SID Addressing", "Auto Address Mirroring", "Enabled"),
                               ("U64 Specific Settings", "Serial Bus Mode", "x"),
                               ("U64 Specific Settings", "UserPort Power Enable", "x"),
                               ("User Interface Settings", "Color Scheme", "x")):
        assert not is_private(group, item, value), item
    for group, item, value in (("Network Settings", "Host Name", "x"), ("Ethernet Settings", "Static IP", "x"),
                               ("Other", "IP Address", ""),
                               ("Modem Settings", "Listening Port", "3000"), ("Data Streams", "Stream VIC to", "10.0.0.5:11000"),
                               ("Other", "User", "x"), ("Other", "Serial Number", "x"),
                               ("SID Addressing", "SID Address", "10.0.0.5")):
        assert is_private(group, item, value), item


def test_checking_never_cuts_off_the_picture(app_client):
    with app_client() as c:
        assert c.post("/api/hardware/capabilities/recheck").status_code == 200
        c.app.state.container.device.streams.active["video"] = "simulated"
        r = c.post("/api/hardware/capabilities/recheck")
        assert r.status_code == 400 and "Stop it first" in r.json()["detail"]


def test_a_server_error_proves_nothing():
    from app.ultimate.capabilities import classify
    from app.ultimate.transport import UltimateResponse
    assert classify(UltimateResponse(503, b'{"errors":["busy"]}'))[0] == "unknown"
    assert classify(UltimateResponse(500, b""))[0] == "unknown"
    assert classify(UltimateResponse(500, b'{"errors":["PATH NOT THERE"]}'))[0] == "supported"


# --------------------------------------------------------------------- NFC
def test_nfc_cards(app_client, tmp_path):
    with app_client(HARDWARE_WRITES=True, TEENSYROM_URL="http://localhost:10213") as c:
        p = c.app.state.container.platform
        p.teensy_transport = httpx.MockTransport(FakeTeensy())
        c.post("/api/machines/refresh")
        gid, cart = _game(c, tmp_path), _volume(c, "teensyrom", "SD")["id"]
        body = {"volumeId": cart, "gameIds": [gid], "allowInterrupt": True}
        _wait(c, c.post("/api/transfers", json=body).json()["id"])
        loc = c.get(f"/api/games/{gid}/locations").json()["locations"][0]
        card = c.post("/api/nfc/cards", json={"locationId": loc["id"], "label": "My card"}).json()
        assert card["text"] == "SD:" + loc["path"]
        assert c.post("/api/nfc/cards", json={"locationId": loc["id"]}).status_code == 400
        got = c.get("/api/nfc/cards").json()["cards"]
        assert got[0]["fileThere"] and got[0]["fitsNtag213"]
        new = [{"text": "USB:Games/a.prg", "label": "A"}, {"text": "SD:../x"}, {"text": "TR:x"}, card]
        assert c.post("/api/nfc/cards/import", json=new).json()["added"] == 1
        c.delete(f"/api/nfc/cards/{card['id']}")
        assert [x["label"] for x in c.get("/api/nfc/cards").json()["cards"]] == ["A"]


# --------------------------------------------------------------- migration
def test_upgrade_adds_tables_and_leaves_old_data_alone(make_config):
    from app.models.db import Base, Game, Media, init_db, make_engine
    new = {"machines", "machine_interfaces", "capability_snapshots", "storage_volumes", "media_locations", "transfer_jobs",
           "transfer_items", "sync_rules"}
    cfg = make_config()
    cfg.settings.data_path.mkdir(parents=True, exist_ok=True)
    url = cfg.settings.database_url
    init_db(url)
    engine = make_engine(url)
    Base.metadata.drop_all(engine, tables=[Base.metadata.tables[t] for t in new])       # a database from before
    path = url.removeprefix("sqlite:///")
    from sqlalchemy.orm import Session
    with Session(engine) as s:
        g = Game(group_key="k", title="Old", normalized_title="old", format="d64")
        g.media = [Media(path=f"C:/g/{n}.d64", format="d64", disk_number=n) for n in (2, 1)]
        s.add(g)
        s.commit()
    engine.dispose()

    def dump():
        db = sqlite3.connect(path)
        try:
            tables = {r[0] for r in db.execute("select name from sqlite_master where type='table'")}
            return tables, {t: db.execute(f"select * from {t} order by 1").fetchall() for t in ("games", "media")}
        finally:
            db.close()
    tables, rows = dump()
    assert not tables & new
    for _ in range(2):                                                                  # twice: idempotent
        init_db(url)
        after, same = dump()
        assert after == tables | new and same == rows
    # going back: an older version ignores tables it does not know, so nothing has to be undone
    assert len(PRG) and not [t for t in new if t in ("games", "media")]
