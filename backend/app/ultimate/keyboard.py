"""Live typing for the full-screen C64 desktop (WS /ws/keyboard).

The browser sends what should be held right now, not single presses and releases, so nothing can get stuck.
Each state stays long enough for the C64 to see it: the KERNAL looks at the keyboard 60 times a second, GEOS and
other programs once per video frame (20 ms on PAL).
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable

from .client import UltimateError
from .input import InputController, InputUnsupported, resolve_key

STEP_SECONDS = 0.025
MAX_WAITING = 200               # a few seconds of very fast typing


class LiveKeyboard:
    def __init__(self, inputs: InputController, on_error: Callable[[str], Awaitable[None]]):
        self.inputs = inputs
        self.on_error = on_error
        self.states: deque[tuple[str, ...]] = deque()
        self.wake = asyncio.Event()
        self.closing = False
        self._task = asyncio.create_task(self._pump(), name="live-keyboard")

    def push(self, key: str) -> None:
        """What is held from now on: a key or combination ("a", "commodore+c"), "" for nothing. RESTORE is a tap."""
        if not isinstance(key, str) or len(key) > 80:
            raise ValueError("invalid key")
        keys = resolve_key(key) if key else ()
        if "restore" in keys and len(keys) > 1:
            raise ValueError("RESTORE can only be tapped on its own")
        if len(self.states) >= MAX_WAITING:
            self.states.clear()                     # the C64 stopped listening long ago
        self.states.append(keys)
        self.wake.set()

    async def _pump(self) -> None:
        last_error = ""
        while True:
            if not self.states:
                if self.closing:
                    return
                self.wake.clear()
                await self.wake.wait()
                continue
            keys = self.states.popleft()
            try:
                if keys == ("restore",):
                    await self.inputs.tap_key("restore")    # what is held stays held (C= + RESTORE)
                else:
                    await self.inputs.set_keys(keys)
                last_error = ""
            except (InputUnsupported, UltimateError) as exc:
                self.states.clear()
                if str(exc) != last_error and not self.closing:     # report each distinct problem once
                    last_error = str(exc)
                    await self.on_error(last_error)
            if not self.closing:
                await asyncio.sleep(STEP_SECONDS)

    async def close(self) -> None:
        """Let go of everything. Finishes a request that is under way first: its key would stay down otherwise."""
        self.closing = True
        self.states.clear()
        if self.inputs.mode == "rest":
            self.states.append(())
        self.wake.set()
        await asyncio.wait({self._task}, timeout=10)    # goes on by itself if whoever waits here is cancelled
        self._task.cancel()
