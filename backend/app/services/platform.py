"""Machines, storage, copies and blank disks: one service behind the Devices and Files pages.

Copying (``_copy``) in one paragraph: read the source, look at the destination, skip a file that is already there and
identical, refuse one that is there and different, write, read the whole file back and compare. Only then is it recorded
as a copy. After a failure or a restart nothing is repeated by itself; Retry looks at the destination first.
"""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import logging
import secrets
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, or_, select

from app.library.formats import FITS
from app.library.media import DiskImage
from app.library.places import PLACE_OF
from app.library.scanner import DISK_FORMATS
from app.library.years import year_in
from app.models.collect import CollectItem
from app.models.db import Game, Media
from app.models.platform import (
    CapabilitySnapshot,
    Machine,
    MachineInterface,
    MediaLocation,
    StorageVolume,
    SyncRule,
    TransferItem,
    TransferJob,
)
from app.models.stick import Stick, StickCatalog, StickTitle
from app.profiles import profile_id
from app.ultimate.client import UltimateError, UltimateNotFound
from app.ultimate.trom import TeensyError, TeensyRom

from .sticks import Top, recognize, shared, top_of
from .storage import (
    MAX_FILE,
    FtpVolume,
    LocalVolume,
    SimVolume,
    StorageError,
    TeensyVolume,
    Volume,
    approved_folders,
    clean_path,
    device_name,
    may_reset,
)
from .tidy import exact_key, read_name
from .years import accepted

log = logging.getLogger("c64.platform")

ACTIVE = ("queued", "validating", "copying", "verifying")
MAX_ITEMS = 500
PLAN_SECONDS = 300
CARTRIDGE_FORMATS = FITS["teensyrom"]
DISK_SIZES = {"d71": 349_696, "d81": 819_200}


def disk_size(fmt: str, tracks: int | None) -> int:
    if fmt == "d64":
        return (683 + 17 * ((tracks or 35) - 35)) * 256
    return (tracks or 0) * 65_536 if fmt == "dnp" else DISK_SIZES[fmt]


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Platform:
    PATIENCE = 1.0

    def __init__(self, container):  # noqa: ANN001
        self.c = container
        self.sf = container.sf
        container.launcher.save_disks = self.save_disks
        container.launcher.save_path = self.save_path
        self.ftp_port = 21
        self.teensy_transport = None            # tests inject a mock
        self._volumes: dict[int, Volume] = {}
        self._seen_at = 0.0
        self._wake = asyncio.Event()
        self._tasks: list[asyncio.Task] = []
        self._plans: dict[str, dict[str, Any]] = {}
        self._write_lock = asyncio.Lock()       # one new file at a time, whoever asks
        self._cancel: set[int] = set()
        # why a file of an automatic copy must wait (set by auto_copy.py); without it such a job copies nothing
        self.auto_hold: Callable[[int, str], str | None] = lambda volume_id, folder: "automatic copies are not set up"
        self._was_there: set[int] = set()       # volumes connected at the last look, for "on connect"
        self._synced_media: dict[int, int] = {}  # rule → newest file it has seen, for "on import"
        self._recover()

    # ------------------------------------------------------------ life cycle
    def _recover(self) -> None:
        """Copies that were running when the console stopped wait for the user: the destination may have changed."""
        with self.sf() as s:
            for item in s.scalars(select(TransferItem).where(TransferItem.state.in_(ACTIVE))):
                item.state, item.error = "interrupted", "The console stopped during this copy."
            for job in s.scalars(select(TransferJob).where(TransferJob.state.in_(("queued", "running")))):
                job.state = "interrupted"
            s.commit()

    def _ensure_worker(self) -> None:
        """Started with the first copy, so a console that never copies runs nothing extra."""
        if not self._tasks or self._tasks[0].done():
            self._tasks = [asyncio.create_task(self._worker(), name="transfers", context=contextvars.Context())]

    def start_sync_loop(self) -> None:
        if not any(t.get_name() == "sync-rules" and not t.done() for t in self._tasks):
            self._ensure_worker()
            self._tasks.append(asyncio.create_task(self._sync_loop(), name="sync-rules",
                                                   context=contextvars.Context()))

    def on_start(self) -> None:
        if any(r["automatic"] for r in self.rules()):
            self.start_sync_loop()

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []

    @property
    def settings(self):  # noqa: ANN201
        return self.c.settings

    def need_writes(self) -> None:
        if not self.settings.HARDWARE_WRITES:
            raise StorageError("Writing to the C64's storage is off. Turn it on in Files → Storage settings.")

    # -------------------------------------------------------------- machines
    def _interface(self, s, kind: str, key: str, name: str, **facts: str) -> MachineInterface:  # noqa: ANN001
        row = s.scalar(select(MachineInterface).where(MachineInterface.key == key))
        if row is None:
            machine = Machine(name=name[:60])
            s.add(machine)
            s.flush()
            row = MachineInterface(machine_id=machine.id, kind=kind, key=key)
            s.add(row)
        for k, v in facts.items():
            setattr(row, k, v or "")
        row.last_seen = datetime.now(UTC)
        s.flush()
        return row

    def ultimate_interface(self, s) -> MachineInterface | None:  # noqa: ANN001
        dev = self.c.device
        info = dev.info
        if not dev.connected or info is None:
            return None
        sim = self.settings.SIMULATE_C64
        key = "simulator" if sim else f"ultimate:{info.unique_id or info.hostname or self.settings.C64_ULTIMATE_HOST}"
        row = self._interface(s, "simulator" if sim else "ultimate", key,
                              "Simulated C64" if sim else info.product or "C64 Ultimate",
                              product=info.product, firmware=info.firmware_version, fpga=info.fpga_version)
        states = {k: v.state for k, v in dev.caps.details.items()}
        snap = s.scalar(select(CapabilitySnapshot).where(
            CapabilitySnapshot.interface_id == row.id, CapabilitySnapshot.firmware == row.firmware,
            CapabilitySnapshot.fpga == row.fpga))
        if snap is None:
            s.add(CapabilitySnapshot(interface_id=row.id, firmware=row.firmware, fpga=row.fpga, states=states))
        elif snap.states != states:
            snap.states = states
        return row

    def teensy(self) -> TeensyRom | None:
        url = self.settings.TEENSYROM_URL.strip()
        return TeensyRom(url, self.teensy_transport) if url else None

    async def refresh(self, force: bool = False) -> dict[str, str]:
        """Look which storage is there now. Volumes that are gone stay in the list as unavailable."""
        if not force and time.monotonic() - self._seen_at < 10 and self._volumes:
            return {}
        problems: dict[str, str] = {}
        dev, st = self.c.device, self.settings
        found: list[tuple[str | None, Volume]] = [(None, LocalVolume(st.data_path / "storage"))]
        try:
            folders = approved_folders(st.HARDWARE_FOLDERS)
        except StorageError as exc:
            folders, problems["folders"] = [], str(exc)
        with self.sf() as s:
            row = self.ultimate_interface(s)
            ultimate_id = row.id if row else None
            s.commit()
        if ultimate_id and dev.simulator is not None:
            found += [("ultimate", SimVolume(r, dev.simulator, folders)) for r in ("Usb0", "SD")]
        elif ultimate_id:
            host = st.C64_ULTIMATE_HOST.split(":")[0]
            try:
                for root in await FtpVolume.roots(host, st.C64_ULTIMATE_PASSWORD, self.ftp_port):
                    found.append(("ultimate", FtpVolume(root, host, st.C64_ULTIMATE_PASSWORD, folders, self.ftp_port)))
            except (StorageError, FileNotFoundError) as exc:
                problems["ultimate"] = str(exc)
        api = self.teensy()
        carts: list[dict[str, Any]] = []
        if api:
            try:
                carts = await api.devices()
            except TeensyError as exc:
                problems["teensyrom"] = str(exc)
        for cart in carts:
            for key in ("sdStorage", "usbStorage"):
                store = cart.get(key) or {}
                if cart.get("isConnected") and store.get("available") and store.get("type") in ("SD", "USB"):
                    found.append((f"teensyrom:{cart['deviceId']}",
                                  TeensyVolume(api, cart["deviceId"], store["type"], str(cart.get("name") or ""))))
        tops = await self._tops([v for key, v in found if key == "ultimate"])
        with self.sf() as s:
            ids: dict[str | None, int | None] = {None: None, "ultimate": ultimate_id}
            for cart in carts:
                key = f"teensyrom:{cart['deviceId']}"
                ids[key] = self._interface(s, "teensyrom", key, str(cart.get("name") or "TeensyROM"),
                                           product="TeensyROM", firmware=str(cart.get("fwVersion") or "")).id
            volumes: dict[int, Volume] = {}
            volumes.update(self._sticks(s, ultimate_id, [v for key, v in found if key == "ultimate"], tops))
            for key, vol in found:
                if key == "ultimate":
                    continue
                iid = ids[key]
                match = StorageVolume.interface_id.is_(None) if iid is None else StorageVolume.interface_id == iid
                v = s.scalar(select(StorageVolume).where(match, StorageVolume.root == vol.root))
                if v is None:
                    v = StorageVolume(interface_id=iid, root=vol.root, label=vol.label)
                    s.add(v)
                    s.flush()
                v.last_seen, v.label = datetime.now(UTC), vol.label
                volumes[v.id] = vol
            for v in s.scalars(select(StorageVolume)):
                v.available = v.id in volumes
            s.commit()
        self._volumes, self._seen_at = volumes, time.monotonic()
        return problems

    @staticmethod
    async def _tops(volumes: list[Volume]) -> dict[str, Top]:
        """The top folder of every stick, which tells them apart. One that can't be read is left out."""
        out = {}
        for vol in volumes:
            try:
                out[vol.root] = top_of(await vol.list(""))
            except (StorageError, FileNotFoundError) as exc:
                log.info("top folder of %s: %s", vol.root, exc)
        return out

    @staticmethod
    def _sticks(s, interface_id: int | None, found: list[Volume], tops: dict[str, Top]) -> dict[int, Volume]:  # noqa: ANN001
        """The volume of each stick, whichever port it is in now. A stick that was never seen gets a new one."""
        rows = {v.id: v for v in s.scalars(select(StorageVolume).where(
            StorageVolume.interface_id == interface_id).order_by(StorageVolume.id))}
        seen = {k.volume_id: k for k in s.scalars(select(Stick).where(Stick.volume_id.in_(rows)))}
        match = recognize(tops, [(i, v.root, seen[i].port if i in seen else v.root, seen[i].top if i in seen else None)
                                 for i, v in rows.items()])
        out: dict[int, Volume] = {}
        for vol in found:
            top = tops.get(vol.root)
            if top is None:                 # not readable just now: say nothing about which stick it is
                continue
            v = rows.get(match.get(vol.root, 0))
            if v is None:
                taken = {r.root for r in rows.values()}
                root = next(r for n in range(1, 10_000) if (r := vol.root if n == 1 else f"{vol.root}#{n}") not in taken)
                v = StorageVolume(interface_id=interface_id, root=root, label=vol.label)
                s.add(v)
                s.flush()
                rows[v.id] = v
            stick = seen.get(v.id)
            if stick is None:
                stick = seen[v.id] = Stick(volume_id=v.id, name="")
                s.add(stick)
            stick.port, stick.top, v.last_seen = vol.root, top, datetime.now(UTC)
            v.label = f"{stick.name} ({vol.root})" if stick.name else vol.label
            out[v.id] = vol
        # two sticks that would read the same in a list get a number
        for v in rows.values():
            if v.id in seen and not seen[v.id].name:
                n = v.root.partition("#")[2]
                v.label = v.label.split(" (stick ")[0] + (f" (stick {n})" if n else "")
        return out

    def name_stick(self, volume_id: int, name: str) -> None:
        name = " ".join(name.split())[:40]
        with self.sf() as s:
            stick, v = s.get(Stick, volume_id), s.get(StorageVolume, volume_id)
            if stick is None or v is None:
                raise StorageError("There is no such stick.")
            stick.name = name
            v.label = f"{name} ({stick.port})" if name else f"C64 Ultimate – {stick.port}"
            s.commit()
        self._seen_at = 0.0                 # the next look writes the full label

    async def machines(self, force: bool = False) -> dict[str, Any]:
        problems = await self.refresh(force)
        with self.sf() as s:
            faces = list(s.scalars(select(MachineInterface).order_by(MachineInterface.id)))
            vols = list(s.scalars(select(StorageVolume).order_by(StorageVolume.id)))
            counts = dict(s.execute(select(MediaLocation.volume_id, func.count()).where(
                MediaLocation.role != "gone").group_by(MediaLocation.volume_id)).all())
            online = {v.interface_id for v in vols if v.available}
            if row := self.ultimate_interface(s):
                online.add(row.id)
            out = []
            for m in s.scalars(select(Machine).order_by(Machine.id)):
                mine = [f for f in faces if f.machine_id == m.id]
                if mine:
                    out.append({"id": m.id, "name": m.name, "interfaces": [
                        {"id": f.id, "kind": f.kind, "product": f.product, "firmware": f.firmware, "fpga": f.fpga,
                         "online": f.id in online, "lastSeen": _iso(f.last_seen)} for f in mine]})
            s.commit()
            return {"machines": out, "problems": problems, "writesOn": self.settings.HARDWARE_WRITES,
                    "busy": self.c.device.coordinator.status(),
                    "volumes": [self._volume_dict(v, counts.get(v.id, 0)) for v in vols]}

    def _volume_dict(self, v: StorageVolume, copies: int = 0) -> dict[str, Any]:
        vol = self._volumes.get(v.id)
        return {"id": v.id, "interfaceId": v.interface_id, "root": self._port(v),
                "label": v.label, "available": v.available,
                "kind": vol.kind if vol else None, "copies": copies, "lastSeen": _iso(v.last_seen),
                "interrupts": bool(vol and vol.interrupts),
                "writable": bool(vol and vol.writable_folders() and (vol.kind == "local" or self.settings.HARDWARE_WRITES)),
                "folders": vol.writable_folders() if vol else []}

    def rename_machine(self, machine_id: int, name: str) -> None:
        with self.sf() as s:
            m = s.get(Machine, machine_id)
            if m is None or not name.strip():
                raise StorageError("There is no such machine.")
            m.name = name.strip()[:60]
            s.commit()

    def move_interface(self, interface_id: int, machine_id: int) -> None:
        """"This cartridge is in that C64": both then count as one machine."""
        with self.sf() as s:
            f, m = s.get(MachineInterface, interface_id), s.get(Machine, machine_id)
            if f is None or m is None:
                raise StorageError("There is no such device.")
            f.machine_id = m.id
            s.commit()

    # ----------------------------------------------------------------- files
    def connected_at(self, volume_id: int) -> str | None:
        """The port a stick is in now, or None."""
        vol = self._volumes.get(volume_id)
        return vol.root if vol else None

    def volume_root(self, volume_id: int) -> str:
        with self.sf() as s:
            v = s.get(StorageVolume, volume_id)
            return self._port(v) if v else ""

    def _port(self, v: StorageVolume) -> str:
        """The name the C64 knows it by now. The stored root can end in "#2" when two sticks had the same port."""
        vol = self._volumes.get(v.id)
        return vol.root if vol else v.root.partition("#")[0]

    async def there_now(self) -> list[tuple[int, str, Volume]]:
        """All storage that is connected at this moment: id, name, storage."""
        await self.refresh(force=True)
        with self.sf() as s:
            return [(v.id, v.label, self._volumes[v.id]) for v in s.scalars(select(StorageVolume).order_by(StorageVolume.id))
                    if v.id in self._volumes]

    async def volume(self, volume_id: int, sure: bool = False) -> Volume:
        """The storage, if it is connected. `sure` looks at a stick again: it could have been swapped seconds ago."""
        await self.refresh()
        if sure and (vol := self._volumes.get(volume_id)) is not None:
            with self.sf() as s:
                stick = s.get(Stick, volume_id)
                top = list(stick.top) if stick else None
            if top is not None:
                now = await self._tops([vol])
                if shared(now.get(vol.root, []), top) < 0.5:
                    await self.refresh(force=True)
        if volume_id not in self._volumes:
            await self.refresh(force=True)
        vol = self._volumes.get(volume_id)
        if vol is None:
            raise StorageError("That storage is not connected right now.")
        return vol

    async def browse(self, volume_id: int, path: str = "", allow_interrupt: bool = False) -> dict[str, Any]:
        vol = await self.volume(volume_id)
        path = clean_path(path, vol.device_names)
        try:
            with may_reset(allow_interrupt):
                entries = await vol.list(path)
        except FileNotFoundError:
            raise StorageError("That folder is not there.") from None
        with self.sf() as s:
            known = {r.path_key: r for r in s.scalars(select(MediaLocation).where(MediaLocation.volume_id == volume_id))}
            years = dict(s.execute(select(Game.id, Game.year).where(Game.year.is_not(None))).all())
            first = accepted(s)
            out = []
            for e in sorted(entries, key=lambda e: (not e.folder, e.name.casefold())):
                row = known.get(f"{path}/{e.name}".strip("/").casefold())
                mine = row is not None and row.role != "gone" and row.profile_id in (None, profile_id())
                year = (years.get(row.game_id) if mine else None) or (
                    first.get(exact_key(read_name(e.name, "")["title"])) if first and not e.folder else None) or year_in(e.name)
                out.append({**e.to_dict(), "year": year, "gameId": row.game_id if mine else None,
                            "role": row.role if mine else None})
        return {"path": path, "entries": out}

    async def make_folder(self, volume_id: int, path: str) -> None:
        vol = await self.volume(volume_id, sure=True)
        path = clean_path(path, vol.device_names)
        if not path:
            raise StorageError("Give the folder a name.")
        if vol.kind != "local":
            self.need_writes()
        vol.check_writable(path)
        async with self._write_lock:
            await vol.ensure_folder(path)

    # -------------------------------------------------------------- transfers
    def _items_from(self, s, game_ids: list[int], media_ids: list[int]) -> list[dict[str, Any]]:  # noqa: ANN001
        rows = list(s.scalars(select(Media).where(Media.game_id.in_(game_ids) | Media.id.in_(media_ids))
                              .order_by(Media.game_id, Media.disk_number)))
        titles = dict(s.execute(select(Game.id, Game.title).where(Game.id.in_({m.game_id for m in rows}))).all())
        many = {m.game_id for m in rows if sum(x.game_id == m.game_id for x in rows) > 1}
        return [{"origin": {"mediaId": m.id}, "name": m.path.replace("\\", "/").rpartition("/")[2], "size": m.size,
                 "format": m.format, "gameId": m.game_id, "mediaId": m.id, "title": titles.get(m.game_id),
                 "problem": "The file is on the C64 already, not on this PC." if m.storage != "local" else
                 "The file is missing on this PC." if m.missing else None,
                 "sub": device_name(titles.get(m.game_id) or "") if m.game_id in many else ""} for m in rows]

    async def plan(self, volume_id: int, folder: str, *, allow_interrupt: bool = False, **what: Any) -> dict[str, Any]:
        """What a copy would do, without doing it. Nothing but folder lists is read, from the destination and the source."""
        with may_reset(allow_interrupt):
            return await self._plan(volume_id, folder, **what)

    async def _plan(self, volume_id: int, folder: str, *, game_ids: list[int] | None = None,
                    media_ids: list[int] | None = None, files: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        vol = await self.volume(volume_id)
        folder = clean_path(folder, vol.device_names)
        interrupts = vol.interrupts
        with self.sf() as s:
            wanted = self._items_from(s, game_ids or [], media_ids or [])
        for f in files or []:
            src = await self.volume(int(f["volumeId"]))
            interrupts = interrupts or src.interrupts
            path = clean_path(str(f["path"]), src.device_names)
            entry = await src.find(path)
            wanted.append({"origin": {"volumeId": int(f["volumeId"]), "path": path}, "name": path.rpartition("/")[2],
                           "size": entry.size if entry else 0, "format": path.rpartition(".")[2].lower(),
                           "gameId": None, "mediaId": None, "title": None, "sub": "",
                           "problem": None if entry and not entry.folder else "Only single files can be copied."})
        if len(wanted) > MAX_ITEMS:
            raise StorageError(f"That is {len(wanted)} files. Copy at most {MAX_ITEMS} at a time.")
        blocked = None
        try:
            if vol.kind != "local":
                self.need_writes()
            vol.check_writable(folder)
        except StorageError as exc:
            blocked = str(exc)
        listings: dict[str, dict[str, Any]] = {}
        taken: set[str] = set()
        items = []
        for w in wanted:
            sub = w.pop("sub")
            target_folder = f"{folder}/{sub}".strip("/")
            name = device_name(w["name"]) if vol.device_names else w["name"]
            if target_folder not in listings:
                try:
                    listings[target_folder] = {e.name.casefold(): e for e in await vol.list(target_folder)}
                except FileNotFoundError:
                    listings[target_folder] = {}
            there = listings[target_folder].get(name.casefold())
            state, note = "new", None
            if w["problem"]:
                state, note = "unsupported", w["problem"]
            elif not w["size"]:
                state, note = "unsupported", "The file is empty."
            elif w["size"] > MAX_FILE:
                state, note = "unsupported", "The file is too large."
            elif vol.kind == "teensyrom" and w["format"] not in CARTRIDGE_FORMATS:
                state, note = "unsupported", f"A TeensyROM can't start {w['format'].upper()} files."
            elif f"{target_folder}/{name}".casefold() in taken:
                state, note = "conflict", "Another file in this list has the same name."
            elif there is not None and not there.folder and there.size == w["size"]:
                state, note = "check", "A file with this name and size is there. It is compared, and skipped if identical."
            elif there is not None:
                state, note = "conflict", "A different file has this name."
            if state == "conflict":
                stem, dot, ext = name.rpartition(".")
                n = 2
                while (new := f"{stem} ({n}){dot}{ext}" if dot else f"{name} ({n})").casefold() in listings[target_folder] \
                        or f"{target_folder}/{new}".casefold() in taken:
                    n += 1
                w["suggested"] = new
            taken.add(f"{target_folder}/{name}".casefold())
            items.append({**w, "path": f"{target_folder}/{name}".strip("/"), "state": state, "note": note})
        copying = [i for i in items if i["state"] in ("new", "check")]
        return {"volumeId": volume_id, "volume": vol.label, "folder": folder, "blocked": blocked, "interrupts": interrupts,
                "items": items, "files": len(copying), "bytes": sum(i["size"] for i in copying)}

    async def enqueue(self, volume_id: int, folder: str, *, source: str = "ui", allow_interrupt: bool = False,
                      rename: bool = False, **what: Any) -> dict[str, Any]:
        plan = await self.plan(volume_id, folder, allow_interrupt=allow_interrupt, **what)
        if plan["blocked"]:
            raise StorageError(plan["blocked"])
        if plan["interrupts"] and not allow_interrupt:
            raise StorageError("Copying to or from a TeensyROM can reset the C64. Confirm that first.")
        chosen = []
        for i in plan["items"]:
            if i["state"] == "conflict" and rename:
                i["path"] = f"{i['path'].rpartition('/')[0]}/{i['suggested']}".strip("/")
            elif i["state"] not in ("new", "check"):
                continue
            chosen.append(i)
        if not chosen:
            raise StorageError("There is nothing to copy.")
        with self.sf() as s:
            job = TransferJob(volume_id=volume_id, folder=plan["folder"], source=source, allow_interrupt=allow_interrupt)
            s.add(job)
            s.flush()
            s.add_all(TransferItem(job_id=job.id, name=i["name"], origin=i["origin"], path=i["path"], size=i["size"],
                                   game_id=i["gameId"], media_id=i["mediaId"]) for i in chosen)
            s.commit()
            job_id = job.id
        self._ensure_worker()
        self._wake.set()
        self._publish(job_id)
        return self.job(job_id)

    def job(self, job_id: int) -> dict[str, Any]:
        with self.sf() as s:
            j = s.get(TransferJob, job_id)
            if j is None:
                raise StorageError("There is no such copy job.")
            return self._job_dict(s, j)

    def jobs(self, limit: int = 30, offset: int = 0) -> list[dict[str, Any]]:
        with self.sf() as s:
            rows = s.scalars(select(TransferJob).order_by(TransferJob.id.desc()).limit(limit).offset(offset))
            return [self._job_dict(s, j) for j in rows]

    def _job_dict(self, s, j: TransferJob) -> dict[str, Any]:  # noqa: ANN001
        items = list(s.scalars(select(TransferItem).where(TransferItem.job_id == j.id).order_by(TransferItem.id)))
        vol = s.get(StorageVolume, j.volume_id)
        return {"id": j.id, "state": j.state, "source": j.source, "volumeId": j.volume_id, "volume": vol.label if vol else "",
                "folder": j.folder, "createdAt": _iso(j.created_at), "finishedAt": _iso(j.finished_at),
                "bytes": sum(i.size for i in items),
                "bytesDone": sum(i.size for i in items if i.state in ("completed", "skipped")),
                "items": [{"id": i.id, "name": i.name, "path": i.path, "state": i.state, "size": i.size, "error": i.error,
                           "attempts": i.attempts, "verified": i.verified, "gameId": i.game_id, "seconds": i.seconds}
                          for i in items]}

    def cancel(self, job_id: int) -> dict[str, Any]:
        """Files not started yet are dropped; the one being written is finished, so no half file is left."""
        with self.sf() as s:
            j = s.get(TransferJob, job_id)
            if j is None:
                raise StorageError("There is no such copy job.")
            if j.state not in ("queued", "running"):
                raise StorageError("That copy has already ended.")
            self._cancel.add(job_id)
            for i in s.scalars(select(TransferItem).where(TransferItem.job_id == job_id, TransferItem.state == "queued")):
                i.state = "canceled"
            if j.state == "queued":
                j.state, j.finished_at = "canceled", datetime.now(UTC)
                self._cancel.discard(job_id)
            s.commit()
        self._publish(job_id)
        return self.job(job_id)

    def retry(self, job_id: int) -> dict[str, Any]:
        with self.sf() as s:
            j = s.get(TransferJob, job_id)
            if j is None:
                raise StorageError("There is no such copy job.")
            if j.state in ("queued", "running"):
                raise StorageError("That copy is still running.")
            again = [i for i in s.scalars(select(TransferItem).where(TransferItem.job_id == job_id))
                     if i.state in ("failed", "interrupted", "canceled")]
            if not again:
                raise StorageError("Every file of that job has arrived.")
            for i in again:
                i.state, i.error = "queued", None
            j.state, j.finished_at = "queued", None
            s.commit()
        self._ensure_worker()
        self._wake.set()
        self._publish(job_id)
        return self.job(job_id)

    def _publish(self, job_id: int) -> None:
        self.c.hub.publish("transfer", self.job(job_id))

    async def _worker(self) -> None:
        while True:
            with self.sf() as s:
                job_id = s.scalar(select(TransferJob.id).where(TransferJob.state == "queued").order_by(TransferJob.id).limit(1))
            if job_id is None:
                self._wake.clear()
                await self._wake.wait()
                continue
            try:
                await self._run_job(job_id)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - one job must not stop the queue
                log.exception("transfer job %d", job_id)
                self._finish(job_id, "failed")

    def _finish(self, job_id: int, state: str | None = None) -> None:
        with self.sf() as s:
            j = s.get(TransferJob, job_id)
            states = {i.state for i in s.scalars(select(TransferItem).where(TransferItem.job_id == job_id))}
            good, bad = states & {"completed", "skipped"}, states & {"failed", "interrupted"}
            j.state = state or ("canceled" if "canceled" in states else "partial" if good and bad else
                                "failed" if bad else "completed")
            j.finished_at = datetime.now(UTC)
            volume_id = j.volume_id
            s.commit()
        self._cancel.discard(job_id)
        self._publish(job_id)
        if "completed" in states:
            self.list_again(volume_id)

    def list_again(self, volume_id: int) -> None:
        if stick := self.c.features.get("stick"):
            stick.changed(volume_id)

    def _set(self, item_id: int, **values: Any) -> None:
        with self.sf() as s:
            i = s.get(TransferItem, item_id)
            for k, v in values.items():
                setattr(i, k, v)
            s.commit()
            job_id = i.job_id
        self._publish(job_id)

    async def _run_job(self, job_id: int) -> None:
        with self.sf() as s:
            j = s.get(TransferJob, job_id)
            j.state = "running"
            ids = list(s.scalars(select(TransferItem.id).where(TransferItem.job_id == job_id, TransferItem.state == "queued")
                                 .order_by(TransferItem.id)))
            volume_id, source, agreed, folder = j.volume_id, j.source, j.allow_interrupt, j.folder
            s.commit()
        async with self.c.audit.action(source, "files.copy", None, {"job": job_id, "files": len(ids)}) as rec:
            waits = False
            for item_id in ids:
                if job_id in self._cancel:
                    break
                if source == "auto-collect" and (held := self.auto_hold(volume_id, folder)):
                    self._set(item_id, state="interrupted", error=held)
                    waits = True
                    continue
                started = time.monotonic()
                try:
                    with may_reset(agreed):
                        await self._copy(item_id, volume_id)
                except asyncio.CancelledError:
                    self._set(item_id, state="interrupted", error="The console stopped during this copy.")
                    raise
                except FileNotFoundError:
                    self._set(item_id, state="failed", error="The file or folder is no longer there.")
                except Exception as exc:  # noqa: BLE001 - reported per file
                    log.info("copy %d: %s", item_id, exc)
                    self._set(item_id, state="failed", error=str(exc)[:500] or type(exc).__name__)
                self._set(item_id, seconds=round(time.monotonic() - started, 2))
            self._finish(job_id)
            state = self.job(job_id)["state"]
            rec.success = waits or state in ("completed", "canceled")
            rec.set_response({"job": job_id, "state": state})

    async def _source_bytes(self, origin: dict[str, Any]) -> bytes:
        if "mediaId" in origin:
            with self.sf() as s:
                m = s.get(Media, origin["mediaId"])
                path = Path(m.path) if m and m.storage == "local" else None
            if path is None or not path.is_file():
                raise StorageError("The file is missing on this PC.")
            if path.stat().st_size > MAX_FILE:
                raise StorageError("The file is too large.")
            return await asyncio.to_thread(path.read_bytes)
        return await (await self.volume(origin["volumeId"], sure=True)).read(origin["path"])

    async def _copy(self, item_id: int, volume_id: int) -> None:
        with self.sf() as s:
            i = s.get(TransferItem, item_id)
            origin, path, game_id, media_id, ours = i.origin, i.path, i.game_id, i.media_id, i.started_write
            attempts = i.attempts + 1
        self._set(item_id, state="validating", attempts=attempts)
        vol = await self.volume(volume_id, sure=True)
        if vol.kind != "local":
            self.need_writes()                      # may have been switched off since it was queued
        vol.check_writable(path)
        data = await self._source_bytes(origin)
        if not data:
            raise StorageError("The file is empty.")
        digest = _sha(data)
        self._set(item_id, size=len(data), sha256=digest)
        async with self._write_lock:
            there = await vol.find(path)
            if there is not None:
                if there.folder:
                    raise StorageError("A folder has this name.")
                have = await vol.read(path)
                if have == data:
                    self._remember(volume_id, path, "copy", len(data), digest, "hash", game_id, media_id)
                    self._set(item_id, state="skipped", verified="hash")
                    return
                if not (ours and data.startswith(have)):    # only our own cut-off copy may be written again
                    raise StorageError("A different file has this name. Nothing was changed.")
            await vol.ensure_folder(path.rpartition("/")[0])
            self._set(item_id, state="copying", started_write=True)
            if vol.interrupts:
                async with self.c.device.coordinator.use("copying to the cartridge", "system"):
                    await vol.write(path, data)
            else:
                await vol.write(path, data)
            self._set(item_id, state="verifying")
            if await vol.read(path) != data:
                raise StorageError("The copy did not arrive complete. Try again.")
        self._remember(volume_id, path, "copy", len(data), digest, "hash", game_id, media_id)
        self._set(item_id, state="completed", verified="hash")

    # ------------------------------------------------------------- locations
    def _remember(self, volume_id: int, path: str, role: str, size: int, sha: str | None, verified: str,
                  game_id: int | None, media_id: int | None = None, profile: int | None = None) -> int:
        with self.sf() as s:
            row = s.scalar(select(MediaLocation).where(MediaLocation.volume_id == volume_id,
                                                       MediaLocation.path_key == path.casefold()))
            if row is None:
                row = MediaLocation(volume_id=volume_id, path=path, path_key=path.casefold())
                s.add(row)
            row.role, row.size, row.sha256, row.verified, row.last_seen = role, size, sha, verified, datetime.now(UTC)
            row.game_id, row.media_id, row.profile_id = game_id or row.game_id, media_id or row.media_id, profile
            s.commit()
            return row.id

    async def copy_volumes(self) -> list[dict[str, Any]]:
        """Storage with copies of games, for the labels in the library. Looks at a device only if it has any."""
        def read() -> list[dict[str, Any]]:
            with self.sf() as s:
                rows = s.execute(select(StorageVolume, MachineInterface.kind).join(
                    MachineInterface, MachineInterface.id == StorageVolume.interface_id).where(or_(
                        StorageVolume.id.in_(select(MediaLocation.volume_id).where(MediaLocation.role == "copy")),
                        StorageVolume.id.in_(select(StickCatalog.volume_id)))).order_by(StorageVolume.id))
                listed = {c.volume_id: c.at for c in s.scalars(select(StickCatalog))}
                new = dict(s.execute(select(StickTitle.volume_id, func.count()).where(StickTitle.match == "new")
                                     .group_by(StickTitle.volume_id)).all())
                return [{"listedAt": _iso(listed.get(v.id)), "notInApp": new.get(v.id, 0),
                         "id": v.id, "label": v.label, "place": PLACE_OF.get(kind, kind),
                         "connected": self._there(v, kind), "lastSeen": _iso(v.last_seen)} for v, kind in rows]
        if read():
            await self.refresh()
        return read()

    def game_volumes(self, s) -> list[tuple[StorageVolume, str, bool]]:  # noqa: ANN001
        """The storage of the Ultimate and of cartridges seen so far, its place, and whether it is there now."""
        rows = s.execute(select(StorageVolume, MachineInterface.kind).join(
            MachineInterface, MachineInterface.id == StorageVolume.interface_id).order_by(StorageVolume.id))
        return [(v, PLACE_OF[kind], self._there(v, kind)) for v, kind in rows if kind in PLACE_OF]

    def remember_copy(self, volume_id: int, path: str, data: bytes, game_id: int, media_id: int | None) -> None:
        """A file that was read there and is identical to the library's."""
        self._remember(volume_id, path, "copy", len(data), _sha(data), "hash", game_id, media_id)

    def _there(self, v: StorageVolume, kind: str | None) -> bool:
        """The last look can be old: storage of a C64 that doesn't answer is not connected either."""
        return v.available and (PLACE_OF.get(kind or "") != "c64" or self.c.device.connected)

    def locations(self, game_id: int | None = None, only_kind: str | None = None) -> list[dict[str, Any]]:
        """Where copies are. Save disks of other people are left out."""
        with self.sf() as s:
            q = select(MediaLocation, StorageVolume, MachineInterface.kind).join(
                StorageVolume, StorageVolume.id == MediaLocation.volume_id).outerjoin(
                MachineInterface, MachineInterface.id == StorageVolume.interface_id).where(MediaLocation.role != "gone")
            if game_id is not None:
                q = q.where(MediaLocation.game_id == game_id)
            out = []
            for loc, v, kind in s.execute(q.order_by(MediaLocation.id)):
                kind = kind or "local"
                if loc.profile_id not in (None, profile_id()) or (only_kind and kind != only_kind):
                    continue
                out.append({"id": loc.id, "gameId": loc.game_id, "mediaId": loc.media_id, "role": loc.role, "path": loc.path,
                            "volumeId": v.id, "volume": v.label, "devicePath": f"/{self._port(v)}/{loc.path}", "kind": kind,
                            "available": self._there(v, kind),
                            "size": loc.size, "verified": loc.verified, "lastSeen": _iso(loc.last_seen)})
            return out

    def remember_save(self, volume_id: int, path: str, size: int, sha: str, game_id: int) -> int:
        """A writable disk of the person who is playing."""
        return self._remember(volume_id, path, "save", size, sha, "hash", game_id, profile=profile_id())

    async def home_volume(self) -> tuple[int, str]:
        """The C64's first connected storage with a folder the app may write to."""
        await self.refresh()
        for vid, vol in self._volumes.items():
            if vol.kind in ("ultimate", "simulator") and vol.writable_folders():
                return vid, vol.writable_folders()[0].strip("/").removeprefix(f"{vol.root}/")
        raise StorageError("No storage of the C64 is connected that the app may write to.")

    def save_disks(self, game_id: int) -> list[dict[str, Any]]:
        """This person's writable disks of a game that can go in a drive now."""
        return [x for x in self.locations(game_id) if x["role"] == "save" and x["available"]
                and x["kind"] in ("ultimate", "simulator") and x["path"].rpartition(".")[2].lower() in DISK_FORMATS]

    async def save_path(self, location_id: int) -> str:
        """Where a save disk is right now, after a look that its own stick is still in. The game writes to this disk."""
        loc = next((x for x in self.locations() if x["id"] == location_id and x["role"] == "save"), None)
        if loc is None:
            raise StorageError("That save disk is not there.")
        vol = await self.volume(loc["volumeId"], sure=True)
        return f"/{vol.root}/{loc['path']}"

    def only_on(self, kind: str) -> list[dict[str, Any]]:
        """Games whose only copy is on one kind of storage (their files on this PC are gone)."""
        with self.sf() as s:
            here = set(s.scalars(select(Media.game_id).where(Media.missing.is_(False))))
            kinds: dict[int, set[str]] = {}
            for loc in self.locations():
                if loc["gameId"] and loc["role"] == "copy":
                    kinds.setdefault(loc["gameId"], set()).add(loc["kind"])
            ids = [g for g, k in kinds.items() if k == {kind} and g not in here]
            return [{"id": g.id, "title": g.title} for g in s.scalars(select(Game).where(Game.id.in_(ids)).order_by(Game.title))]

    def duplicates(self) -> dict[str, Any]:
        """The same content twice on one volume, and titles that are in the library twice. Nothing is removed."""
        with self.sf() as s:
            twice = s.execute(select(MediaLocation.volume_id, MediaLocation.sha256).where(MediaLocation.sha256.is_not(None),
                              MediaLocation.role == "copy").group_by(MediaLocation.volume_id, MediaLocation.sha256)
                              .having(func.count() > 1).limit(200)).all()
            by_key: dict[tuple[int, str], dict[str, Any]] = {}
            for loc, label in s.execute(select(MediaLocation, StorageVolume.label).join(
                    StorageVolume, StorageVolume.id == MediaLocation.volume_id).where(
                    MediaLocation.sha256.in_([sha for _, sha in twice]), MediaLocation.role == "copy")):
                if (loc.volume_id, loc.sha256) in twice:
                    new = {"key": f"f:{loc.volume_id}:{loc.sha256}", "volume": label, "size": loc.size, "paths": []}
                    by_key.setdefault((loc.volume_id, loc.sha256), new)["paths"].append(loc.path)
            names = s.scalars(select(Game.normalized_title).group_by(Game.normalized_title, Game.category)
                              .having(func.count() > 1).limit(200)).all()
            games: dict[str, list[dict[str, Any]]] = {}
            for g in s.scalars(select(Game).where(Game.normalized_title.in_(names)).order_by(Game.id)):
                games.setdefault(g.normalized_title, []).append({"id": g.id, "title": g.title, "format": g.format})
            kept = self.c.hidden.keys("copies") if getattr(self.c, "hidden", None) else set()
            files = [f for f in by_key.values() if f["key"] not in kept]
            titles = [{"key": "t:" + "-".join(str(g["id"]) for g in t), "games": t} for t in games.values()]
            return {"files": files, "titles": [t["games"] for t in titles if t["key"] not in kept], "kept": len(kept)}

    async def import_to_library(self, volume_id: int, path: str, allow_interrupt: bool = False) -> int:
        vol = await self.volume(volume_id, sure=True)
        path = clean_path(path, vol.device_names)
        with may_reset(allow_interrupt):
            data = await vol.read(path)
        game_id = await self.c.imports.import_bytes(path.rpartition("/")[2], data, source="storage")
        self._remember(volume_id, path, "copy", len(data), _sha(data), "hash", game_id)
        return game_id

    async def restore(self, location_id: int, allow_interrupt: bool = False) -> int:
        """Reads a known copy back into the app when the app's own file is gone. Nothing is written to the C64."""
        loc = next((x for x in self.locations() if x["id"] == location_id and x["role"] == "copy"), None)
        with self.sf() as s:
            row = s.get(MediaLocation, location_id) if loc else None
            if row is None or not row.media_id or not row.sha256:
                raise StorageError("The app doesn't know which file this copy is. Nothing was added.")
            media_id, sha = row.media_id, row.sha256
        with may_reset(allow_interrupt):
            data = await (await self.volume(loc["volumeId"], sure=True)).read(loc["path"])
        if _sha(data) != sha:
            raise StorageError("The file there has changed since it was copied. Nothing was added.")
        return await self.c.imports.restore(media_id, loc["path"].rpartition("/")[2], data)

    async def launch_cartridge(self, location_id: int, source: str = "ui") -> dict[str, Any]:
        loc = next((x for x in self.locations() if x["id"] == location_id), None)
        if loc is None or loc["kind"] != "teensyrom":
            raise StorageError("That game is not on a TeensyROM.")
        vol = await self.volume(loc["volumeId"], sure=True)
        async with self.c.audit.action(source, "teensyrom.launch", None, {"path": loc["path"]}) as rec, \
                self.c.device.coordinator.use("starting from the cartridge", source):
            try:
                await vol.api.launch(vol.device, vol.root, "/" + loc["path"])
            except TeensyError as exc:
                raise StorageError(str(exc)) from exc
            rec.set_response({"ok": True})
        return {"ok": True, "started": loc["path"]}

    # ------------------------------------------------------------ disk workshop
    async def plan_disk(self, *, volume_id: int, folder: str, name: str, fmt: str, tracks: int | None = None,
                        label: str | None = None, game_id: int | None = None) -> dict[str, Any]:
        """Check everything, change nothing. The answer's ``plan`` makes exactly this disk, once, for five minutes."""
        if fmt not in ("d64", "d71", "d81", "dnp"):
            raise StorageError("Choose D64, D71, D81 or DNP.")
        if fmt == "d64":
            tracks = tracks or 35
            if not 35 <= tracks <= 41:
                raise StorageError("A D64 has 35 to 41 tracks.")
        elif fmt == "dnp":
            if not tracks or not 1 <= tracks <= 255:
                raise StorageError("A DNP needs 1 to 255 tracks (64 KB each).")
        elif tracks:
            raise StorageError(f"A {fmt.upper()} has a fixed size.")
        if label and (len(label) > 16 or not all(32 <= ord(ch) < 127 and ch not in '",:*?' for ch in label)):
            raise StorageError("A disk name has at most 16 plain characters.")
        vol = await self.volume(volume_id)
        if vol.kind not in ("ultimate", "simulator"):
            raise StorageError("The C64 Ultimate makes these disks, so choose storage that is in it.")
        if not self.c.device.caps.usable("createDisk"):
            raise StorageError("This firmware has no known way to create disks.")
        self.need_writes()
        name = name if name.lower().endswith("." + fmt) else f"{name}.{fmt}"
        if "/" in name:
            raise StorageError("A file name can't contain /.")
        path = clean_path(f"{folder.strip('/')}/{name}", device=True)
        vol.check_writable(path)
        if await self._exists(vol, path):
            raise StorageError(f"“{name}” already exists there. Choose another name; the firmware would erase it.")
        title = None
        if game_id is not None:
            with self.sf() as s:
                g = s.get(Game, game_id)
                if g is None:
                    raise StorageError("There is no such game.")
                title = g.title
        plan = {"plan": secrets.token_urlsafe(16), "volumeId": volume_id, "volume": vol.label, "path": path, "format": fmt,
                "tracks": tracks, "label": label, "gameId": game_id, "game": title, "bytes": disk_size(fmt, tracks),
                "expires": time.time() + PLAN_SECONDS, "profile": profile_id()}
        self._plans = {k: p for k, p in self._plans.items() if p["expires"] > time.time()}
        self._plans[plan["plan"]] = plan
        return plan

    async def _exists(self, vol: Volume, path: str) -> bool:
        """Two independent looks: the folder list and the firmware's own file information."""
        if await vol.find(path) is not None:
            return True
        try:
            await self.c.device.client.file_info(f"/{vol.root}/{path}")
        except UltimateNotFound as exc:
            if exc.route_missing:
                raise StorageError("This firmware can't tell whether a file exists, so no disk is created.") from exc
            return False
        except UltimateError as exc:
            raise StorageError(f"The C64 could not say whether that file exists ({exc}). No disk is created.") from exc
        return True

    async def create_disk(self, plan_id: str, source: str = "ui") -> dict[str, Any]:
        plan = self._plans.pop(plan_id, None)
        if plan is None or plan["expires"] < time.time() or plan["profile"] != profile_id():
            raise StorageError("That plan is no longer valid. Look at the disk's details again.")
        self.need_writes()
        vol = await self.volume(plan["volumeId"], sure=True)
        path, full = plan["path"], f"/{vol.root}/{plan['path']}"
        async with self._write_lock, self.c.audit.action(source, "disks.create", None,
                                                         {"path": full, "format": plan["format"]}) as rec:
            vol.check_writable(path)
            await vol.ensure_folder(path.rpartition("/")[0])
            if await self._exists(vol, path):
                raise StorageError("A file with that name has appeared there. Nothing was changed.")
            note = None
            try:
                await self.c.device.client.create_disk(plan["format"], full, tracks=plan["tracks"], name=plan["label"])
            except UltimateNotFound as exc:
                if exc.route_missing:
                    self.c.device.caps.record_use("createDisk", False, not_found=True)
                raise
            except UltimateError as exc:
                if exc.status:                          # a clear no from the firmware
                    raise
                note = "The C64 did not answer in time, so the disk was looked up instead."
            verified = await self._check_disk(vol, path, plan, patient=note is not None)    # never sent twice
            self.c.device.caps.record_use("createDisk", True)
            role = "save" if plan["gameId"] else "blank"
            loc = self._remember(plan["volumeId"], path, role, plan["bytes"], None, verified, plan["gameId"],
                                 profile=plan["profile"] if role == "save" else None)
            rec.set_response({"path": full, "verified": verified})
        self.list_again(plan["volumeId"])
        return {"locationId": loc, "path": path, "volume": vol.label, "bytes": plan["bytes"], "verified": verified,
                "note": note, "mountable": plan["format"] != "dnp"}

    async def _check_disk(self, vol: Volume, path: str, plan: dict[str, Any], patient: bool = False) -> str:
        entry = await vol.find(path)
        for _ in range(10 if patient else 0):           # it may still be writing the file
            if entry is not None and entry.size == plan["bytes"]:
                break
            await asyncio.sleep(self.PATIENCE)
            entry = await vol.find(path)
        if entry is None:
            raise StorageError("The disk was not created.")
        if entry.size != plan["bytes"]:
            raise StorageError(f"The new file is {entry.size:,} bytes instead of {plan['bytes']:,}. Don't use it.")
        if plan["format"] == "dnp":
            return "size"
        data = await vol.read(path)
        img = DiskImage(data, plan["format"])
        if len(data) != plan["bytes"] or img.directory():
            raise StorageError("The new disk is not an empty formatted disk. Don't use it.")
        return "format"

    async def mount(self, location_id: int, drive: str, source: str = "ui") -> dict[str, Any]:
        """Insert a copy or a save disk. Save disks are writable; game disks stay read-only."""
        loc = next((x for x in self.locations() if x["id"] == location_id), None)
        if loc is None or loc["kind"] not in ("ultimate", "simulator"):
            raise StorageError("That disk is not in the C64's own storage.")
        if not loc["available"]:
            raise StorageError("That storage is not connected right now.")
        dev = self.c.device
        known = {d.id: d for d in dev.drive_list}
        if drive not in known:
            raise StorageError(f"This C64 has no drive {drive.upper()}.")
        vol = await self.volume(loc["volumeId"], sure=True)
        fmt = loc["path"].rpartition(".")[2].lower()
        needs = {"d64": ("1541", "1571"), "d71": ("1571",), "d81": ("1581",)}.get(fmt)
        if needs is None:
            raise StorageError(f"A {fmt.upper()} can't be inserted in a drive.")
        if known[drive].type and known[drive].type not in needs:
            raise StorageError(f"Drive {drive.upper()} is a {known[drive].type}; a {fmt.upper()} needs a {needs[0]}. "
                               "Change the drive type first.")
        mode = "readonly" if loc["role"] == "copy" else "readwrite"
        async with self.c.audit.action(source, "disks.mount", None, {"drive": drive, "path": loc["path"], "mode": mode}) as rec, \
                dev.coordinator.use(f"inserting a disk in drive {drive.upper()}", source):
            if not known[drive].enabled:
                await dev.drives.power(drive, True)
            await dev.drives.mount_device_path(drive, f"/{vol.root}/{loc['path']}", mode)
            await dev.refresh_drives()
            rec.set_response({"ok": True})
        dev.publish_status()
        return {"ok": True, "drive": drive, "mode": mode, "path": loc["path"]}

    # ------------------------------------------------------------------ sync
    def _selection(self, s, which: str) -> list[int]:  # noqa: ANN001
        q = select(Game.id).order_by(Game.id)
        return list(s.scalars(q.where(Game.favorite.is_(True)) if which == "favorites" else q))

    async def sync_plan(self, volume_id: int, folder: str, which: str, automatic: bool = False,
                        allow_interrupt: bool = False) -> dict[str, Any]:
        with self.sf() as s:
            ids = self._selection(s, which)
            if automatic and which == "all":    # what automatic downloads fetched goes to a C64 only when a person says so
                fetched = set(s.scalars(select(CollectItem.game_id).where(CollectItem.state == "done")))
                ids = [i for i in ids if i not in fetched]
            # taken off the stick by a person: only a copy that somebody starts puts it back
            kept = MediaLocation.role.in_(("copy", "gone") if automatic else ("copy",))
            done = set(s.scalars(select(MediaLocation.media_id).where(kept, MediaLocation.volume_id == volume_id,
                                                                      MediaLocation.verified == "hash")))
            media = [m.id for m in s.scalars(select(Media).where(Media.game_id.in_(ids)).order_by(Media.id))
                     if m.id not in done]
            already = len([m for m in s.scalars(select(Media.id).where(Media.game_id.in_(ids))) if m in done])
        plan = await self.plan(volume_id, folder, media_ids=media[:MAX_ITEMS], allow_interrupt=allow_interrupt)
        return {**plan, "already": already, "later": max(0, len(media) - MAX_ITEMS), "mediaIds": media[:MAX_ITEMS]}

    async def sync(self, volume_id: int, folder: str, which: str, source: str = "ui",
                   allow_interrupt: bool = False) -> dict[str, Any] | None:
        plan = await self.sync_plan(volume_id, folder, which, automatic=source == "system",
                                    allow_interrupt=allow_interrupt)
        if plan["blocked"]:
            raise StorageError(plan["blocked"])
        if not plan["files"]:
            return None
        return await self.enqueue(volume_id, folder, source=source, allow_interrupt=allow_interrupt,
                                  media_ids=plan["mediaIds"])

    def rules(self) -> list[dict[str, Any]]:
        with self.sf() as s:
            return [{"id": r.id, "volumeId": r.volume_id, "folder": r.folder, "selection": r.selection,
                     "automatic": r.automatic, "trigger": r.trigger, "lastRun": _iso(r.last_run)}
                    for r in s.scalars(select(SyncRule))]

    async def add_rule(self, volume_id: int, folder: str, which: str, automatic: bool,
                       trigger: str = "daily") -> int:
        vol = await self.volume(volume_id)
        folder = clean_path(folder, vol.device_names)
        vol.check_writable(folder)
        if automatic and vol.interrupts:
            raise StorageError("Copying to a TeensyROM can reset the C64, so it is never done automatically.")
        with self.sf() as s:
            r = SyncRule(volume_id=volume_id, folder=folder, selection=which, automatic=automatic, trigger=trigger)
            s.add(r)
            s.commit()
            rid = r.id
        if automatic:
            self.start_sync_loop()
        return rid

    def remove_rule(self, rule_id: int) -> None:
        with self.sf() as s:
            if r := s.get(SyncRule, rule_id):
                s.delete(r)
                s.commit()

    async def run_due_rules(self) -> int:
        """Automatic rules: daily, when their storage appears, or after new files came into the library. Only while no game is
        running and nothing else uses the C64; a rule that could not run now is still due at the next look."""
        dev = self.c.device
        if not self.settings.HARDWARE_WRITES or dev.coordinator.status() or self.c.launcher.session.game_id:
            return 0
        ran, day_ago = 0, datetime.now(UTC) - timedelta(days=1)
        await self.refresh()
        with self.sf() as s:
            there = set(s.scalars(select(StorageVolume.id).where(StorageVolume.available.is_(True))))
            newest = s.scalar(select(func.max(Media.id))) or 0

            def is_due(r: SyncRule) -> bool:
                if r.last_run is None:
                    return True
                if r.trigger == "connect":
                    return r.volume_id in there and r.volume_id not in self._was_there
                if r.trigger == "import":
                    return self._synced_media.get(r.id, -1) < newest
                return _utc(r.last_run) < day_ago
            due = [(r.id, r.volume_id, r.folder, r.selection) for r in s.scalars(select(SyncRule).where(SyncRule.automatic))
                   if r.volume_id in there and is_due(r)]
        self._was_there = there
        for rid, volume_id, folder, which in due:
            try:
                await self.sync(volume_id, folder, which, source="system")
            except StorageError as exc:             # stick not there: try again at the next look
                log.info("sync rule %d: %s", rid, exc)
                continue
            ran += 1
            self._synced_media[rid] = newest
            with self.sf() as s:
                s.get(SyncRule, rid).last_run = datetime.now(UTC)
                s.commit()
        return ran

    async def _sync_loop(self) -> None:
        while True:
            await asyncio.sleep(300)
            try:
                await self.run_due_rules()
            except Exception:  # noqa: BLE001
                log.exception("sync rules")


def _utc(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=UTC)         # SQLite gives times back without a zone


def _iso(d: datetime | None) -> str | None:
    return _utc(d).isoformat() if d else None


def attach(container) -> Platform:  # noqa: ANN001
    from .agent_requests import AgentRequests
    from .disk_plan import DiskPlans
    from .hardware_report import HardwareReport
    from .nfc import NfcCards
    from .storage_commands import StorageCommands
    from .studio import Studio
    container.hardware = HardwareReport(container)
    container.studio = Studio(container)
    container.agent_requests = AgentRequests(container)
    container.nfc = NfcCards(container)
    container.disk_plans = DiskPlans(container)
    container.router.storage = StorageCommands(container)
    return Platform(container)
