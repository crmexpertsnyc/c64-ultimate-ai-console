"""Compatibility knowledge and temporary settings (matrix B), Game Doctor and firmware guidance (matrix C)."""

import pytest
from helpers import make_d64
from sqlalchemy import select

from app.library.scanner import scan_root
from app.models.db import Game
from app.services.firmware_watch import update_guide

DRIVE, U64 = "Drive A Settings", "U64 Specific Settings"


def _sim(c):
    return c.app.state.container.device.simulator


def _library(c, tmp_path, files: dict[str, bytes]) -> dict[str, int]:
    root = tmp_path / "games"
    root.mkdir(exist_ok=True)
    for name, data in files.items():
        (root / name).write_bytes(data)
    k = c.app.state.container
    with k.sf() as s:
        scan_root(s, str(root))
        return {m.path.replace("\\", "/").rsplit("/", 1)[-1]: g.id for g in s.scalars(select(Game)) for m in g.media}


def _game(c, tmp_path, name="Orbit.d64", text="ORBIT") -> int:
    return _library(c, tmp_path, {name: make_d64(text, [("GAME", b"\x01\x08" + text.encode())])})[name]


def _writes(c):
    return [x for x in c.app.state.container.audit.recent_calls if x["method"] != "GET"]


# ---------------------------------------------------------------- B: knowledge
def test_unknown_game_is_called_unknown(app_client, tmp_path):
    with app_client() as c:
        r = c.get(f"/api/games/{_game(c, tmp_path)}/compat").json()
        assert r["verdict"] == "unknown" and r["evidence"] == [] and r["changes"] == []
        assert r["canPlayAsIs"] and "not tried" in r["message"].lower()


def test_a_result_belongs_to_the_exact_file(app_client, tmp_path):
    with app_client() as c:
        a, b = _game(c, tmp_path), _game(c, tmp_path, "Orbit two.d64", "OTHER")
        r = c.post(f"/api/games/{a}/compat/result", json={"worked": True}).json()
        assert r["verdict"] == "worked" and r["evidence"][0]["kind"] == "simulator"  # never called hardware
        assert r["evidence"][0]["firmware"] and r["evidence"][0]["at"]
        assert c.get(f"/api/games/{b}/compat").json()["verdict"] == "unknown"


def test_exact_and_verified_outrank_the_rest_and_disagreement_is_shown(app_client, tmp_path):
    with app_client() as c:
        gid = _game(c, tmp_path)
        compat = c.app.state.container.compat
        sha = c.get(f"/api/games/{gid}/compat").json()["sha256"]
        compat.add(sha256=None, title="Orbit", kind="guess", worked=True, settings={U64: {"System Mode": "NTSC"}}, source="t")
        compat.add(sha256=sha, title="Orbit", kind="community", worked=True, settings={U64: {"System Mode": "NTSC"}}, source="t")
        compat.add(sha256=sha, title="Orbit", kind="hardware", worked=True, settings={U64: {"System Mode": "PAL"}}, source="t")
        r = c.get(f"/api/games/{gid}/compat").json()
        assert [e["kind"] for e in r["evidence"]] == ["hardware", "community", "guess"]
        assert r["recommended"] == {U64: {"System Mode": "PAL"}} and r["changes"] == []
        assert r["disagreement"] and not r["needsChoice"]
        compat.add(sha256=sha, title="Orbit", kind="hardware", worked=True, settings={U64: {"System Mode": "NTSC"}}, source="t")
        r = c.get(f"/api/games/{gid}/compat").json()
        assert r["needsChoice"] and r["changes"] == []  # equal evidence: the person chooses


def test_changes_show_now_and_recommended_with_risk(app_client, tmp_path):
    with app_client() as c:
        gid = _game(c, tmp_path)
        c.app.state.container.compat.add(
            sha256=c.get(f"/api/games/{gid}/compat").json()["sha256"],
            title="Orbit",
            kind="hardware",
            worked=True,
            source="t",
            settings={
                U64: {"System Mode": "NTSC"},
                DRIVE: {"Drive Type": "1541"},
                "Network Settings": {"Static IP": "192.0.2.9"},
            },
        )
        r = c.get(f"/api/games/{gid}/compat").json()
        assert [(x["item"], x["now"], x["recommended"]) for x in r["changes"]] == [("System Mode", "PAL", "NTSC")]
        assert r["changes"][0]["reason"] and r["changes"][0]["risk"]
        assert [x["item"] for x in r["refused"]] == ["Static IP"] and "192.0.2" not in str(r)
        assert not [x for x in _writes(c) if "configs" in x["path"]]


# ---------------------------------------------------------------- B: one session of changed settings
def _with_changes(c, tmp_path) -> int:
    gid = _game(c, tmp_path)
    c.app.state.container.compat.add(
        sha256=c.get(f"/api/games/{gid}/compat").json()["sha256"],
        title="Orbit",
        kind="hardware",
        worked=True,
        source="t",
        settings={U64: {"System Mode": "NTSC", "Joystick Swapper": "Swapped"}, DRIVE: {"Drive Type": "1571"}},
    )
    return gid


def test_apply_and_restore_only_the_differences(app_client, tmp_path):
    with app_client() as c:
        gid, sim = _with_changes(c, tmp_path), _sim(c)
        before = {k: dict(v) for k, v in sim.config.items()}
        assert c.post(f"/api/games/{gid}/compat/apply", json={}).status_code == 409  # needs a yes
        r = c.post(f"/api/games/{gid}/compat/apply", json={"confirm": True}).json()
        assert r["state"] == "applied" and len(r["items"]) == 3
        assert sim.config[U64]["System Mode"] == "NTSC" and sim.config[DRIVE]["Drive Type"] == "1571"
        assert c.post(f"/api/games/{gid}/compat/apply", json={"confirm": True}).status_code == 409  # one at a time
        r = c.post("/api/compat/session/restore").json()
        assert r["state"] == "restored" and sim.config == before
        assert c.get("/api/compat/session").json()["session"] is None


def test_interrupted_halfway_then_restarted_restores_only_what_it_owns(app_client, tmp_path):
    with app_client() as c:
        gid, sim = _with_changes(c, tmp_path), _sim(c)
        client, real, n = c.app.state.container.device.client, None, {"sent": 0}
        real = client.config_set

        async def dies(category, item, value):
            n["sent"] += 1
            if n["sent"] == 3:
                raise ConnectionError("gone")
            await real(category, item, value)

        client.config_set = dies
        r = c.post(f"/api/games/{gid}/compat/apply", json={"confirm": True})
        assert r.status_code == 409 and n["sent"] == 3  # not sent twice
        client.config_set = real
        left = {k: dict(v) for k, v in sim.config.items()}
    with app_client() as c:  # the console starts again
        sim = _sim(c)
        sim.config.update({k: dict(v) for k, v in left.items()})
        s = c.get("/api/compat/session").json()["session"]
        assert s["state"] == "interrupted" and s["needsRestore"]
        sim.config[U64]["System Mode"] = "PAL-60"  # the person changed it meanwhile
        r = c.post("/api/compat/session/restore").json()
        assert r["state"] == "restored"
        assert sim.config[U64] == {"System Mode": "PAL-60", "Joystick Swapper": "Normal"}
        assert sim.config[DRIVE]["Drive Type"] == "1541"
        assert [x["item"] for x in r["kept"]] == ["System Mode"]


def test_a_real_machine_never_gets_settings(app_client, tmp_path):
    with app_client() as c:
        gid, sim, k = _with_changes(c, tmp_path), _sim(c), c.app.state.container
        before = {x: dict(v) for x, v in sim.config.items()}
        k.compat.is_simulated = lambda: False
        assert c.get(f"/api/games/{gid}/compat").json()["liveChanges"] is False
        r = c.post(f"/api/games/{gid}/compat/apply", json={"confirm": True})
        assert r.status_code == 409 and "by hand" in r.json()["detail"] and sim.config == before


def test_cfg_export_is_a_checked_preview(app_client, tmp_path):
    with app_client() as c:
        gid = _with_changes(c, tmp_path)
        old = "; my notes\n[Network Settings]\nNetwork Password=keepme\n[U64 Specific Settings]\nSystem Mode=PAL\n"
        r = c.post(f"/api/games/{gid}/compat/cfg", json={"existing": old}).json()
        assert r["name"] == "Orbit.cfg" and "; my notes" in r["text"] and "Network Password=keepme" in r["text"]
        assert "System Mode=NTSC" in r["text"] and "System Mode=PAL" not in r["text"]
        assert any(x.startswith("-System Mode=PAL") for x in r["diff"]) and not r["installed"]
        assert "keepme" not in "".join(r["diff"]) and "not tried" in r["note"].lower()
        assert not [x for x in _writes(c) if "configs" in x["path"]]


# ---------------------------------------------------------------- C: doctor
def test_check_before_start_reads_only(app_client, tmp_path):
    with app_client() as c:
        gid = _game(c, tmp_path)
        n = len(_writes(c))
        r = c.get(f"/api/games/{gid}/preflight").json()
        assert r["ok"] and {x["name"] for x in r["checks"]} >= {"file", "format", "connection", "drive", "firmware"}
        assert len(_writes(c)) == n
        (tmp_path / "games" / "Orbit.d64").unlink()
        r = c.get(f"/api/games/{gid}/preflight").json()
        bad = next(x for x in r["checks"] if x["name"] == "file")
        assert not r["ok"] and bad["state"] == "fail" and r["next"]["text"]


@pytest.mark.parametrize(
    "symptom",
    [
        "black_screen",
        "glitches",
        "no_sound",
        "joystick",
        "network",
        "storage",
        "mount",
        "boot_file",
        "drives",
        "cartridge",
        "region",
        "loader",
    ],
)
def test_every_symptom_gives_one_next_test(app_client, tmp_path, symptom):
    with app_client() as c:
        r = c.post("/api/doctor", json={"symptom": symptom, "gameId": _game(c, tmp_path)}).json()
        assert r["facts"] and all(f["observed"] in (True, False) for f in r["facts"])
        assert r["confidence"] in ("high", "medium", "low")
        assert r["next"]["text"] and r["next"]["undo"] and r["escalate"]
        r2 = c.post("/api/doctor", json={"symptom": symptom, "tried": [r["next"]["id"]]}).json()
        assert r2["next"] is None or r2["next"]["id"] != r["next"]["id"]


def test_tests_are_separate_and_the_export_is_redacted(app_client, tmp_path):
    with app_client() as c:
        gid = _game(c, tmp_path, "Secret Title.d64")
        t = {x["id"]: x["state"] for x in c.get("/api/doctor/tests").json()["tests"]}
        assert set(t) == {"connection", "control", "picture", "sound", "files"} and t["connection"] == "pass"
        text = c.get("/api/doctor/report", params={"gameId": gid}).text
        assert "Secret Title" not in text and "sim-host" not in text and str(tmp_path) not in text and "sha256" in text


def test_compare_with_the_last_time_it_worked(app_client, tmp_path):
    with app_client() as c:
        gid = _game(c, tmp_path)
        c.post(f"/api/games/{gid}/compat/result", json={"worked": True})
        _sim(c).config[U64]["System Mode"] = "NTSC"
        r = c.get(f"/api/games/{gid}/preflight").json()
        assert [(x["item"], x["then"], x["now"]) for x in r["sinceItWorked"]] == [("System Mode", "PAL", "NTSC")]


def test_why_wont_this_game_load_without_ai(app_client, tmp_path):
    with app_client() as c:
        gid = _game(c, tmp_path)
        (tmp_path / "games" / "Orbit.d64").unlink()
        for text, ctx in (("Why won't this game load?", {"selectedGameId": gid}), ("why won't Orbit load?", {})):
            r = c.post("/api/command", json={"text": text, "context": ctx, "use_ai": False}).json()
            assert r["ok"] and "file" in r["message"].lower(), r
        r = c.post("/api/command", json={"text": "why won't this game load?", "use_ai": False}).json()
        assert r["ok"] and "which game" in r["message"].lower()


# ---------------------------------------------------------------- C: firmware
@pytest.mark.parametrize(
    ("installed", "ext"),
    [
        ("1.0.5", ".ue2"),
        ("1.1.0", ".ue2"),
        ("1.1.0s2", ".ue2"),
        ("1.2.0", ".cfw"),
        ("1.2.1", None),
        ("", None),
        ("0.9", None),
        ("3.14d", None),
    ],
)
def test_only_a_known_version_gets_a_file_type(installed, ext):
    g = update_guide("commodore", installed, "1.2.1")
    assert g["fileType"] == ext and g["backup"] and g["recovery"]
    assert g["source"].startswith("https://") and g["readOn"]


def test_a_later_release_than_the_rule_gets_no_guess():
    assert update_guide("commodore", "1.2.1", "1.4.0")["fileType"] is None
    assert update_guide("ultimate64", "3.14d", "3.15a")["fileType"] is None
