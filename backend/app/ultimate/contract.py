"""The firmware's REST operations as data, and what the console is willing to do with each.

The table (``app/data/ultimate_api.json``) comes from the Ultimate firmware's own generated OpenAPI file. It describes the
Ultimate 64 family; a Commodore 64 Ultimate may lack routes, so it never decides that a device *has* a feature: the
capability matrix does. It decides how careful to be, which holds whatever the device.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

DATA = Path(__file__).resolve().parents[1] / "data" / "ultimate_api.json"

# Never sent, by anyone. Flash and factory resets outlive the session; ROM and FPGA registers can leave a drive or the
# bus unusable until somebody is at the machine.
BLOCKED: dict[tuple[str, str], str] = {
    **{("PUT", f"/v1/configs{scope}:{action}"): why
       for scope in ("", "/{category}")
       for action, why in (("save_to_flash", "writes the C64's flash"),
                           ("load_from_flash", "discards settings changed on the C64"),
                           ("reset_to_default", "replaces the C64's settings with factory values"))},
    ("PUT", "/v1/drives/{drive}:load_rom"): "replaces the drive's ROM",
    ("POST", "/v1/drives/{drive}:load_rom"): "replaces the drive's ROM",
    ("PUT", "/v1/machine:debugreg"): "writes an FPGA debug register",
}

# Always allowed at once, even while something else is using the machine: they are how a person gets out of trouble.
EMERGENCY = {"/v1/machine:reset", "/v1/machine:reboot", "/v1/machine:poweroff", "/v1/machine:resume"}

# Not marked by the firmware, but two of them at once (or one during a launch) leaves the machine in a mixed state.
ALSO_EXCLUSIVE = {"/v1/drives/{drive}:on", "/v1/drives/{drive}:off", "/v1/drives/{drive}:reset",
                  "/v1/drives/{drive}:set_mode", "/v1/configs/{category}/{item}", "/v1/configs"}
# Memory writes are the guarded KERNAL keyboard path, which has its own lock and also runs inside launches.
NOT_EXCLUSIVE = {"/v1/machine:writemem", "/v1/machine:pause"}


@dataclass(frozen=True)
class Risk:
    method: str
    path: str                       # normalised template, or the raw path when the operation is unknown
    known: bool
    hints: tuple[str, ...] = ()
    blocked: str | None = None
    exclusive: bool = False         # needs the machine to itself
    retry_safe: bool = False        # reads only. "idempotent" is a property of the request, not a licence to repeat it


@lru_cache(maxsize=1)
def contract() -> dict[str, Any]:
    return json.loads(DATA.read_text(encoding="utf-8"))


def _pattern(path: str) -> re.Pattern[str]:
    # {path} spans folders; every other placeholder is one segment
    parts = re.split(r"(\{\w+\})", path)
    return re.compile("".join(re.escape(p) if not p.startswith("{") else (".+" if p == "{path}" else "[^/]+?")
                              for p in parts))


@lru_cache(maxsize=1)
def _table() -> list[tuple[str, re.Pattern[str], dict[str, Any]]]:
    ops = contract()["operations"]
    # most literal first, so "configs/{category}:save_to_flash" wins over "configs/{category}"
    ops = sorted(ops, key=lambda o: (o["path"].count("{"), -len(re.sub(r"\{\w+\}", "", o["path"]))))
    return [(o["method"], _pattern(o["path"]), o) for o in ops]


def find(method: str, path: str) -> dict[str, Any] | None:
    route = path.split("?")[0]
    best = None
    for m, rx, op in _table():
        if m == method and rx.fullmatch(route):
            literal = len(re.sub(r"\{\w+\}", "", op["path"]))
            if best is None or literal > best[0]:
                best = literal, op
    return best[1] if best else None


@lru_cache(maxsize=512)
def risk(method: str, path: str) -> Risk:
    op = find(method, path)
    if op is None:
        # An operation nobody has described: assume the worst about it, but reads stay reads.
        return Risk(method, path.split("?")[0], False, exclusive=method != "GET", retry_safe=method == "GET")
    key = op["path"]
    hints = tuple(op["hints"])
    write = method != "GET"
    exclusive = write and key not in EMERGENCY | NOT_EXCLUSIVE and (
        bool(set(hints) & {"destructive", "machine-state", "persistent", "power"}) or key in ALSO_EXCLUSIVE)
    return Risk(method, key, True, hints, BLOCKED.get((method, key)), exclusive, not write)
