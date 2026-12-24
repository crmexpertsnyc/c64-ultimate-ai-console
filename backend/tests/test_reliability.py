"""Phase 1: what the device says is taken at its word: no data is not zeroes, an error is not success."""

import asyncio

import httpx
import pytest
from conftest import build

from app.ultimate.client import (
    UltimateAuthError,
    UltimateClient,
    UltimateConnectionError,
    UltimateError,
    UltimateIncomplete,
    UltimateNotFound,
    UltimatePolicyError,
)
from app.ultimate.contract import BLOCKED, contract, risk
from app.ultimate.coordinator import MachineBusy, MachineCoordinator
from app.ultimate.transport import HttpTransport

BIN = {"content-type": "application/octet-stream"}


def client_for(handler, password="pw-for-tests"):
    return UltimateClient(HttpTransport("http://c64u.test", password, transport=httpx.MockTransport(handler)))


@pytest.mark.parametrize("resp", [httpx.Response(203), httpx.Response(203, headers=BIN), httpx.Response(200, headers=BIN),
                                  httpx.Response(404), httpx.Response(404, json={"errors": ["Menu screen unavailable."]})])
async def test_menu_with_nothing_attached_is_closed(resp):
    assert await client_for(lambda r: resp).menu_screen() is None


async def test_menu_errors_are_not_a_menu():
    with pytest.raises(UltimateError):
        await client_for(lambda r: httpx.Response(200, json={"errors": ["busy"]})).menu_screen()
    with pytest.raises(UltimateAuthError):
        await client_for(lambda r: httpx.Response(403)).menu_screen()
    frame = b" " * 2000
    assert await client_for(lambda r: httpx.Response(200, content=frame, headers=BIN)).menu_screen() == frame


@pytest.mark.parametrize("resp", [httpx.Response(203), httpx.Response(200, content=b"\x01", headers=BIN),
                                  httpx.Response(200, content=b"\x01\x02\x03", headers=BIN)])
async def test_short_or_empty_memory_is_an_error_never_zeroes(resp):
    with pytest.raises(UltimateIncomplete):
        await client_for(lambda r: resp).read_memory(0x0314, 2)


async def test_memory_that_looks_like_a_json_error_is_still_memory():
    data = b'{"errors":["x"]}'
    assert await client_for(lambda r: httpx.Response(200, content=data, headers=BIN)).read_memory(0x0400, len(data)) == data


async def test_error_list_fails_a_2xx_whatever_the_content_type_says():
    with pytest.raises(UltimateError, match="Cannot open file"):
        await client_for(lambda r: httpx.Response(200, text='{"errors":["Cannot open file"]}')).run_prg("/Usb0/x.prg")


@pytest.mark.parametrize("body", ["<html>router login</html>", "[1,2]", '{"product": '])
async def test_malformed_identity_is_not_an_ultimate(body):
    with pytest.raises(UltimateError):
        await client_for(lambda r: httpx.Response(200, text=body)).info()


async def test_a_timed_out_write_is_sent_once():
    sent = []

    def handler(request):
        sent.append(request.url.path)
        raise httpx.ReadTimeout("late")
    with pytest.raises(UltimateConnectionError, match="timeout"):
        await client_for(handler).run_prg("/Usb0/x.prg")
    assert len(sent) == 1


async def test_password_does_not_follow_a_redirect():
    hosts = []

    def handler(request):
        hosts.append(request.url.host)
        return httpx.Response(302, headers={"location": "http://elsewhere.test/v1/info"})
    with pytest.raises(UltimateError):
        await client_for(handler).info()
    assert hosts == ["c64u.test"]


async def test_missing_file_is_not_a_missing_route():
    for text, missing in (("FILE DOESN'T EXIST", False), ("PATH DOESN'T EXIST", False), ("Unknown route", True), ("", True)):
        body = httpx.Response(404, json={"errors": [text]}) if text else httpx.Response(404)
        with pytest.raises(UltimateNotFound) as e:
            await client_for(lambda r, b=body: b).file_info("/Usb0/x.d64")
        assert e.value.route_missing is missing, text


async def test_unknown_drive_does_not_unlearn_drive_control():
    from app.ultimate.drives import DriveService
    _, client, caps, _ = await build()
    with pytest.raises(UltimateNotFound):
        await DriveService(client, caps).reset("z")
    assert caps.state("driveControl") == "unverified"


# ------------------------------------------------------------------ policy
def test_every_operation_has_a_policy():
    ops = contract()["operations"]
    assert len(ops) == 59
    for op in ops:
        path = op["path"]
        for name, value in (("{category}", "Drive A Settings"), ("{item}", "Drive"), ("{value}", "On"), ("{drive}", "a"),
                            ("{path}", "Usb0/a/b.d64"), ("{stream}", "video")):
            path = path.replace(name, value)
        r = risk(op["method"], path)
        assert (r.path, r.known) == (op["path"], True), path
        assert r.retry_safe == (op["method"] == "GET")      # "idempotent" never makes a write repeatable
    assert risk("PUT", "/v1/machine:selfdestruct").exclusive and not risk("PUT", "/v1/machine:selfdestruct").known
    assert not risk("PUT", "/v1/machine:reset").exclusive   # a person can always get out
    assert risk("PUT", "/v1/runners:run_prg").exclusive


async def test_flash_rom_and_registers_are_never_sent():
    sim, client, _, _ = await build()
    before = len(sim.calls)
    for call in (client.config_save_to_flash(), client.config_load_from_flash(), client.drive_load_rom("a", "x"),
                 client.drive_load_rom_upload("a", bytes(16384))):
        with pytest.raises(UltimatePolicyError):
            await call
    assert len(sim.calls) == before
    assert {m for m, _ in BLOCKED} == {"PUT", "POST"}


async def test_connecting_changes_nothing_on_the_machine():
    from app.ultimate.capabilities import CapabilityProber
    sim, client, _, _ = await build()
    mem, drives, config = bytes(sim.mem), repr(sim.drives), repr(sim.config)
    sim.calls.clear()
    await CapabilityProber(client).probe()
    assert bytes(sim.mem) == mem and repr(sim.drives) == drives and repr(sim.config) == config and sim.reset_count == 0
    touched = {p for m, p in sim.calls if m != "GET"}
    assert not [p for p in touched if any(w in p for w in ("unlink", "create_", "heap", "measure", "debugreg", "flash",
                                                          "reset", "input", "set_mode"))]


# ------------------------------------------------------------- one at a time
async def test_launch_keeps_the_machine_but_reset_gets_through():
    _, client, _, _ = await build()
    client.coordinator.WAIT_SECONDS = 0.02
    started, finish = asyncio.Event(), asyncio.Event()

    async def launch():
        async with client.coordinator.use("starting Test"):
            await client.mount("a", "/Usb0/x.d64")          # nested: no deadlock
            started.set()
            await finish.wait()
    task = asyncio.create_task(launch())
    await started.wait()
    with pytest.raises(MachineBusy, match="starting Test"):
        await client.run_prg("/Usb0/y.prg")
    with pytest.raises(MachineBusy):
        await client.drive_set_mode("a", "1581")
    await client.reset()
    await client.drives()
    finish.set()
    await task
    await client.run_prg("/Usb0/y.prg")
    assert client.coordinator.status() is None


async def test_quick_actions_queue_and_a_failure_frees_the_machine():
    c = MachineCoordinator()
    order = []

    async def job(n):
        async with c.use(f"job {n}"):
            await asyncio.sleep(0.01)
            order.append(n)
    await asyncio.gather(*(job(i) for i in range(4)))
    assert order == [0, 1, 2, 3]
    with pytest.raises(ValueError):
        async with c.use("broken"):
            raise ValueError
    assert c.status() is None


async def test_work_started_by_a_finished_job_has_to_wait_its_turn():
    """A background task inherits the context of the launch that started it, but not its hold."""
    c = MachineCoordinator()
    go = asyncio.Event()

    async def later():
        await go.wait()
        async with c.use("after", wait=0.02):
            pass
    async with c.use("launch"):
        task = asyncio.create_task(later())
    async with c.use("someone else"):
        go.set()
        with pytest.raises(MachineBusy):
            await task
