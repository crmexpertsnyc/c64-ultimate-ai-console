"""Memory reads halt the C64's CPU and cut disk loads short, so nothing may be read while a disk could be loading."""

import time

from conftest import build
from test_api import _make_library, _scan, _wait_job


async def test_run_is_queued_before_the_load_and_nothing_is_read_during_it(monkeypatch):
    sim, client, _, inputs = await build("modern")
    sim.drives["a"].update(enabled=True, image_file="game.d64")
    sim.load_delay = 0.2
    assert await inputs.load_then_run('LOAD"*",8,1') is True

    async def no_reads(*a, **k):  # noqa: ANN002, ANN003
        raise AssertionError("read during the load")
    monkeypatch.setattr(client, "read_memory", no_reads)
    sim._tick()                                     # RETURN is consumed: the load starts
    assert sim._pending_ready_at and not sim.running
    time.sleep(0.25)
    sim._tick()
    assert sim.running == "game"                    # BASIC ran it without help


async def test_another_kernal_still_loads_but_run_is_left_to_the_caller():
    sim, _, _, inputs = await build("modern")
    sim.drives["a"].update(enabled=True, image_file="game.d64")
    sim.mem[0x0314:0x0316] = b"\x00\xc0"
    assert await inputs.load_then_run('LOAD"*",8,1') is False
    assert "".join(sim.typed_log).endswith('LOAD"*",8,1\r')


def test_assist_pauses_with_a_disk_inserted(app_client, monkeypatch):
    with app_client() as c:
        dev = c.app.state.container.device
        reads = []
        original = dev.client.read_memory

        async def spy(address, length=256):  # noqa: ANN001
            reads.append(address)
            return await original(address, length)
        monkeypatch.setattr(dev.client, "read_memory", spy)
        for d in dev.simulator.drives.values():
            d.update(image_file="", enabled=False)
        dev.simulator.drives["a"]["enabled"] = True
        assert c.post("/api/device/progress", json={}).json()["sample"] and reads

        dev.simulator.drives["a"]["image_file"] = "game.d64"      # e.g. inserted from the C64's own menu
        reads.clear()
        r = c.post("/api/device/progress").json()
        assert r["paused"] == "disk" and r["sample"] is None and not reads
        c.app.state.container.screen_watcher.last_at = 0        # not the reading from a moment ago
        assert c.post("/api/device/progress", json={"force": True}).json()["sample"] and reads

        reads.clear()
        monkeypatch.setattr(c.app.state.container.launcher, "current_job", lambda: object())
        assert c.post("/api/device/progress", json={"force": True}).json()["paused"] == "launching" and not reads


def test_launching_a_disk_game_does_not_read_after_load_was_typed(app_client, tmp_path):
    lib = _make_library(tmp_path)
    with app_client() as c:
        _scan(c, lib)
        r = c.post("/api/command", json={"text": "Load Summer Games"}).json()
        job = _wait_job(c, r["data"]["job"]["id"])
        assert job["status"] == "done", job
        assert job["steps"][-1]["name"].endswith("queue RUN")       # no "wait for load" step that polls the screen
