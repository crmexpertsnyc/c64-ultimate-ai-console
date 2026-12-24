"""The program for the C64 itself: makes copies, and starts the game that a paired copy asks for.

The C64 never connects to anything. The program leaves a note in its own memory; the console reads those 18 bytes, and only
while it waits for them. So there is no open port, no password on the C64, and nothing that could be asked except "start one of
the games in your list".
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import secrets
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.library.c64client import BOX, BOX_SIZE, MOST, ClientError, budget, build, read_box
from app.models.db import Game
from app.models.native import PairedDevice
from app.profiles import current_profile, profile_id

log = logging.getLogger("c64.native")
EVERY, WAIT_FOR, GAP = 2.0, 2 * 3600, 5.0  # seconds between looks, how long it waits, and between two starts
DAYS = 30


def _aware(d: datetime | None) -> datetime | None:
    return d.replace(tzinfo=UTC) if d and d.tzinfo is None else d


def _players(n: str | None) -> str:
    return "" if not n else "1 PLAYER" if n == "1" else f"{n} PLAYERS"


class Native:
    def __init__(self, container):  # noqa: ANN001
        self.c = container
        self.until = 0.0
        self.last_start = 0.0
        self._task: asyncio.Task | None = None
        self._loading = False
        container.audit.watchers.append(self._saw)

    def _saw(self, call: dict[str, Any]) -> None:
        """Anything else that starts on the C64 ends the waiting: a running game is never disturbed by reading its memory."""
        what = str(call.get("operation") or "")
        if (
            not self._loading
            and call.get("ok")
            and (what.startswith("runners.") or what in ("machine.reboot", "machine.poweroff"))
        ):
            self.until = 0.0

    # ------------------------------------------------------------ making a copy
    def _list(self) -> tuple[list[int], list[dict[str, Any]], list[int]]:
        """Favorites and what was played last always fit; the rest by title."""
        with self.c.sf() as s:
            rows = [
                g
                for g in s.scalars(select(Game).where(Game.category.in_(("game", "demo", "tool"))).order_by(Game.title))
                if any(not m.missing for m in g.media)
            ]
            played = sorted((g for g in rows if g.last_played), key=lambda g: _aware(g.last_played), reverse=True)[:20]
            first = {g.id for g in played}
            chosen = sorted(rows, key=lambda g: (not g.favorite, g.id not in first))[:MOST]
            chosen.sort(key=lambda g: g.title.lower())
            ids = [g.id for g in chosen]
            games = [
                {
                    "title": g.title,
                    "favorite": g.favorite,
                    "line1": ", ".join(str(x) for x in (g.publisher, g.year) if x) or "MAKER AND YEAR NOT KNOWN",
                    "line2": ", ".join(
                        x
                        for x in (
                            _players(g.players),
                            f"PORT {g.joystick_port}" if g.joystick_port else "",
                            f"{g.num_disks} DISKS" if g.num_disks > 1 else "",
                            g.genre or "",
                        )
                        if x
                    )
                    or g.format,
                }
                for g in chosen
            ]
            return ids, games, [ids.index(g.id) for g in played if g.id in ids]

    def make(self, name: str = "", days: int = DAYS, may_start: bool = True) -> dict[str, Any]:
        ids, games, recent = self._list()
        if not games:
            raise ClientError("There are no games in the library yet.")
        key = secrets.token_bytes(8) if may_start else None
        prg = build(games, recent, datetime.now().strftime("%d.%m.%Y"), key)
        out = {"prg": prg, "games": len(games), "budget": budget(prg), "id": None}
        if key:
            with self.c.sf() as s:
                row = PairedDevice(
                    profile_id=profile_id(),
                    name=name.strip()[:60] or "C64",
                    games=ids,
                    key_hash=hashlib.sha256(key).hexdigest(),
                    expires_at=datetime.now(UTC) + timedelta(days=days),
                )
                s.add(row)
                s.commit()
                out["id"] = row.id
        return out

    async def start_on_c64(self, name: str, days: int, source: str) -> dict[str, Any]:
        dev = self.c.device
        if not dev.connected:
            raise ClientError("The C64 is not connected.")
        made = self.make(name, days)
        path = self.c.settings.data_path / f"c64client-{secrets.token_hex(4)}.prg"
        try:
            path.write_bytes(made["prg"])
            self._loading = True
            async with (
                self.c.audit.action(source, "native.start", None, {"copy": made["id"], "games": made["games"]}) as rec,
                dev.coordinator.use("starting the C64 program", source),
            ):
                await dev.runners.run("run_prg", local_path=path)
                rec.set_response({"ok": True})
        except Exception:
            self.revoke(made["id"])
            raise
        finally:
            self._loading = False
            with contextlib.suppress(OSError):
                path.unlink()
        self.listen()
        return {k: v for k, v in made.items() if k != "prg"}

    # ------------------------------------------------------------ the copies
    def list(self) -> dict[str, Any]:
        now = datetime.now(UTC)
        with self.c.sf() as s:
            rows = s.scalars(select(PairedDevice).order_by(PairedDevice.id.desc())).all()
            copies = [
                {
                    "id": r.id,
                    "name": r.name,
                    "games": len(r.games),
                    "madeAt": _aware(r.made_at).isoformat(),
                    "expiresAt": _aware(r.expires_at).isoformat(),
                    "uses": r.uses,
                    "lastResult": r.last_result,
                    "lastUsed": _aware(r.last_used).isoformat() if r.last_used else None,
                    "state": "stopped" if r.revoked_at else "expired" if _aware(r.expires_at) <= now else "ok",
                }
                for r in rows
            ]
        left = max(0, int(self.until - time.monotonic()))
        return {
            "copies": copies,
            "waiting": left > 0,
            "secondsLeft": left,
            "connected": self.c.device.connected,
            "canRead": bool(self.c.device.connected and self.c.device.caps.usable("memoryRead")),
        }

    def revoke(self, copy_id: int) -> None:
        with self.c.sf() as s:
            row = s.get(PairedDevice, copy_id)
            if row is None:
                raise LookupError("no such copy")
            row.revoked_at = row.revoked_at or datetime.now(UTC)
            s.commit()

    # ------------------------------------------------------------ waiting for a request
    def listen(self, on: bool = True) -> None:
        self.until = time.monotonic() + WAIT_FOR if on else 0.0
        if on and (self._task is None or self._task.done()):
            self._task = asyncio.create_task(self._wait(), name="c64-program")

    async def _wait(self) -> None:
        while time.monotonic() < self.until:
            await asyncio.sleep(EVERY)
            try:
                await self.look()
            except Exception as exc:  # noqa: BLE001 - one failed look must not end the waiting
                log.info("looking for a request failed: %s", type(exc).__name__)

    async def look(self) -> dict[str, Any] | None:
        """Reads the note once. Returns what happened when there was a request."""
        dev = self.c.device
        if (
            time.monotonic() >= self.until
            or not dev.connected
            or not dev.caps.usable("memoryRead")
            or self.c.launcher.current_job()
        ):
            return None
        note = read_box(await dev.client.read_memory(BOX, BOX_SIZE))
        if not note or not note["asks"]:
            return None
        now = datetime.now(UTC)
        with self.c.sf() as s:
            row = s.scalar(select(PairedDevice).where(PairedDevice.key_hash == hashlib.sha256(note["key"]).hexdigest()))
            if row is None:
                return {"started": False, "why": "unknown copy"}
            if row.last_number == note["number"]:
                return None  # the same request again: it was answered
            row.last_number, row.last_used = note["number"], now
            why = (
                "stopped"
                if row.revoked_at
                else "expired"
                if _aware(row.expires_at) <= now
                else "too fast"
                if time.monotonic() - self.last_start < GAP and self.last_start
                else "not in its list"
                if note["game"] >= len(row.games)
                else ""
            )
            gid = 0 if why else row.games[note["game"]]
            if not why and s.get(Game, gid) is None:
                why = "no longer in the library"
            if why:
                row.last_result = f"refused: {why}"
                s.commit()
                return {"started": False, "why": why}
            row.uses += 1
            row.last_result = "started"
            person, copy_id = row.profile_id, row.id
            s.commit()
        self.last_start = time.monotonic()
        token = current_profile.set(person if self.c.profiles.valid(person) else 1)
        try:
            job = await self.c.launcher.launch(gid, source="c64")
        except Exception as exc:  # noqa: BLE001 - shown next to the copy
            with self.c.sf() as s:
                s.get(PairedDevice, copy_id).last_result = f"could not start: {exc}"[:200]
                s.commit()
            return {"started": False, "why": str(exc)}
        finally:
            current_profile.reset(token)
        return {"started": True, "game": gid, "job": job.id}

    async def stop(self) -> None:
        self.until = 0.0
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task


def attach(container) -> Native:  # noqa: ANN001
    return Native(container)
