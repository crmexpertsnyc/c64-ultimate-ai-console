"""Automatic downloads: a wish list and rules, followed within limits the person sets.

    wish / rule / folder → waiting → fetched → checked → library on this PC

Off until switched on, and each source is off until switched on. Nothing that exists is replaced or deleted. Copies for
the C64's stick are a separate switch and a separate step (``auto_copy.py``). No AI or agent can reach this service.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import os
import shutil
import time
import zipfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from app.library.scanner import EXTENSIONS
from app.models.collect import CollectItem, CollectRule, CollectSettings, CollectWish
from app.models.db import Game, Media, NewsItem

from . import tidy
from .assembly64 import Assembly64Error
from .auto_copy import AutoCopy
from .catalog import MAX_FILES, MAX_TOTAL_BYTES, TooLarge
from .imports import FileTooLarge, ImportError_
from .tidy import exact_key

log = logging.getLogger("c64.collect")

MB = 1024 * 1024
HOUR, DAY = 3600, 86400
MAX_TRIES = 3
SEARCHES_PER_RUN = 15
FOLDER_PER_RUN = 200
KEEP_FREE = 1024 * MB                 # never fill the last GB of the disk
SETTLE = 60                           # a file younger than this may still be arriving
WAIT_FOR_DISKS = 6 * HOUR             # "Disk 1" alone: give the others time to arrive
DEFAULTS: dict[str, Any] = {
    "enabled": False, "sources": {"csdb": False, "catalog": False, "folder": False}, "folder": "", "folderSince": 0,
    "perDay": 5, "mbPerDay": 50, "mbTotal": 1000, "hourFrom": 0, "hourTo": 0,
    "c64": {"enabled": False, "volumeId": None, "folder": ""},
}


class Refused(Exception):
    """The file must not go into the library."""


class Owned(Exception):
    def __init__(self, game_id: int | None):
        super().__init__("You already have exactly this")
        self.game_id = game_id


def look_inside(files: list[tuple[str, bytes]]) -> list[tidy.File]:
    """The C64 files in a download (one zip level). Raises Refused when there is nothing safe or usable in it."""
    out: list[tidy.File] = []

    def one(name: str, data: bytes) -> None:
        name = name.replace("\\", "/").rsplit("/", 1)[-1]
        fmt = EXTENSIONS.get(Path(name).suffix.lower())
        f = tidy.inspect(name, "", name, fmt, data) if fmt else None
        if f:
            out.append(f)

    for name, data in files:
        if not name.lower().endswith(".zip"):
            one(name, data)
            continue
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                infos = [i for i in z.infolist() if not i.is_dir() and Path(i.filename).suffix.lower() in EXTENSIONS]
                for i in sorted(infos, key=lambda i: i.filename.lower())[:MAX_FILES]:
                    if i.flag_bits & 1:
                        raise Refused("The zip file is locked with a password")
                    if i.file_size > tidy.MAX_FILE:
                        raise Refused("It is too large to be a C64 file")
                    with z.open(i) as fh:
                        one(i.filename, fh.read(tidy.MAX_FILE + 1))
        except Refused:
            raise
        except Exception as exc:  # noqa: BLE001 - damaged zips fail in many ways
            raise Refused("The zip file is damaged") from exc
    if not out:
        raise Refused("There is no C64 file in it that can be started")
    bad = next((f for f in out if f.unreadable), None)
    if bad:
        raise Refused(bad.unreadable)
    if all(f.problem for f in out):
        raise Refused(out[0].problem)
    return out


class CollectService:
    def __init__(self, container):  # noqa: ANN001
        self.c = container
        self.running = False
        self.last: dict[str, Any] | None = None
        self.pause = 2.0                          # seconds between downloads: polite to the sites
        self._task: asyncio.Task | None = None
        self._hashes: dict[tuple, str] = {}
        self.copy = AutoCopy(self)

    # ------------------------------------------------------------ settings
    def settings(self) -> dict[str, Any]:
        with self.c.sf() as s:
            row = s.get(CollectSettings, 1)
            data = dict(row.data) if row else {}
        return {**DEFAULTS, **data, "sources": {**DEFAULTS["sources"], **data.get("sources", {})}}

    def configure(self, changes: dict[str, Any]) -> dict[str, Any]:
        now = self.settings()
        new = {**now, **{k: v for k, v in changes.items() if k in DEFAULTS and k not in ("sources", "folderSince", "c64")}}
        new["sources"] = {**now["sources"], **(changes.get("sources") or {})}
        if new["folder"] != now["folder"]:
            new["folder"] = self._good_folder(new["folder"]) if new["folder"] else ""
        if new["sources"]["folder"] and not new["folder"]:
            raise ValueError("Choose the folder first.")
        if new["sources"]["folder"] and (new["folder"] != now["folder"] or not now["sources"]["folder"]):
            new["folderSince"] = time.time()      # only what arrives from now on
        if new["enabled"] and not any(new["sources"].values()):
            raise ValueError("Switch on at least one source first.")
        return self.save(new)

    def save(self, changes: dict[str, Any]) -> dict[str, Any]:
        new = {**self.settings(), **changes}
        with self.c.sf() as s:
            row = s.get(CollectSettings, 1)
            if row is None:
                s.add(CollectSettings(id=1, data=new))
            else:
                row.data = new
            s.commit()
        return new

    def _good_folder(self, folder: str) -> str:
        p = Path(folder.strip()).expanduser()
        if not p.is_absolute() or not p.is_dir():
            raise ValueError("This folder can't be opened.")
        p = p.resolve()
        data = self.c.settings.data_path.resolve()
        if p == data or data in p.parents or p in data.parents:
            raise ValueError("RetroPilot keeps its own files in there. Choose another folder.")
        if p.parent == p or p == Path.home():
            raise ValueError("That is too much to watch. Choose one folder, such as the one for your bought games.")
        return str(p)

    def why_not(self) -> str | None:
        """Why the timetable does nothing (shown in Settings → Updates)."""
        return None if self.settings()["enabled"] else "switched off (Play → Automatic downloads)"

    # ------------------------------------------------------------ wishes and rules
    def _library(self, key: str) -> int | None:
        with self.c.sf() as s:
            for gid, title in s.execute(select(Game.id, Game.title)):
                if exact_key(title) == key:
                    return gid
        return None

    def add_wish(self, title: str) -> None:
        title = " ".join(title.split())[:80]
        key = exact_key(title)[:80]
        if len(key) < 2:
            raise ValueError("Type the title of a game.")
        with self.c.sf() as s:
            if s.scalar(select(CollectWish).where(CollectWish.key == key)):
                raise ValueError("That is already on your wish list.")
            s.add(CollectWish(title=title, key=key))
            s.commit()

    def add_rule(self, category: str, words: str) -> None:
        words = " ".join(words.split())[:80]
        with self.c.sf() as s:
            same = s.scalars(select(CollectRule.words).where(CollectRule.category == category))
            if words.lower() in [w.lower() for w in same]:
                raise ValueError("You already have this rule.")
            s.add(CollectRule(category=category, words=words))
            s.commit()

    def remove(self, kind: str, row_id: int) -> None:
        """A wish or rule, with what still waits because of it. Games already in the library stay."""
        model, column = (CollectWish, CollectItem.wish_id) if kind == "wish" else (CollectRule, CollectItem.rule_id)
        with self.c.sf() as s:
            row = s.get(model, row_id)
            if row is None:
                raise LookupError
            for i in s.scalars(select(CollectItem).where(column == row_id, CollectItem.state == "waiting")):
                s.delete(i)
            s.delete(row)
            s.commit()

    def choose(self, wish_id: int, key: str | None) -> None:
        """The person's answer to "is it one of these?"; None = none of them."""
        with self.c.sf() as s:
            w = s.get(CollectWish, wish_id)
            if w is None or w.state != "ask":
                raise LookupError
            pick = next((o for o in w.options if o["key"] == key), None) if key else None
            if key and pick is None:
                raise LookupError
            if pick:
                self._queue_catalog(s, w, pick, f"You chose it for your wish “{w.title}”")
            else:
                w.refused = [*w.refused, *(o["key"] for o in w.options)]
                w.state, w.note, w.next_at = "looking", "Not found yet", time.time() + DAY
            w.options = []
            s.commit()

    def retry(self, item_id: int, skip: bool = False) -> None:
        with self.c.sf() as s:
            i = s.get(CollectItem, item_id)
            if i is None or i.state not in (("waiting", "failed") if skip else ("failed",)):
                raise LookupError
            w = s.get(CollectWish, i.wish_id) if i.wish_id else None
            if skip:
                i.state, i.note, i.done_at = "skipped", "You skipped it", time.time()
                if w:
                    w.refused = [*w.refused, i.key]
                    w.state, w.note, w.next_at = "looking", "Not found yet", time.time() + DAY
            else:
                i.state, i.note, i.tries, i.next_at, i.done_at = "waiting", None, 0, 0.0, None
                if w:
                    w.state, w.note = "queued", "Waiting to be fetched"
            s.commit()

    # ------------------------------------------------------------ what it shows
    def usage(self) -> dict[str, int]:
        midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        online = CollectItem.source != "folder"
        with self.c.sf() as s:
            return {
                "today": s.scalar(select(func.count()).where(
                    online, CollectItem.state == "done", CollectItem.done_at >= midnight)),
                "bytesToday": s.scalar(select(func.coalesce(func.sum(CollectItem.size), 0)).where(
                    online, CollectItem.done_at >= midnight)),
                "bytesTotal": s.scalar(select(func.coalesce(func.sum(CollectItem.size), 0)).where(CollectItem.state == "done"))}

    def summary(self) -> dict[str, Any]:
        with self.c.sf() as s:
            states = dict(s.execute(select(CollectItem.state, func.count()).group_by(CollectItem.state)).all())
            wishes = [{"id": w.id, "title": w.title, "state": w.state, "note": w.note, "options": w.options, "gameId": w.game_id}
                      for w in s.scalars(select(CollectWish).order_by(CollectWish.state != "ask", CollectWish.created_at.desc()))]
            rules = [{"id": r.id, "category": r.category, "words": r.words}
                     for r in s.scalars(select(CollectRule).order_by(CollectRule.id))]
        out = {k: v for k, v in self.settings().items() if k != "folderSince"}
        return {**out, "running": self.running, "last": self.last, "usage": self.usage(), "wishes": wishes, "rules": rules,
                "states": states, "c64": self.copy.summary(),
                "timetable": bool(self.c.settings.NEWS_MONITOR), "catalogReady": self.c.catalog.configured}

    def activity(self, offset: int = 0, limit: int = 30) -> dict[str, Any]:
        with self.c.sf() as s:
            total = s.scalar(select(func.count(CollectItem.id)))
            rows = s.scalars(select(CollectItem).order_by(
                CollectItem.state != "waiting", func.coalesce(CollectItem.done_at, CollectItem.created_at).desc(),
                CollectItem.id.desc()).offset(offset).limit(limit))
            return {"total": total, "items": [
                {"id": i.id, "title": i.title, "source": i.source, "why": i.why, "url": i.url, "state": i.state, "note": i.note,
                 "size": i.size, "gameId": i.game_id, "at": i.done_at or i.created_at, "c64": self.copy.shown(i)} for i in rows]}

    # ------------------------------------------------------------ a run
    def start_run(self) -> None:
        if not self.settings()["enabled"]:
            raise ValueError("Automatic downloads are switched off.")
        if self.running:
            raise RuntimeError("It is already checking.")
        self.running = True                       # from this moment, so the page follows along
        self._task = asyncio.create_task(self._run(any_hour=True), name="auto-collect")

    async def stop(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        await self.copy.stop()

    async def run_timed(self) -> str:
        return await self.run() if self.in_hours() else "outside your hours"

    def in_hours(self) -> bool:
        cfg = self.settings()
        hour, a, b = datetime.now().hour, cfg["hourFrom"], cfg["hourTo"]
        return a == b or (a <= hour < b if a < b else hour >= a or hour < b)

    async def run(self) -> str:
        if self.running or not self.settings()["enabled"]:
            return "nothing to do"
        self.running = True
        return await self._run()

    async def _run(self, any_hour: bool = False) -> str:
        errors: list[str] = []
        got: Counter = Counter()
        try:
            for name, find in (("csdb", self._find_releases), ("catalog", self._find_wishes), ("folder", self._find_files)):
                if self.settings()["sources"][name]:
                    try:
                        await find()
                    except Exception as exc:  # noqa: BLE001 - one source must not stop the others
                        log.info("collect: %s: %s", name, exc)
                        errors.append(str(exc) if isinstance(exc, (Assembly64Error, ValueError)) else type(exc).__name__)
            await self._fetch_waiting(got)
        finally:
            self.running = False
            text = ", ".join(t for t in (got["done"] and f"{got['done']} added", got["owned"] and f"{got['owned']} already owned",
                                         got["refused"] and f"{got['refused']} refused",
                                         got["failed"] and f"{got['failed']} could not be fetched") if t) or "nothing new"
            self.last = {"at": time.time(), "text": text, "errors": errors[:3]}
        if self.copy.why_not() is None:           # a problem with the C64 is no problem of the downloads
            try:
                text += f"; {await self.copy.run(any_hour)}"
            except Exception:  # noqa: BLE001
                log.exception("copying downloads to the C64")
        return text + (f"; {errors[0]}" if errors else "")

    # -- finding
    async def _find_releases(self) -> None:
        with self.c.sf() as s:
            rules = list(s.scalars(select(CollectRule)))
            if not rules:
                return
            since = datetime.fromtimestamp(min(r.created_at for r in rules) - 7 * DAY)
            known = set(s.scalars(select(CollectItem.key).where(CollectItem.source == "csdb")))
            for n in s.scalars(select(NewsItem).where(
                    NewsItem.kind == "release", NewsItem.csdb_id.is_not(None), NewsItem.playable.is_(True),
                    NewsItem.game_id.is_(None), NewsItem.published_at >= since).order_by(NewsItem.published_at)):
                key = f"csdb:{n.csdb_id}"
                if key in known or "crack" in (n.release_type or "").lower():     # cracked shop games are never automatic
                    continue
                text = f"{n.title} {n.author or ''}".lower()
                rule = next((r for r in rules if r.category == n.category and n.published_at.timestamp() >= r.created_at - 7 * DAY
                             and all(w in text for w in r.words.lower().split())), None)
                if rule is None:
                    continue
                known.add(key)
                kind = {"game": "games", "demo": "demos", "music": "music"}[rule.category]
                s.add(CollectItem(key=key, source="csdb", title=n.title, url=f"https://csdb.dk/release/?id={n.csdb_id}",
                                  why=f"Your rule: new {kind}" + (f" with “{rule.words}”" if rule.words else ""),
                                  meta={"news": n.id, "by": n.author}, rule_id=rule.id))
            s.commit()

    def _queue_catalog(self, s, wish: CollectWish, r: dict[str, Any], why: str) -> None:  # noqa: ANN001
        item = s.scalar(select(CollectItem).where(CollectItem.key == r["key"]))
        if item is None:
            s.add(item := CollectItem(key=r["key"], source="catalog", title=r["name"], why=why))
        item.meta = {k: r.get(k) for k in ("id", "category", "name", "group", "year", "source")}
        item.why, item.wish_id, item.state, item.note, item.tries, item.next_at = why, wish.id, "waiting", None, 0, 0.0
        item.done_at = None
        wish.state, wish.note = "queued", "Waiting to be fetched"

    async def _find_wishes(self) -> None:
        with self.c.sf() as s:
            todo = [(w.id, w.title, w.key, set(w.refused)) for w in s.scalars(
                select(CollectWish).where(CollectWish.state == "looking", CollectWish.next_at <= time.time())
                .order_by(CollectWish.next_at).limit(SEARCHES_PER_RUN))]
        for n, (wid, title, key, refused) in enumerate(todo):
            owned = await asyncio.to_thread(self._library, key)
            found = []
            if owned is None:
                if n and self.pause:
                    await asyncio.sleep(self.pause)
                hits = await self.c.catalog.find_for_play(title, "game")
                found = [{**r, "key": f"a64:{r['category']}-{r['id']}"} for r in hits]
                found = [r for r in found if r["key"] not in refused]
            with self.c.sf() as s:
                w = s.get(CollectWish, wid)
                if w is None or w.state != "looking":
                    continue
                exact = next((r for r in found if exact_key(r["name"]) == key), None)
                if owned is not None:
                    w.state, w.note, w.game_id = "have", "Already in your library", owned
                elif exact:
                    self._queue_catalog(s, w, exact, f"Your wish “{w.title}”")
                elif found:
                    w.state, w.note = "ask", "Is it one of these?"
                    w.options = [{k: r.get(k) for k in ("key", "id", "category", "name", "group", "year", "source")}
                                 for r in found[:5]]
                else:
                    w.note, w.next_at = "Not found yet", time.time() + DAY
                s.commit()

    async def _find_files(self) -> None:
        cfg = self.settings()
        if not Path(cfg["folder"]).is_dir():
            raise ValueError("Your folder can't be opened right now.")
        with self.c.sf() as s:
            known = set(s.scalars(select(CollectItem.key).where(CollectItem.source == "folder")))
        for key, title, paths, size in (await asyncio.to_thread(self._new_files, cfg, known))[:FOLDER_PER_RUN]:
            with self.c.sf() as s:
                s.add(CollectItem(key=key, source="folder", title=title, why="New in your folder", meta={"paths": paths},
                                  size=size))
                s.commit()

    @staticmethod
    def _new_files(cfg: dict[str, Any], known: set[str]) -> list[tuple[str, str, list[str], int]]:
        """New C64 files; the disks of one game stay together. The folder is only read."""
        now, out, loose, stats = time.time(), [], [], {}
        for p in tidy.list_files([cfg["folder"]], Counter(), lambda: False):
            try:
                st = p.stat()
            except OSError:
                continue
            arrived = max(st.st_mtime, st.st_ctime)
            if arrived < cfg["folderSince"] or now - arrived < SETTLE or getattr(st, "st_file_attributes", 0) & tidy.CLOUD_ONLY:
                continue
            if not 0 < st.st_size <= MAX_TOTAL_BYTES:
                continue
            stats[str(p)] = st
            if p.suffix.lower() != ".zip":
                loose.append(p)
                continue
            try:
                with zipfile.ZipFile(p) as z:
                    ours = any(Path(n).suffix.lower() in EXTENSIONS for n in z.namelist())
            except (OSError, zipfile.BadZipFile, ValueError):
                continue
            if ours:                              # other zips in the folder are none of our business
                out.append((p.stem, [str(p)]))
        files = tidy.read_files(loose, Counter(), lambda: False, lambda n: None)
        for s in tidy.make_sets(files):
            paths = [f.path for f in s.files]
            if s.missing and now - max(max(stats[p].st_mtime, stats[p].st_ctime) for p in paths) < WAIT_FOR_DISKS:
                continue
            out.append((s.title, paths))
        rows = []
        for title, paths in out:
            mark = "|".join(f"{p}:{stats[p].st_size}:{stats[p].st_mtime_ns}" for p in paths)
            key = "folder:" + hashlib.sha256(mark.encode()).hexdigest()[:40]
            if key not in known:
                rows.append((key, title[:300], paths, sum(stats[p].st_size for p in paths)))
        return rows

    # -- fetching
    async def _fetch_waiting(self, got: Counter) -> None:
        with self.c.sf() as s:
            ids = list(s.scalars(select(CollectItem.id).where(CollectItem.state == "waiting", CollectItem.next_at <= time.time())
                                 .order_by(CollectItem.source != "folder", CollectItem.wish_id.is_(None), CollectItem.id)))
        fetched = False
        for iid in ids:
            cfg = self.settings()                 # read each time: switching off stops at once
            if not cfg["enabled"]:
                return
            with self.c.sf() as s:
                item = s.get(CollectItem, iid)
            if item is None or item.state != "waiting" or not cfg["sources"][item.source]:
                continue
            use, online = self.usage(), item.source != "folder"
            space = cfg["mbTotal"] * MB - use["bytesTotal"]
            day = cfg["mbPerDay"] * MB - use["bytesToday"]
            room = min(MAX_TOTAL_BYTES, space, day) if online else min(MAX_TOTAL_BYTES, space)
            if shutil.disk_usage(self.c.settings.data_path).free < KEEP_FREE:
                self._note(iid, "Waiting: this PC's disk is almost full")
                continue
            if space <= 0 or (not online and item.size > space):
                self._note(iid, "Waiting: the space you allowed is used up")
                continue
            if online and (use["today"] >= cfg["perDay"] or day <= 0):
                self._note(iid, "Waiting for tomorrow: today's limit is reached")
                continue
            if item.source == "csdb" and self.c.rest.resting("csdb"):
                self._note(iid, "Waiting: CSDb is limiting requests, so this follows later")
                continue
            if fetched and online and self.pause:
                await asyncio.sleep(self.pause)
            fetched = fetched or online
            got[await self._fetch(item, room, whole_day=not use["bytesToday"] and room < MAX_TOTAL_BYTES)] += 1

    def _note(self, iid: int, note: str) -> None:
        with self.c.sf() as s:
            i = s.get(CollectItem, iid)
            if i:
                i.note = note
                s.commit()

    async def _fetch(self, item: CollectItem, room: int, whole_day: bool) -> str:
        size = [0]

        def check(files: list[tuple[str, bytes]]) -> None:
            size[0] = sum(len(d) for _, d in files)
            if size[0] > room:
                raise TooLarge
            inside = look_inside(files)
            have = [self._have(f) for f in inside]
            if all(h is not None for h in have):
                raise Owned(have[0])

        same = await asyncio.to_thread(self._library, exact_key(item.title))
        before = self.copy.newest_file()
        state, note, game_id = "done", "Another version of a game you have" if same else None, None
        try:
            async with self.c.audit.action("auto-collect", "collect.fetch", item.title, {"key": item.key}) as rec:
                game_id = await self._get(item, room, check)
                rec.set_response({"gameId": game_id})
        except Owned as exc:
            state, note, game_id = "owned", str(exc), exc.game_id
        except Refused as exc:
            state, note = "refused", str(exc)
        except (TooLarge, FileTooLarge):
            if whole_day or room >= MAX_TOTAL_BYTES:
                state, note = "refused", "It is larger than your limits allow"
            else:
                state, note = "waiting", "Waiting for tomorrow: it doesn't fit in today's limit"
        except Exception as exc:  # noqa: BLE001 - recorded and tried again
            known = isinstance(exc, (Assembly64Error, ImportError_, OSError))
            log.info("collect: %s failed: %s", item.key, exc)
            state = "failed" if item.tries + 1 >= MAX_TRIES else "waiting"
            start = "Could not be fetched" if state == "failed" else "Will try again"
            note = f"{start}: {exc if known else type(exc).__name__}"[:300]
        self._finish(item.id, state, note, game_id, size[0], before)
        return "later" if state == "waiting" else state

    async def _get(self, item: CollectItem, room: int, check) -> int:  # noqa: ANN001
        if item.source == "catalog":
            m = item.meta
            return await self.c.catalog.fetch(m["id"], m["category"], m, check=check, max_bytes=room)
        if item.source == "csdb":
            name, data, url = await self.c.imports.download(item.url, room)
            await asyncio.to_thread(check, [(name, data)])
            game_id = await self.c.imports.import_bytes(name, data, title=item.title, source="csdb", url=url)
            self.c.news.link_game(item.meta["news"], game_id)
            return game_id
        files = [(Path(p).name, await asyncio.to_thread(Path(p).read_bytes)) for p in item.meta["paths"]]
        await asyncio.to_thread(check, files)
        name, data = files[0]
        if len(files) > 1:                        # disks of one game: imported together
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for n, d in files:
                    z.writestr(zipfile.ZipInfo(n), d)     # fixed date: the same disks make the same file
            name, data = "game.zip", buf.getvalue()
        return await self.c.imports.import_bytes(name, data, title=item.title, source="folder")

    def _finish(self, iid: int, state: str, note: str | None, game_id: int | None, size: int, before: int = 0) -> None:
        now = time.time()
        with self.c.sf() as s:
            i = s.get(CollectItem, iid)
            if i is None:                         # its wish or rule was removed meanwhile
                return
            i.state, i.note, i.game_id = state, note, game_id
            i.size = size or i.size
            if state == "waiting":
                later = (note or "").startswith("Waiting")
                i.tries += 0 if later else 1
                i.next_at = 0.0 if later else now + HOUR * 4 ** (i.tries - 1)
            else:
                i.done_at = now
                if state == "done":
                    self.copy.mark(s, i, before)
            w = s.get(CollectWish, i.wish_id) if i.wish_id else None
            if w and state in ("done", "owned"):
                w.state, w.note, w.game_id = "have", "In your library", game_id
            elif w and state == "refused":        # look for another copy of it
                w.refused = [*w.refused, i.key]
                w.state, w.note, w.next_at = "looking", f"The copy found was refused: {note}"[:300], 0.0
            elif w and state == "failed":
                w.note = "Could not be fetched"
            s.commit()

    def _have(self, f: tidy.File) -> int | None:
        """The library game that already holds exactly this file."""
        with self.c.sf() as s:
            rows = s.execute(select(Media.path, Media.size, Media.mtime, Media.game_id).where(
                Media.storage == "local", Media.size == f.size, Media.missing.is_(False))).all()
        for path, size, mtime, gid in rows:
            key = (os.path.normcase(path), size, mtime)
            if key not in self._hashes:
                try:
                    self._hashes[key] = hashlib.sha256(Path(path).read_bytes()).hexdigest()
                except OSError:
                    continue
            if self._hashes[key] == f.sha:
                return gid
        return None


def attach(container) -> CollectService:  # noqa: ANN001
    return CollectService(container)
