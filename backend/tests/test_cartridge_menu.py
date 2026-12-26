"""A cartridge menu after the reset: the person is told what to press, nothing is pressed for them, and the start goes on."""

import time

import pytest
from helpers import make_d64
from test_stick import _put, _run
from test_storage import _volume

from app.services import launcher

SMALL = b"\x01\x08" + b"\xea" * 20


def _wait(what, seconds=10):
    end = time.monotonic() + seconds
    while not (got := what()):
        assert time.monotonic() < end
        time.sleep(0.02)
    return got


@pytest.fixture
def c(app_client, monkeypatch):
    monkeypatch.setattr(launcher, "MENU_AFTER", 0.3)
    with app_client(HARDWARE_WRITES=True) as client:
        client.box = client.app.state.container
        client.menu = None                              # what the screen shows instead of BASIC
        real = client.box.device.inputs.read_text_screen

        async def screen():
            return client.menu or await real()
        monkeypatch.setattr(client.box.device.inputs, "read_text_screen", screen)
        _put(client, {"/Usb0/Games/Iron Vale.d64": make_d64("IRON VALE", [("GAME", SMALL)])})
        _run(client, _volume(client)["id"])
        client.title = client.get("/api/stick/titles").json()["items"][0]["id"]
        yield client


def _job(c):
    return c.get("/api/current-session").json()["job"]


@pytest.mark.parametrize(("menu", "says"), [([" TeensyROM Main Menu "], "Press F2"), (["SOME OTHER MENU"], "choose BASIC")])
def test_the_menu_is_explained_and_the_game_goes_on_by_itself(c, menu, says):
    c.menu = menu
    typed = []
    real = c.box.device.inputs.load_then_run

    async def load(cmd):
        typed.append(cmd)
        return await real(cmd)
    c.box.device.inputs.load_then_run = load
    assert c.post(f"/api/stick/titles/{c.title}/play").status_code == 200
    job = _wait(lambda: _job(c) if _job(c)["needs"] else None)
    assert says in job["needs"] and job["status"] == "running" and not typed
    c.menu = None                                       # the person chose BASIC
    job = _wait(lambda: _job(c) if _job(c)["status"] != "running" else None)
    assert job["status"] == "done" and job["needs"] is None and len(typed) == 1


def test_nobody_there_ends_with_a_reason_and_stop_works(c, monkeypatch):
    c.menu = ["TEENSYROM"]
    c.post(f"/api/stick/titles/{c.title}/play")
    job = _wait(lambda: _job(c) if _job(c)["needs"] else None)
    c.post(f"/api/launches/{job['id']}/cancel")
    assert _wait(lambda: _job(c) if _job(c)["status"] != "running" else None)["status"] == "canceled"
    monkeypatch.setattr(launcher, "MENU_WAIT", 0.5)
    c.post(f"/api/stick/titles/{c.title}/play")
    job = _wait(lambda: _job(c) if _job(c)["status"] != "running" else None)
    assert job["status"] == "failed" and "choose BASIC" in job["error"] and job["needs"] is None
