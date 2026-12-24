import asyncio

import pytest
from conftest import build

from app.ultimate.input import resolve_key
from app.ultimate.keyboard import LiveKeyboard


async def _live(inputs):
    errors = []

    async def on_error(detail):
        errors.append(detail)
    return LiveKeyboard(inputs, on_error), errors


async def _drained(live):
    for _ in range(200):
        if not live.states:
            return
        await asyncio.sleep(0.01)


async def test_fast_typing_arrives_complete_and_in_order():
    sim, _, _, inputs = await build("modern")
    live, errors = await _live(inputs)
    for key in ("h", "e", "l", "", "l", "o", "", "left_shift", ":", "left_shift", "", '"', ""):
        live.push(key)
    await _drained(live)
    await live.close()
    assert "".join(sim.typed_log).endswith('HELLO:"') and not sim.held_keys and not inputs.held and not errors


async def test_closing_releases_what_is_held_but_not_other_inputs():
    sim, _, _, inputs = await build("modern")
    await inputs.press_joystick(["fire"], 2)
    live, _ = await _live(inputs)
    live.push("commodore+c")
    await asyncio.sleep(0.03)
    assert sim.held_keys == {"commodore", "c"}
    await live.close()
    assert not sim.held_keys and sim.held_joy[2] == {"fire"}


async def test_closing_during_a_slow_request_leaves_no_key_down(monkeypatch):
    sim, client, _, inputs = await build("modern")
    original = client.send_input

    async def slow(events):
        await asyncio.sleep(0.05)
        return await original(events)
    monkeypatch.setattr(client, "send_input", slow)
    live, _ = await _live(inputs)
    live.push("a")
    await asyncio.sleep(0.02)
    await live.close()
    assert not sim.held_keys and not inputs.held


async def test_bad_keys_and_old_firmware():
    _, _, _, inputs = await build("legacy")
    live, errors = await _live(inputs)
    for bad in ("nonsense", None, 5, "x" * 100, "run_stop+restore"):
        with pytest.raises(ValueError):
            live.push(bad)
    live.push("a")
    await asyncio.sleep(0.03)
    assert len(errors) == 1
    await live.close()


@pytest.mark.parametrize("key", [
    "left_shift+a", "plus", "arrow_left", "pound", "insert", "f2", "cursor_left", "commodore+ctrl+left_shift+f1",
    "commodore+@", "left_shift+clr_home", *"!\"#$%&'()-.,:;=/@*£^_<>?[]"])
def test_every_name_the_page_sends_is_known(key):
    assert resolve_key(key)


def test_websocket(app_client):
    with app_client() as c:
        sim = c.app.state.container.device.simulator
        with c.websocket_connect("/ws/keyboard") as ws:
            ws.send_json({"key": "junk key"})
            ws.send_json({"key": "a"})
            for _ in range(100):
                if sim.held_keys:
                    break
                c.get("/api/health")
            assert sim.held_keys == {"a"}
        for _ in range(200):                # let go within a moment, not only when the app stops
            if not sim.held_keys:
                break
            c.get("/api/health")
        assert not sim.held_keys
