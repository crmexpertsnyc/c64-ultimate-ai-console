"""One machine, one thing at a time.

Launches, disk changes, drive modes, configuration writes and new disk images all change what the C64 is doing. The
buttons, the API, AI agents and automatic jobs share one ``MachineCoordinator``: whoever holds it finishes first. The
typed client takes it for every operation that needs it, so no route can forget to, and a longer job (a launch) holds it
from its first call to its last. A reset, reboot or power off is never made to wait: that is how a person gets out of a
stuck launch.
"""

from __future__ import annotations

import asyncio
import contextvars
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any


class MachineBusy(Exception):
    """Something else is using the machine."""


@dataclass(eq=False)
class Hold:
    label: str
    source: str = "system"
    since: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {"what": self.label, "source": self.source, "since": self.since}


_mine: contextvars.ContextVar[Hold | None] = contextvars.ContextVar("machine_hold", default=None)


class MachineCoordinator:
    WAIT_SECONDS = 3.0              # two quick clicks queue up; a launch in progress is reported instead

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self.holder: Hold | None = None

    @asynccontextmanager
    async def use(self, label: str, source: str = "system", wait: float | None = None):
        """Hold the machine. Nested use by the same job is free, so a launch can mount and reset."""
        current = _mine.get()
        if current is not None and current is self.holder:
            yield current
            return
        try:
            await asyncio.wait_for(self._lock.acquire(), self.WAIT_SECONDS if wait is None else wait)
        except TimeoutError:
            busy = self.holder.label if self.holder else "another action"
            raise MachineBusy(f"The C64 is busy ({busy}). Try again when it has finished.") from None
        hold = self.holder = Hold(label, source)
        token = _mine.set(hold)
        try:
            yield hold
        finally:
            _mine.reset(token)
            self.holder = None
            self._lock.release()

    def status(self) -> dict[str, Any] | None:
        return self.holder.to_dict() if self.holder else None
