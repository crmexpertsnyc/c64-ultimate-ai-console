"""Shared results, challenges, NFC cards and shared actions (feature matrix M, N, O). Every game, card and person is made up."""

import copy
import io
import json
import time

import httpx
import pytest
from PIL import Image
from test_hardware_studio_agents import MCP, FakeTeensy, _game, _volume, _wait

from app.library.formats import FITS
from app.library.scanner import LIBRARY_EXTENSIONS
from app.models.compat import CompatEntry
from app.services.community import plain

SHA = "ab" * 32


def _entry(c, sha, **kw):
    base = {"title": "Orbit Runner", "kind": "hardware", "worked": True, "product": "C64 Ultimate", "firmware": "1.2.1",
            "method": "run_prg", "format": "prg"}  # fmt: skip
    return c.app.state.container.compat.add(sha256=sha, **{**base, **kw})


def _sha(c, gid):
    return c.get(f"/api/games/{gid}/compat").json()["sha256"]


def _result(i, sha=SHA, **kw):
    return {"id": f"{i:016x}", "sha256": sha, "title": "Orbit Runner", "worked": True, "kind": "hardware", "month": "2026-11",
            "product": "C64 Ultimate", "firmware": "1.2.1", **kw}  # fmt: skip


def _doc(*rows):
    return {"format": "retropilot-results", "version": 1, "results": list(rows)}


# ------------------------------------------------------------------ M
@pytest.mark.parametrize(
    "text",
    [
        r"see C:\Users\Sam\games\x.prg",
        "at /home/sam/x",
        "mail sam@example.com",
        "http://192.168.1.4/x",
        "c64 is 192.168.1.4:80",
        "host c64u.local",
        "password: hunter22",
        "key sk-abcdefghijkl",
        r"\\nas\games\x",
        "/USB2/Games/x.d64",
    ],
)
def test_private_things_never_leave_in_a_note(text):
    got = plain(text, 300)
    assert "…" in got
    for bad in ("Sam", "sam", "192.168", "hunter22", "abcdefghijkl", "c64u.local", "Games", "games"):
        assert bad not in got


def test_shared_file_holds_only_what_is_shown(app_client, tmp_path):
    with app_client() as c:
        gid = _game(c, tmp_path)
        sha = _sha(c, gid)
        _entry(c, sha, note=r"Fine from C:\Users\Sam\x.prg", setup={"Network Settings": {"Host Name": "secret-host"}},
               settings={"Drive A Settings": {"Drive Type": "1571"},
                         "Network Settings": {"Password": "secret-word"}})  # fmt: skip
        _entry(c, sha, note="again")  # the same outcome twice is one line
        _entry(c, sha, worked=False, kind="community", source="Shared results 9")  # others' results are not passed on as mine
        doc = c.get("/api/community/share").json()
        assert len(doc["results"]) == 1 and "note" not in doc["results"][0]
        text = json.dumps(c.get("/api/community/share?notes=true").json())
        for bad in ("Sam", "secret", "Users", "Network", str(tmp_path)):
            assert bad not in text
        doc = c.get(f"/api/community/share?gameId={gid}").json()
        assert set(doc["results"][0]) <= {"id", "sha256", "title", "worked", "product", "firmware", "method", "format", "kind",
                                          "month", "needs", "note"}  # fmt: skip
        assert c.get("/api/community/share").json() == c.get("/api/community/share").json()  # the same number every time


def test_shared_results_wait_count_once_and_can_be_undone(app_client, tmp_path):
    with app_client() as c:
        gid = _game(c, tmp_path)
        sha = _sha(c, gid)
        doc = _doc(
            _result(1, sha, needs=["Drive Type: 1571"], note="Works <b>well</b>, see http://evil.example/x"),
            _result(1, sha),  # the same line again
            _result(2, sha),  # another number, but nothing new
            _result(3, sha, worked=False, firmware="1.1.0"),
            {"id": "x", "sha256": "../../etc"},
        )
        got = c.post("/api/community/shared?name=Forum", json=doc).json()
        assert got["count"] == 2 and got["leftOut"] == {"double": 2, "unreadable": 1} and got["state"] == "waiting"
        assert c.get(f"/api/games/{gid}/numbers").json()["others"]["of"] == 0  # waiting: counts for nothing
        assert c.post("/api/community/shared", json=doc).json()["already"] is True
        url = f"/api/community/shared/{got['id']}"
        assert c.post(url, json={"use": True}, headers=MCP).status_code == 403
        assert c.post(url, json={"use": True}).json()["state"] == "used"
        assert c.post(url, json={"use": True}).status_code == 400
        n = c.get(f"/api/games/{gid}/numbers").json()
        assert n["others"] == {"worked": 1, "of": 2, "files": 1} and n["here"]["of"] == 0
        assert "from 1 shared file (few results)" in n["text"] and "On this console" not in n["text"]
        look = c.get(f"/api/games/{gid}/compat").json()
        assert (
            look["recommended"] == {} and look["changes"] == [] and look["verdict"] in ("mixed", "worked")
        )  # words, no settings
        assert "evil.example" not in json.dumps(look) and "Drive Type: 1571" in json.dumps(look)
        assert c.get("/api/community/share").json()["results"] == []
        assert c.delete(url).json()["state"] == "undone"
        assert c.get(f"/api/games/{gid}/numbers").json()["others"]["of"] == 0


def test_own_results_outrank_shared_ones_and_advice_can_conflict(app_client, tmp_path):
    with app_client() as c:
        gid = _game(c, tmp_path)
        sha = _sha(c, gid)
        bid = c.post("/api/community/shared", json=_doc(_result(1, sha, worked=False))).json()["id"]
        c.post(f"/api/community/shared/{bid}", json={"use": True})
        assert c.get(f"/api/games/{gid}/compat").json()["verdict"] == "failed"
        _entry(c, sha)
        look = c.get(f"/api/games/{gid}/compat").json()
        assert look["verdict"] == "worked" and look["disagreement"] is True


@pytest.mark.parametrize(
    "doc,words",
    [
        ([], "not a file"),
        ({"format": "other"}, "not a file"),
        ({"format": "retropilot-results", "version": 2, "results": []}, "another version"),
        (_doc(), "no usable"),
        (_doc(*[_result(i) for i in range(501)]), "up to 500"),
        (_doc({**_result(1), "month": "2026-13"}), "no usable"),
    ],
)
def test_bad_files_are_refused_in_words(app_client, doc, words):
    with app_client() as c:
        r = c.post("/api/community/shared", json=doc)
        assert r.status_code == 400 and words in r.json()["detail"]
        assert c.post("/api/community/shared", content=b"[" * 200_000).status_code == 400
        assert c.post("/api/community/shared", content=b" " * 1_000_001).status_code == 413


def test_exchange_point_is_off_then_limited_and_revocable(app_client):
    with app_client() as c:
        for method, url in (("GET", ""), ("POST", ""), ("DELETE", "/1?receipt=x")):
            assert c.request(method, f"/api/exchange/v1/results{url}", json=_doc(_result(1))).status_code == 404
        c.app.state.container.settings.EXCHANGE_POINT = True
        got = c.post("/api/exchange/v1/results", json=_doc(_result(1)))
        assert got.status_code == 202 and "results" not in got.json()
        got = got.json()
        assert c.get("/api/exchange/v1/results").json()["results"] == []  # nobody said yes yet
        c.post(f"/api/community/shared/{got['id']}", json={"use": True})
        assert len(c.get("/api/exchange/v1/results").json()["results"]) == 1
        again = c.post("/api/exchange/v1/results", json=_doc(_result(1))).json()  # a retry: the same file, no new receipt
        assert again["already"] and "receipt" not in again
        assert c.delete(f"/api/exchange/v1/results/{got['id']}?receipt=wrong").status_code == 404
        assert c.delete(f"/api/exchange/v1/results/{got['id']}?receipt={got['receipt']}").json()["state"] == "undone"
        assert c.get("/api/exchange/v1/results").json()["results"] == []
        codes = [c.post("/api/exchange/v1/results", json=_doc(_result(i))).status_code for i in range(10, 20)]
        assert codes[-1] == 429 and codes[0] == 202


def test_an_agent_cannot_turn_the_exchange_point_on(app_client):
    with app_client() as c:
        r = c.put("/api/settings", json={"EXCHANGE_POINT": True}, headers=MCP)
        assert r.status_code in (403, 405) and c.get("/api/exchange/v1/results").status_code == 404


def test_challenge_is_won_by_the_best_score_read_from_the_screen(app_client, tmp_path):
    with app_client() as c:
        gid = _game(c, tmp_path)
        second = c.post("/api/profiles", json={"name": "Robin"}).json()
        pid = second.get("id") or next(p["id"] for p in c.get("/api/profiles").json()["profiles"] if p["name"] == "Robin")
        play = c.app.state.container.achievements.progress

        def score(n, person):
            from app.profiles import current_profile

            token = current_profile.set(person)
            try:
                for _ in range(2):
                    play(gid, {"mode": "text", "rows": [f"SCORE {n}"], "rawRows": []}, source="browser")
            finally:
                current_profile.reset(token)

        score(9000, 1)  # before it started: does not count, though it stays this person's best
        ch = c.post("/api/challenges", json={"gameId": gid, "days": 3}).json()
        assert c.post("/api/challenges", json={"gameId": gid}).status_code == 400
        score(500, 1)
        score(700, pid)
        score(600, pid)
        got = c.get(f"/api/challenges?gameId={gid}").json()["items"][0]
        assert [(b["name"], b["value"]) for b in got["board"]][0] == ("Robin", 700) and got["board"][1]["value"] == 500
        assert got["winner"] is None and not got["over"]
        assert c.delete(f"/api/challenges/{ch['id']}", headers={"X-C64-Profile": str(pid)}).status_code == 404  # not Robin's
        c.delete(f"/api/challenges/{ch['id']}")
        score(5000, 1)  # after the end
        got = c.get("/api/challenges").json()["items"][0]
        assert got["over"] and got["winner"] == "Robin" and got["board"][0]["value"] == 700


def test_reviews_are_per_person(app_client, tmp_path):
    with app_client() as c:
        gid = _game(c, tmp_path)
        c.post("/api/profiles", json={"name": "Robin"})
        pid = next(p["id"] for p in c.get("/api/profiles").json()["profiles"] if p["name"] == "Robin")
        url, robin = f"/api/games/{gid}/reviews", {"X-C64-Profile": str(pid)}
        c.put(url, json={"text": "Great music"})
        c.put(url, json={"text": "Too hard"}, headers=robin)
        got = c.put(url, json={"text": "Great music, short"}).json()["items"]
        assert sorted((r["text"], r["mine"]) for r in got) == [("Great music, short", True), ("Too hard", False)]
        assert [r["text"] for r in c.put(url, json={"text": " "}).json()["items"]] == ["Too hard"]


# ------------------------------------------------------------------ N
def _cards(c, tmp_path):
    p = c.app.state.container.platform
    p.teensy_transport = httpx.MockTransport(FakeTeensy())
    c.post("/api/machines/refresh")
    gid, cart = _game(c, tmp_path), _volume(c, "teensyrom", "SD")["id"]
    _wait(c, c.post("/api/transfers", json={"volumeId": cart, "gameIds": [gid], "allowInterrupt": True}).json()["id"])
    loc = c.get(f"/api/games/{gid}/locations").json()["locations"][0]
    return gid, loc, c.post("/api/nfc/cards", json={"locationId": loc["id"], "label": "Orbit"}).json()


TEENSY = {"HARDWARE_WRITES": True, "TEENSYROM_URL": "http://localhost:10213"}


def test_a_damaged_card_list_is_never_overwritten(app_client, tmp_path):
    with app_client(**TEENSY) as c:
        _, loc, card = _cards(c, tmp_path)
        file = c.app.state.container.settings.data_path / "nfc-cards.json"
        file.write_text('[{"id": 1, "text"', encoding="utf-8")
        got = c.get("/api/nfc/cards").json()
        assert got["cards"] == [] and "can't be read" in got["damaged"]
        assert c.post("/api/nfc/cards", json={"locationId": loc["id"]}).status_code == 400
        assert c.post("/api/nfc/cards/import", json=[card]).status_code == 400
        assert c.delete("/api/nfc/cards/1").status_code == 400
        assert file.read_text(encoding="utf-8") == '[{"id": 1, "text"'
        kept = c.post("/api/nfc/cards/start-new").json()["kept"]
        assert (file.parent / kept).read_text(encoding="utf-8").startswith("[{")
        assert c.post("/api/nfc/cards/import", json=[card]).json()["added"] == 1
        assert c.post("/api/nfc/cards/start-new").status_code == 400


def test_import_finds_the_game_and_capitals_make_no_second_card(app_client, tmp_path):
    with app_client(**TEENSY) as c:
        gid, loc, card = _cards(c, tmp_path)
        assert c.post("/api/nfc/cards/import", json=[{"text": card["text"].upper(), "label": "x"}]).json()["added"] == 0
        c.delete(f"/api/nfc/cards/{card['id']}")
        assert c.post("/api/nfc/cards/import", json=[{**card, "gameId": 999}]).json()["added"] == 1
        got = c.get("/api/nfc/cards").json()["cards"][0]
        assert got["gameId"] == gid and got["locationId"] == loc["id"] and got["fileThere"]


def test_trial_scan_and_tap(app_client, tmp_path):
    with app_client(**TEENSY) as c:
        gid, loc, card = _cards(c, tmp_path)
        started = []

        async def cartridge(location_id, source):
            started.append(location_id)

        c.app.state.container.platform.launch_cartridge = cartridge
        got = c.post("/api/nfc/scan", json={"text": card["text"]}).json()
        assert got["known"] and [w["how"] for w in got["ways"]] == ["teensyrom", "c64u"] and started == []
        for bad in ("http://evil.example/a.prg", "SD:../../x", "TR:x", "POKE 53280,0", "", "SD:Games/unknown.prg"):
            r = c.post("/api/nfc/tap", json={"text": bad}).json()
            assert r["known"] is False and r["started"] is False
        assert started == []
        assert c.post("/api/nfc/tap", json={"text": card["text"]}, headers=MCP).status_code == 403
        assert c.post("/api/nfc/tap", json={"text": card["text"]}).json()["started"] is True
        assert c.post("/api/nfc/tap", json={"text": card["text"]}).json()["started"] is False  # still on the reader
        assert started == [loc["id"]]


def test_card_for_a_missing_file_is_repaired_by_hand(app_client, tmp_path):
    with app_client(**TEENSY) as c:
        gid, loc, card = _cards(c, tmp_path)
        name = card["text"].rpartition("/")[2]
        c.delete(f"/api/nfc/cards/{card['id']}")
        c.post("/api/nfc/cards/import", json=[{"text": f"SD:Old folder/{name}", "label": "Orbit"}])
        old = c.get("/api/nfc/cards").json()["cards"][0]
        assert old["fileThere"] is False and old["instead"] == [{"locationId": loc["id"], "text": card["text"]}]
        assert c.post("/api/nfc/tap", json={"text": old["text"]}).json()["started"] is False
        c.post(f"/api/nfc/cards/{old['id']}/check", json={"text": old["text"]})
        new = c.patch(f"/api/nfc/cards/{old['id']}", json={"locationId": loc["id"]}).json()
        assert new["text"] == card["text"] and new["gameId"] == gid and new["fileThere"] and "checkedAt" not in new


def test_read_back_shows_the_difference(app_client, tmp_path):
    with app_client(**TEENSY) as c:
        _, _, card = _cards(c, tmp_path)
        url = f"/api/nfc/cards/{card['id']}/check"
        short = c.post(url, json={"text": card["text"][:-2]}).json()
        assert short["same"] is False and short["at"] == len(card["text"]) - 2 and short["want"] == card["text"]
        assert "capitals" in c.post(url, json={"text": card["text"].swapcase()}).json()["message"]
        assert c.post(url, json={"text": card["text"]}).json()["same"] is True
        assert c.get("/api/nfc/cards").json()["cards"][0]["checkedAt"]


def test_card_picture_and_collection_link(app_client, tmp_path):
    with app_client(**TEENSY) as c:
        _, _, card = _cards(c, tmp_path)
        url = f"/api/nfc/cards/{card['id']}"
        buf = io.BytesIO()
        Image.new("RGB", (2000, 1000), "red").save(buf, "PNG")
        assert c.put(f"{url}/picture", content=buf.getvalue()).json()["picture"] is True
        with Image.open(io.BytesIO(c.get(f"{url}/picture").content)) as img:
            assert img.format == "JPEG" and max(img.size) == 900
        assert c.put(f"{url}/picture", content=b"<svg onload=x>").status_code == 400
        assert c.patch(url, json={"collectionId": 77}).status_code == 400
        item = c.post("/api/collection", json={"title": "Orbit box", "kind": "game"}).json()
        assert c.patch(url, json={"collectionId": item["id"]}).json()["collectionId"] == item["id"]
        assert c.put(f"{url}/picture", content=b"").json()["picture"] is False


def test_one_table_of_formats(app_client, tmp_path):
    with app_client() as c:
        table = {f["format"]: f for f in c.get("/api/formats").json()["formats"]}
        assert set(table) == set(LIBRARY_EXTENSIONS.values())  # every type the library takes is in it
        assert table["tap"] == {"format": "tap", "name": "tape recording", "c64u": False, "teensyrom": False, "browser": True}
        assert all(FITS[d] <= set(table) for d in FITS)
        _game(c, tmp_path)
        fmt = c.get("/api/library").json()["items"][0]["format"]
        for device, some in FITS.items():
            assert (c.get(f"/api/library?fits={device}").json()["total"] > 0) == (fmt in some)


# ------------------------------------------------------------------ O
@pytest.mark.parametrize(
    "said,words",
    [
        ("show the controls for {t}", "{t}"),
        ("Show my saves for {t}", "saved versions here"),
        ("known fixes", "No known fixes"),
        ("Will {t} run on my C64?", "not tried yet"),
        ("is {t} compatible", "not tried yet"),
        ("compare settings for {t}", "Nothing was changed"),
        ("stop the start", "Nothing is being started"),
    ],
)
def test_the_same_answers_by_sentence(app_client, tmp_path, said, words):
    with app_client() as c:
        gid = _game(c, tmp_path)
        title = "Orbit Runner"
        assert c.patch(f"/api/games/{gid}", json={"title": title}).status_code == 200
        for source in ("ui", "voice", "mcp"):
            r = c.post("/api/command", json={"text": said.format(t=title)}, headers={"X-C64-Source": source}).json()
            assert r["ok"] and words.format(t=title) in r["message"]


async def test_agent_tools_are_the_same_use_cases(app_client, tmp_path, monkeypatch):
    pytest.importorskip("mcp")
    from app.mcp import server

    with app_client() as c:
        gid = _game(c, tmp_path)

        async def call(method, path, json=None, params=None):
            r = c.request(method, path, json=json, params=params, headers=MCP)
            assert r.status_code < 400, r.text
            return r.json()

        monkeypatch.setattr(server, "_call", call)
        assert (await server.c64_controls(gid)) == c.get(f"/api/games/{gid}/card").json()
        look = await server.c64_compatibility(gid)
        assert look["verdict"] == "unknown" and look["numbers"]["here"]["of"] == 0
        assert (await server.c64_list_saves(gid))["versions"] == []
        assert "items" in await server.c64_find_games("games I never played")
        assert "items" in await server.c64_known_fixes()
        assert (await server.c64_cancel_start())["canceled"] is False
        assert "checks" in await server.c64_check_start(gid)
    names = {t.name for t in await server.mcp.list_tools()}
    assert not {n for n in names if any(w in n for w in ("approve", "memory", "register", "flash", "shell", "restore_now"))}


def test_requests_are_in_the_activity_list_and_can_be_withdrawn(app_client):
    with app_client(HARDWARE_WRITES=True) as c:
        ask = {"kind": "blank_disk", "params": {"volumeId": _volume(c)["id"], "name": "a"}}
        rid = c.post("/api/agent/requests", json=ask, headers=MCP).json()["id"]
        assert c.delete(f"/api/agent/requests/{rid}", headers=MCP).json()["state"] == "withdrawn"
        assert c.delete(f"/api/agent/requests/{rid}", headers=MCP).status_code == 400
        rid = c.post("/api/agent/requests", json=ask, headers=MCP).json()["id"]
        c.post(f"/api/agent/requests/{rid}/decline")
        done = [(a["operation"], a["source"]) for a in c.get("/api/audit").json()]
        for what in (("agent.ask", "mcp"), ("agent.withdraw", "mcp"), ("agent.decline", "ui")):
            assert what in done


def test_a_running_start_can_be_stopped(app_client, tmp_path):
    with app_client() as c:
        gid = _game(c, tmp_path)
        launcher = c.app.state.container.launcher
        sent = []

        async def ready(delay, timeout):
            import asyncio

            sent.append("wait")
            await asyncio.sleep(30)

        async def typed(cmd):
            sent.append(cmd)

        async def execute(job, game, media):
            await launcher._step(job, "wait for BASIC READY.", launcher._pause(job, ready(1, 1)))
            await launcher._step(job, "type LOAD", typed("LOAD"))

        launcher._execute = execute
        job = c.post(f"/api/games/{gid}/play").json()
        for _ in range(100):
            if sent:
                break
            time.sleep(0.02)
        assert c.post(f"/api/launches/{job['id']}/cancel", headers=MCP).status_code == 200
        for _ in range(100):
            now = c.get("/api/current-session").json()["job"]
            if now["status"] != "running":
                break
            time.sleep(0.02)
        assert now["status"] == "canceled" and sent == ["wait"]
        assert c.post(f"/api/launches/{job['id']}/cancel").status_code in (400, 409)
        assert c.post("/api/launches/nope/cancel").status_code == 404
        assert (c.get(f"/api/games/{gid}").json().get("playCount") or 0) == 0


def test_withdrawn_results_stay_in_the_database(app_client, tmp_path):
    with app_client() as c:
        gid = _game(c, tmp_path)
        doc = _doc(_result(1, _sha(c, gid)))
        bid = c.post("/api/community/shared", json=copy.deepcopy(doc)).json()["id"]
        c.post(f"/api/community/shared/{bid}", json={"use": True})
        c.delete(f"/api/community/shared/{bid}")
        with c.app.state.container.sf() as s:
            assert s.query(CompatEntry).filter_by(kind="community", withdrawn=True).count() == 1
        assert c.post("/api/community/shared", json=doc).json()["state"] == "waiting"  # brought in again on purpose
