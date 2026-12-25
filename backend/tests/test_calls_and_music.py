"""Bulletin boards and music (feature matrix J and K). Every board and every tune is made up."""

import asyncio
import json
import struct

import pytest
from test_bbs import ORIGIN, MockBoard, _approved_board, _dialer, _recv_until, _resolver, _wire
from test_bbs import FakeC64 as FakeTerminal
from test_jukebox import CATALOG, _fake_catalog, make_sid

from app.library.scanner import scan_root
from app.services import bbs_net
from app.services.bbs_dial import DialError
from app.services.bbs_sources import parse_oasis, parse_syncterm, parse_tbg_csv
from app.services.jukebox import parse_psid, year_in


# ------------------------------------------------------------------ J
def test_no_board_is_contacted_without_a_yes(app_client):
    with app_client() as c:
        bbs = c.app.state.container.bbs
        _approved_board(bbs)
        asked = []

        async def opener(ip, port):
            asked.append(ip)
            raise ConnectionRefusedError

        bbs.resolver, bbs.opener = _resolver(["93.184.216.34"]), opener
        assert asyncio.run(bbs.check_due(spacing=0)) == {"checked": 0, "off": True} and asked == []
        jobs = {j["id"]: j for j in c.get("/api/scheduler").json()["jobs"]} if c.get("/api/scheduler").status_code == 200 else {}
        for j in ("bbs-checks", "bbs-art"):
            assert not jobs or "yes" in str(jobs[j])
        c.app.state.container.settings.BBS_CHECKS = True
        assert asyncio.run(bbs.check_due(spacing=0))["checked"] == 1 and asked == ["93.184.216.34"]


@pytest.mark.parametrize(
    "error,step,words",
    [
        ("name", "name", "not known on the internet"),
        (ConnectionRefusedError(), "refused", "no board answers on this port"),
        (TimeoutError(), "silent", "Nothing answered"),
    ],
)
def test_each_failure_is_explained_differently_and_noted(app_client, error, step, words):
    with app_client() as c:
        bbs = c.app.state.container.bbs
        bid = _approved_board(bbs)

        async def nowhere(host, port):
            raise OSError("unknown name")

        async def opener(ip, port):
            raise error

        bbs.resolver, bbs.opener = (nowhere if error == "name" else _resolver(["93.184.216.34"])), opener
        with c.websocket_connect(f"/ws/bbs/{bid}", headers=ORIGIN) as ws:
            ws.receive_text()
            got = json.loads(ws.receive_text())
        assert got["step"] == step and words in got["detail"]
        call = c.get("/api/bbs/calls").json()["calls"][0]
        assert call["name"] == "Mock" and call["result"] in ("name not found", "refused", "no answer")


def test_calls_are_kept_per_person_without_what_was_typed(app_client):
    with app_client() as c:
        bbs, mock = c.app.state.container.bbs, MockBoard()
        bid = _approved_board(bbs)
        _wire(bbs, mock)
        with c.websocket_connect(f"/ws/bbs/{bid}?mode=ansi", headers=ORIGIN) as ws:
            _recv_until(ws, b"WELCOME")
            ws.send_bytes(b"hi SECRETWORD\r")
            _recv_until(ws, b"hi\r\n")
        assert mock.closed.wait(5)
        calls = c.get("/api/bbs/calls").json()["calls"]
        assert len(calls) == 1 and calls[0]["way"] == "browser" and "SECRETWORD" not in json.dumps(calls)
        other = c.post("/api/profiles", json={"name": "Kim"}).json()["id"]
        assert c.get("/api/bbs/calls", headers={"X-C64-Profile": str(other)}).json()["calls"] == []
        assert c.delete("/api/bbs/calls").json()["removed"] == 1 and c.get("/api/bbs/calls").json()["calls"] == []


def test_bad_rows_of_a_list_are_counted():
    rows = parse_tbg_csv(
        "bbsName,TelnetAddress,bbsPort\nGood,a.example.org,\nHigh,b.example.org,99999\nZero,c.example.org,0\n"
        "Text,d.example.org,abc\nBad host,not a host!,23\nLong,e.example.org,23,extra,more\n",
        "u",
    )
    assert [r.name for r in rows] == ["Good", "Long"] and rows.skipped == 4
    got = parse_syncterm("[A]\n\tAddress=a.example.org\n\tPort=70000\n[B]\n\tAddress=b.example.org\n[S]\n\tConnectionType=ssh\n")
    assert len(got) == 1 and got.skipped == 1  # another kind of connection is not a bad row
    page = (
        '<table class="tablepress"><td class="column-1">BBS</td><td class="column-2">X</td>'
        '<td class="column-1">Telnet</td><td class="column-2">x.example.org:99999</td></table>'
    )
    assert parse_oasis(page).skipped == 1


def test_hang_up_only_types_into_the_terminal_program():
    fake = FakeTerminal()
    d = _dialer(fake)
    d.c.launcher.session.game_id = 7  # a game runs now
    with pytest.raises(DialError, match="nothing was typed"):
        asyncio.run(d.hang_up())
    d.c.launcher.session.game_id, d.busy = 21, True
    with pytest.raises(DialError, match="dialing"):
        asyncio.run(d.hang_up())
    d.busy, d.c.device.simulator = False, object()
    with pytest.raises(DialError):
        asyncio.run(d.hang_up())
    assert fake.typed == []


def test_steps_of_a_refusal():
    async def no(host, port):
        raise OSError

    with pytest.raises(bbs_net.DestinationError) as e:
        asyncio.run(bbs_net.resolve_destination("x.example.org", 23, no))
    assert e.value.step == "name"
    with pytest.raises(bbs_net.DestinationError) as e:
        asyncio.run(bbs_net.resolve_destination("x.example.org", 23, _resolver(["10.0.0.1"])))
    assert e.value.step == "private"


# ------------------------------------------------------------------ K
def chip_sid(title, chip, released="1987 Made Here", author="Our Own"):
    data = bytearray(make_sid(title, author, released))
    data[0x76:0x78] = struct.pack(">H", {"6581": 0b010100, "8580": 0b101000, None: 0}[chip])
    return bytes(data)


def _own(c, tmp_path):
    folder = tmp_path / "tunes"
    folder.mkdir()
    for name, chip, year in (("Old", "6581", 1985), ("New", "8580", 1993), ("Plain", None, 1990)):
        (folder / f"{name}.sid").write_bytes(chip_sid(f"{name} Tune", chip, f"{year} Made Here"))
    with c.app.state.container.sf() as s:
        scan_root(s, str(folder))
        s.commit()


def test_the_header_says_which_chip():
    assert parse_psid(chip_sid("A", "8580"))["chip"] == "8580" and parse_psid(chip_sid("A", "6581"))["clock"] == "PAL"
    assert parse_psid(chip_sid("A", None))["chip"] is None and year_in("198? Someone") is None


def test_own_files_are_found_by_chip_and_year_and_play(app_client, tmp_path):
    with app_client() as c:  # no online catalog at all
        _own(c, tmp_path)

        def find(**q):
            return [t["title"] for t in c.get("/api/jukebox/search", params=q).json()["tunes"]]

        assert find(own=True) == ["New Tune", "Old Tune", "Plain Tune"] and find(q="old") == ["Old Tune"]
        assert find(chip="6581") == ["Old Tune"] and find(chip="8580", own=True) == ["New Tune"]
        assert find(first=1986, last=1991) == ["Plain Tune"]
        tune = c.get("/api/jukebox/search", params={"q": "Old"}).json()["tunes"][0]
        r = c.post("/api/jukebox/play", json={"id": tune["id"], "category": 0}).json()
        assert r["track"]["title"] == "Old Tune" and r["track"]["chip"] == "6581"
        for bad in ("99999", "abc"):
            assert c.post("/api/jukebox/play", json={"id": bad, "category": 0}).status_code == 404


def test_lists_keep_their_order_and_belong_to_one_person(app_client):
    with app_client() as c:
        fav, queue = c.get("/api/jukebox/lists").json()["lists"]
        assert (fav["kind"], queue["kind"]) == ("favorites", "queue")
        tunes = [{"id": str(n), "category": 18, "title": f"T{n}", "url": "http://x"} for n in range(3)]
        for t in [*tunes, tunes[0]]:
            got = c.post(f"/api/jukebox/lists/{fav['id']}/tune", json={"tune": t}).json()
        assert [t["title"] for t in got["tracks"]] == ["T0", "T1", "T2"] and "url" not in got["tracks"][0]
        c.put(f"/api/jukebox/lists/{fav['id']}", json={"tracks": got["tracks"][::-1]})
        assert [t["title"] for t in c.get("/api/jukebox/lists").json()["lists"][0]["tracks"]] == ["T2", "T1", "T0"]
        c.post(f"/api/jukebox/lists/{fav['id']}/tune", json={"tune": tunes[1], "on": False})
        assert len(c.get("/api/jukebox/lists").json()["lists"][0]["tracks"]) == 2
        mine = c.post("/api/jukebox/lists", json={"name": "Evening"}).json()
        other = {"X-C64-Profile": str(c.post("/api/profiles", json={"name": "Kim"}).json()["id"])}
        assert all(not x["tracks"] for x in c.get("/api/jukebox/lists", headers=other).json()["lists"])
        assert c.delete(f"/api/jukebox/lists/{mine['id']}", headers=other).status_code == 404
        assert c.put(f"/api/jukebox/lists/{mine['id']}", json={"tracks": [{"id": "../x", "category": 18}]}).status_code == 400
        assert c.delete(f"/api/jukebox/lists/{mine['id']}").json() == {"ok": True}


def test_a_list_never_ends_what_another_person_started(app_client, monkeypatch, tmp_path):
    with app_client(**CATALOG) as c:
        _fake_catalog(c, monkeypatch)
        first = c.post("/api/jukebox/play", json={"id": "100", "category": 18}).json()["track"]
        assert c.get("/api/jukebox/status").json()["nowPlaying"]["mine"]
        follow = c.post("/api/jukebox/play", json={"id": "100", "category": 18, "after": first["turn"]}).json()["track"]
        old_page = c.post("/api/jukebox/play", json={"id": "100", "category": 18, "after": first["turn"]})
        assert old_page.status_code == 409 and "Something else" in old_page.json()["detail"]
        dev = c.app.state.container.device
        c.portal.call(dev.client.run_prg_upload, b"\x01\x08\x00\x00")  # somebody starts a program
        assert c.get("/api/jukebox/status").json()["nowPlaying"] is None
        assert c.post("/api/jukebox/play", json={"id": "100", "category": 18, "after": follow["turn"]}).status_code == 409
        stop = c.post("/api/jukebox/stop")  # and stopping doesn't reset it
        assert stop.status_code == 409 and "not reset" in stop.json()["detail"]


def test_history_is_personal(app_client, monkeypatch):
    with app_client(**CATALOG) as c:
        _fake_catalog(c, monkeypatch)
        c.post("/api/jukebox/play", json={"id": "100", "category": 18})
        other = {"X-C64-Profile": str(c.post("/api/profiles", json={"name": "Kim"}).json()["id"])}
        assert c.get("/api/jukebox/history", headers=other).json()["plays"] == []
        assert c.delete("/api/jukebox/history", headers=other).json()["removed"] == 0
        assert len(c.get("/api/jukebox/history").json()["plays"]) == 1
        assert c.delete("/api/jukebox/history").json()["removed"] == 1
