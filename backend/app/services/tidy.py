"""Tidy my games: read folders full of C64 files and say what is in them. Reads only; nothing is moved, renamed, deleted,
added to the library or sent anywhere.

    folders → files (also inside .zip) → sets (the disks of one release) → games (every version of a title) → a pick

Merging two different games is worse than leaving two versions apart, so only equal titles are joined. Titles that are
merely alike become questions for the person.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import os
import re
import stat
import threading
import zipfile
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import or_, select

from app.library.media import DiskImage, p00_extract_prg, t64_entries, t64_extract_prg
from app.library.scanner import DISK_FORMATS, EXTENSIONS, ParsedName, parse_filename
from app.library.titles import loose_key, tidy_title
from app.models.db import Game, Media

log = logging.getLogger("c64.tidy")

MAX_FILE = 17 * 1024 * 1024
MAX_ZIP_ENTRIES = 5000
MAX_FILES = 200_000
MUSIC = {"sid", "mod"}
NOT_OPENED = {".7z", ".rar", ".gz", ".lha", ".lzh", ".arc", ".tap", ".nib", ".lnx", ".dnp", ".d80", ".d82", ".ef", ".reu"}
SMALLEST = {"d64": 174848, "d71": 349696, "d81": 819200}
# "only in the cloud": reading one would make OneDrive & co. download it
CLOUD_ONLY = getattr(stat, "FILE_ATTRIBUTE_OFFLINE", 0x1000) | 0x400000
ZIP_SEP = " » "

_NUM = r"(?P<n>\d{1,2}|[a-h])(?![a-z0-9])(?:\s*(?:of|/)\s*(?P<total>\d{1,2}))?"
_DISK = re.compile(rf"[\s_\-.,(\[]*(?<![a-z])(?:disk|disc|dsk|d)[\s_\-]*{_NUM}\s*[)\]]?", re.I)
_SIDE = re.compile(r"[\s_\-.,(\[]*(?<![a-z])side[\s_\-]*(?P<n>[a-h1-8])(?![a-z0-9])\s*[)\]]?", re.I)
_GENERIC = re.compile(r"(?i)^(?:disk|disc|dsk|side|game|program|prg|boot|main|start|image|new|untitled|copy|d)?"
                      r"[\s_\-]*(?:\d{0,2}|[a-h])$")
_MARKS = re.compile(r"[(\[]([^)\]]*)[)\]]")
_BAD = re.compile(r"(?i)\[(?:b\d*|o\d*)\]|\bbad[ _]?dump\b")
_EARLY = re.compile(r"(?i)[(\[](?:[^)\]]*\b)?(?:preview|demo|beta|alpha|prototype)\b[^)\]]*[)\]]|\bpreview\b")
_PAL, _NTSC = re.compile(r"(?i)(?<![a-z])pal(?![a-z])"), re.compile(r"(?i)(?<![a-z])ntsc(?![a-z])")
_ROMAN = {"ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9"}


class Stopped(Exception):
    pass


@dataclass
class File:
    path: str                      # as shown; a zip member is "archive.zip » name"
    parent: str
    name: str
    fmt: str
    size: int = 0
    sha: str = ""
    program: str = ""              # fingerprint of the program itself, without its .p00 / .t64 wrapper
    title: str = ""
    named: bool = True             # the title came from a readable name, not from an 8-letter or generic one
    number: int = 1
    total: int | None = None
    marked: bool = False           # the name says which disk or side this is
    year: int | None = None
    publisher: str | None = None
    variant: str = ""
    region: str | None = None
    problem: str | None = None     # may not work
    unreadable: str | None = None
    unchecked: bool = False        # a format whose contents are not looked at
    blank: bool = False


@dataclass
class Set:
    files: list[File]
    title: str
    key: str
    named: bool
    missing: str | None = None
    problem: str | None = None
    played: bool = False
    copies: int = 1
    content: tuple = field(default_factory=tuple)

    @property
    def first(self) -> File:
        return self.files[0]

    def any(self, name: str) -> Any:
        return next((v for f in self.files if (v := getattr(f, name))), None)


# ---------------------------------------------------------------- names
def exact_key(title: str) -> str:
    """Equal only for the same title written differently: The / case / punctuation, "II" = "2", "& / 'n" = and."""
    t = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", tidy_title(title or "")).lower()
    t = re.sub(r"\s*\+\s*\d*[a-z]?\s*$", "", t)                         # trainer suffix "+4"
    t = re.sub(r"['’‘´`]\s*n\b", " and ", t).replace("&", " and ")
    t = re.sub(r"['’‘´`]", "", t)
    words = re.findall(r"[^\W_]+", t)
    if len(words) > 1 and words[0] in ("the", "a", "an"):
        words = words[1:]
    return "".join("and" if w == "n" else _ROMAN.get(w, w) if i else w for i, w in enumerate(words))


def _place(stem: str) -> tuple[str, int, int | None, bool]:
    """("Game (Disk 2)(Side B)") → the stem without the markers, 4, None, True."""
    def num(v: str) -> int:
        return int(v) if v.isdigit() else ord(v.lower()) - 96
    disk = side = None
    for m in _DISK.finditer(stem):
        rest = stem[m.end():]
        inside = m.group(0).strip()[:1] in "([" if m.group(0).strip() else False
        if inside or not re.sub(r"[(\[][^)\]]*[)\]]", "", _SIDE.sub("", rest)).strip(" _-."):
            disk = m
            break
    if disk:
        stem = stem[:disk.start()] + " " + stem[disk.end():]
    for m in _SIDE.finditer(stem):
        if m.group(0).strip()[:1] in "([" or not re.sub(r"[(\[][^)\]]*[)\]]", "", stem[m.end():]).strip(" _-."):
            side = m
            break
    if side:
        stem = stem[:side.start()] + " " + stem[side.end():]
    d, s = num(disk.group("n")) if disk else 1, num(side.group("n")) if side else 1
    total = int(disk.group("total")) if disk and disk.group("total") else None
    if disk and side:
        return stem, (d - 1) * 2 + s, total * 2 if total else None, True
    return stem, d if disk else s, total, bool(disk or side)


def read_name(name: str, folder: str, c64_name: str = "") -> dict[str, Any]:
    raw = Path(name).stem
    stem, number, total, marked = _place(raw)
    named = True
    if _GENERIC.match(stem.strip(" _-.()[]")):
        up = re.split(r"[\\/]|" + ZIP_SEP, folder.rstrip("\\/"))[-1]
        up = re.sub(r"(?i)\.zip$", "", up)
        if up and not _GENERIC.match(up) and not up.endswith(":"):
            stem = _place(up)[0]
        named = False
    elif c64_name and len(raw) <= 8:                                     # BOULDERD.P00 → BOULDER DASH II
        stem = re.sub(r'[/\\?*:"<>|]+', " ", c64_name)
    elif len(raw) <= 8 and (raw.isupper() or raw.islower()) and len(raw) >= 6:
        named = False                                                    # squeezed by an old PC: SUMMERGA
    p: ParsedName = parse_filename(stem.strip() + ".prg")
    marks = [m.strip().lower() for m in _MARKS.findall(stem)]
    skip = {str(p.year), (p.publisher or "").lower()}
    region = "PAL" if _PAL.search(stem) else None
    if _NTSC.search(stem):
        region = "both" if region else "NTSC"
    return {"title": tidy_title(p.title), "number": number, "total": total, "marked": marked, "year": p.year,
            "publisher": p.publisher, "variant": " ".join(sorted(m for m in marks if m and m not in skip)),
            "region": region, "named": named}


# ---------------------------------------------------------------- one file
def inspect(path: str, parent: str, name: str, fmt: str, data: bytes) -> File | None:
    """None = not a C64 file after all (for example part of a split archive called .p01)."""
    f = File(path=path, parent=parent, name=name, fmt=fmt, size=len(data), sha=hashlib.sha256(data).hexdigest())
    c64_name = ""
    program = b""
    try:
        if not data:
            f.unreadable = "The file is empty"
        elif fmt in SMALLEST:
            if len(data) < SMALLEST[fmt]:
                f.problem = "The disk image is cut short"
            else:
                disk = DiskImage(data, fmt)
                entries = disk.directory()
                if not entries:
                    f.problem, f.blank = "The disk is empty, or uses a format this scan can't read", True
                elif not disk.boot_entry():
                    f.problem = "No program that can start was found on it"
        elif fmt in ("g64", "g71"):
            f.unchecked = True
            if not data.startswith(b"GCR-15"):
                f.unreadable = "This is not a readable G64 disk image"
        elif fmt == "crt":
            if not data.startswith(b"C64 CARTRIDGE"):
                f.unreadable = "This is not a readable cartridge file"
        elif fmt == "t64":
            entries = t64_entries(data)
            if not entries:
                f.problem = "The tape file is empty"
            elif len(entries) == 1:
                program = t64_extract_prg(data)[1]
        elif fmt == "p00":
            c64_name, program = p00_extract_prg(data)
        elif fmt == "prg":
            if len(data) < 3:
                f.unreadable = "The file is too short to be a program"
            program = data
    except (ValueError, IndexError) as exc:
        if fmt == "p00" and not name.lower().endswith(".p00"):
            return None
        f.unreadable = f"Damaged: {exc}"
    if len(program) > 2:
        f.program = hashlib.sha256(program).hexdigest()
    for k, v in read_name(name, parent, c64_name).items():
        setattr(f, k, v)
    return f


def _unreadable(path: str, parent: str, name: str, fmt: str, why: str, size: int = 0) -> File:
    f = File(path=path, parent=parent, name=name, fmt=fmt, size=size, unreadable=why)
    for k, v in read_name(name, parent).items():
        setattr(f, k, v)
    return f


def _zip_files(path: Path, note: Counter) -> Iterator[File]:
    try:
        with zipfile.ZipFile(path) as z:
            infos = [i for i in z.infolist() if not i.is_dir()]
            for i in infos[:MAX_ZIP_ENTRIES]:
                name = i.filename.replace("\\", "/").rsplit("/", 1)[-1]
                fmt = EXTENSIONS.get(Path(name).suffix.lower())
                if fmt is None or fmt in MUSIC:
                    if fmt:
                        note["music"] += 1
                    continue
                shown, parent = f"{path}{ZIP_SEP}{i.filename}", str(path)
                if "/" in i.filename.strip("/"):
                    parent += ZIP_SEP + i.filename.rsplit("/", 1)[0]
                if i.flag_bits & 1:
                    yield _unreadable(shown, parent, name, fmt, "Locked with a password", i.file_size)
                    continue
                if i.file_size > MAX_FILE:
                    yield _unreadable(shown, parent, name, fmt, "Too large to be a C64 file", i.file_size)
                    continue
                try:
                    with z.open(i) as fh:
                        data = fh.read(MAX_FILE + 1)
                except Exception as exc:  # noqa: BLE001 - zip members fail in many ways (zlib, CRC, method)
                    yield _unreadable(shown, parent, name, fmt, f"Damaged inside the zip ({type(exc).__name__})", i.file_size)
                    continue
                if len(data) > MAX_FILE:
                    yield _unreadable(shown, parent, name, fmt, "Too large to be a C64 file")
                    continue
                f = inspect(shown, parent, name, fmt, data)
                if f:
                    yield f
            if len(infos) > MAX_ZIP_ENTRIES:
                note["zipLimit"] += 1
    except (OSError, zipfile.BadZipFile, NotImplementedError, ValueError) as exc:
        log.info("tidy: zip not readable: %s", type(exc).__name__)
        note["badZip"] += 1


def list_files(folders: Iterable[str], note: Counter, stopped: Callable[[], bool]) -> list[Path]:
    out: dict[str, Path] = {}

    def failed(exc: OSError) -> None:
        note["closedFolders"] += 1

    for folder in folders:
        for base, dirs, names in os.walk(folder, onerror=failed, followlinks=False):
            if stopped():
                raise Stopped
            dirs[:] = sorted(d for d in dirs if not d.startswith((".", "$RECYCLE")) and d != "System Volume Information")
            for n in sorted(names):
                ext = Path(n).suffix.lower()
                if ext in EXTENSIONS or ext == ".zip":
                    p = Path(base) / n
                    out.setdefault(os.path.normcase(os.path.abspath(p)), p)     # folders may overlap
                elif ext in NOT_OPENED:
                    note["notOpened"] += 1
            if len(out) > MAX_FILES:
                raise ValueError(f"There are more than {MAX_FILES:,} files here. Choose smaller folders.")
    return list(out.values())


def read_files(paths: list[Path], note: Counter, stopped: Callable[[], bool], progress: Callable[[int], None]) -> list[File]:
    out: list[File] = []
    for n, p in enumerate(paths):
        if stopped():
            raise Stopped
        progress(n)
        ext, shown, parent = p.suffix.lower(), str(p), str(p.parent)
        fmt = EXTENSIONS.get(ext, "zip")
        if fmt in MUSIC:
            note["music"] += 1
            continue
        try:
            st = p.stat()
            if getattr(st, "st_file_attributes", 0) & CLOUD_ONLY:
                if fmt == "zip":
                    note["cloudZip"] += 1
                else:
                    out.append(_unreadable(shown, parent, p.name, fmt, "Only in the cloud, not on this PC", st.st_size))
                continue
            if fmt == "zip":
                out.extend(_zip_files(p, note))
                continue
            if st.st_size > MAX_FILE:
                out.append(_unreadable(shown, parent, p.name, fmt, "Too large to be a C64 file", st.st_size))
                continue
            f = inspect(shown, parent, p.name, fmt, p.read_bytes())
            if f:
                out.append(f)
        except OSError as exc:
            out.append(_unreadable(shown, parent, p.name, fmt, f"Windows could not read it ({exc.strerror or 'error'})"
                                   if os.name == "nt" else "It could not be read"))
    progress(len(paths))
    return out


# ---------------------------------------------------------------- sets
def make_sets(files: list[File]) -> list[Set]:
    groups: dict[tuple, list[File]] = defaultdict(list)
    sets: list[Set] = []
    for f in files:
        if f.unreadable:
            continue
        key = exact_key(f.title) or f.name.lower()
        if f.fmt in DISK_FORMATS and f.marked:
            groups[(f.parent.lower(), key, f.fmt, f.variant)].append(f)
        else:
            sets.append(Set([f], f.title or f.name, key, f.named))
    for (_, key, _, _), members in groups.items():
        rows: list[dict[int, File]] = []
        for f in sorted(members, key=lambda f: f.path.lower()):
            row = next((r for r in rows if f.number not in r), None)
            if row is None:
                rows.append(row := {})
            row[f.number] = f
        for row in rows:
            fs = [row[n] for n in sorted(row)]
            sets.append(Set(fs, fs[0].title or fs[0].name, key, any(f.named for f in fs)))
    for s in sets:
        s.content = tuple(f.program or f.sha for f in s.files)
        nums = [f.number for f in s.files]
        total = max([max(nums), *(f.total or 0 for f in s.files)])
        gaps = [n for n in range(1, total + 1) if n not in nums]
        if s.first.marked and gaps:
            s.missing = f"Disk or side {', '.join(map(str, gaps))} is missing"
        elif s.first.marked and len(nums) == 1:
            s.missing = "Only one disk or side was found; there may be more"
        s.problem = s.first.problem or next((f.problem for f in s.files[1:] if f.problem and not f.blank), None)
    return sets


# ---------------------------------------------------------------- games
def _conflict(a: Set, b: Set) -> bool:
    """Same title, but made by others in another year: probably two games."""
    ya, yb, pa, pb = a.any("year"), b.any("year"), a.any("publisher"), b.any("publisher")
    return bool(ya and yb and abs(ya - yb) > 1 and pa and pb and loose_key(pa) != loose_key(pb))


def _near(a: str, b: str) -> bool:
    """One letter different, missing or swapped with its neighbour."""
    if min(len(a), len(b)) < 7 or abs(len(a) - len(b)) > 1:
        return False
    if re.findall(r"\d+", a) != re.findall(r"\d+", b):
        return False                                                    # a sequel, not a spelling
    a, b = sorted((a, b), key=len)
    i = next((n for n, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), len(a))
    if len(a) != len(b):
        return a[i:] == b[i + 1:]
    return a[i + 1:] == b[i + 1:] or (a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:])


def _other_word(a: str, b: str) -> bool:
    """"Dusty Anchor" / "Rusty Anchor", "Hall" / "Hill": other words. "Falcon" / "Falcom": probably a slip."""
    wa, wb = re.findall(r"\w+", a.lower()), re.findall(r"\w+", b.lower())
    return len(wa) == len(wb) and any(x != y and (x[0] != y[0] or min(len(x), len(y)) < 5) for x, y in zip(wa, wb, strict=True))


def make_games(sets: list[Set], region: str | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    questions: list[dict[str, Any]] = []

    # the same content under a poor name takes the good name ("SUMMERGA.D64" = "Summer Games.d64")
    by_content: dict[tuple, list[Set]] = defaultdict(list)
    for s in sets:
        by_content[s.content].append(s)
    for same in by_content.values():
        if same[0].first.blank:
            continue
        good = {s.key: s for s in same if s.named}
        if len(good) == 1:
            title = next(iter(good.values()))
            for s in same:
                s.key, s.title = title.key, title.title
        elif len(good) > 1:
            questions.append({"kind": "names", "text": "The same file has different names. Which game is it?",
                              "titles": sorted({s.title for s in good.values()}),
                              "files": sorted(f.path for s in same for f in s.files)})
    for same in by_content.values():
        for s in same:
            s.copies = len(same)

    by_key: dict[str, list[Set]] = defaultdict(list)
    for s in sets:
        by_key[s.key].append(s)

    games: list[list[Set]] = []
    for members in by_key.values():
        members.sort(key=lambda s: s.first.path.lower())
        split: list[list[Set]] = []
        for s in sorted(members, key=lambda s: not s.any("publisher")):
            home = next((g for g in split if not any(_conflict(s, o) for o in g)), None)
            if home is None:
                split.append([s])
            else:
                home.append(s)
        if len(split) > 1:
            questions.append({"kind": "same-title", "text": "Same title, but different makers and years. Kept as separate games.",
                              "titles": [_label(g) for g in split], "files": sorted(g[0].first.path for g in split)})
        games.extend(split)

    # alike but not equal: ask
    keys = sorted(k for k in by_key if len(k) >= 7)
    buckets: dict[str, list[str]] = defaultdict(list)
    for k in keys:
        buckets[k[:3]].append(k)
        buckets["-" + k[-4:]].append(k)
    asked = set()
    for ks in buckets.values():
        for i, a in enumerate(ks[:400]):
            for b in ks[i + 1:400]:
                if (a, b) in asked or not _near(a, b) or _other_word(by_key[a][0].title, by_key[b][0].title):
                    continue
                asked.add((a, b))
                questions.append({"kind": "alike", "text": "These titles are nearly the same. Are they one game?",
                                  "titles": [by_key[a][0].title, by_key[b][0].title],
                                  "files": [by_key[a][0].first.path, by_key[b][0].first.path]})
    # "Game A.d64" + "Game B.d64" / "Game1" + "Game2" where the second can't start: two disks of one game?
    singles = {(s.first.parent.lower(), s.key): s for s in sets if s.first.fmt in DISK_FORMATS and not s.first.marked}
    for (parent, key), s in singles.items():
        if s.problem or key[-1:] not in ("1", "a"):
            continue
        other = singles.get((parent, key[:-1] + ("2" if key[-1] == "1" else "b")))
        if other and other.problem:
            questions.append({"kind": "disks", "text": "Are these two disks of one game?", "titles": [s.title, other.title],
                              "files": [s.first.path, other.first.path]})

    out = [_game(i, g, region) for i, g in enumerate(sorted(games, key=lambda g: (_title(g).lower(), g[0].first.path)))]
    return out, questions


def _title(g: list[Set]) -> str:
    named = [s.title for s in g if s.named] or [s.title for s in g]
    return min(Counter(named).items(), key=lambda kv: (-kv[1], kv[0].isupper(), kv[0]))[0]


def _label(g: list[Set]) -> str:
    extra = ", ".join(str(v) for v in (next((s.any("publisher") for s in g if s.any("publisher")), None),
                                      next((s.any("year") for s in g if s.any("year")), None)) if v)
    return f"{_title(g)} ({extra})" if extra else _title(g)


# Best first. Each rule: a value (lower is better) and why the winner is better than the next one.
def _rules(region: str | None) -> list[tuple[Callable[[Set], Any], str]]:
    def wrong_region(s: Set) -> int:
        r = s.any("region")
        return 0 if not region or r in (region, "both") else 1 if r is None else 2
    return [
        (lambda s: not s.played, "You have played this one from your library"),
        (lambda s: bool(s.missing), "All of its disks are here"),
        (lambda s: bool(s.problem), "It has a program that can start"),
        (lambda s: any(_BAD.search(f.name) for f in s.files), "The other is marked as a bad copy in its name"),
        (lambda s: any(_EARLY.search(f.name) for f in s.files), "The other is a preview or demo"),
        (wrong_region, f"Best match for your {region} C64"),
        (lambda s: s.first.unchecked, "Its contents could be checked"),
        (lambda s: len(s.files), "One file instead of several disks"),
        (lambda s: -s.copies, "You have the most copies of this one"),
    ]


def _game(n: int, g: list[Set], region: str | None) -> dict[str, Any]:
    rules = _rules(region)
    ranked = sorted(g, key=lambda s: (*(r(s) for r, _ in rules), not s.named, ZIP_SEP in s.first.path,
                                     len(s.first.path), s.first.path.lower()))
    seen: dict[tuple, dict[str, Any]] = {}
    pick = ranked[0]
    rival = next((s for s in ranked if s.content != pick.content), None)
    if rival is None:
        why = "The only version you have"
    else:
        why = next((text for r, text in rules if r(pick) != r(rival)), "No clear difference, so the simplest name was picked")
    for s in ranked:
        row = seen.get(s.content)
        paths = [f.path for f in s.files]
        if row:
            row["copies"].append(paths)
            continue
        seen[s.content] = {"files": paths, "format": s.first.fmt, "disks": len(s.files), "region": s.any("region"),
                           "note": s.missing or s.problem or ("Its contents could not be checked" if s.first.unchecked else None),
                           "ok": not (s.missing or s.problem), "copies": []}
    trouble = pick.missing or pick.problem
    return {"id": n, "title": _title(g), "year": next((y for s in ranked if (y := s.any("year"))), None),
            "publisher": next((p for s in ranked if (p := s.any("publisher"))), None),
            "state": "maybe" if trouble else "ready", "why": trouble or why, "versions": list(seen.values()),
            "size": sum(f.size for f in pick.files)}


def count(files: list[File], games: list[dict[str, Any]]) -> dict[str, int]:
    """Every file is counted exactly once."""
    sha = {f.path: f.sha for f in files}
    c = Counter(unreadable=sum(1 for f in files if f.unreadable))
    seen: set[str] = set()
    for g in games:
        for p in g["versions"][0]["files"]:
            c["picked" if g["state"] == "ready" else "maybe"] += 1
            seen.add(sha[p])
    for g in games:
        rest = [p for v in g["versions"][1:] for p in v["files"]] + [p for v in g["versions"] for ps in v["copies"] for p in ps]
        for p in rest:
            c["copies" if sha[p] in seen else "versions"] += 1
            seen.add(sha[p])
    return {k: c[k] for k in ("picked", "copies", "versions", "maybe", "unreadable")}


def report(files: list[File], region: str | None, played: set[str]) -> dict[str, Any]:
    sets = make_sets(files)
    for s in sets:
        s.played = any(os.path.normcase(f.path) in played for f in s.files)
    games, questions = make_games(sets, region)
    return {"files": len(files), "games": games, "questions": questions, "counts": count(files, games),
            "unreadable": [{"path": f.path, "why": f.unreadable} for f in files if f.unreadable]}


# ---------------------------------------------------------------- the service
class TidyService:
    """One scan at a time, in a thread. The last report is kept on this PC so it survives a restart."""

    def __init__(self, container):  # noqa: ANN001
        self.c = container
        self.state: dict[str, Any] = {"running": False, "phase": None, "done": 0, "total": 0, "error": None}
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._report: dict[str, Any] | None = None

    @property
    def file(self) -> Path:
        return self.c.settings.data_path / "tidy" / "report.json"

    def report(self) -> dict[str, Any] | None:
        if self._report is None and self.file.is_file():
            try:
                self._report = json.loads(self.file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return None
        return self._report

    def start_scan(self, folders: list[str], region: str | None) -> None:
        clean = list(dict.fromkeys(str(Path(f).expanduser()) for f in folders if f.strip()))
        if not clean:
            raise ValueError("Add at least one folder.")
        gone = [f for f in clean if not Path(f).is_absolute() or not Path(f).is_dir()]
        if gone:
            raise ValueError(f"This folder can't be opened: {', '.join(gone)}")
        with self._lock:
            if self.state["running"]:
                raise RuntimeError("A scan is already running.")
            self._stop.clear()
            self.state = {"running": True, "phase": "finding", "done": 0, "total": 0, "error": None}
            self._thread = threading.Thread(target=self._run, args=(clean, region), name="tidy-scan", daemon=True)
            self._thread.start()

    def cancel(self) -> None:
        self._stop.set()

    def stop(self) -> None:                       # the console is closing
        self._stop.set()
        if self._thread:
            self._thread.join(5)

    def _played(self) -> set[str]:
        with self.c.sf() as s:
            q = select(Media.path).join(Game, Media.game_id == Game.id).where(
                Media.storage == "local", or_(Game.play_count > 0, Game.last_played.is_not(None)))
            return {os.path.normcase(p) for p in s.scalars(q)}

    def _run(self, folders: list[str], region: str | None) -> None:
        try:
            note: Counter = Counter()
            paths = list_files(folders, note, self._stop.is_set)
            self.state.update(phase="reading", total=len(paths))
            files = read_files(paths, note, self._stop.is_set, lambda n: self.state.update(done=n))
            self.state["phase"] = "matching"
            out = report(files, region, self._played())
            if self._stop.is_set():
                raise Stopped
            out.update(folders=folders, region=region, notes=dict(note), at=datetime.now(UTC).isoformat())
            self.file.parent.mkdir(parents=True, exist_ok=True)
            part = self.file.with_suffix(".part")
            part.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
            part.replace(self.file)
            self._report = out
        except Stopped:
            self.state["error"] = None
        except ValueError as exc:
            self.state["error"] = str(exc)
        except Exception as exc:  # noqa: BLE001 - shown to the person, details in the log
            log.exception("tidy scan failed")
            self.state["error"] = f"The scan stopped because of a problem ({type(exc).__name__}). Your files were not changed."
        finally:
            self.state.update(running=False, phase=None)

    def summary(self) -> dict[str, Any]:
        r = self.report()
        return {"scan": dict(self.state), "report": None if r is None else {
            "at": r["at"], "folders": r["folders"], "region": r["region"], "files": r["files"], "games": len(r["games"]),
            "ready": sum(g["state"] == "ready" for g in r["games"]), "counts": r["counts"], "notes": r["notes"],
            "questions": len(r["questions"]), "pickedBytes": sum(g["size"] for g in r["games"] if g["state"] == "ready")}}

    def games(self, show: str, q: str, offset: int, limit: int) -> dict[str, Any]:
        r = self.report() or {"games": [], "questions": [], "unreadable": []}
        words = q.lower().split()

        def hit(text: str) -> bool:
            return all(w in text.lower() for w in words)
        if show == "questions":
            rows = [x for x in r["questions"] if hit(" ".join(x["titles"]))]
        elif show == "unreadable":
            rows = [x for x in r["unreadable"] if hit(x["path"])]
        else:
            rows = [g for g in r["games"] if hit(g["title"]) and (
                show == "all" or (show == "maybe" and g["state"] == "maybe")
                or (show == "versions" and (len(g["versions"]) > 1 or g["versions"][0]["copies"])))]
        return {"total": len(rows), "items": rows[offset:offset + limit]}

    def csv(self) -> str:
        def safe(v: Any) -> str:                   # a file name must not become a spreadsheet formula
            v = "" if v is None else str(v)
            return "'" + v if v[:1] in "=+-@\t\r" else v
        r = self.report() or {"games": [], "unreadable": []}
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["Game", "File", "Result", "Reason"])
        for g in r["games"]:
            for n, v in enumerate(g["versions"]):
                kind = ("Picked" if g["state"] == "ready" else "May not work") if n == 0 else "Other version"
                for p in v["files"]:
                    w.writerow([safe(g["title"]), safe(p), kind, safe(g["why"] if n == 0 else v["note"])])
                for ps in v["copies"]:
                    for p in ps:
                        w.writerow([safe(g["title"]), safe(p), "Copy", ""])
        for u in r["unreadable"]:
            w.writerow(["", safe(u["path"]), "Could not be read", safe(u["why"])])
        return buf.getvalue()


def attach(container) -> TidyService:  # noqa: ANN001
    return TidyService(container)
