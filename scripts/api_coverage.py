"""The 59 firmware operations against this repository: ``python scripts/api_coverage.py`` rewrites
docs/unified-platform/API_COVERAGE.md; ``--check`` only says whether it is up to date.

Client calls are read from the source, the simulator is asked, and every name in PLAN (service, route, MCP tool, test) is
looked up, so a row can't keep describing something that was renamed or removed. No device is contacted.
"""
# ruff: noqa: E501

from __future__ import annotations

import ast
import asyncio
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
OUT = ROOT / "docs" / "unified-platform" / "API_COVERAGE.md"
sys.path.insert(0, str(BACKEND))

N = "–"
LAUNCH = ("ultimate/runners.py:RunnerService.run", "POST /api/games/{game_id}/play", "Library, Game page")
FLASH = "Changes or discards what is in flash; not undone by a restart."
D = "services/device.py:DeviceService"
# op: (capability, service, route, UI, command, MCP tool, test, status, action, reason)
PLAN: dict[str, tuple[str, ...]] = {
    "GET /v1/version": ("identity", f"{D}.connect", "GET /api/device", "Home, Devices", "SHOW_DEVICE_INFO", "c64_device_info", "test_reliability", "used", "keep", ""),
    "GET /v1/info": ("identity", f"{D}.connect", "GET /api/device", "Home, Devices", "SHOW_DEVICE_INFO", "c64_device_info", "test_reliability", "used", "keep", ""),
    "GET /v1/help": (N, N, N, "Devices (note)", N, N, N, "absent", "leave", "Reserved: the firmware returns a fixed page, not an API description."),
    "GET /v1/configs": ("configApi", "services/hardware_report.py:HardwareReport.categories", "GET /api/hardware/settings", "Devices → Hardware settings", N, N, "test_hardware_studio_agents", "used", "keep read-only", "Private values are hidden."),
    "POST /v1/configs": (N, N, N, N, N, N, N, "absent", "leave", "Applies partially and is not proven to leave flash alone on Commodore firmware."),
    "GET /v1/configs/{category}": ("configApi", "services/hardware_report.py:HardwareReport.category", "GET /api/hardware/settings/group", "Devices → Hardware settings; BBS modem", N, N, "test_bbs", "used", "keep", "Also used by the BBS modem check."),
    "GET /v1/configs/{category}/{item}": ("configApi", "services/hardware_report.py:HardwareReport.category", "GET /api/hardware/settings/group", "Devices → Hardware settings", N, N, "test_hardware_studio_agents", "used", "keep read-only", "Asked as category/* for choices and ranges."),
    "PUT /v1/configs/{category}/{item}": ("configApi", N, N, N, N, N, "test_client_and_capabilities", "wrapper only", "leave", "No caller. Needs proof on the user's firmware that it stays out of flash."),
    "PUT /v1/configs/{category}/{item}/{value}": (N, N, N, N, N, N, N, "absent", "leave", "Same effect as the query form; a second way to write adds only risk."),
    "GET /v1/drives": ("driveStatus", f"{D}.refresh_drives", "GET /api/device/drives", "Home, Devices → Drives", "SHOW_DRIVE_STATUS", "c64_device_info", "test_client_and_capabilities", "used", "keep", ""),
    "PUT /v1/drives/{drive}:mount": ("mountDisk", "ultimate/drives.py:DriveService.mount_device_path", "POST /api/locations/{location_id}/mount", "Files, Game page", "MOUNT_DISK", "c64_mount_companion", "test_storage", "used", "keep", "Save disks writable, copies read-only."),
    "POST /v1/drives/{drive}:mount": ("mountDisk", "ultimate/drives.py:DriveService.mount_local_file", "POST /api/session/disk/{number}", "Game page", "MOUNT_DISK", "c64_mount_disk", "test_api", "used", "keep", "Read-only by default."),
    "PUT /v1/drives/{drive}:on": ("driveControl", "ultimate/drives.py:DriveService.power", "POST /api/device/drives/{drive}/{action}", "Devices → Drives", N, N, "test_api", "used", "keep", ""),
    "PUT /v1/drives/{drive}:off": ("driveControl", "ultimate/drives.py:DriveService.power", "POST /api/device/drives/{drive}/{action}", "Devices → Drives", N, N, "test_api", "used", "keep", ""),
    "PUT /v1/drives/{drive}:remove": ("driveControl", "ultimate/drives.py:DriveService.remove", "POST /api/device/drives/{drive}/{action}", "Home, Devices → Drives", N, N, "test_api", "used", "keep", ""),
    "PUT /v1/drives/{drive}:reset": ("driveControl", "ultimate/drives.py:DriveService.reset", "POST /api/device/drives/{drive}/{action}", "Devices → Drives", N, N, "test_api", "used", "keep", "Resets the drive, not the C64."),
    "PUT /v1/drives/{drive}:set_mode": ("driveMode", "ultimate/drives.py:DriveService.set_mode", "POST /api/device/drives/{drive}/mode", "Devices → Drives", N, N, "test_api", "used", "keep", ""),
    "PUT /v1/drives/{drive}:unlink": (N, N, N, N, N, N, N, "absent", "leave", "Cuts the inserted image off from its file: later saves are lost on eject. Unproven on Commodore firmware."),
    "PUT /v1/drives/{drive}:load_rom": ("driveRom", "ultimate/drives.py:DriveService.load_rom", N, N, N, N, "test_reliability", "blocked", "keep blocked", "Can leave a drive unusable."),
    "POST /v1/drives/{drive}:load_rom": (N, N, N, N, N, N, "test_reliability", "blocked", "keep blocked", "Can leave a drive unusable."),
    "GET /v1/files/{path}:info": ("fileApi", "services/platform.py:Platform._exists", "POST /api/disks/plan", "Files → New blank disk", N, N, "test_storage", "used", "keep", "Second look before a disk is made."),
    **{f"PUT /v1/files/{{path}}:create_{f}": ("createDisk", "services/platform.py:Platform.create_disk", "POST /api/disks", "Files → New blank disk", "“prepare a save disk” (opens the form)", "c64_create_blank_disk", "test_storage", "used, opt-in", "check on hardware", "The firmware overwrites, so the console checks first. Off until HARDWARE_WRITES is on.") for f in ("d64", "d71", "d81", "dnp")},
    "GET /v1/machine:input": ("directKeyboard", "ultimate/capabilities.py:CapabilityProber", "GET /api/hardware/input", "Devices → Input", N, N, "test_hardware_studio_agents", "used", "keep", "Asked only while the page is visible."),
    "POST /v1/machine:input": ("directKeyboard, directJoystick, directMouse", "ultimate/input.py:InputController", "POST /api/device/input", "Controller, C64 Screen", "PRESS_KEY, JOYSTICK_INPUT", "c64_press_key", "test_mouse", "used", "keep", ""),
    "GET /v1/machine:menu_screen": ("menuScreen", "ultimate/menu.py:MenuController", "GET /api/device/menu", "Ultimate Menu", "READ_MENU", "c64_read_menu", "test_input_and_menu", "used", "keep", "203 and 404 both mean closed."),
    "PUT /v1/machine:menu_button": ("menuButton", "ultimate/menu.py:MenuController", "POST /api/device/menu", "Ultimate Menu", "OPEN_MENU", "c64_open_menu", "test_input_and_menu", "used", "keep", ""),
    "PUT /v1/machine:reset": ("machineReset", "services/launcher.py:Launcher", "POST /api/device/reset", "Home", "RESET", "c64_reset", "test_api", "used", "keep", ""),
    "PUT /v1/machine:reboot": ("machineReboot", N, "POST /api/device/reboot", "Troubleshooting", "REBOOT", N, "test_api", "used", "keep", ""),
    "PUT /v1/machine:pause": ("machinePause", N, "POST /api/device/pause", "Home", "PAUSE", N, "test_api", "used", "keep", ""),
    "PUT /v1/machine:resume": ("machineResume", N, "POST /api/device/resume", "Home", "RESUME", N, "test_api", "used", "keep", ""),
    "PUT /v1/machine:poweroff": ("machinePowerOff", N, "POST /api/device/power-off", "Home", "POWER_OFF", N, "test_api", "used", "keep", "Asks first; never from an AI agent."),
    "GET /v1/machine:readmem": ("memoryRead", "ultimate/input.py:InputController.read_text_screen", "GET /api/device/screen", "C64 Screen", N, N, "test_client_and_capabilities", "used", "keep", "Fixed ranges only; no free address in the API or MCP."),
    "PUT /v1/machine:writemem": ("memoryWrite", "ultimate/input.py:InputController", N, N, N, N, "test_input_and_menu", "used", "keep", "Only the guarded keyboard fallback for old firmware."),
    "POST /v1/machine:writemem": (N, N, N, N, N, N, N, "wrapper only", "leave", "Only for writes over 128 bytes; nothing makes one."),
    "GET /v1/machine:heap": (N, N, N, N, N, N, N, "absent", "leave", "Memory of the Ultimate's own controller, for firmware developers."),
    "GET /v1/machine:measure": (N, N, N, N, N, N, N, "absent", "leave", "Bus timing capture; may disturb a running game."),
    "GET /v1/machine:debugreg": (N, N, N, N, N, N, "test_reliability", "wrapper only", "leave", "No caller."),
    "PUT /v1/machine:debugreg": (N, N, N, N, N, N, "test_reliability", "blocked", "keep blocked", "Writes an FPGA register."),
    "PUT /v1/streams/{stream}:start": ("videoStream, audioStream", f"{D}.start_stream", "POST /api/streams/{kind}/{action}", "C64 Screen", N, N, "test_stream_recovery", "used", "keep", "Never the debug stream."),
    "PUT /v1/streams/{stream}:stop": ("videoStream, audioStream", f"{D}.stop_stream", "POST /api/streams/{kind}/{action}", "C64 Screen", N, N, "test_stream_recovery", "used", "keep", ""),
    **{f"PUT /v1/configs{s}:{a}": (N, N, N, N, N, N, "test_reliability", "blocked", "keep blocked", FLASH)
       for s in ("", "/{category}") for a in ("save_to_flash", "load_from_flash", "reset_to_default")},
    **{f"{m} /v1/runners:{r}": (cap, *LAUNCH, cmd, tool, test, "used", "keep", why) for m in ("PUT", "POST") for r, cap, cmd, tool, test, why in (
        ("run_prg", "runPrg", "PLAY_GAME", "c64_play_game", "test_api", ""), ("run_crt", "runCrt", "PLAY_GAME", "c64_play_game", "test_client_and_capabilities", ""),
        ("load_prg", "loadPrg", "“load my project without running it”", "c64_load_program", "test_hardware_studio_agents", "Loads without starting; still replaces what is in memory."),
        ("sidplay", "sidPlayback", "PLAY_SID", "c64_play_sid", "test_commands", ""), ("modplay", "modPlayback", "PLAY_MOD", N, "test_client_and_capabilities", ""))},
}


def client_calls() -> dict[str, tuple[str, int]]:
    """"PUT /v1/drives/{}:on" → (method name, line), from every literal request in the typed client."""
    tree = ast.parse((BACKEND / "app/ultimate/client.py").read_text(encoding="utf-8"))
    out: dict[str, tuple[str, int]] = {}
    for fn in ast.walk(tree):
        if not isinstance(fn, ast.AsyncFunctionDef):
            continue
        text = {a.targets[0].id: a.value for a in ast.walk(fn) if isinstance(a, ast.Assign) and isinstance(a.targets[0], ast.Name)}
        for call in ast.walk(fn):
            if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute) or len(call.args) < 2:
                continue
            method, path = call.args[:2]
            if not isinstance(method, ast.Constant) or method.value not in ("GET", "PUT", "POST"):
                continue
            path = text.get(path.id, path) if isinstance(path, ast.Name) else path
            if isinstance(path, ast.JoinedStr):
                s = "".join(p.value if isinstance(p, ast.Constant) else "{}" for p in path.values)
            elif isinstance(path, ast.Constant):
                s = path.value
            else:
                continue
            s = s.replace("/v1/files{}", "/v1/files/{}")
            for one in [s.replace("create_{}", f"create_{f}") for f in ("d64", "d71", "d81", "dnp")] if "create_{}" in s else [s]:
                out.setdefault(f"{method.value} {one}", (fn.name, fn.lineno))
    return out


def simulated(ops: list[dict]) -> set[str]:
    from app.ultimate.simulator import SimulatedUltimate
    fill = {"category": "Audio%20Mixer", "item": "Vol%20UltiSid%201", "value": "x", "drive": "a", "path": "Usb0/x.d64", "stream": "video"}

    async def run() -> set[str]:
        have = set()
        for o in ops:
            path = re.sub(r"\{(\w+)\}", lambda m: fill[m[1]], o["path"])
            status, body, _ = await SimulatedUltimate(load_delay=0).handle(o["method"], path, {}, b"", None)
            if status != 501 and body != {"errors": ["Unknown route"]}:
                have.add(f"{o['method']} {o['path']}")
        return have
    return asyncio.run(run())


def report() -> tuple[str, list[str]]:
    from app.mcp import server
    from app.ultimate.capabilities import CAPABILITY_NAMES
    from app.ultimate.contract import contract, risk
    sys.path.insert(0, str(BACKEND / "tests"))
    from contract_snapshot import snapshot
    doc = contract()
    ops = doc["operations"]
    keys = [f"{o['method']} {o['path']}" for o in ops]
    problems = [f"duplicate operation {k}" for k in {k for k in keys if keys.count(k) > 1}]
    problems += [f"no row for {k}" for k in keys if k not in PLAN] + [f"row for unknown operation {k}" for k in PLAN if k not in keys]
    calls, sim = client_calls(), simulated(ops)
    routes = set(snapshot()["rest"])
    tools = {t.name for t in asyncio.run(server.mcp.list_tools())}
    rows, counts = [], {}
    for o, key in zip(ops, keys, strict=True):
        if key not in PLAN:
            continue
        cap, service, route, ui, command, tool, test, status, action, why = PLAN[key]
        call = calls.get(re.sub(r"\{\w+\}", "{}", key))
        if (call is None) != (status in ("absent",) or (status == "blocked" and call is None)):
            problems.append(f"{key}: status “{status}” but the client {'has no' if call is None else 'has a'} call")
        if status == "blocked" and not risk(o["method"], o["path"]).blocked and call:
            problems.append(f"{key}: listed as blocked but the policy allows it")
        for c in cap.split(", ") if cap not in (N, "identity") else []:
            if c not in CAPABILITY_NAMES:
                problems.append(f"{key}: no capability {c}")
        if service != N:
            file, _, symbol = service.partition(":")
            f = BACKEND / "app" / file
            if not f.is_file() or not re.search(rf"(class|def) {symbol.split('.')[-1]}\b", f.read_text(encoding="utf-8")):
                problems.append(f"{key}: no {service}")
            service = f"[{symbol}](../../backend/app/{file})"
        if route != N and route not in routes:
            problems.append(f"{key}: no route {route}")
        if tool != N and tool not in tools:
            problems.append(f"{key}: no MCP tool {tool}")
        if test != N:
            if not (BACKEND / "tests" / f"{test}.py").is_file():
                problems.append(f"{key}: no {test}")
            test = f"[{test}](../../backend/tests/{test}.py)"
        client = f"[{call[0]}](../../backend/app/ultimate/client.py)" if call else N
        counts[status] = counts.get(status, 0) + 1
        cells = [o["method"], f"`{o['path']}`", client, cap, service, f"`{route}`" if route != N else N, ui, command,
                 f"`{tool}`" if tool != N else N, "yes" if key in sim else "no", test, ", ".join(o["hints"]) or N, "none recorded",
                 status, action, why or N]
        rows.append("| " + " | ".join(cells) + " |")
    src = doc["source"]
    typed = sum(k in calls for k in (re.sub(r"\{\w+\}", "{}", k) for k in keys))
    head = ["Method", "Firmware route", "Client method", "Capability", "Service", "Console route", "UI", "Command", "MCP tool", "Simulator",
            "Tests", "Firmware caution", "Device evidence", "Status", "Action", "Reason"]
    text = f"""# Firmware API coverage

Written by `python scripts/api_coverage.py`; don't edit it by hand. `backend/tests/test_coverage.py` fails when it is out of date.

{len(ops)} operations, {typed} with a typed client call, {len(ops) - typed} without. {', '.join(f'{v} {k}' for k, v in sorted(counts.items()))}.

- **used**: a person can reach it through the console. **wrapper only**: the client can, nothing calls it.
- **blocked**: the policy in `backend/app/ultimate/contract.py` refuses it for everyone. **absent**: no code sends it.
- **Device evidence** is "none recorded" in this table; the reads that were tried on a real C64 are in TEST_MATRIX.md. What your own C64 has shown is on
  Devices → Capabilities.
- Source: {src['project']} `{src['file']}`, revision {src['revision']}, retrieved {src['retrieved']}. It describes the Ultimate 64 family, not Commodore's firmware.

| {' | '.join(head)} |
|{'---|' * len(head)}
""" + "\n".join(rows) + "\n"
    return text, problems


def main() -> int:
    text, problems = report()
    for p in problems:
        print(p)
    if "--check" in sys.argv:
        if not OUT.is_file() or OUT.read_text(encoding="utf-8") != text:
            problems.append("stale")
            print("API_COVERAGE.md is out of date: run python scripts/api_coverage.py")
    else:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(text, encoding="utf-8", newline="\n")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
