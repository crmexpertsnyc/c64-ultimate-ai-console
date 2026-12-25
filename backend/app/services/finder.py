"""Games on this PC: look for folders with C64 files and suggest them. Only names, sizes and dates are looked at; no file
is opened, and nothing is added to the library until a person says yes. Network drives are never searched.

    drives → folders with C64 files → the folder that holds them together → a suggestion
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import re
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.library.scanner import EXTENSIONS
from app.models.db import Media

from .tidy import CLOUD_ONLY, Stopped

log = logging.getLogger("c64.finder")

SURE = {".d64", ".d71", ".d81", ".g64", ".g71", ".t64", ".p00"}
SIZES = {".prg": (3, 65_538), ".crt": (4_096 + 0x40, 17 * 1024 * 1024), ".sid": (100, 70_000)}    # .crt: not a certificate
MUSIC = {".sid"}
# next to games in any collection, so they say nothing against a folder
BESIDE = {".zip", ".7z", ".rar", ".gz", ".txt", ".nfo", ".diz", ".md", ".pdf", ".htm", ".html", ".xml", ".json", ".dat", ".jpg",
          ".jpeg", ".png", ".gif", ".bmp", ".webp", ".ico", ".ini", ".db", ".tap", ".nib", ".lnx", ".reu", ".vsf", ".sav", ".m3u",
          ".vfl", ".cfg", ""}
SKIP = {"node_modules", "site-packages", "__pycache__", "appdata", "system volume information", "windows.old"}
SKIP_TOP = {"windows", "program files", "program files (x86)", "programdata", "recovery", "perflogs", "msocache"}
GENERAL = {"downloads", "desktop", "documents", "onedrive", "users", "pictures", "videos", "music", "public"}
C64_NAME = re.compile(r"(?i)(?<![a-z0-9])(?:c[ _-]?64|commodore)(?![0-9])")
AT_LEAST, WEAK_AT_LEAST = 3, 5
JUNCTION = 0xA0000003           # a Windows folder that is really another one
MAX_DEPTH, MAX_FILES, SHOWN = 40, 300_000, 200


@dataclass
class Place:
    path: str
    removable: bool = False


@dataclass
class Node:
    path: str
    own: list[tuple[str, str, int, bool]] = field(default_factory=list)    # path, extension, size, only in the cloud
    other: int = 0                 # files that have nothing to do with a C64, in here and below
    zips: int = 0
    kids: list[Node] = field(default_factory=list)          # only those with C64 files (or zips in a C64 folder) below

    def files(self) -> list[tuple[str, str, int, bool]]:
        return self.own + [f for k in self.kids for f in k.files()]

    def zipped(self) -> int:
        return self.zips + sum(k.zipped() for k in self.kids)


def _key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def places() -> list[Place]:
    """The drives in or plugged into this PC. Mapped network drives, CDs and RAM disks are left out."""
    if os.name != "nt":
        return [Place(str(Path.home()))] + [Place(p, True) for p in ("/media", "/run/media") if Path(p).is_dir()]
    out, mask = [], ctypes.windll.kernel32.GetLogicalDrives()
    for i in range(26):
        if mask >> i & 1:
            root = f"{chr(65 + i)}:\\"
            kind = ctypes.windll.kernel32.GetDriveTypeW(root)           # 2 removable, 3 fixed, 4 network
            if kind in (2, 3) and os.path.isdir(root):
                out.append(Place(root, kind == 2))
    return out


class Walk:
    def __init__(self, leave_out: Iterable[str], stopped: Callable[[], bool], progress: Callable[[int, int], None]):
        self.leave_out = {_key(p) for p in leave_out}
        self.stopped, self.progress = stopped, progress
        self.folders = self.found = self.closed = 0

    def walk(self, path: str, depth: int = 0) -> Node:
        if self.stopped():
            raise Stopped
        self.folders += 1
        if self.folders % 200 == 0:
            self.progress(self.folders, self.found)
            time.sleep(0.002)                                           # leave the disk some room
        node, below = Node(path), []
        named = bool(C64_NAME.search(path))
        try:
            with os.scandir(path) as entries:
                for e in entries:
                    try:
                        if e.is_symlink():                              # leads elsewhere, maybe in a circle
                            continue
                        if e.is_dir(follow_symlinks=False):
                            if getattr(e.stat(follow_symlinks=False), "st_reparse_tag", 0) == JUNCTION:
                                continue
                            low = e.name.lower()
                            if not (low.startswith((".", "$")) or low in SKIP or (depth == 0 and low in SKIP_TOP)
                                    or _key(e.path) in self.leave_out):
                                below.append(e.path)
                            continue
                        ext = os.path.splitext(e.name)[1].lower()
                        if ext in EXTENSIONS and ext != ".mod":
                            st = e.stat(follow_symlinks=False)
                            low_, high = SIZES.get(ext, (1, 17 * 1024 * 1024))
                            if low_ <= st.st_size <= high:
                                cloud = bool(getattr(st, "st_file_attributes", 0) & CLOUD_ONLY)
                                node.own.append((e.path, ext, st.st_size, cloud))
                                continue
                        if ext == ".zip" and named:
                            node.zips += 1
                        if ext not in BESIDE:
                            node.other += 1
                    except OSError:
                        continue
        except OSError:
            self.closed += 1
            return node
        self.found += len(node.own)
        if self.found > MAX_FILES:
            raise ValueError(f"There are more than {MAX_FILES:,} C64 files on this PC. Add the main folder by hand in Settings.")
        if depth < MAX_DEPTH:
            for p in sorted(below, key=str.lower):
                kid = self.walk(p, depth + 1)
                node.other += kid.other
                if kid.own or kid.kids or kid.zips:
                    node.kids.append(kid)
        return node


def _enough(files: list[tuple[str, str, int, bool]]) -> bool:
    """Three files with at least one that only a C64 uses, or five that could be something else too (.prg, .crt, .sid)."""
    return len(files) >= (AT_LEAST if any(f[1] in SURE for f in files) else WEAK_AT_LEAST)


def _one_game(node: Node, files: list[tuple[str, str, int, bool]]) -> bool:
    """A folder for a single game: a disk or two that only a C64 uses, and nothing that belongs to something else."""
    return any(f[1] in SURE for f in files) and not node.other


def _any(nodes: list[Node], test: Callable[[str], bool]) -> bool:
    return any(test(n.path) or _any(n.kids, test) for n in nodes)


def suggest(node: Node, general: Callable[[str], bool]) -> list[Node]:
    """The highest folder that is mostly about the C64, but never "Downloads" just because one folder in it is."""
    files = node.files()
    if not files and not node.zipped():
        return []
    if not node.own and not node.zips and len(node.kids) == 1:
        return suggest(node.kids[0], general)                           # nothing here but the way down
    if not general(node.path) and not _any(node.kids, general):
        # a folder that is called C64 may hold more of other things, such as tools
        if _enough(files) and len(files) >= node.other * (1 if C64_NAME.search(os.path.basename(node.path)) else 10):
            return [node]
        if _one_game(node, files):
            return [node]
        if not files and node.zipped() >= WEAK_AT_LEAST and node.zipped() >= node.other:
            return [node]
    below = [s for k in node.kids for s in suggest(k, general)]
    return ([node] if _enough(node.own) else []) + below


class FinderService:
    """One search at a time, in a thread, when a person asks for it. The last result is kept on this PC."""

    def __init__(self, container):  # noqa: ANN001
        self.c = container
        self.state: dict[str, Any] = {"running": False, "folders": 0, "files": 0, "place": None, "error": None}
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    @property
    def file(self) -> Path:
        return self.c.settings.data_path / "finder" / "found.json"

    def _load(self) -> dict[str, Any]:
        try:
            return json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"at": None, "found": [], "hidden": []}

    def _save(self, data: dict[str, Any]) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        part = self.file.with_suffix(".part")
        part.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        part.replace(self.file)

    def start_search(self) -> None:
        with self._lock:
            if self.state["running"]:
                raise RuntimeError("This PC is being searched already.")
            self._stop.clear()
            self.state = {"running": True, "folders": 0, "files": 0, "place": None, "error": None}
            self._thread = threading.Thread(target=self._run, name="finder", daemon=True)
            self._thread.start()

    def cancel(self) -> None:
        self._stop.set()

    def stop(self) -> None:                       # the console is closing
        self._stop.set()
        if self._thread:
            self._thread.join(5)

    @staticmethod
    def _general(where: list[Place]) -> Callable[[str], bool]:
        home = _key(str(Path.home()))
        tops = {_key(p.path) for p in where if not p.removable}

        def general(path: str) -> bool:
            k = _key(path)
            name = os.path.basename(k).lower()
            return k in tops or k == home or os.path.dirname(k) == os.path.dirname(home) or (
                name in GENERAL or name.startswith("onedrive"))
        return general

    def _run(self) -> None:
        try:
            where = places()
            walk = Walk([str(self.c.settings.data_path), *self.c.settings.library_paths], self._stop.is_set,
                        lambda folders, files: self.state.update(folders=folders, files=files))
            general = self._general(where)
            with self.c.sf() as s:
                have = {(os.path.basename(p.replace("\\", "/")).lower(), size) for p, size in s.execute(
                    select(Media.path, Media.size).where(Media.missing.is_(False)))}
            found, few = [], 0
            for place in where:
                self.state["place"] = place.path
                node = walk.walk(place.path)
                picked = suggest(node, general)
                found += [self._describe(n, place, have) for n in picked]
                covered = {f[0] for n in picked for f in n.files()}
                few += sum(1 for f in node.files() if f[0] not in covered)
            found.sort(key=lambda f: (-f["new"], -f["files"], f["path"].lower()))
            data = {"at": datetime.now(UTC).isoformat(), "found": found[:SHOWN], "hidden": self._load()["hidden"], "few": few,
                    "folders": walk.folders, "closed": walk.closed, "places": [p.path for p in where]}
            self._save(data)
        except Stopped:
            pass
        except ValueError as exc:
            self.state["error"] = str(exc)
        except Exception as exc:  # noqa: BLE001 - shown to the person, details in the log
            log.exception("search failed")
            self.state["error"] = f"The search stopped because of a problem ({type(exc).__name__}). Nothing was changed."
        finally:
            self.state.update(running=False, place=None)

    @staticmethod
    def _describe(node: Node, place: Place, have: set[tuple[str, int]]) -> dict[str, Any]:
        files = node.files()
        return {"path": node.path, "files": len(files), "bytes": sum(f[2] for f in files),
                "kinds": dict(Counter(EXTENSIONS[f[1]] for f in files).most_common()),
                "music": sum(f[1] in MUSIC for f in files), "cloud": sum(f[3] for f in files), "zips": node.zipped(),
                "new": sum((os.path.basename(f[0]).lower(), f[2]) not in have for f in files),
                "removable": place.removable,
                "examples": [os.path.basename(f[0]) for f in files[:4]]}

    def summary(self) -> dict[str, Any]:
        data = self._load()
        hidden = {_key(p) for p in data["hidden"]}
        inside = [_key(p) for p in self.c.settings.library_paths]

        def added(path: str) -> bool:
            k = _key(path)
            return any(k == r or k.startswith(r.rstrip(os.sep) + os.sep) for r in inside)
        rows = [f | {"added": added(f["path"]), "hidden": _key(f["path"]) in hidden, "there": os.path.isdir(f["path"])}
                for f in data["found"]]
        return {"search": dict(self.state), "at": data["at"], "found": rows, "few": data.get("few", 0),
                "closed": data.get("closed", 0), "places": data.get("places", []),
                "library": self.c.settings.library_paths}

    def hide(self, path: str, hidden: bool) -> None:
        data = self._load()
        rest = [p for p in data["hidden"] if _key(p) != _key(path)]
        self._save(data | {"hidden": rest + [path] if hidden else rest})

    def add(self, path: str, cloud_too: bool = False) -> None:
        """Yes to one suggestion: the library reads the folder where it is. No file is copied, moved or changed."""
        row = next((f for f in self._load()["found"] if _key(f["path"]) == _key(path)), None)
        if row is None:
            raise ValueError("That folder is not in the list any more. Search again.")
        if not os.path.isdir(path):
            raise ValueError("That folder is not there right now. Is the drive plugged in?")
        if not row["files"]:
            raise ValueError("There are only zip files in this folder, and the library does not read those.")
        if row["cloud"] and not cloud_too:
            raise ValueError(f"{row['cloud']} files are only in the cloud. Adding the folder would download them.")
        self.c.start_scan([row["path"]])                                # says no while another scan is running
        paths = list(dict.fromkeys([*self.c.settings.library_paths, row["path"]]))
        self.c.config.update({"LIBRARY_PATHS": ";".join(paths)})


def attach(container) -> FinderService:  # noqa: ANN001
    return FinderService(container)
