"""Automatic downloads, last step: a copy of each new download in one folder on the C64's stick.

Off until a person picks the folder; that choice is the approval, for that folder only. It waits while a game that was
started from here runs, while something else uses the C64, and while the stick is out. Files are only added: nothing on
the stick is replaced, moved or deleted, and nothing is reset or started. The copying itself is the same checked copy
job as on the Files page (``platform.py``), so a file counts as copied only after it was read back.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from sqlalchemy import func, select

from app.models.collect import CollectItem
from app.models.db import Media
from app.models.platform import StorageVolume

from .storage import StorageError, clean_path

log = logging.getLogger("c64.auto_copy")

SOURCE = "auto-collect"
HOUR = 3600
MAX_TRIES = 3
PLACES = ("ultimate", "simulator")              # never a TeensyROM: writing to it can reset the C64
OTHER_FILE = "A different file has this name"   # how platform.py's message starts


class AutoCopy:
    POLL = 0.2

    def __init__(self, collect):  # noqa: ANN001
        self.k, self.c = collect, collect.c
        self.note: str | None = None            # why the last look copied nothing, when only a look can tell
        self._lock = asyncio.Lock()
        self._task: asyncio.Task | None = None
        self.c.platform.auto_hold = self.hold_job

    # ------------------------------------------------------------ settings
    def config(self) -> dict[str, Any]:
        return self.k.settings()["c64"]

    async def places(self) -> dict[str, Any]:
        """Approved folders on the sticks that are in the C64 now."""
        if not self.c.settings.HARDWARE_WRITES:
            return {"places": [], "why": "Writing to the C64's storage is off. Turn it on in Files → Storage settings first."}
        there = await self.c.platform.there_now()
        out = [{"volumeId": vid, "label": label, "folder": f}
               for vid, label, vol in there if vol.kind in PLACES for f in vol.writable_folders()]
        why = None if out else ("There is no approved folder for the stick in your C64. Add one in Files → Storage settings."
                                if any(v.kind in PLACES for _, _, v in there) else
                                "No USB stick or SD card was found in your C64. Is the C64 on, and is the stick in?")
        return {"places": out, "why": why}

    async def change(self, enabled: bool, volume_id: int | None = None, folder: str | None = None) -> None:
        new = {**self.config(), "enabled": enabled}
        if enabled:
            new["volumeId"] = volume_id or new["volumeId"]
            new["folder"] = clean_path(new["folder"] if folder is None else folder, device=True)
            if not new["volumeId"] or not new["folder"]:
                raise StorageError("Choose the folder on your C64's stick first.")
            self.c.platform.need_writes()
            vol = await self.c.platform.volume(new["volumeId"], sure=True)
            if vol.kind not in PLACES:
                raise StorageError("Automatic copies only go to a stick or SD card in the C64 Ultimate.")
            vol.check_writable(new["folder"])
        self.note = None
        self.k.save({"c64": new})

    @property
    def busy(self) -> bool:
        """Copying, or about to: a page that asks right after an answer must keep following."""
        return self._lock.locked() or (self._task is not None and not self._task.done())

    # ------------------------------------------------------------ what it shows
    def _where(self, *states: str):  # noqa: ANN202
        return (CollectItem.state == "done", CollectItem.meta["c64"]["state"].as_string().in_(states))

    def summary(self) -> dict[str, Any]:
        cfg = self.config()
        with self.c.sf() as s:
            waiting = s.scalar(select(func.count(CollectItem.id)).where(*self._where("waiting")))
            asks = s.scalar(select(func.count(CollectItem.id)).where(*self._where("conflict", "failed")))
            vol = s.get(StorageVolume, cfg["volumeId"]) if cfg["volumeId"] else None
            label = vol.label if vol else None
        return {**cfg, "label": label, "waiting": waiting, "asks": asks, "copying": self.busy,
                "why": (self.hold() or self.note) if cfg["enabled"] and waiting and not self.busy else None}

    @staticmethod
    def shown(item: CollectItem) -> dict[str, Any] | None:
        c = (item.meta or {}).get("c64")
        return {"state": c["state"], "note": c.get("note")} if c else None

    # ------------------------------------------------------------ may it copy now?
    def hold(self) -> str | None:
        """Why nothing may be copied right now. Asks no device."""
        cfg = self.k.settings()
        if not cfg["enabled"]:
            return "automatic downloads are switched off"
        if not cfg["c64"]["enabled"]:
            return "copying to the C64 is switched off"
        if not self.c.settings.HARDWARE_WRITES:
            return "writing to the C64's storage is off (Files → Storage settings)"
        if not self.c.device.connected:
            return "your C64 doesn't answer"
        if self.c.launcher.session.game_id:
            return f"“{self.c.launcher.session.title}” is running on the C64. Reset the C64 from here when you are done playing"
        return "the C64 is busy" if self.c.device.coordinator.status() else None

    def hold_job(self, volume_id: int, folder: str) -> str | None:
        """Asked before every file of a job, since a game can start or the person can change their mind meanwhile."""
        cfg = self.config()
        if (volume_id, folder) != (cfg["volumeId"], cfg["folder"]):
            return "another folder was chosen"
        return self.hold()

    def why_not(self) -> str | None:
        """For the timetable: nothing to do, or a reason to wait that needs no look at the C64."""
        with self.c.sf() as s:
            due = s.scalar(select(func.count(CollectItem.id)).where(*self._where("waiting")))
        return self.hold() or (None if due else "no new downloads are waiting")

    # ------------------------------------------------------------ copying
    def newest_file(self) -> int:
        with self.c.sf() as s:
            return s.scalar(select(func.max(Media.id))) or 0

    def mark(self, s, item: CollectItem, before: int) -> None:  # noqa: ANN001
        """A download has just reached the library: remember its files, if copying is on."""
        if not self.config()["enabled"] or not item.game_id:
            return
        ids = list(s.scalars(select(Media.id).where(Media.game_id == item.game_id, Media.id > before).order_by(Media.id)))
        ids = ids or list(s.scalars(select(Media.id).where(Media.game_id == item.game_id).order_by(Media.id)))
        item.meta = {**item.meta, "c64": {"state": "waiting", "media": ids, "tries": 0, "next": 0}}

    def _set(self, item_id: int, **changes: Any) -> None:
        with self.c.sf() as s:
            i = s.get(CollectItem, item_id)
            if i is not None:
                i.meta = {**i.meta, "c64": {**i.meta["c64"], **changes}}
                s.commit()

    def answer(self, item_id: int, do: str) -> None:
        """What the person says about one download: try again, copy it with another name, or don't copy it."""
        with self.c.sf() as s:
            i = s.get(CollectItem, item_id)
            state = ((i.meta or {}).get("c64") or {}).get("state") if i else None
        if state not in {"retry": ("failed",), "rename": ("conflict",), "skip": ("waiting", "conflict", "failed")}[do]:
            raise LookupError
        if do == "skip":
            self._set(item_id, state="skipped", note="You chose not to copy it")
            return
        other = {"rename": True, "job": None} if do == "rename" else {}
        self._set(item_id, state="waiting", note=None, tries=0, next=0, **other)
        self.start()

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self.run(any_hour=True), name="auto-copy")

    async def stop(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def run(self, any_hour: bool = False) -> str:
        if self._lock.locked():
            return "already copying"
        async with self._lock:
            self.note, copied = None, 0
            looked: set[int] = set()
            while (iid := self._next(looked)) is not None:      # looks again each time: answers can arrive meanwhile
                looked.add(iid)
                why = self.hold() or (None if any_hour or self.k.in_hours() else "it is outside your hours")
                if why is None:
                    await self.c.platform.refresh()
                    if self.c.platform.connected_at(self.config()["volumeId"]) is None:
                        why = "that stick is not in your C64"
                if why:
                    self.note = why
                    break
                try:
                    copied += await self._one(iid)
                except (StorageError, FileNotFoundError) as exc:
                    self._failed(iid, str(exc) if isinstance(exc, StorageError) else "The folder is no longer there.")
            text = f"{copied} copied to the C64" if copied else "nothing copied"
            return text + (f"; waiting: {self.note}" if self.note else "")

    def _next(self, looked: set[int]) -> int | None:
        with self.c.sf() as s:
            rows = s.execute(select(CollectItem.id, CollectItem.meta).where(*self._where("waiting")).order_by(CollectItem.id))
            return next((iid for iid, meta in rows if iid not in looked and meta["c64"].get("next", 0) <= time.time()), None)

    def _failed(self, item_id: int, why: str) -> None:
        with self.c.sf() as s:
            tries = s.get(CollectItem, item_id).meta["c64"].get("tries", 0) + 1
        if tries >= MAX_TRIES:
            self._set(item_id, state="failed", tries=tries, note=f"Could not be copied: {why}"[:300])
        else:
            self._set(item_id, tries=tries, next=time.time() + HOUR * 4 ** (tries - 1), note=f"Will try again: {why}"[:300])

    async def _one(self, item_id: int) -> bool:
        p, cfg = self.c.platform, self.config()
        vid, folder = cfg["volumeId"], cfg["folder"]
        with self.c.sf() as s:
            i = s.get(CollectItem, item_id)
            mine = (i.meta.get("c64") or {}) if i else {}
        if mine.get("state") != "waiting":                      # answered or removed meanwhile
            return False
        job = None
        if mine.get("job"):
            try:
                job = p.job(mine["job"])
            except StorageError:
                pass
            if job and (job["volumeId"], job["folder"]) != (vid, folder):
                job = None
        if job is None:
            job = await self._new_job(item_id, mine, vid, folder)
            if job is None:
                return False
        elif job["state"] not in ("queued", "running", "completed"):
            job = p.retry(job["id"])                            # the same job knows its own cut-off file and may finish it
        while job["state"] in ("queued", "running"):
            await asyncio.sleep(self.POLL)
            job = p.job(job["id"])
        return self._result(item_id, job)

    async def _new_job(self, item_id: int, mine: dict[str, Any], vid: int, folder: str) -> dict[str, Any] | None:
        p = self.c.platform
        plan = await p.plan(vid, folder, media_ids=mine["media"])
        if plan["blocked"]:
            raise StorageError(plan["blocked"])
        if not plan["items"]:
            self._set(item_id, state="skipped", note="It is no longer in your app")
            return None
        bad = next((x for x in plan["items"] if x["state"] == "unsupported"), None)
        if bad:
            self._set(item_id, state="failed", note=f"Could not be copied: {bad['name']}: {bad['note']}"[:300])
            return None
        clash = next((x for x in plan["items"] if x["state"] == "conflict"), None)
        if clash and not mine.get("rename"):
            self._set(item_id, state="conflict", note=f"A different file on the stick has the name “{clash['name']}”")
            return None
        job = await p.enqueue(vid, folder, source=SOURCE, rename=bool(mine.get("rename")), media_ids=mine["media"])
        self._set(item_id, job=job["id"])
        return job

    def _result(self, item_id: int, job: dict[str, Any]) -> bool:
        states = {x["state"] for x in job["items"]}
        if states <= {"completed", "skipped"}:
            self._set(item_id, state="copied", note=None)
            return True
        if "canceled" in states:
            self._set(item_id, state="skipped", note="You stopped this copy")
            return False
        failed = next((x["error"] or "" for x in job["items"] if x["state"] == "failed"), None)
        if failed is None:                                      # held back or cut off: not its fault, so no try is used up
            why = next((x["error"] for x in job["items"] if x["state"] == "interrupted"), None)
            self._set(item_id, note=None)
            self.note = why
        elif failed.startswith(OTHER_FILE):
            self._set(item_id, state="conflict", note="A different file on the stick has the same name")
        else:
            self._failed(item_id, failed)
        return False
