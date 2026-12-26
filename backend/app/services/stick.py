"""The list of what is on the C64's USB sticks and SD card and on a TeensyROM, and which of it is in the app.

Only ``Volume.list`` and ``Volume.read`` are used here: nothing is written, moved, deleted or started on the C64. It runs
when a person asks for it, and again after the app itself put files on a stick that was listed before (never on a
TeensyROM); it stops when a game is started. A list replaces the earlier one only when
it is complete. Reading a TeensyROM can reset the C64, so that needs a person's word each time (``may_reset``). Names and
sizes give "probably the same"; only reading and comparing a file gives "the same".
"""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import io
import logging
import zipfile
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, insert, or_, select

from app.library.places import PLACE_OF
from app.library.scanner import DISK_FORMATS, EXTENSIONS, inspect_data
from app.library.years import Sort, in_order, year_in
from app.models.db import Game, Media
from app.models.platform import MediaLocation, TransferJob
from app.models.stick import Stick, StickCatalog, StickFile, StickTitle

from .catalog import MAX_TOTAL_BYTES
from .launcher import load_time, printed
from .storage import MAX_READ_BACK, Entry, NeedsReset, StorageError, Volume, clean_path, device_name, may_reset
from .tidy import MUSIC, SMALLEST, File, exact_key, make_sets, read_name
from .years import accepted

log = logging.getLogger("c64.stick")

MAX_FILES, MAX_FOLDERS, MAX_DEPTH = 100_000, 20_000, 15
SKIP = {"system volume information", "$recycle.bin", "found.000", "lost+found"}
FORMATS = {**{ext: f for ext, f in EXTENSIONS.items() if f not in MUSIC}, ".tap": "tap"}
PLAYABLE = DISK_FORMATS | {"prg", "crt", "t64", "p00"}


class Stopped(Exception):
    pass


def _ext(name: str) -> str:
    dot = name.rfind(".")
    return name[dot:].lower() if dot > 0 else ""


def _above(path: str) -> str:
    return path.rpartition("/")[0]


class StickService:
    QUIET = 2.0                         # seconds without a new copy before the list is read again
    PAUSE = 0.02                        # between folders: the C64's file service gets some air

    def __init__(self, container):  # noqa: ANN001
        self.c, self.sf = container, container.sf
        self.task: asyncio.Task | None = None
        self.job: dict[str, Any] = {"running": False, "kind": None, "volumeId": None, "done": 0, "total": 0, "files": 0,
                                    "error": None}
        self._stop = self._cut = False
        self._changed: dict[int, datetime] = {}         # storages the app copied to since they were listed
        self._follower: asyncio.Task | None = None
        self._matching = asyncio.Lock()

    async def stop(self) -> None:
        self._stop = True
        for t in (self._follower, self.task):
            if t and not t.done():
                t.cancel()
                await asyncio.gather(t, return_exceptions=True)

    # ------------------------------------------------------------------ after the app copied something
    def changed(self, volume_id: int) -> None:
        """The app put files on this storage: list it again when the C64 is free. One that was never listed stays that way."""
        vol = self.c.platform._volumes.get(volume_id)
        if vol is None or vol.interrupts or vol.kind not in PLACE_OF:
            return
        with self.sf() as s:
            if s.get(StickCatalog, volume_id) is None:
                return
        self._changed[volume_id] = datetime.now(UTC)
        if self._follower is None or self._follower.done():
            self._follower = asyncio.create_task(self._follow(), name="stick-again", context=contextvars.Context())

    def _copying(self) -> bool:
        with self.sf() as s:
            return s.scalar(select(TransferJob.id).where(TransferJob.state.in_(("queued", "running"))).limit(1)) is not None

    async def _follow(self) -> None:
        while self._changed:
            await asyncio.sleep(self.QUIET)
            now = datetime.now(UTC)
            volume_id, since = next(
                ((v, t) for v, t in self._changed.items() if (now - t).total_seconds() >= self.QUIET), (None, now))
            if volume_id is None or self.job["running"] or self._in_use() or self._copying():
                continue
            try:
                await self.start("list", volume_id)
                await asyncio.wait({self.task})
                if self._cut:                           # a game was started meanwhile: once more, later
                    self.job["error"] = None
                    continue
            except Exception as exc:  # noqa: BLE001 - taken out, or the C64 is off: the person can still read it
                log.info("listing storage %s again: %s", volume_id, exc)
            if self._changed.get(volume_id) == since:
                del self._changed[volume_id]

    # ------------------------------------------------------------------ jobs
    def _in_use(self) -> str | None:
        if self.c.launcher.session.game_id:
            return f"“{self.c.launcher.session.title}” is running on the C64"
        held = self.c.device.coordinator.status()
        return "the C64 is busy" if held else None

    async def _volume(self, volume_id: int, allow_interrupt: bool) -> Volume:
        vol = await self.c.platform.volume(volume_id, sure=True)
        if vol.kind not in PLACE_OF:
            raise StorageError("Only the storage of a C64 Ultimate or a TeensyROM can be listed.")
        if vol.interrupts and not allow_interrupt:
            raise NeedsReset
        return vol

    async def start(self, kind: str, volume_id: int, title_id: int | None = None,
                    allow_interrupt: bool = False) -> None:
        if self.job["running"]:
            raise StorageError("The storage is being read already.")
        if why := self._in_use():
            raise StorageError(f"Nothing was read, because {why}. Reset the C64 or wait, then try again.")
        # set before the first await: two quick clicks must not start two jobs
        self.job = {"running": True, "kind": kind, "volumeId": volume_id, "done": 0, "total": 0, "files": 0, "error": None}
        self._stop = self._cut = False
        try:
            vol = await self._volume(volume_id, allow_interrupt)
        except BaseException:
            self.job["running"] = False
            raise
        work = self._scan(volume_id, vol) if kind == "list" else self._compare(volume_id, vol, title_id)
        self.task = asyncio.create_task(self._run(work, allow_interrupt), name="stick", context=contextvars.Context())

    def cancel(self) -> None:
        self._stop = True

    async def _run(self, work, allow_interrupt: bool) -> None:  # noqa: ANN001
        kept = " The earlier list is kept." if self.job["kind"] == "list" else " What was compared so far is kept."
        try:
            with may_reset(allow_interrupt):
                await work
        except Stopped as exc:
            self.job["error"] = f"Stopped{exc}.{kept}"
        except (StorageError, FileNotFoundError) as exc:
            self.job["error"] = (str(exc) if isinstance(exc, StorageError) else "The storage is gone.") + kept
        except Exception:  # noqa: BLE001
            log.exception("reading the storage")
            self.job["error"] = f"Something went wrong while reading.{kept}"
        finally:
            self.job["running"] = False

    def _go_on(self) -> None:
        if self._stop:
            raise Stopped()
        if why := self._in_use():
            self._cut = True
            raise Stopped(f", because {why}")

    # ------------------------------------------------------------------ list
    async def _list(self, vol: Volume, path: str) -> list[Entry]:
        try:
            return await vol.list(path)
        except StorageError:                            # one lost connection is no reason to give up
            await asyncio.sleep(self.PAUSE * 25)
            return await vol.list(path)

    async def _top(self, vol: Volume) -> None:
        try:
            await self._list(vol, "")
        except (StorageError, FileNotFoundError) as exc:
            raise StorageError(f"The storage stopped answering. {exc}") from exc

    async def _scan(self, volume_id: int, vol: Volume) -> None:
        began = datetime.now(UTC)
        todo, found, unread, failed = [""], [], [], 0
        counts = {"files": 0, "music": 0, "other": 0}
        while todo:
            self._go_on()
            path = todo.pop()
            try:
                entries = await self._list(vol, path)
                failed = 0
            except (StorageError, FileNotFoundError) as exc:
                failed += 1
                if not path:                            # it is gone: don't pretend that it is empty
                    raise StorageError(f"The storage did not answer. {exc}") from exc
                if failed % 3 == 0:                     # odd folders, or did the storage go away? The top folder tells
                    await self._top(vol)
                unread.append(path)
                continue
            for e in entries:
                if e.name.startswith(".") or e.name.lower() in SKIP:
                    continue
                full = f"{path}/{e.name}".strip("/")
                fmt = FORMATS.get(_ext(e.name))
                if e.folder and fmt not in DISK_FORMATS:
                    try:
                        clean_path(full, device=True)
                        deep = full.count("/") >= MAX_DEPTH
                    except StorageError:                # a name the console can't ask the C64 for
                        deep = True
                    if deep:
                        unread.append(full)
                    else:
                        todo.append(full)
                elif fmt:
                    found.append((full, fmt, e))
                    counts["files"] += 1
                else:
                    counts["music" if EXTENSIONS.get(_ext(e.name)) in MUSIC else "other"] += 1
            self.job["done"] += 1
            self.job["files"] = counts["files"]
            if len(found) > MAX_FILES or self.job["done"] + len(todo) > MAX_FOLDERS:
                raise StorageError(f"There are more than {MAX_FILES:,} files or {MAX_FOLDERS:,} folders.")
            await asyncio.sleep(self.PAUSE)
        if failed:
            await self._top(vol)
        await self.c.platform.refresh(force=True)       # swapped while it was read? Then the list is of two sticks
        if self.c.platform.connected_at(volume_id) != vol.root:
            raise StorageError("The storage was taken out or swapped while it was read.")
        async with self._matching:
            await asyncio.to_thread(self._save, volume_id, began, found, unread, counts)
        if (t := self._changed.get(volume_id)) and t < began:
            del self._changed[volume_id]

    def _save(self, volume_id: int, began: datetime, found: list[tuple[str, str, Entry]], unread: list[str],
              counts: dict[str, int]) -> None:
        files, entry = [], {}
        for path, fmt, e in found:
            n = read_name(e.name, _above(path))
            files.append(File(path, _above(path), e.name, fmt, e.size, title=n["title"], named=n["named"], number=n["number"],
                              total=n["total"], marked=n["marked"], variant=n["variant"]))
            entry[path] = e
        with self.sf() as s:
            old = {(f.path_key, f.size, f.modified): f.differs for f in s.scalars(
                select(StickFile).where(StickFile.volume_id == volume_id)) if f.differs}
            for t in (StickFile, StickTitle):
                s.execute(delete(t).where(t.volume_id == volume_id))
            next_id = (s.scalar(select(func.max(StickTitle.id))) or 0) + 1
            titles, rows = [], []
            for i, st in enumerate(make_sets(files), next_id):
                titles.append({"id": i, "volume_id": volume_id, "title": st.title[:255], "key": st.key[:255], "named": st.named,
                               "format": st.first.fmt, "folder": st.first.parent, "size": sum(f.size for f in st.files),
                               "missing": st.missing, "match": "new"})
                rows += [{"volume_id": volume_id, "title_id": i, "path": f.path, "path_key": f.path.casefold(),
                          "number": f.number, "size": f.size, "modified": entry[f.path].modified,
                          "differs": old.get((f.path.casefold(), f.size, entry[f.path].modified), [])} for f in st.files]
            if titles:
                s.execute(insert(StickTitle), titles)
                s.execute(insert(StickFile), rows)
            self._known_copies(s, volume_id, began, {f.path.casefold(): f.size for f in files}, unread)
            s.merge(StickCatalog(volume_id=volume_id, at=datetime.now(UTC), counts={**counts, "unread": len(unread)},
                                 unread=unread[:50], matched_with=""))
            s.flush()
            self._match(s, volume_id)
            s.commit()

    @staticmethod
    def _known_copies(s, volume_id: int, began: datetime, sizes: dict[str, int], unread: list[str]) -> None:  # noqa: ANN001
        """Copies the app made that are not there any more, or were replaced, stop counting. They are kept as "gone", so an
        automatic rule does not put back what a person took off the stick."""
        away = tuple(f"{u.casefold()}/" for u in unread)
        for loc in s.scalars(select(MediaLocation).where(MediaLocation.volume_id == volume_id,
                                                         MediaLocation.role.in_(("copy", "gone")))):
            seen = loc.last_seen if loc.last_seen.tzinfo else loc.last_seen.replace(tzinfo=UTC)
            if _ext(loc.path) not in FORMATS or seen >= began or loc.path_key.startswith(away):
                continue                                # not listed, copied during the reading, or its folder was unreadable
            loc.role = "copy" if sizes.get(loc.path_key) == loc.size else "gone"

    # ----------------------------------------------------------------- match
    @staticmethod
    def _signature(s) -> str:  # noqa: ANN001
        """Changes when the library or the known copies do, so the list is matched again only then."""
        parts = [s.execute(select(func.count(Media.id), func.max(Media.id),
                                  func.count(Media.id).filter(Media.missing.is_(True)))).one(),
                 s.execute(select(func.count(Game.id), func.max(Game.id))).one(),
                 s.execute(select(func.count(MediaLocation.id), func.max(MediaLocation.last_seen))).one()]
        return hashlib.sha1(repr([tuple(p) for p in parts]).encode()).hexdigest()

    async def refresh_matches(self) -> None:
        def work() -> None:
            with self.sf() as s:
                now = self._signature(s)
                for cat in s.scalars(select(StickCatalog).where(StickCatalog.matched_with != now)).all():
                    self._match(s, cat.volume_id)
                s.commit()
        async with self._matching:
            await asyncio.to_thread(work)

    def _match(self, s, volume_id: int) -> None:  # noqa: ANN001
        games = {g.id: g for g in s.execute(select(Game.id, Game.title, Game.alternate_names, Game.format).where(
            Game.category != "music"))}
        by_key: dict[str, list[int]] = defaultdict(list)
        for g in games.values():
            for k in {exact_key(t) for t in [g.title, *(g.alternate_names or [])] if t} - {""}:
                by_key[k].append(g.id)
        by_name: dict[tuple[str, int], list[Any]] = defaultdict(list)
        by_game: dict[int, list[Any]] = defaultdict(list)
        for m in s.execute(select(Media.id, Media.game_id, Media.path, Media.format, Media.size)):
            if m.game_id in games:
                by_name[device_name(m.path.replace("\\", "/").rpartition("/")[2]).casefold(), m.size].append(m)
                by_game[m.game_id].append(m)
        known = {loc.path_key: loc for loc in s.scalars(select(MediaLocation).where(
            MediaLocation.volume_id == volume_id, MediaLocation.role != "gone"))}
        files: dict[int, list[StickFile]] = defaultdict(list)
        for f in s.scalars(select(StickFile).where(StickFile.volume_id == volume_id).order_by(StickFile.number)):
            files[f.title_id].append(f)

        def look(t: StickTitle, f: StickFile) -> tuple[str, int | None, int | None]:
            loc = known.get(f.path_key)
            if loc is not None and loc.role != "copy":
                return "save", None, None
            if loc is not None and loc.game_id in games and loc.size == f.size:
                return "same", loc.game_id, loc.media_id
            titled = by_key.get(t.key, [])
            # every D64 has the same size: "disk1.d64" says nothing, "Moss Garden.d64" does
            telling = t.named or f.size not in SMALLEST.values()
            near = by_name.get((f.path_key.rpartition("/")[2], f.size), []) if telling else []
            near = near + [m for g in titled for m in by_game[g] if m.size == f.size and m.format == t.format]
            hit = next((m for m in near if m.id not in f.differs), None)
            if hit:
                return "likely", hit.game_id, hit.id
            if titled:
                return "version", min(titled, key=lambda g: games[g].format != t.format), None
            return "new", None, None

        for t in s.scalars(select(StickTitle).where(StickTitle.volume_id == volume_id)):
            got = [look(t, f) for f in files[t.id]]
            for f, (_, _, media_id) in zip(files[t.id], got, strict=True):
                if f.media_id != media_id:
                    f.media_id = media_id
            order = ("save", "new", "version", "likely", "same")
            weakest = min((g[0] for g in got), key=order.index)
            game = next((g for _, g, _ in got if g), None)
            if game and (weakest == "new" or len({g for _, g, _ in got if g}) > 1):
                weakest = "version"                     # some of its disks are in the app
            t.match, t.game_id = weakest, game if weakest != "save" else None
        s.get(StickCatalog, volume_id).matched_with = self._signature(s)

    # --------------------------------------------------------------- compare
    async def _compare(self, volume_id: int, vol: Volume, title_id: int | None) -> None:
        with self.sf() as s:
            q = select(StickFile.id, StickFile.path, StickFile.media_id, StickTitle.game_id).join(
                StickTitle, StickTitle.id == StickFile.title_id).join(Media, Media.id == StickFile.media_id).where(
                StickFile.volume_id == volume_id, StickTitle.match == "likely", Media.missing.is_(False))
            if vol.kind == "teensyrom":                 # its service returns no larger files
                q = q.where(StickFile.size <= MAX_READ_BACK)
            todo = s.execute(q.where(StickTitle.id == title_id) if title_id else q).all()
        self.job["total"] = len(todo)
        try:
            for file_id, path, media_id, game_id in todo:
                self._go_on()
                await self._compare_file(volume_id, vol, file_id, path, media_id, game_id)
                self.job["done"] += 1
                await asyncio.sleep(self.PAUSE)
        finally:
            await self.refresh_matches()

    async def _compare_file(self, volume_id: int, vol: Volume, file_id: int, path: str, media_id: int, game_id: int) -> None:
        with self.sf() as s:
            media = s.get(Media, media_id)
            here = Path(media.path) if media and not media.missing else None
        try:
            mine = await asyncio.to_thread(here.read_bytes) if here else None
        except OSError:
            mine = None                                 # the app's file can't be read now: nothing is learned
        if mine is None:
            return
        try:
            data = await vol.read(path)
        except FileNotFoundError:
            return                                      # taken off since the list was made
        if data == mine:
            self.c.platform.remember_copy(volume_id, path, data, game_id, media_id)
            return
        with self.sf() as s:
            f = s.get(StickFile, file_id)
            if f:
                f.differs = [*f.differs, media_id]
                s.get(StickCatalog, volume_id).matched_with = ""
                s.commit()

    # -------------------------------------------------------------- add, list
    async def add(self, title_id: int, allow_interrupt: bool = False) -> int:
        """Copies a title from the stick or cartridge into the app. That storage is only read."""
        with self.sf() as s:
            t = s.get(StickTitle, title_id)
            if t is None or t.match == "save":
                raise StorageError("That is not in the list any more. Read the storage again.")
            title, volume_id = t.title, t.volume_id
            paths = list(s.scalars(select(StickFile.path).where(StickFile.title_id == title_id).order_by(StickFile.number)))
            if t.size > MAX_TOTAL_BYTES:
                raise StorageError("That is too large to add.")
        vol = await self._volume(volume_id, allow_interrupt)
        try:
            with may_reset(allow_interrupt):
                data = [(p, await vol.read(p)) for p in paths]
        except FileNotFoundError as exc:
            raise StorageError("The file is not there any more. Read the storage again.") from exc
        name = data[0][0].rpartition("/")[2]
        if len(data) == 1:
            game_id = await self.c.imports.import_bytes(name, data[0][1], title=title, source="storage")
        else:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                for p, d in data:
                    z.writestr(zipfile.ZipInfo(p.rpartition("/")[2]), d)
            game_id = await self.c.imports.import_bytes(f"{device_name(title)}.zip", buf.getvalue(), title=title,
                                                        source="storage")
        with self.sf() as s:
            media = [(m.id, Path(m.path)) for m in s.scalars(select(Media).where(Media.game_id == game_id,
                                                                               Media.missing.is_(False)))]
        by_data = {(await asyncio.to_thread(p.read_bytes)): i for i, p in media if p.is_file()}
        for p, d in data:
            self.c.platform.remember_copy(volume_id, p, d, game_id, by_data.get(d))
        await self.refresh_matches()
        return game_id

    async def play(self, title_id: int, source: str = "ui"):  # noqa: ANN201
        """Starts a title on the C64 from its own stick. The stick is only read, and its disks go in write-protected. When the
        same files are in the app, the library game is started, with its settings, saves and scores."""
        with self.sf() as s:
            t = s.get(StickTitle, title_id)
            if t is None or t.match == "save":
                raise StorageError("That is not in the list any more. Read the storage again.")
            title, volume_id, fmt = t.title, t.volume_id, t.format
            files = [(f.path, f.number, f.size) for f in s.scalars(
                select(StickFile).where(StickFile.title_id == title_id).order_by(StickFile.number))]
            mine = t.game_id if t.match == "same" and t.game_id and s.scalar(select(func.count()).select_from(Media).where(
                Media.game_id == t.game_id, Media.missing.is_(False))) else None
        if fmt not in PLAYABLE:
            raise StorageError(f"The C64 can't start {fmt.upper()} files from here.")
        if self.c.launcher.current_job():
            raise StorageError("Another game is being started.")
        vol = await self._volume(volume_id, False)
        if PLACE_OF[vol.kind] != "c64":
            raise StorageError("Only games on the C64's own stick or SD card can be started here.")
        if mine:
            return await self.c.launcher.launch(mine, source=source)
        out: list[dict[str, Any]] = []
        for n, (path, _, size) in enumerate(files, 1):
            entry = await vol.find(path)
            if entry is None or entry.folder or entry.size != size:
                raise StorageError(f"{path.rpartition('/')[2]} is not there any more, or it has changed. Read the storage again.")
            stem = path.rpartition("/")[2].rpartition(".")[0].rstrip(" )]")
            out.append({"path": f"/{vol.root}/{path}", "format": FORMATS[_ext(path)], "diskNumber": n,
                        "label": stem if printed(stem, n)[1] else None})
        seconds = 0.0
        if fmt not in ("prg", "crt"):                   # which program starts it, or the program inside a tape file
            data = await vol.read(files[0][0])
            out[0]["info"], seconds = await asyncio.to_thread(inspect_data, data, fmt), load_time(data, fmt)
            out[0]["data"] = data if fmt in ("t64", "p00") else None
        return await self.c.launcher.launch_from_stick(title_id, title, out, seconds, source)

    async def summary(self) -> dict[str, Any]:
        problems = await self.c.platform.refresh()
        await self.refresh_matches()
        with self.sf() as s:
            cats = {c.volume_id: c for c in s.scalars(select(StickCatalog))}
            names = dict(s.execute(select(Stick.volume_id, Stick.name)).all())
            by: dict[int, dict[str, int]] = defaultdict(dict)
            for v, match, n in s.execute(select(StickTitle.volume_id, StickTitle.match, func.count()).group_by(
                    StickTitle.volume_id, StickTitle.match)):
                by[v][match] = n
            work = {v: (n, size) for v, n, size in s.execute(
                select(StickFile.volume_id, func.count(), func.sum(StickFile.size)).join(
                    StickTitle, StickTitle.id == StickFile.title_id).join(Media, Media.id == StickFile.media_id).where(
                    StickTitle.match == "likely", Media.missing.is_(False)).group_by(StickFile.volume_id))}
            out = []
            for v, place, there in self.c.platform.game_volumes(s):
                cat = cats.get(v.id)
                if cat is None and not there and not names.get(v.id):
                    continue
                files, size = work.get(v.id, (0, 0))
                out.append({"id": v.id, "place": place, "label": v.label, "name": names.get(v.id, ""),
                            "connected": there, "outdated": v.id in self._changed, "list": cat and {
                    "at": _iso(cat.at), **cat.counts, "unreadFolders": cat.unread,
                    "titles": {m: by[v.id].get(m, 0) for m in ("same", "likely", "version", "new")},
                    "toCompare": {"files": files, "bytes": size or 0}}})
            return {"volumes": out, "teensyrom": bool(self.c.platform.settings.TEENSYROM_URL.strip()),
                    "problem": problems.get("teensyrom"), "job": dict(self.job), "inUse": self._in_use()}

    @staticmethod
    def years(s, rows: list[StickTitle]) -> dict[int, int | None]:  # noqa: ANN001
        """The year of the same game in the library, which a person can correct, else an accepted original year, else the one in
        the file or folder name."""
        mine = dict(s.execute(select(Game.id, Game.year).where(Game.year.is_not(None))).all())
        first = accepted(s)
        out = {t.id: mine.get(t.game_id) or (first.get(exact_key(t.title)) if first else None) for t in rows}
        if todo := {i for i, y in out.items() if y is None}:
            which = (StickFile.title_id.in_(todo) if len(todo) <= 200 else StickFile.volume_id.in_({t.volume_id for t in rows}))
            for title_id, path in s.execute(select(StickFile.title_id, StickFile.path).where(which).order_by(StickFile.number)):
                if title_id in todo and out[title_id] is None:
                    out[title_id] = year_in(path)
        return out

    async def titles(self, volume_id: int | None = None, show: str = "all", q: str = "", game_id: int | None = None,
                     offset: int = 0, limit: int = 50, sort: Sort = "title") -> dict[str, Any]:
        await self.refresh_matches()
        with self.sf() as s:
            where = [StickTitle.match != "save"]
            if volume_id:
                where.append(StickTitle.volume_id == volume_id)
            if show != "all":
                where.append(StickTitle.match == show)
            if game_id:
                where.append(StickTitle.game_id == game_id)
            if q.strip():
                text = q.strip().lower()
                where.append(or_(func.lower(StickTitle.title).contains(text, autoescape=True),
                                 func.lower(StickTitle.folder).contains(text, autoescape=True)))
            total = s.scalar(select(func.count(StickTitle.id)).where(*where)) or 0
            stmt = select(StickTitle).where(*where).order_by(func.lower(StickTitle.title), StickTitle.id)
            if sort == "title":
                rows = list(s.scalars(stmt.offset(offset).limit(limit)))
                years = self.years(s, rows)
            else:
                rows = list(s.scalars(stmt))
                years = self.years(s, rows)
                rows = in_order(rows, sort, lambda t: years[t.id])[offset:offset + limit]
            files: dict[int, list[StickFile]] = defaultdict(list)
            for f in s.scalars(select(StickFile).where(StickFile.title_id.in_([t.id for t in rows])).order_by(StickFile.number)):
                files[f.title_id].append(f)
            volumes = {v.id: (v.label, there, place) for v, place, there in self.c.platform.game_volumes(s)}
            here = set(s.scalars(select(Media.game_id).where(Media.game_id.in_([t.game_id for t in rows if t.game_id]),
                                                             Media.missing.is_(False))))
            return {"total": total, "items": [{
                "id": t.id, "title": t.title, "year": years[t.id],
                "format": t.format, "size": t.size, "missing": t.missing, "match": t.match,
                "gameId": t.game_id, "inApp": t.game_id in here, "volumeId": t.volume_id, "volume": volumes[t.volume_id][0],
                "connected": volumes[t.volume_id][1], "place": volumes[t.volume_id][2],
                "canPlay": t.format in PLAYABLE and volumes[t.volume_id][2] == "c64",
                "files": [f.path for f in files[t.id]]} for t in rows]}


def _iso(d: datetime) -> str:
    return (d if d.tzinfo else d.replace(tzinfo=UTC)).isoformat()


def attach(container) -> StickService:  # noqa: ANN001
    return StickService(container)
