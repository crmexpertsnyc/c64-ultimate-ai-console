"""Recursive library import.

* Walks one or more directories (local paths, mounted network shares, UNC paths).
* Identifies C64 media by extension and reads headers for metadata (read-only).
* Normalises filenames and groups multi-disk sets:
      "Summer Games Disk 1.d64" + "Summer Games Disk 2.d64" → one game, two disks
      "Last Ninja (1987)(System 3)(Side A).d64" → title, year, publisher, disk 1
* Never renames, moves, modifies or deletes source files.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.db import Game, LibraryRoot, Media

from .media import DiskImage, crt_header, mod_header, p00_extract_prg, sid_header, t64_entries

log = logging.getLogger("c64.library.scanner")

EXTENSIONS = {".d64": "d64", ".d71": "d71", ".d81": "d81", ".g64": "g64", ".g71": "g71", ".prg": "prg",
              ".crt": "crt", ".sid": "sid", ".mod": "mod", ".t64": "t64",
              # PC64 numbers programs whose shortened names collide: GAME.P00, GAME.P01 … are different programs.
              **{f".p{n:02d}": "p00" for n in range(100)}}
DISK_FORMATS = {"d64", "d71", "d81", "g64", "g71"}
# Kept in the library although the C64 Ultimate has no way to start them from here; the browser can.
LIBRARY_EXTENSIONS = {**EXTENSIONS, ".tap": "tap", ".x64": "x64"}
# C64 files the app can't open: counted and named after a scan, so nothing disappears silently.
UNSUPPORTED = {".nib", ".nbz", ".lnx", ".dnp", ".d80", ".d82", ".ef", ".reu", ".lha", ".lzh", ".arc", ".7z", ".rar", ".gz"}
SAVE_DISK = 90          # the number of a save disk: after every disk of the game, never the one it starts from
CATEGORY_BY_FORMAT = {"sid": "music", "mod": "music"}
MAX_PARSE_BYTES = 2 * 1024 * 1024

_DISK_RE = re.compile(
    r"""[\s_\-.]*[\(\[]?\s*
        \b(?:disk|disc|side|dsk|d)\s*[_\-]?\s*
        (?P<num>\d{1,2}|[a-hA-H])
        (?:\s*(?:of|/)\s*(?P<total>\d{1,2}))?
        \s*[\)\]]?\s*$""",
    re.IGNORECASE | re.VERBOSE,
)
_NUM = r"(?P<n>\d{1,2}|[a-h])(?![a-z0-9])(?:\s*(?:of|/)\s*(?P<total>\d{1,2}))?"
_DISK_ANY = re.compile(rf"[\s_\-.,(\[]*(?<![a-z])(?:disk|disc|dsk|d)[\s_\-]*{_NUM}\s*[)\]]?", re.I)
_SIDE_ANY = re.compile(r"[\s_\-.,(\[]*(?<![a-z])side[\s_\-]*(?P<n>[a-h1-8])(?![a-z0-9])\s*[)\]]?", re.I)
_SAVE_RE = re.compile(r"(?i)[\s_\-.,(\[]*\b(?:save|saved games?|player|character|scenario save|data save)[\s_\-]*"
                      r"(?:game[\s_\-]*)?(?:disk|disc|dsk)\b\s*[)\]]?")
_YEAR_RE = re.compile(r"\((19[7-9]\d|20[0-2]\d)\)")
_PAREN_RE = re.compile(r"\(([^()]*)\)")
_ROMAN = {"ii", "iii", "iv", "vi", "vii", "viii", "ix"}      # "BOULDER DASH II"
_BRACKET_RE = re.compile(r"\[[^\]]*\]")
# "[Side 2]", "[Disk 1 of 2]", "[Disk 2 Side B]": other brackets hold tags, these say which disk it is
_BRACKET_DISK = re.compile(r"\[\s*((?:(?:disk|disc|side)[\s_\-]*(?:\d{1,2}|[a-h])"
                           r"(?:\s*(?:of|/)\s*\d{1,2})?[\s_\-,]*){1,2})\]", re.I)


@dataclass
class ParsedName:
    title: str
    normalized: str
    disk_number: int = 1
    disk_total: int | None = None
    disk_label: str | None = None
    year: int | None = None
    publisher: str | None = None
    tags: list[str] = field(default_factory=list)
    save_disk: bool = False


def normalize_key(title: str) -> str:
    t = title.lower()
    t = re.sub(r"^the\s+", "", t)
    t = t.replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", "", t)


def parse_filename(filename: str) -> ParsedName:
    stem = _BRACKET_DISK.sub(r"(\1)", Path(filename).stem)
    tags = [b.strip("[] ") for b in _BRACKET_RE.findall(stem)]
    stem = _BRACKET_RE.sub(" ", stem)
    year = None
    publisher = None
    m = _YEAR_RE.search(stem)
    if m:
        year = int(m.group(1))
        after = stem[m.end():]
        pm = _PAREN_RE.match(after.strip())
        if pm and not _DISK_RE.fullmatch("(" + pm.group(1) + ")"):
            publisher = pm.group(1).strip() or None

    disk_number, disk_total, disk_label = 1, None, None
    save_disk = False
    if (sm := _SAVE_RE.search(stem)) and sm.start() > 0:
        save_disk, disk_label = True, sm.group(0).strip(" _-.,()[]")
        stem = stem[:sm.start()] + " " + stem[sm.end():]
        disk_number = SAVE_DISK
    combined = _both(stem)
    if combined:                                    # "(Disk 2 Side B)", "(Disk 2 of 4)(Side B)", "Disk 2 Side B"
        stem, disk_number, disk_total, disk_label = combined
    # Disk markers may be inside parentheses anywhere, e.g. "(Disk 1 of 2)" / "(Side B)".
    for group in _PAREN_RE.findall(stem) if not (combined or save_disk) else []:
        dm = _DISK_RE.fullmatch("(" + group + ")")
        if dm:
            disk_number, disk_total, disk_label = _disk_num(dm.group("num")), _int(dm.group("total")), group
            stem = stem.replace("(" + group + ")", " ")
            break
    else:
        dm = None if combined or save_disk else _DISK_RE.search(stem.replace("_", " "))
        if dm and dm.start() > 0:
            disk_number, disk_total = _disk_num(dm.group("num")), _int(dm.group("total"))
            disk_label = dm.group(0).strip(" _-.()[]")
            stem = stem.replace("_", " ")[: dm.start()]

    # Remove remaining TOSEC-style parenthesised metadata from the display title.
    title = _PAREN_RE.sub(" ", stem)
    title = re.sub(r"[_]+", " ", title)
    title = re.sub(r"(?<=[a-z])\.(?=[A-Za-z])", " ", title)
    title = re.sub(r"\s+", " ", title).strip(" -_.")
    # TOSEC puts articles last: "Last Ninja, The" → "The Last Ninja".
    m_article = re.match(r"^(.*),\s*(The|A|An|Der|Die|Das|Le|La|Les)$", title, flags=re.I)
    if m_article:
        title = f"{m_article.group(2).capitalize()} {m_article.group(1)}"
    if title.isupper() or title.islower():
        title = " ".join(w.upper() if i and w in _ROMAN else w.capitalize() if len(w) > 2 or i == 0 else w
                         for i, w in enumerate(title.lower().split()))
    return ParsedName(title=title or Path(filename).stem, normalized=normalize_key(title or stem),
                      disk_number=disk_number, disk_total=disk_total, disk_label=disk_label,
                      year=year, publisher=publisher, tags=tags, save_disk=save_disk)


def _both(stem: str) -> tuple[str, int, int | None, str] | None:
    """A name that gives a disk and a side: each side is its own image, so disk 2 side B is number 4."""
    d, s = _DISK_ANY.search(stem), _SIDE_ANY.search(stem)
    if not d or not s or s.start() < d.end() - 1:
        return None
    rest, number, total, _ = place_in_set(stem)
    if _DISK_ANY.search(rest) or _SIDE_ANY.search(rest):
        return None                                 # not at a place that marks a disk ("Side B Story Disk 2 Blues")
    label = re.sub(r"[\s_()\[\]]+", " ", stem[d.start():s.end()]).strip(" -.,")
    return re.sub(r"\(\s*\)?\s*$|\(\s*\)", " ", rest), number, total, label


def place_in_set(stem: str) -> tuple[str, int, int | None, bool]:
    """("Game (Disk 2)(Side B)") → the stem without the markers, 4, None, True."""
    def num(v: str) -> int:
        return int(v) if v.isdigit() else ord(v.lower()) - 96
    disk = side = None
    for m in _DISK_ANY.finditer(stem):
        rest = stem[m.end():]
        inside = m.group(0).strip()[:1] in "([" if m.group(0).strip() else False
        if inside or not re.sub(r"[(\[][^)\]]*[)\]]", "", _SIDE_ANY.sub("", rest)).strip(" _-."):
            disk = m
            break
    if disk:
        stem = stem[:disk.start()] + " " + stem[disk.end():]
    for m in _SIDE_ANY.finditer(stem):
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



def variant_of(name: str) -> tuple[str, ...]:
    """What the name says about the version, without the disk and side: "(PAL)", "[cr X]", the year, the publisher."""
    stem = Path(name).stem
    marks = {m.strip().lower() for m in re.findall(r"[(\[]([^)\]]*)[)\]]", _SAVE_RE.sub(" ", place_in_set(stem)[0]))}
    return tuple(sorted(m for m in marks if m and not _DISK_RE.fullmatch(f"({m})")))


def version_text(name: str, parsed: ParsedName) -> str:
    """What to show next to the title: "pal, cr flt". The year and the publisher have their own places."""
    known = {str(parsed.year or ""), (parsed.publisher or "").lower()}
    return ", ".join(v for v in variant_of(name) if v not in known)


_KEPT = ("restoredFrom", "mine", "role")


def _carry(old: dict | None, info: dict) -> dict:
    """A new reading of a file keeps what a person said about it, and that it is a save disk."""
    return {**info, **{k: v for k, v in (old or {}).items() if k in _KEPT}}


def _int(v: str | None) -> int | None:
    return int(v) if v and v.isdigit() else None


def _disk_num(v: str) -> int:
    return int(v) if v.isdigit() else ord(v.lower()) - ord("a") + 1


def iter_media(root: Path) -> Iterator[Path]:
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for name in filenames:
            if Path(name).suffix.lower() in LIBRARY_EXTENSIONS:
                yield Path(dirpath) / name


def _walk(root: Path, result: ScanResult) -> list[Path]:
    """Every media file in a steady order (disk 1 before disk 2); archives and unknown C64 files are noted."""
    out: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for name in sorted(filenames, key=str.lower):
            ext = Path(name).suffix.lower()
            if ext in LIBRARY_EXTENSIONS:
                out.append(Path(dirpath) / name)
            elif ext == ".zip":
                result.archives.append(str(Path(dirpath) / name))
            elif ext in UNSUPPORTED:
                result.unsupported[ext] = result.unsupported.get(ext, 0) + 1
    return out


def inspect_file(path: Path, fmt: str) -> dict:
    """Header metadata; errors are recorded, never raised."""
    try:
        if path.stat().st_size > MAX_PARSE_BYTES and fmt not in ("mod",):
            return {"note": "large file; header not parsed"}
        with path.open("rb") as fh:
            data = fh.read(MAX_PARSE_BYTES)
    except OSError as exc:
        return {"parseError": str(exc)}
    return inspect_data(data, fmt)


def inspect_data(data: bytes, fmt: str) -> dict:
    try:
        if fmt in ("d64", "d71", "d81"):
            disk = DiskImage(data, fmt)
            directory = disk.directory()
            boot = disk.boot_entry()
            return {"diskName": disk.disk_name,
                    "directory": [{"name": e.name, "type": e.type, "blocks": e.blocks} for e in directory[:64]],
                    "boot": boot.name if boot else None,
                    "bootIsFirst": bool(boot and directory and directory[0].name == boot.name)}
        if fmt == "sid":
            return sid_header(data)
        if fmt == "crt":
            return crt_header(data)
        if fmt == "mod":
            return mod_header(data)
        if fmt == "t64":
            return {"entries": [{"name": e["name"], "start": e["start"]} for e in t64_entries(data)[:32]]}
        if fmt == "p00":
            name, prg = p00_extract_prg(data)
            return {"c64Name": name, "loadAddress": f"${prg[0] | (prg[1] << 8):04X}", "size": len(prg)}
        if fmt == "prg" and len(data) >= 2:
            return {"loadAddress": f"${data[0] | (data[1] << 8):04X}", "size": len(data)}
    except (ValueError, IndexError) as exc:
        return {"parseError": str(exc)}
    return {}


@dataclass
class ScanResult:
    root: str
    files_found: int = 0
    games_created: int = 0
    media_added: int = 0
    media_updated: int = 0
    missing: int = 0
    moved: int = 0                                          # renamed or moved files that kept their game
    archives: list[str] = field(default_factory=list)       # ZIP files, not opened by a scan
    unsupported: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


class _Moves:
    """Finds the library entry of a file that was renamed or moved: the old place is empty and the contents are the same."""

    def __init__(self, session: Session, here: set[str]):
        self.gone: dict[tuple[int, str], list[Media]] = {}
        for m in session.scalars(select(Media).where(Media.storage == "local")):
            if m.path not in here:
                self.gone.setdefault((m.size, m.format), []).append(m)

    def find(self, path: Path, st: os.stat_result, fmt: str, info: dict) -> Media | None:
        left = [m for m in self.gone.get((st.st_size, fmt), []) if self._empty(Path(m.path))]
        if not left:
            return None
        known = [m for m in left if (m.info or {}).get("sha256")]
        hits = []
        if known:
            try:
                sha = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError:
                return None
            hits = [m for m in known if m.info["sha256"] == sha]
        if not hits:        # indexed by an older version, without a hash: same time stamp and same contents list, or no match
            hits = [m for m in left if m not in known and m.mtime == st.st_mtime and info
                    and {k: v for k, v in (m.info or {}).items() if k in info} == info]
            if len(hits) > 1:
                return None
        hits.sort(key=lambda m: (Path(m.path).name.lower() != path.name.lower(), m.id))
        if hits:
            self.gone[(st.st_size, fmt)].remove(hits[0])
        return hits[0] if hits else None

    @staticmethod
    def _empty(old: Path) -> bool:
        """The old place can be looked at (its drive is connected) and holds no file."""
        try:
            return Path(old.anchor or "/").exists() and not old.exists()
        except OSError:
            return False


def _same_version(game: Game, parsed: ParsedName, variant: tuple[str, ...], exact: bool) -> bool:
    here = [m for m in game.media if not m.missing]
    if not here or any(m.disk_number == parsed.disk_number for m in here):
        return False                                        # that disk is there already: this is another version
    theirs = {variant_of(re.split(r"[\\/]", m.path)[-1]) for m in here}
    if exact:
        return variant in theirs
    mine, other = set(variant), set().union(*theirs)
    regions = {"pal", "ntsc"}
    return not (mine & regions and other & regions and not mine & other & regions)


def _find_game(session: Session, key: str, parsed: ParsedName, variant: tuple[str, ...],
               cache: dict[str, list[Game]]) -> tuple[Game | None, str]:
    """The game this file belongs to, or the key for a new one. Two versions of a title in one folder are two games."""
    if key not in cache:
        cache[key] = list(session.scalars(select(Game).where(or_(
            Game.group_key == key, Game.group_key.startswith(key + "|v", autoescape=True))).order_by(Game.id)))
    games = cache[key]
    for exact in (True, False):
        for g in games:
            if _same_version(g, parsed, variant, exact):
                return g, key
    if not games:
        return None, key
    taken = {g.group_key for g in games}
    n = 2
    while f"{key}|v{n}" in taken:
        n += 1
    return None, f"{key}|v{n}"


def scan_root(session: Session, root_path: str, progress=None, moves: bool = True) -> ScanResult:  # noqa: ANN001
    root = Path(root_path).expanduser()
    result = ScanResult(root=str(root))
    if not root.is_dir():
        result.errors.append(f"not a directory: {root}")
        return result

    root_row = session.scalar(select(LibraryRoot).where(LibraryRoot.path == str(root)))
    if root_row is None:
        root_row = LibraryRoot(path=str(root))
        session.add(root_row)

    existing = {m.path: m for m in session.scalars(select(Media).where(
        Media.path.startswith(str(root).rstrip("\\/") + os.sep, autoescape=True)))}
    # files that went missing and were added back from a copy: the original turning up again is not another disk
    restored = {str((m.info or {})["restoredFrom"]) for m in session.scalars(select(Media).where(
        func.json_extract(Media.info, "$.restoredFrom").is_not(None), Media.missing.is_(False)))}
    paths = _walk(root, result)
    seen = {str(p) for p in paths}
    finder = _Moves(session, seen) if moves and any(str(p) not in existing for p in paths) else None
    games_by_key: dict[str, list[Game]] = {}

    for path in paths:
        result.files_found += 1
        spath = str(path)
        if spath in restored and spath not in existing:
            continue
        fmt = LIBRARY_EXTENSIONS[path.suffix.lower()]
        try:
            st = path.stat()
        except OSError as exc:
            result.errors.append(f"{spath}: {exc}")
            continue
        media = existing.get(spath)
        if media and media.mtime == st.st_mtime and media.size == st.st_size and not media.missing:
            continue
        parsed = parse_filename(path.name)
        info = inspect_file(path, fmt)
        if fmt == "p00":
            if info.get("parseError") and not media:
                continue                            # e.g. a part of a split archive (.p01), not a C64 program
            parsed = _p00_name(path, parsed, info)
        family = "disk" if fmt in DISK_FORMATS else fmt
        group_key = f"{path.parent}|{path.name.lower() if fmt == 'p00' else parsed.normalized}|{family}"
        if media:
            media.size, media.mtime, media.missing, media.info = st.st_size, st.st_mtime, False, _carry(media.info, info)
            result.media_updated += 1
            continue
        if finder and (old := finder.find(path, st, fmt, info)):
            keep = {k: v for k, v in (old.info or {}).items() if k == "sha256"}
            if "sha256" in keep:
                keep["sha256Stamp"] = f"{st.st_size}:{int(st.st_mtime)}"
            old.path, old.mtime, old.missing, old.info = spath, st.st_mtime, False, {**_carry(old.info, info), **keep}
            result.moved += 1
            continue
        variant = variant_of(path.name)
        base_key = group_key
        game, group_key = _find_game(session, base_key, parsed, variant, games_by_key)
        if game is None:
            title = parsed.title
            if fmt == "sid" and info.get("title"):
                title = info["title"]
            game = Game(
                group_key=group_key, title=title, normalized_title=normalize_key(title),
                alternate_names=[parsed.title] if title != parsed.title else [],
                publisher=parsed.publisher or (info.get("author") if fmt == "sid" else None),
                year=parsed.year or _year_from(info.get("released")),
                category=CATEGORY_BY_FORMAT.get(fmt, "game"), format=fmt, tags=parsed.tags,
                source_root=str(root), num_disks=0,
                joystick_port=2 if fmt in DISK_FORMATS | {"prg", "crt", "t64", "p00", "tap", "x64"} else None,
                media=[], extra={"version": shown} if (shown := version_text(path.name, parsed)) else {},
            )
            session.add(game)
            result.games_created += 1
            games_by_key[base_key].append(game)
        if parsed.save_disk:
            info = {**info, "role": "save"}
        game.media.append(Media(path=spath, storage="local", format=fmt, disk_number=parsed.disk_number,
                                label=parsed.disk_label, size=st.st_size, mtime=st.st_mtime, info=info))
        disks = [m for m in game.media if (m.info or {}).get("role") != "save"]
        game.num_disks = max(len(disks), parsed.disk_total or 0, 1)
        result.media_added += 1
        if progress and result.files_found % 200 == 0:
            progress(result)

    for spath, media in existing.items():
        if spath not in seen and media.path == spath and not media.missing:   # (a moved file has a new path by now)
            media.missing = True  # recorded only — nothing is deleted
            result.missing += 1

    root_row.last_scan = datetime.now(UTC)
    root_row.file_count = result.files_found
    root_row.last_error = "; ".join(result.errors[:5]) or None
    session.commit()
    return result


def _p00_name(path: Path, parsed: ParsedName, info: dict) -> ParsedName:
    """PC64 squeezed names into 8 characters (BOULDERD.P00); the real one is in the header. Longer file names were
    chosen by a person and say more, so they stay."""
    if len(path.stem) <= 8:
        name = re.sub(r'[/\\?*:"<>|]+', " ", info.get("c64Name") or "").strip()
        if normalize_key(name):
            parsed = parse_filename(name + ".p00")
    parsed.disk_number, parsed.disk_total, parsed.disk_label = 1, None, None
    return parsed


def _year_from(text: str | None) -> int | None:
    if not text:
        return None
    m = re.search(r"(19[7-9]\d|20[0-2]\d)", text)
    return int(m.group(1)) if m else None
