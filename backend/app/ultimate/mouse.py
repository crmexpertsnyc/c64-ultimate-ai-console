"""Mouse on control port 1 through ``POST /v1/machine:input`` (C64 Ultimate firmware 1.2.1 and newer).

The firmware drives a virtual 1351/Micromys mouse: relative moves in steps of the C64 pointer (at the default
Mouse Sensitivity), three buttons and a wheel. Source: GideonZ/1541ultimate pull request 914 and its
``doc/api/rest_api_openapi_u64.yaml``. What matters here:

* reports leave the firmware's queue at least 20 ms apart, so a browser's 60-1000 moves a second must be merged,
* about 63 steps per axis fit in one video frame; much faster movement is dropped, so long moves are split,
* the first event attaches the mouse, ``release_all`` detaches it and forgets what is still queued.
"""

from __future__ import annotations

import asyncio
import contextlib
import math
import time
from collections.abc import Awaitable, Callable
from typing import Any

from .client import UltimateError
from .input import HeldInput, InputController, InputUnsupported

BUTTONS = ("left", "right", "middle")
REPORT_SECONDS = 0.02           # the firmware sends one report per 20 ms
MAX_STEP = 48                   # steps per report, safely under what one video frame can carry
MAX_MOVE = 1000                 # one API call: enough to cross the 320x200 screen from any corner
MAX_WHEEL = 20
LIVE_REPORTS = 6                # live channel: at most 120 ms of movement per batch, the rest of a flick is dropped
MAX_LIVE_OPS = 24


def split_move(dx: int, dy: int) -> list[list[int]]:
    """Equal small steps that add up to exactly (dx, dy)."""
    n = math.ceil(max(abs(dx), abs(dy)) / MAX_STEP)
    at = [(round(dx * i / n), round(dy * i / n)) for i in range(n + 1)] if n else []
    return [[b[0] - a[0], b[1] - a[1]] for a, b in zip(at, at[1:], strict=False)]


def move_event(steps: list[list[int]]) -> dict[str, Any]:
    if len(steps) == 1:
        return {"kind": "mouse", "move": {"x": steps[0][0], "y": steps[0][1]}}
    return {"kind": "mouse", "path": steps}


def button_event(button: str, transition: str) -> dict[str, Any]:
    if button not in BUTTONS:
        raise ValueError(f"unknown mouse button {button!r} (left, right, middle)")
    if transition not in ("tap", "press", "release"):
        raise ValueError(f"unknown transition {transition!r}")
    return {"kind": "mouse", "inputs": [button], "transition": transition}


class Mouse:
    """Sends mouse events through the input controller, so holds, the watchdog and release_all cover them too."""

    def __init__(self, inputs: InputController):
        self.inputs = inputs

    def require(self) -> None:
        if not self.inputs.mouse_supported:
            raise InputUnsupported("mouse control over the network needs C64 Ultimate firmware 1.2.1 or newer")

    async def send(self, events: list[dict[str, Any]]) -> int:
        """Send a batch; returns how many reports the firmware still has queued."""
        self.require()
        held = self.inputs.held
        async with self.inputs._lock:
            state = await self.inputs._send(events)
        for ev in events:
            for b in ev.get("inputs", ()):
                if ev["transition"] == "press":
                    held[f"mouse:{b}"] = HeldInput("mouse", (b,), 1)
                else:
                    held.pop(f"mouse:{b}", None)
        for key, h in held.items():             # a long drag is not a forgotten button
            if key.startswith("mouse:"):
                h.since = time.time()
        pending = (state.get("mouse") or {}).get("pending")
        return pending if isinstance(pending, int) else 0

    async def act(self, dx: int = 0, dy: int = 0, button: str | None = None, transition: str = "tap",
                  wheel: int = 0) -> None:
        """One action: move, then the button, then the wheel (positive = away from you, scrolls up)."""
        if max(abs(dx), abs(dy)) > MAX_MOVE or abs(wheel) > MAX_WHEEL:
            raise ValueError(f"mouse moves are limited to ±{MAX_MOVE} steps and ±{MAX_WHEEL} wheel clicks")
        events = []
        if dx or dy:
            events.append(move_event(split_move(dx, dy)))
        if button:
            events.append(button_event(button, transition))
        if wheel:
            events.append({"kind": "mouse", "wheel": {"vertical": wheel}})
        if not events:
            raise ValueError("nothing to do: give a move, a button or a wheel turn")
        await self.send(events)

    async def end(self) -> None:
        """Let go of the mouse. Detaching needs release_all, so it only happens when nothing else is held."""
        if not self.inputs.mouse_supported:
            return
        held = [k for k in self.inputs.held if k.startswith("mouse:")]
        if len(held) == len(self.inputs.held):
            await self.inputs.release_all()
        elif held:
            await self.send([button_event(k.split(":")[1], "release") for k in held])


class LiveMouse:
    """A browser's stream of mouse operations, merged and paced to what the firmware can send.

    Operations are ``["move", dx, dy]``, ``["wheel", n]`` and ``["press"|"release"|"tap", button]``. Their order is
    kept (a click lands where the pointer was), only neighbouring moves and wheel turns are added together.
    """

    def __init__(self, mouse: Mouse, on_error: Callable[[str], Awaitable[None]]):
        self.mouse = mouse
        self.on_error = on_error
        self.ops: list[list[Any]] = []
        self.wake = asyncio.Event()
        self.used = False
        self._task = asyncio.create_task(self._pump(), name="live-mouse")

    def push(self, op: Any) -> None:
        """Queue one operation from the browser. Raises ValueError for anything malformed."""
        if not isinstance(op, list) or not op:
            raise ValueError("invalid mouse operation")
        kind, args = op[0], op[1:]
        if kind in ("press", "release", "tap") and len(args) == 1:
            button_event(args[0], kind)
        elif not (kind == "move" and len(args) == 2 or kind == "wheel" and len(args) == 1) \
                or any(type(a) is not int or abs(a) > 10_000 for a in args):
            raise ValueError("invalid mouse operation")
        if kind in ("move", "wheel") and self.ops and self.ops[-1][0] == kind:
            self.ops[-1] = [kind, *(a + b for a, b in zip(self.ops[-1][1:], args, strict=True))]
        elif len(self.ops) >= MAX_LIVE_OPS and kind != "release":
            return                                      # hopelessly behind: never drop a release, though
        else:
            self.ops.append([kind, *args])
        self.wake.set()

    def _take(self) -> list[dict[str, Any]]:
        events = []
        for kind, *args in self.ops:
            if kind == "move":
                steps = split_move(*args)[:LIVE_REPORTS]
                if steps:
                    events.append(move_event(steps))
            elif kind == "wheel":
                turn = max(-MAX_WHEEL, min(MAX_WHEEL, args[0]))
                if turn:
                    events.append({"kind": "mouse", "wheel": {"vertical": turn}})
            else:
                events.append(button_event(args[0], kind))
        self.ops = []
        return events

    async def _pump(self) -> None:
        last_error = ""
        while True:
            await self.wake.wait()
            self.wake.clear()
            events = self._take()
            if not events:
                continue
            pending = 1
            try:
                for i in range(0, len(events), 60):     # 64 events is the firmware's limit
                    pending = await self.mouse.send(events[i:i + 60])
                self.used = True
                last_error = ""
            except (InputUnsupported, UltimateError) as exc:
                self.ops = []
                if str(exc) != last_error:              # report each distinct problem once
                    last_error = str(exc)
                    await self.on_error(last_error)
            # Wait until the firmware has caught up, so the pointer never lags behind the hand.
            await asyncio.sleep(REPORT_SECONDS * max(1, min(pending, 25)))

    async def close(self) -> None:
        self._task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await self._task
        if self.used:
            with contextlib.suppress(Exception):
                await self.mouse.end()
