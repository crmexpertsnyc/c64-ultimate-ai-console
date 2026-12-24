import asyncio

import pytest
from conftest import build

from app.ultimate.capabilities import CapabilityProber
from app.ultimate.input import InputUnsupported
from app.ultimate.mouse import LIVE_REPORTS, MAX_STEP, LiveMouse, Mouse, split_move


@pytest.mark.parametrize("dx,dy", [(1, 0), (-48, 48), (49, -3), (1000, -777), (-1000, -1000), (0, 0)])
def test_long_moves_are_split_without_losing_a_step(dx, dy):
    steps = split_move(dx, dy)
    assert sum(s[0] for s in steps) == dx and sum(s[1] for s in steps) == dy
    assert all(max(abs(x), abs(y)) <= MAX_STEP + 1 for x, y in steps)


async def test_mouse_is_detected_only_where_the_firmware_has_it():
    sim, client, caps, inputs = await build("modern")
    assert caps.supported("directMouse") and inputs.status()["mouseSupported"]
    sim.mouse_supported = False                                      # firmware 1.2.0
    older = await CapabilityProber(client).probe()
    assert older.supported("directKeyboard") and not older.usable("directMouse")
    _, _, legacy, legacy_inputs = await build("legacy")
    assert not legacy.usable("directMouse")
    with pytest.raises(InputUnsupported):
        await Mouse(legacy_inputs).act(dx=1)


async def test_move_click_and_drag():
    sim, _, _, inputs = await build("modern")
    m = Mouse(inputs)
    await m.act(dx=-1000, dy=-1000)
    assert sim.pointer == [0, 0]
    await m.act(dx=200, dy=50, button="left", transition="press")
    assert sim.pointer == [200, 50] and sim.mouse_buttons == {"left"} and "mouse:left" in inputs.held
    await m.act(button="left", transition="release", wheel=-3)
    assert not sim.mouse_buttons and not inputs.held and sim.wheel == -3
    for bad in ({}, {"dx": 1001}, {"button": "fourth"}, {"wheel": 99}):
        with pytest.raises(ValueError):
            await m.act(**bad)


async def test_release_all_lets_go_of_the_mouse():
    sim, _, _, inputs = await build("modern")
    await Mouse(inputs).act(button="right", transition="press")
    await inputs.release_all()
    assert not sim.mouse_buttons and not sim.mouse_attached and not inputs.held


async def _live(inputs):
    errors = []

    async def on_error(detail):
        errors.append(detail)
    return LiveMouse(Mouse(inputs), on_error), errors


async def test_live_moves_are_merged_and_clicks_keep_their_place(monkeypatch):
    sim, client, _, inputs = await build("modern")
    sent = []
    original = client.send_input

    async def spy(events):
        sent.append(events)
        return await original(events)
    monkeypatch.setattr(client, "send_input", spy)
    live, errors = await _live(inputs)
    for _ in range(10):
        live.push(["move", 2, 1])
    live.push(["press", "left"])
    live.push(["move", 5, 0])
    live.push(["release", "left"])
    await asyncio.sleep(0.06)
    assert sent == [[{"kind": "mouse", "move": {"x": 20, "y": 10}},
                     {"kind": "mouse", "inputs": ["left"], "transition": "press"},
                     {"kind": "mouse", "move": {"x": 5, "y": 0}},
                     {"kind": "mouse", "inputs": ["left"], "transition": "release"}]]
    assert not errors
    await live.close()
    assert not sim.mouse_attached


async def test_a_huge_flick_does_not_build_up_lag():
    sim, _, _, inputs = await build("modern")
    sim.pointer = [0, 0]
    live, _ = await _live(inputs)
    live.push(["move", 9000, 0])
    assert len(live._take()[0]["path"]) == LIVE_REPORTS
    await live.close()


async def test_closing_while_dragging_releases_the_button_but_keeps_other_keys():
    sim, _, _, inputs = await build("modern")
    await inputs.press_key("a")
    live, _ = await _live(inputs)
    live.push(["press", "left"])
    await asyncio.sleep(0.03)
    assert sim.mouse_buttons == {"left"}
    await live.close()
    assert not sim.mouse_buttons and sim.held_keys == {"a"}


async def test_live_rejects_nonsense_and_reports_a_problem_once():
    _, _, _, inputs = await build("legacy")
    live, errors = await _live(inputs)
    for bad in (None, [], ["move", 1], ["move", 1.5, 0], ["move", True, 0], ["press", "x"], ["press", []], ["jump", 1]):
        with pytest.raises(ValueError):
            live.push(bad)
    for _ in range(3):
        live.push(["move", 1, 0])
        await asyncio.sleep(0.03)
    assert len(errors) == 1 and "1.2.1" in errors[0]
    await live.close()


def test_endpoint_and_socket(app_client):
    with app_client() as c:
        sim = c.app.state.container.device.simulator
        r = c.post("/api/device/mouse", json={"dx": 10, "dy": 5, "button": "left"})
        assert r.status_code == 200 and sim.pointer == [170, 105]
        assert c.post("/api/device/mouse", json={}).status_code == 400
        assert c.post("/api/device/mouse", json={"dx": 5000}).status_code == 422
        with c.websocket_connect("/ws/mouse") as ws:
            ws.send_json({"ops": [["move", 1, 1], ["press", "left"], "junk"]})
            for _ in range(100):
                if sim.mouse_buttons:
                    break
                c.get("/api/health")
            assert sim.pointer == [171, 106] and sim.mouse_buttons == {"left"}
        c.get("/api/health")
        assert not sim.mouse_buttons
    with app_client(SIMULATE_PROFILE="legacy") as c:
        assert "1.2.1" in c.post("/api/device/mouse", json={"dx": 1}).text
