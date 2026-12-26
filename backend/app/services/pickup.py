"""Get it on itch.io: the person downloads the game there in their own browser, and this picks up the finished file.

Nothing is fetched from itch.io by the app. For half an hour after the button was pressed it looks at which new files
appear in this PC's Downloads folder, on this computer only. A new C64 file goes through the same checks as an automatic
download, a zip is unpacked into a folder of its own next to it, and the game goes to the library (and to the C64's stick,
if copying there is on). No file in Downloads is changed, moved or deleted."""

from __future__ import annotations

import asyncio
import hashlib
import io
import itertools
import logging
import os
import re
import time
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import select

from app.library.scanner import EXTENSIONS
from app.library.titles import loose_key
from app.models.collect import CollectItem

from .assembly64 import safe_cache_path
from .catalog import MAX_TOTAL_BYTES
from .collect import Refused, look_inside
from .imports import ImportError_

log = logging.getLogger("c64.pickup")
WAIT = 30 * 60                      # seconds after the button was pressed
MORE = 2 * 60                       # after the first file: the same page often has a PAL and an NTSC version
MAX_WAITING = 20
MAX_UNPACK, MAX_UNPACK_FILES = 100 * 1024 * 1024, 200
PACKED = {".7z", ".rar", ".gz", ".tar", ".lha", ".lzh"}
PAPERS = {".txt", ".md", ".nfo", ".pdf", ".png", ".jpg", ".jpeg", ".gif"}       # manuals and pictures, next to the game
ITCH_PAGE = re.compile(r"^https://[a-z0-9-]+\.itch\.io/[a-z0-9_-]+/?(\?[^#]*)?$", re.I)
Seen = dict[str, tuple[int, int]]


def downloads_folder() -> Path | None:
    """Where this person's browser saves files; Windows lets them move it."""
    p = Path.home() / "Downloads"
    if os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
                p = Path(os.path.expandvars(winreg.QueryValueEx(k, "{374DE290-123F-4565-9164-39C4925E467B}")[0]))
        except OSError:
            pass
    return p if p.is_dir() else None


def came_from(path: Path) -> str | None:
    """The site a browser says a file came from (Windows keeps that with the file)."""
    try:
        with open(f"{path}:Zone.Identifier", encoding="utf-8", errors="replace") as fh:
            m = re.search(r"^ReferrerUrl=(\S+)", fh.read(4000), re.M)
    except OSError:
        return None
    return (urlparse(m[1]).hostname or "").lower() or None if m else None


def look(folder: Path) -> Seen:
    out: Seen = {}
    with os.scandir(folder) as entries:
        for e in entries:
            if Path(e.name).suffix.lower() in EXTENSIONS.keys() | PACKED | {".zip"}:
                try:
                    st = e.stat()
                except OSError:
                    continue
                if st.st_size and not os.path.exists(e.path + ".part"):     # Firefox: still arriving
                    out[e.path] = (st.st_size, st.st_mtime_ns)
    return out


def unpack(path: Path, data: bytes) -> Path | None:
    """The C64 files, manuals and pictures of a zip, in a new folder beside it. Never writes into a folder that exists."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        want = [i for i in z.infolist() if not i.is_dir() and Path(i.filename).suffix.lower() in EXTENSIONS.keys() | PAPERS
                and not i.filename.startswith("__MACOSX")]
        if not want or len(want) > MAX_UNPACK_FILES or sum(i.file_size for i in want) > MAX_UNPACK:
            return None
        for n in itertools.count(1):
            folder = path.with_name(path.stem.rstrip(" .") + (f" ({n})" if n > 1 else ""))
            try:
                folder.mkdir()
                break
            except FileExistsError:
                continue
        left = MAX_UNPACK
        for i in want:
            target = safe_cache_path(folder, i.filename.replace("\\", "/").rsplit("/", 1)[-1])
            stem = target.stem
            for n in itertools.count(2):
                if not target.exists():
                    break
                target = target.with_name(f"{stem} ({n}){target.suffix}")
            with z.open(i) as fh:                   # the size in a zip's list can lie
                part = fh.read(left + 1)
            left -= len(part)
            if left < 0:
                break
            target.write_bytes(part)
    return folder


class PickupService:
    POLL = 1.0

    def __init__(self, container):  # noqa: ANN001
        self.c = container
        self.waits: list[dict[str, Any]] = []
        self._ids = itertools.count(1)
        self._task: asyncio.Task | None = None
        self._before: Seen = {}             # what was there already, or is dealt with
        self._last: Seen = {}
        self._pages: set[asyncio.Task] = set()

    # ------------------------------------------------------------ what the page shows
    def summary(self) -> dict[str, Any]:
        folder = downloads_folder()
        copying = self.c.collect.copy.config()["enabled"]
        with self.c.sf() as s:
            items = {i.id: i for i in s.scalars(select(CollectItem).where(
                CollectItem.id.in_([w["item"] for w in self.waits if w["item"]])))}
            waits = [{**{k: w[k] for k in ("id", "title", "url", "state", "note", "gameId", "folder")},
                      "c64": self.c.collect.copy.shown(items[w["item"]]) if w["item"] in items else None} for w in self.waits]
        return {"available": folder is not None, "folder": str(folder) if folder else None, "waits": waits,
                "c64Why": self.c.collect.copy.summary()["why"] if copying and waits else None}

    # ------------------------------------------------------------ what the person does
    def start(self, title: str, url: str, news_id: int | None = None) -> None:
        if not ITCH_PAGE.match(url):
            raise ValueError("That is not a game page on itch.io.")
        folder = downloads_folder()
        if folder is None:
            raise ValueError("This PC's Downloads folder can't be found.")
        if not self._active():
            self._before = look(folder)
            self._last = {}
        self.waits = [w for w in self.waits if w["url"] != url][-(MAX_WAITING - 1):]
        self.waits.append({"id": next(self._ids), "title": title.strip(), "url": url, "news": news_id, "state": "waiting",
                           "note": None, "gameId": None, "item": None, "folder": None, "until": time.monotonic() + WAIT})
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._watch(), name="pickup")
        look_up = asyncio.create_task(self._is_there_a_file(self.waits[-1]), name="pickup-page")
        self._pages.add(look_up)
        look_up.add_done_callback(self._pages.discard)

    def forget(self, wait_id: int) -> None:
        self.waits = [w for w in self.waits if w["id"] != wait_id]

    async def stop(self) -> None:
        tasks = [t for t in (self._task, *self._pages) if t and not t.done()]
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _is_there_a_file(self, w: dict[str, Any]) -> None:
        """Some games are only played on their page: say so instead of waiting for nothing."""
        try:
            nothing = await self.c.news.web_only(w["url"])
        except Exception as exc:  # noqa: BLE001 - then it just waits
            log.info("reading %s failed: %s", w["url"], exc)
            return
        if nothing and w["state"] == "waiting":
            w.update(state="stopped", note="This game is played on its itch.io page. It has no download for your library or C64.")

    # ------------------------------------------------------------ looking
    def _active(self) -> list[dict[str, Any]]:
        now = time.monotonic()
        for w in self.waits:
            if w["state"] == "waiting" and now > w["until"]:
                w.update(state="stopped", note="No download was seen for half an hour, so the app stopped looking.")
        return [w for w in self.waits if w["state"] in ("waiting", "added") and now <= w["until"]]

    async def _watch(self) -> None:
        while self._active():
            try:
                folder = downloads_folder()
                now = await asyncio.to_thread(look, folder) if folder else {}
                for path, mark in now.items():
                    if self._before.get(path) != mark and self._last.get(path) == mark:       # new, and no longer growing
                        self._before[path] = mark
                        await self._found(Path(path), mark)
                self._last = now
            except Exception:  # noqa: BLE001 - one odd file must not end the watch
                log.exception("looking at the Downloads folder failed")
            await asyncio.sleep(self.POLL)

    def _whose(self, path: Path) -> dict[str, Any] | None:
        active, site = self._active(), came_from(path)
        if site and site != "itch.io" and not site.endswith((".itch.io", ".itch.zone")):
            return None                                     # the browser says it is from somewhere else
        same = [w for w in active if site and urlparse(w["url"]).hostname.lower() == site]
        if len(same) == 1:
            return same[0]
        name = loose_key(path.stem)
        named = [w for w in same or active if name and (loose_key(w["title"]) in name or name in loose_key(w["title"])
                                                        or loose_key(urlparse(w["url"]).path) in name)]
        if named:
            return named[-1]
        waiting = [w for w in same or active if w["state"] == "waiting"]
        return waiting[0] if len(waiting) == 1 else None    # several games and no telling: better not a wrong title

    async def _found(self, path: Path, mark: tuple[int, int]) -> None:
        w = self._whose(path)
        if w is None:
            if sum(x["state"] == "waiting" for x in self.waits) > 1 and not came_from(path):
                for x in self.waits:
                    if x["state"] == "waiting":
                        x["note"] = (f"“{path.name}” arrived, but it doesn't say which game it is. "
                                     "Add it in the Library with ⬆ Add game file.")
            return
        first = w["state"] == "waiting"
        try:
            if path.suffix.lower() in PACKED:
                raise Refused(f"The app can't open {path.suffix} files. Unpack it, then add the game in the Library")
            if mark[0] > MAX_TOTAL_BYTES:
                raise Refused("It is too large to be a C64 game")
            data = await asyncio.to_thread(path.read_bytes)
            inside = await asyncio.to_thread(look_inside, [(path.name, data)])
            have = [await asyncio.to_thread(self.c.collect._have, f) for f in inside]
            owned = all(h is not None for h in have)
            before = self.c.collect.copy.newest_file()
            async with self.c.audit.action("pickup", "pickup.add", w["title"], {"file": path.name}) as rec:
                game_id = have[0] if owned else await self.c.imports.import_bytes(
                    path.name, data, title=w["title"], source="itch", url=w["url"])
                rec.set_response({"gameId": game_id})
        except (Refused, ImportError_, OSError) as exc:
            if first:
                w["note"] = f"“{path.name}”: {exc}. Still waiting for another file." if not isinstance(exc, OSError) else \
                    f"“{path.name}” could not be read."
            return
        w.update(state="added", gameId=game_id, note="You already had exactly this game." if owned else None,
                 until=time.monotonic() + MORE)
        if path.suffix.lower() == ".zip" and not owned:
            try:
                made = await asyncio.to_thread(unpack, path, data)
                w["folder"] = str(made) if made else None
            except (OSError, zipfile.BadZipFile, ValueError, RuntimeError) as exc:
                log.info("unpacking %s failed: %s", path.name, exc)
        if w["news"]:
            self.c.news.link_game(w["news"], game_id)
        w["item"] = self._record(w, path, mark, game_id, before, owned)
        if self.c.collect.copy.config()["enabled"]:
            self.c.collect.copy.start()

    def _record(self, w: dict[str, Any], path: Path, mark: tuple[int, int], game_id: int, before: int, owned: bool) -> int:
        """In the list of automatic downloads, under the key that its folder watch uses: it won't be added twice."""
        key = "folder:" + hashlib.sha256(f"{path}:{mark[0]}:{mark[1]}".encode()).hexdigest()[:40]
        with self.c.sf() as s:
            i = s.scalar(select(CollectItem).where(CollectItem.key == key))
            i = i or CollectItem(key=key, meta={"paths": [str(path)]})
            i.source, i.title, i.why, i.url = "folder", w["title"][:300], "You got it on itch.io", w["url"]
            i.state, i.note, i.game_id = "owned" if owned else "done", w["note"], game_id
            i.size, i.done_at = mark[0], time.time()
            s.add(i)
            if not owned:
                self.c.collect.copy.mark(s, i, before)
            s.commit()
            return i.id


def attach(container) -> PickupService:  # noqa: ANN001
    return PickupService(container)
