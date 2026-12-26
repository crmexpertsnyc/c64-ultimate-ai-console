"""Universal game launcher and multi-disk session state.

launch_game() picks a method from the media type (or the game's stored preference):

  prg  → run_prg (upload or device path)
  crt  → run_crt
  sid  → sidplay, mod → modplay
  t64  → extract first file locally → run_prg upload
  disk → mount drive A (read-only upload for local files) → reset → wait for READY.
         → type load command (default LOAD"*",8,1) → wait for READY. → RUN
         Optionally fall back to "dma_first_prg" (extract first PRG from the image).

Each launch runs as a job with step-by-step progress published over the event hub.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy.orm import sessionmaker

from app.library.media import DiskImage, p00_extract_prg, t64_extract_prg
from app.library.repository import LibraryRepository, game_to_dict
from app.models.db import Game, Media
from app.ultimate.input import InputUnsupported

from .audit import AuditService
from .device import DeviceService
from .events import EventHub
from .storage import StorageError

log = logging.getLogger("c64.launcher")

DISK_FORMATS = {"d64", "d71", "d81", "g64", "g71"}
DEFAULT_LOAD = 'LOAD"*",8,1'
MENU_AFTER, MENU_WAIT = 6.0, 180.0      # seconds without READY. before the person is asked to look, and before giving up
TEENSYROM_MENU = ("The TeensyROM menu is on your C64. Press F2 on the C64's keyboard to go to BASIC. "
                  "The game then loads by itself.")
OTHER_MENU = ("The C64 is not in BASIC yet. If a cartridge menu is showing, choose BASIC there (F2 on a TeensyROM). "
              "The game then loads by itself.")


class LaunchError(Exception):
    pass


def library_id(game_id: int | None) -> int | None:
    """A game started straight from the C64's stick has a number below zero while it runs: it is not in the library."""
    return game_id if game_id and game_id > 0 else None


class LaunchCanceled(LaunchError):
    """A person stopped the start. Nothing more is sent; what was already sent stays."""


@dataclass
class Step:
    name: str
    status: str = "pending"  # pending | running | ok | skipped | failed
    detail: str = ""
    at: float = 0.0


@dataclass
class LaunchJob:
    id: str
    game_id: int
    title: str
    method: str
    status: str = "running"  # running | done | failed | canceled
    steps: list[Step] = field(default_factory=list)
    error: str | None = None
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    played: bool = True             # False: only a disk was put in
    needs: str | None = None        # what the person has to do on the C64 before the start can go on
    load_seconds: float = 0.0       # estimate: the disk is still loading for this long after the launch

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["gameId"] = library_id(d.pop("game_id"))
        d["startedAt"] = d.pop("started_at")
        d["finishedAt"] = d.pop("finished_at")
        d["loadSeconds"] = round(d.pop("load_seconds"))
        return d


@dataclass
class SessionState:
    game_id: int | None = None          # below zero: started from the stick, not a library game (see library_id)
    title: str | None = None
    format: str | None = None
    disks: list[dict[str, Any]] = field(default_factory=list)  # {mediaId, diskNumber, label, path}
    current_disk: int | None = None  # disk number
    drive: str = "a"
    joystick_port: int | None = None
    started_at: float | None = None
    missing_disks: list[int] = field(default_factory=list)
    inserted: str = ""               # confirmed: the C64 names this disk | sent: it only says that a disk is in

    def to_dict(self) -> dict[str, Any]:
        return {"missingDisks": self.missing_disks, "inserted": self.inserted,
                "gameId": library_id(self.game_id), "title": self.title, "format": self.format, "disks": self.disks,
                "currentDisk": self.current_disk, "drive": self.drive, "joystickPort": self.joystick_port,
                "startedAt": self.started_at, "diskCount": sum(d.get("role") != "save" for d in self.disks)}


_PRINTED = re.compile(r"(?i)(?:dis[kc](?:ette)?|part|teil|tape)?\s*(\d{1,2}|[a-h])?\s*"
                      r"(?:of\s*\d+\s*)?(?:(?:side|seite)\s*([ab12]))?$")
SAVE_FROM = 90                      # save disks come after every game disk


def printed(label: str | None, number: int) -> tuple[int, str | None]:
    """The disk and side as printed on the disk. Files are numbered through (1A 1B 2A 2B are 1 to 4), games ask for "disk 2"."""
    m = _PRINTED.search((label or "").strip())
    if not m or not m[2]:
        return number, None
    disk = int(m[1]) if m[1] and m[1].isdigit() else ord(m[1].lower()) - 96 if m[1] else 1
    return disk, {"1": "A", "2": "B"}.get(m[2], m[2].upper())


def find_disk(disks: list[dict[str, Any]], disk: int | None, side: str | None,
              current: int | None = None) -> dict[str, Any] | None:
    """The file for "disk 2", "side B" or "disk 2 side B". None when it is not there: never another one instead."""
    games = [d for d in disks if d.get("role") != "save"]
    if not any(d["side"] for d in games):
        n = disk if disk is not None else {"A": 1, "B": 2}.get(side or "")
        return None if disk is not None and side == "B" else next((d for d in games if d["diskNumber"] == n), None)
    if disk is None:
        disk = next((d["disk"] for d in games if d["diskNumber"] == current), 1)
    return next((d for d in games if d["disk"] == disk and d["side"] == (side or "A")), None)


def load_time(data: bytes, fmt: str | None) -> float:
    try:
        if fmt in ("d64", "d71", "d81") and (found := DiskImage(data, fmt).boot_prg()):
            return min(240.0, 5 + len(found[1]) / 400)
    except (ValueError, IndexError):
        pass
    return 60.0


def resolve_method(game: Game, media: Media) -> str:
    if game.preferred_launch and game.preferred_launch != "auto":
        return game.preferred_launch
    fmt = media.format
    if fmt == "prg":
        return "run_prg"
    if fmt == "crt":
        return "run_crt"
    if fmt == "sid":
        return "sid"
    if fmt == "mod":
        return "mod"
    if fmt == "t64":
        return "t64_extract"
    if fmt == "p00":
        return "p00_extract"
    if fmt in DISK_FORMATS:
        return "mount_and_load"
    raise LaunchError(f"don't know how to launch format {fmt}")


class Launcher:
    def __init__(self, device: DeviceService, session_factory: sessionmaker, hub: EventHub, audit: AuditService):
        self.device = device
        self.sf = session_factory
        self.hub = hub
        self.audit = audit
        self.session = SessionState()
        self.jobs: dict[str, LaunchJob] = {}
        self._stops: dict[str, asyncio.Event] = {}      # one per start that is running: set = send nothing more
        self._task: asyncio.Task | None = None
        self._lock = asyncio.Lock()
        # Called (as background tasks) after a successful launch, e.g. automatic cover art.
        self.after_launch: list = []
        self.save_disks = lambda game_id: []        # set by the platform: writable disks of a game on the C64's storage
        self.save_path = None                       # set by the platform: where one of them is now, or an error

    # ----------------------------------------------------------------- public
    def current_job(self) -> LaunchJob | None:
        running = [j for j in self.jobs.values() if j.status == "running"]
        return running[-1] if running else None

    async def launch(self, game_id: int, *, disk: int | None = None, method: str | None = None,
                     source: str = "api", user_command: str | None = None, wait: bool = False,
                     played: bool = True) -> LaunchJob:
        with self.sf() as s:
            repo = LibraryRepository(s)
            game = repo.get(game_id)
            if game is None:
                raise LaunchError(f"game {game_id} not found")
            media_list = [m for m in game.media if not m.missing]
            if not media_list:
                raise LaunchError(f"{game.title} has no available media files")
            startable = sorted((m for m in media_list if (m.info or {}).get("role") != "save"),
                               key=lambda m: (m.disk_number, m.path))
            if not startable:
                raise LaunchError(f"{game.title} has only a save disk here. The game itself is missing.")
            media = next((m for m in startable if m.disk_number == disk), None) if disk else startable[0]
            if media is None:
                raise LaunchError(f"{game.title} has no disk {disk} here (available: "
                                  f"{', '.join(str(m.disk_number) for m in startable)}).")
            chosen = method or resolve_method(game, media)
            snapshot = game_to_dict(game)
            media_snapshot = {"id": media.id, "path": media.path, "storage": media.storage, "format": media.format,
                              "diskNumber": media.disk_number}
        return await self._begin(snapshot, media_snapshot, chosen, source, user_command, wait, played)

    async def launch_from_stick(self, title_id: int, title: str, files: list[dict[str, Any]], load_seconds: float = 0,
                                source: str = "ui") -> LaunchJob:
        """Start a game that is on the C64's own storage and not in the library. ``files``: path on the C64, format,
        diskNumber, label, info, and data for a file that has to be unpacked first. Nothing is written there."""
        media = [{"id": None, "storage": "device", "missing": False, "label": None, "info": {}, **f} for f in files]
        fmt = media[0]["format"]
        chosen = "mount_and_load" if fmt in DISK_FORMATS else {"prg": "run_prg", "crt": "run_crt", "t64": "t64_extract",
                                                              "p00": "p00_extract"}.get(fmt)
        if chosen is None:
            raise LaunchError(f"The C64 can't start {fmt.upper()} files from here.")
        game = {"id": -title_id, "title": title, "media": media, "numDisks": None, "loadSeconds": load_seconds}
        return await self._begin(game, media[0], chosen, source, None, False, True)

    async def _begin(self, snapshot: dict[str, Any], media_snapshot: dict[str, Any], chosen: str, source: str,
                     user_command: str | None, wait: bool, played: bool) -> LaunchJob:
        if self.current_job():
            raise LaunchError("another launch is in progress")
        job = LaunchJob(id=uuid.uuid4().hex[:10], game_id=snapshot["id"], title=snapshot["title"], method=chosen)
        self.jobs[job.id] = job
        self._stops[job.id] = asyncio.Event()
        if len(self.jobs) > 50:
            for old in list(self.jobs)[:-50]:
                self.jobs.pop(old, None)
        job.played = played
        coro = self._run(job, snapshot, media_snapshot, source, user_command)
        if wait:
            await coro
        else:
            self._task = asyncio.create_task(coro, name=f"launch-{job.id}")
        return job

    def cancel(self, job_id: str) -> LaunchJob:
        """Stops a start between two steps, or while it waits. A command that is on its way is not cut off, because then
        nobody would know whether the C64 got it."""
        job, stop = self.jobs.get(job_id), self._stops.get(job_id)
        if job is None:
            raise LookupError("There is no such start.")
        if job.status != "running" or stop is None:
            raise LaunchError("That start is over already.")
        stop.set()
        return job

    async def _pause(self, job: LaunchJob, waiting):  # noqa: ANN001, ANN202
        """Waits for ``waiting`` (only looking, nothing is sent), or until the person stops the start."""
        stop = self._stops[job.id]
        task, stopped = asyncio.ensure_future(waiting), asyncio.ensure_future(stop.wait())
        try:
            await asyncio.wait({task, stopped}, return_when=asyncio.FIRST_COMPLETED)
            if stop.is_set():
                raise LaunchCanceled("Stopped by you.")
            return task.result()
        finally:
            for t in (task, stopped):
                t.cancel()

    def _save_disks(self, game_id: int) -> list[dict[str, Any]]:
        return [{"mediaId": None, "locationId": x["id"], "diskNumber": SAVE_FROM + 1 + n, "label": x["path"].rpartition("/")[2],
                 "path": x["devicePath"], "storage": "device", "role": "save", "writable": True, "disk": None, "side": None}
                for n, x in enumerate(self.save_disks(game_id))]

    def refresh_disks(self) -> None:
        """A save disk was made while its game is running: it can be chosen at once. Numbers in use stay."""
        s = self.session
        if s.game_id and s.disks:
            known = {d["path"] for d in s.disks}
            last = max((d["diskNumber"] for d in s.disks), default=0)
            new = [d for d in self._save_disks(s.game_id) if d["path"] not in known]
            s.disks = s.disks + [{**d, "diskNumber": max(last, SAVE_FROM) + 1 + n} for n, d in enumerate(new)]
            self._publish()

    async def mount_disk(self, number: int, source: str = "api", user_command: str | None = None,
                         drive: str | None = None, confirm: bool = False) -> dict[str, Any]:
        """Insert a disk of the running game: no reset, no RUN. ``drive``: for games that use two drives; the session keeps
        its own. A disk the game may be writing to is only taken out after a yes."""
        if not self.session.game_id or not self.session.disks:
            raise LaunchError("no multi-disk game is active; start a game first")
        if self.current_job():
            raise LaunchError("The game is still being started. Change the disk when that is done.")
        disk = next((d for d in self.session.disks if d["diskNumber"] == number), None)
        if disk is None:
            available = ", ".join(str(d["diskNumber"]) for d in self.session.disks)
            raise LaunchError(f"{self.session.title} has no disk {number} (available: {available})")
        target, here = drive or self.session.drive, self.session
        inside = next((d for d in here.disks if d["diskNumber"] == here.current_disk), None) if target == here.drive else None
        if inside and inside.get("writable") and inside is not disk and not confirm:
            raise LaunchError("A save disk is in the drive. Wait until the drive light is off, then confirm the change.")
        async with self.audit.action(source, "session.mount_disk", user_command,
                                     {"disk": number, "game": here.title}) as rec, \
                self.device.coordinator.use(f"inserting disk {number}", source):
            if self.session is not here:
                raise LaunchError("Another game was started meanwhile. No disk was changed.")
            path = disk["path"]
            if disk.get("locationId") and self.save_path is not None:
                try:
                    path = disk["path"] = await self.save_path(disk["locationId"])
                except (StorageError, OSError) as exc:
                    raise LaunchError(f"The save disk was not inserted: {exc}") from exc
            await self._mount(path, disk["storage"], target, writable=bool(disk.get("writable")))
            if target == here.drive:
                here.current_disk = number
            rec.set_response({"mounted": disk["path"], "disk": number, "inserted": here.inserted})
        self._publish()
        return here.to_dict()

    async def mount_named(self, disk: int | None, side: str | None, source: str = "api", user_command: str | None = None,
                          confirm: bool = False) -> dict[str, Any]:
        """"Disk 2 side B", as printed on the disk."""
        found = find_disk(self.session.disks, disk, side, self.session.current_disk)
        if found is None:
            if not self.session.disks:
                raise LaunchError("no multi-disk game is active; start a game first")
            what = " ".join(x for x in (f"disk {disk}" if disk else "", f"side {side}" if side else "") if x)
            raise LaunchError(f"{self.session.title} has no {what} here.")
        return await self.mount_disk(found["diskNumber"], source, user_command, confirm=confirm)

    async def insert_only(self, game_id: int, disk: int | None, source: str) -> LaunchJob | None:
        """Put a disk in without starting anything. For the running game this is a disk change, so nothing restarts."""
        if self.session.game_id == game_id and self.session.disks and self.session.current_disk:
            await self.mount_disk(disk or self.session.current_disk, source)
            return None
        return await self.launch(game_id, disk=disk, method="mount_only", source=source, wait=True, played=False)

    async def next_disk(self, source: str = "api", user_command: str | None = None, confirm: bool = False) -> dict[str, Any]:
        return await self.mount_disk(self._relative_disk(+1), source, user_command, confirm=confirm)

    async def previous_disk(self, source: str = "api", user_command: str | None = None, confirm: bool = False) -> dict[str, Any]:
        return await self.mount_disk(self._relative_disk(-1), source, user_command, confirm=confirm)

    def _relative_disk(self, delta: int) -> int:
        numbers = sorted(d["diskNumber"] for d in self.session.disks if d.get("role") != "save")
        if not numbers:
            raise LaunchError("no multi-disk game is active")
        cur = self.session.current_disk or numbers[0]
        if cur not in numbers:                                  # a save disk is in: back to a disk by its number
            raise LaunchError("A save disk is in the drive. Choose the disk the game asks for.")
        idx = numbers.index(cur)
        new = idx + delta
        if not 0 <= new < len(numbers):
            raise LaunchError(f"already at {'last' if delta > 0 else 'first'} disk ({cur} of {len(numbers)})")
        return numbers[new]

    # -------------------------------------------------------------- internals
    def _publish(self, job: LaunchJob | None = None) -> None:
        if job:
            self.hub.publish("launch", job.to_dict())
        self.hub.publish("session", self.session.to_dict())

    async def _step(self, job: LaunchJob, name: str, coro=None, detail: str = ""):  # noqa: ANN001
        if self._stops[job.id].is_set():
            if coro is not None:
                coro.close()
            raise LaunchCanceled("Stopped by you.")
        step = Step(name=name, status="running", detail=detail, at=time.time())
        job.steps.append(step)
        self._publish(job)
        try:
            result = await coro if coro is not None else None
        except Exception as exc:
            step.status, step.detail = "failed", str(exc)
            self._publish(job)
            raise
        step.status = "ok"
        if isinstance(result, str) and result:
            step.detail = result
        self._publish(job)
        return result

    def _skip(self, job: LaunchJob, name: str, detail: str) -> None:
        job.steps.append(Step(name=name, status="skipped", detail=detail, at=time.time()))
        self._publish(job)

    async def _mount(self, path: str, storage: str, drive: str = "a", writable: bool = False) -> None:
        """Library disks go in read-only, so an original can't change. Save disks on the C64's storage can be written."""
        dev = self.device
        drives = {d.id: d for d in dev.drive_list}
        if drive in drives and not drives[drive].enabled and dev.caps.usable("driveControl"):
            await dev.drives.power(drive, True)
        if storage == "device":
            await dev.drives.mount_device_path(drive, path, "readwrite" if writable else "readonly")
        else:
            await dev.drives.mount_local_file(drive, Path(path))
        self.session.inserted = "sent"
        if dev.caps.usable("driveStatus"):
            await dev.refresh_drives()
            dev.publish_status()
            got = next((d for d in dev.drive_list if d.id == drive), None)
            name = re.split(r"[\\/]", got.image_file or "")[-1] if got else ""
            if storage == "device" and name:                    # a disk sent from here gets a name of the C64's own
                want = path.rpartition("/")[2]
                if name.lower() != want.lower():
                    raise LaunchError(f"The C64 reports {name} in drive {drive.upper()} instead of {want}.")
                self.session.inserted = "confirmed"

    async def _run(self, job: LaunchJob, game: dict[str, Any], media: dict[str, Any], source: str,
                   user_command: str | None) -> None:
        async with self._lock:
            try:
                async with self.device.coordinator.use(f"starting {job.title}", source), \
                        self.audit.action(source, f"launch.{job.method}", user_command,
                                          {"gameId": job.game_id, "title": job.title, "method": job.method}) as rec:
                    await self._execute(job, game, media)
                    rec.set_response({"job": job.id, "steps": [s.name for s in job.steps]})
                job.status = "done"
                if not job.played or library_id(job.game_id) is None:
                    return
                for hook in self.after_launch:
                    asyncio.create_task(hook(job))
                with self.sf() as s:
                    g = s.get(Game, job.game_id)
                    if g:
                        LibraryRepository(s).record_play(g)
            except LaunchCanceled as exc:
                job.status, job.error = "canceled", str(exc)
                await self.device.release_all_inputs(reason="start stopped")
            except Exception as exc:  # noqa: BLE001
                job.status, job.error = "failed", str(exc)
                log.warning("launch %s failed: %s", job.title, exc)
                await self.device.release_all_inputs(reason="launch failure")
            finally:
                job.finished_at = time.time()
                self._stops.pop(job.id, None)
                self._publish(job)

    async def _execute(self, job: LaunchJob, game: dict[str, Any], media: dict[str, Any]) -> None:
        dev = self.device
        method = job.method
        path, storage, fmt = media["path"], media["storage"], media["format"]
        local = storage == "local"
        if local and not Path(path).is_file():
            raise LaunchError(f"file not found: {path}")

        disks = [d for d in game["media"] if d["format"] in DISK_FORMATS and not d["missing"]]
        have = {d["diskNumber"] for d in disks if (d["info"] or {}).get("role") != "save"}
        total = max([game["numDisks"] or 0, *have]) if have else 0
        saves = self._save_disks(game["id"])
        self.session = SessionState(
            game_id=game["id"], title=game["title"], format=fmt,
            disks=[{"mediaId": d["id"], "diskNumber": d["diskNumber"], "label": d["label"], "path": d["path"],
                    "storage": d["storage"], "role": (d["info"] or {}).get("role"), "writable": False,
                    **dict(zip(("disk", "side"), printed(d["label"], d["diskNumber"]), strict=True))} for d in disks] + saves,
            missing_disks=[n for n in range(1, total + 1) if n not in have],
            current_disk=media["diskNumber"] if fmt in DISK_FORMATS else None,
            joystick_port=game.get("joystickPort"), started_at=time.time(),
        )
        if game.get("joystickPort") in (1, 2):
            dev.inputs.set_joystick_port(game["joystickPort"])
        self._publish(job)

        runner_kinds = {"run_prg": "run_prg", "load_prg": "load_prg", "run_crt": "run_crt", "sid": "sid", "mod": "mod"}
        if method in runner_kinds:
            kind = runner_kinds[method]
            kw = {"device_path": path} if not local else {"local_path": Path(path)}
            await self._step(job, f"{kind} {Path(path).name}", dev.runners.run(kind, **kw))
        elif method == "t64_extract":
            if not local and not media.get("data"):
                raise LaunchError("T64 extraction needs a local file")
            name, prg = t64_extract_prg(media.get("data") or Path(path).read_bytes())
            await self._step(job, f"extract '{name}' from T64", None, f"{len(prg)} bytes")
            await self._step(job, "run_prg (upload)", dev.client.run_prg_upload(prg, f"{name or 'tape'}.prg"))
        elif method == "p00_extract":
            if not local and not media.get("data"):
                raise LaunchError("P00 extraction needs a local file")
            name, prg = p00_extract_prg(media.get("data") or Path(path).read_bytes())  # works on every firmware
            await self._step(job, f"unpack '{name}' from P00", None, f"{len(prg)} bytes")
            await self._step(job, "run_prg (upload)", dev.client.run_prg_upload(prg, f"{name or 'program'}.prg"))
        elif method == "dma_first_prg":
            if not local or fmt not in ("d64", "d71", "d81"):
                raise LaunchError("dma_first_prg needs a local D64/D71/D81 image")
            found = DiskImage(Path(path).read_bytes(), fmt).boot_prg()
            if not found:
                raise LaunchError("no PRG file on the disk image")
            entry, prg = found
            # Mount as well so games that load further files from disk keep working.
            await self._step(job, f"mount {Path(path).name} on drive A", self._mount(path, storage))
            if not dev.caps.usable("runPrg"):
                raise InputUnsupported("runPrg is not supported by this device")
            await self._step(job, f"run_prg '{entry.name}' via DMA", dev.client.run_prg_upload(prg, f"{entry.name}.prg"))
        elif method in ("mount_and_load", "mount_only"):
            await self._step(job, f"mount {Path(path).name} on drive A", self._mount(path, storage))
            if method == "mount_only":
                return
            await self._load_from_disk(job, game)
        else:
            raise LaunchError(f"unknown launch method {method}")

        if game.get("needsFire") and method != "load_prg":        # loaded, not started: nothing is waiting for fire
            await self._pause(job, asyncio.sleep(job.load_seconds + float(game.get("startupDelay") or 3)))
            if dev.caps.supported("directJoystick"):
                port = game.get("joystickPort") or dev.inputs.joystick_port
                await self._step(job, f"press fire (port {port})", dev.inputs.tap_joystick(["fire"], port))
            else:
                self._skip(job, "press fire", "joystick injection not supported on this firmware")

    async def _load_from_disk(self, job: LaunchJob, game: dict[str, Any]) -> None:
        dev = self.device
        mode = dev.inputs.mode
        if mode == "none":
            raise InputUnsupported("disk mounted, but this firmware offers no way to type LOAD. Use a PRG, or "
                                   "set the game's launch method to dma_first_prg.")
        if game.get("resetBeforeLoad", True):
            await self._step(job, "reset C64", dev.client.reset())
            dev.caps.record_use("machineReset", True)
        delay = float(game.get("startupDelay") or 3.0)
        if dev.simulator is not None:
            delay = min(delay, 0.05)
        await self._step(job, "wait for BASIC READY.", self._pause(job, self._wait_ready(job, delay)))
        cmd = (game.get("loadCommand") or self._boot_command(game) or DEFAULT_LOAD).strip()
        run_after = bool(game.get("runAfterLoad", True)) and "RUN" not in cmd.upper().split(":")[-1:]
        job.load_seconds = 0.05 if dev.simulator is not None else game.get("loadSeconds") or await asyncio.to_thread(
            self._load_seconds, game)
        if run_after:
            queued = await self._step(job, f"type {cmd} and queue RUN", dev.inputs.load_then_run(cmd))
            if queued:
                return
        else:
            await self._step(job, f"type {cmd}", dev.inputs.type_text(cmd + "\r"))
            return
        timeout = float(game.get("loadTimeout") or 90)
        await self._step(job, "wait for load to finish", self._pause(job, self._wait_load_done(timeout)))
        await self._step(job, "type RUN", dev.inputs.type_text("RUN\r"))

    def _load_seconds(self, game: dict[str, Any]) -> float:
        """Roughly how long the first program takes to load at the 1541's normal speed (about 400 bytes a second)."""
        disk = next((d for d in self.session.disks if d["diskNumber"] == self.session.current_disk), None)
        try:
            if disk and disk["storage"] == "local":
                return load_time(Path(disk["path"]).read_bytes(), self.session.format)
        except OSError:
            pass
        return 60.0

    def _boot_command(self, game: dict[str, Any]) -> str | None:
        """LOAD"<boot program>",8,1 when the disk's boot program isn't its first directory entry
        (directory art, notes or data parts first); None → the default LOAD"*",8,1."""
        from app.library.media import loadable_name
        disk_no = self.session.current_disk or 1
        media = next((m for m in game.get("media", []) if m.get("diskNumber") == disk_no), None)
        info = (media or {}).get("info") or {}
        boot = info.get("boot")
        if boot and not info.get("bootIsFirst") and loadable_name(boot):
            return f'LOAD"{boot}",8,1'
        return None

    async def _wait_ready(self, job: LaunchJob, delay: float) -> str:
        """Waits for BASIC. A cartridge with a menu of its own, like the TeensyROM, takes the C64 there after a reset: then the
        person is told what to press, and the start goes on by itself once BASIC is there. No key is pressed for them."""
        await asyncio.sleep(delay)
        dev = self.device
        if not dev.caps.usable("memoryRead"):
            return f"waited {delay:.0f}s (screen not readable on this firmware)"
        started = time.monotonic()
        try:
            while time.monotonic() - started < MENU_WAIT:
                lines = await dev.inputs.read_text_screen()
                if lines is None:
                    return f"waited {delay:.0f}s (screen not readable)"
                if any(line.strip() == "READY." for line in lines):
                    return "READY. detected"
                if not job.needs or job.needs == OTHER_MENU:
                    needs = (TEENSYROM_MENU if any("teensyrom" in line.replace(" ", "").lower() for line in lines) else
                             OTHER_MENU if time.monotonic() - started > MENU_AFTER else None)
                    if needs and needs != job.needs:
                        job.needs = needs
                        self.hub.publish("launch", job.to_dict())
                await asyncio.sleep(0.25 if not job.needs else 1.0)
        finally:
            job.needs = None
        raise LaunchError("The C64 did not get to its READY. screen after the reset. If a cartridge menu is showing, choose "
                          "BASIC there and start the game again.")

    async def _wait_load_done(self, timeout: float) -> str:
        dev = self.device
        if not dev.caps.usable("memoryRead"):
            await asyncio.sleep(min(timeout, 20))
            return "waited 20s (screen not readable; timing is a guess)"
        deadline = time.monotonic() + timeout
        poll = 0.05 if dev.simulator is not None else 5.0     # rarely: every read can cut the load short
        while time.monotonic() < deadline:
            await asyncio.sleep(poll)
            lines = await dev.inputs.read_text_screen() or []
            load_rows = [i for i, line in enumerate(lines) if 'LOAD"' in line]
            if not load_rows:
                continue
            after = lines[load_rows[-1] + 1:]
            if any("ERROR" in line for line in after):
                raise LaunchError("C64 reported: " + next(line.strip() for line in after if "ERROR" in line))
            if any(line.strip() == "READY." for line in after):
                return "load complete"
        raise LaunchError(f"load did not finish within {timeout:.0f}s")
