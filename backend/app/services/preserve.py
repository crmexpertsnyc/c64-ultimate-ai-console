"""Keeping old disks: a guide for reading them, checked copies, notes and a photo per disk, and a list that can be checked.

This console does not drive a real 1541 by itself. The reading is done with a cable and its own program, or on the C64; what
comes out is brought in here, compared and kept. A file that is brought in is never changed.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.library import basic
from app.library.formats import DISK_FORMATS
from app.library.media import DiskImage, t64_entries
from app.models.db import Media
from app.models.media_notes import MediaNote

from .input_profiles import media_sha256
from .storage import StorageError

LOGICAL = {"d64", "d71", "d81"}
RAW = {"nib": "raw", "g64": "raw", "g71": "raw", "scp": "flux", "kf": "flux", "hfe": "flux"}
MAX_READ, MAX_FLUX, MAX_PHOTO, MAX_READS = 1_000_000, 80_000_000, 8_000_000, 8
KINDS = {
    "logical": (
        "Copy of the files",
        "Holds every sector as the drive reads it. Enough for your own disks and for most games. It can't hold copy protection.",
    ),
    "raw": ("Copy of the tracks", "Holds the tracks almost as they are on the disk, with most copy protection."),
    "flux": (
        "Recording of the disk itself",
        "Holds what the drive head saw. The best thing to keep. It must be converted to G64 or D64 before a C64 can use it.",
    ),
}
PLAYS = {
    "g64": "The C64 Ultimate and the emulator can use it.",
    "nib": "Convert it to G64 to use it. Keep this file as well.",
    "g71": "Convert it to use it. Keep this file as well.",
}
TOOLS = {
    "cable": {
        "name": "USB cable for Commodore drives (ZoomFloppy or similar)",
        "drives": ["1541", "1571", "1581"],
        "steps": [
            "Connect the drive to this computer with the cable, not to the C64.",
            "For your own disks, read a D64 with the OpenCBM program: d64copy {source} mydisk.d64",
            "For a protected original, read a NIB with nibtools: nibread mydisk.nib (this needs a 1541 or 1571 with a "
            "parallel cable or a 1571; see the cable's own manual).",
        ],
    },
    "flux": {
        "name": "Flux reader with a PC floppy drive (Greaseweazle or similar)",
        "drives": ["5.25 inch PC drive"],
        "steps": [
            "Connect the 5.25 inch PC drive to the reader and the reader to this computer.",
            "Read the whole disk to an SCP file with the reader's own program. Read both sides if the disk has two.",
            "Convert a copy of that file to D64 or G64. Keep the SCP file: it is your original.",
        ],
    },
    "c64": {
        "name": "The C64 itself, with a real drive and a virtual drive",
        "drives": ["1541", "1571"],
        "steps": [
            "Make a blank D64 on the Files page and put it on the C64's storage.",
            "Give the virtual drive number {target} and mount the blank D64 in it. The real drive is number {source}.",
            "Start a disk copy program on the C64. Set it to copy from {source} to {target}. Check this twice.",
            "Copy the D64 back to this computer on the Files page, then bring it in here.",
        ],
    },
}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def kind_of(fmt: str) -> dict[str, str] | None:
    k = "logical" if fmt in LOGICAL else RAW.get(fmt)
    return {"kind": k, "name": KINDS[k][0], "about": KINDS[k][1], "use": PLAYS.get(fmt, "")} if k else None


def guide(tool: str, source: int, target: int | None, others: list[int]) -> dict[str, Any]:
    """The steps for one way of reading, and what is wrong with the drive numbers."""
    if tool not in TOOLS:
        raise StorageError("There is no such way of reading.")
    problems = []
    numbers = [source, *([target] if tool == "c64" and target is not None else []), *others]
    if tool != "flux" and any(not 8 <= n <= 11 for n in numbers):
        problems.append("A Commodore drive has a number from 8 to 11.")
    if tool == "c64":
        if target is None:
            problems.append("Choose the number of the virtual drive.")
        for n in sorted({n for n in numbers if numbers.count(n) > 1}):
            free = next(x for x in range(8, 13) if x not in numbers)
            problems.append(
                f"Two drives have number {n}. Then both answer and the copy fails. Give one of them number {free}"
                + (" (for example the virtual drive)." if free < 12 else ".")
            )
    steps = [
        "Cover the notch on the edge of the old disk with a write protect tab. Then nothing can write to it. "
        "On a 3.5 inch disk, open the small window.",
        "Look at the disk. If you see mold or scratches, don't put it in the drive: it can ruin the head and the next disk.",
        "Take a photo of the label.",
        *[s.format(source=source, target=target or "?") for s in TOOLS[tool]["steps"]],
        "Read every disk at least twice, to two files. Bring both in below: they are compared, and a sector that failed once "
        "is taken from the read where it worked.",
        "Never format, clean up or write to the old disk, also not when a program offers it.",
    ]
    return {
        "tool": tool,
        "name": TOOLS[tool]["name"],
        "drives": TOOLS[tool]["drives"],
        "problems": problems,
        "steps": steps,
        "limits": "This console can't start these programs or read a real drive by itself.",
    }


def combine(reads: list[tuple[str, bytes]], fmt: str) -> dict[str, Any]:
    """Several reads of one disk as one image. Every sector comes from a read that has no error for it.

    A sector that differs between two good reads is not decided here: it is kept from the first read and named."""
    if fmt not in LOGICAL:
        raise StorageError("Only D64, D71 and D81 can be compared by sector.")
    images, reports = [], []
    for name, data in reads:
        img = DiskImage(data, fmt)
        found = img.damage()
        if len(data) < 256 or found["odd"] or (len(data) % 256 and not found["hasMap"]):
            raise StorageError(f"“{name}” does not have the size of a {fmt.upper()}.")
        bad = {(b["track"], b["sector"]): b["why"] for b in found["bad"]}
        images.append((img, bad))
        reports.append({"name": name, "size": len(data), "sha256": _sha(data), "bad": len(bad), "missing": found["missing"]})
    places = max((i.sectors() for i, _ in images), key=len)
    out, codes, problems = bytearray(), bytearray(), []
    for t, s in places:
        got = [(img._sector(t, s), bad.get((t, s))) for img, bad in images]
        good = [data for data, why in got if data is not None and why is None]
        if good:
            out += good[0]
            differ = any(g != good[0] for g in good)
            codes.append(5 if differ else 1)
            if differ:
                problems.append({"track": t, "sector": s, "why": "two reads gave different data"})
        else:
            out += next((d for d, _ in got if d is not None), bytes(256))
            codes.append(4 if all(d is None for d, _ in got) else 5)
            problems.append({"track": t, "sector": s, "why": next((w for _, w in got if w), "not in the file")})
    data = bytes(out) + (bytes(codes) if problems else b"")
    return {
        "data": data,
        "bad": problems,
        "reads": reports,
        "status": "partial" if problems else "complete",
        "sectors": len(places),
    }


class Preserve:
    def __init__(self, container):  # noqa: ANN001
        self.c, self.sf = container, container.sf

    @property
    def root(self) -> Path:
        return self.c.settings.data_path / "archive"

    # ------------------------------------------------------------ reading a file that is in the library
    def _media(self, s, media_id: int) -> Media:  # noqa: ANN001
        m = s.get(Media, media_id)
        if m is None:
            raise LookupError("There is no such disk.")
        return m

    def _bytes(self, media_id: int) -> tuple[str, str, bytes, str]:
        with self.sf() as s:
            m = self._media(s, media_id)
            path, fmt, name = Path(m.path), m.format, Path(m.path).name
            sha = media_sha256(m)
            s.commit()
        try:
            if path.stat().st_size > MAX_FLUX:
                raise StorageError("This file is too large to look into.")
            return name, fmt, path.read_bytes(), sha or ""
        except OSError as exc:
            raise StorageError("The file is not here now.") from exc

    def look(self, media_id: int) -> dict[str, Any]:
        """Directory, bad sectors and what kind of copy it is."""
        name, fmt, data, sha = self._bytes(media_id)
        out: dict[str, Any] = {
            "mediaId": media_id,
            "name": name,
            "format": fmt,
            "sha256": sha,
            "kind": kind_of(fmt),
            "files": [],
            "damage": None,
            "note": self.note(sha),
        }
        if fmt in LOGICAL:
            img = DiskImage(data, fmt)
            out["damage"] = img.damage()
            broken = {(b["track"], b["sector"]) for b in out["damage"]["bad"]}
            for i, e in enumerate(img.directory()):
                out["files"].append(
                    {
                        "index": i,
                        "name": e.name,
                        "type": e.type,
                        "blocks": e.blocks,
                        "basic": e.type == "PRG" and (img.load_address(e) or 0) & 0xFF == 1,
                        "damaged": bool(broken & self._chain(img, e)),
                    }
                )
        elif fmt == "t64":
            try:
                out["files"] = [
                    {
                        "index": i,
                        "name": e["name"],
                        "type": "PRG",
                        "blocks": (e["end"] - e["start"]) // 254 + 1,
                        "basic": e["start"] & 0xFF == 1,
                        "damaged": False,
                    }
                    for i, e in enumerate(t64_entries(data))
                ]
            except ValueError:
                pass
        return out

    @staticmethod
    def _chain(img: DiskImage, entry: Any) -> set[tuple[int, int]]:
        seen: set[tuple[int, int]] = set()
        at = (entry.track, entry.sector)
        while at[0] and at not in seen and (sec := img._sector(*at)) is not None:
            seen.add(at)
            at = (sec[0], sec[1])
        return seen

    def listing(self, media_id: int, index: int) -> dict[str, Any]:
        """The text of one BASIC program on a disk or tape image, or of a PRG."""
        from app.library.media import p00_extract_prg, t64_extract_prg

        name, fmt, data, _ = self._bytes(media_id)
        try:
            if fmt in LOGICAL:
                img = DiskImage(data, fmt)
                files = img.directory()
                if not 0 <= index < len(files):
                    raise LookupError("There is no such file on this disk.")
                name, prg = files[index].name, img.read_file(files[index])
            elif fmt == "t64":
                name, prg = t64_extract_prg(data, index)
            elif fmt == "p00":
                name, prg = p00_extract_prg(data)
            else:
                prg = data
            return {"name": name, **basic.listing(prg)}
        except (ValueError, IndexError) as exc:
            raise StorageError(str(exc)) from exc

    # ------------------------------------------------------------ notes
    def note(self, sha: str) -> dict[str, Any] | None:
        with self.sf() as s:
            r = s.scalar(select(MediaNote).where(MediaNote.sha256 == sha)) if sha else None
            return self._dict(r) if r else None

    @staticmethod
    def _dict(r: MediaNote) -> dict[str, Any]:
        return {
            "id": r.id,
            "sha256": r.sha256,
            "name": r.name,
            "format": r.format,
            "size": r.size,
            "label": r.label,
            "dated": r.dated,
            "note": r.note,
            "photo": bool(r.photo),
            "status": r.status,
            "tool": r.tool,
            "reads": r.reads,
            "bad": r.bad,
            "kind": kind_of(r.format),
            "kept": bool(r.folder),
            "at": r.at.isoformat(),
        }

    def write(self, media_id: int | None, note_id: int | None, label: str, dated: str, note: str) -> dict[str, Any]:
        if note_id is None:
            name, fmt, data, sha = self._bytes(media_id or 0)
        with self.sf() as s:
            if note_id is not None:
                r = s.get(MediaNote, note_id)
                if r is None:
                    raise LookupError("There is no such disk.")
            else:
                r = s.scalar(select(MediaNote).where(MediaNote.sha256 == sha))
                if r is None:
                    r = MediaNote(sha256=sha, name=name, format=fmt, size=len(data), reads=[], bad=[])
                    s.add(r)
            r.label, r.dated, r.note = label.strip()[:200] or None, dated.strip()[:40] or None, note.strip()[:4000] or None
            s.commit()
            return self._dict(r)

    def add_photo(self, note_id: int, data: bytes) -> None:
        ext = "jpg" if data[:3] == b"\xff\xd8\xff" else "png" if data[:8] == b"\x89PNG\r\n\x1a\n" else None
        if ext is None or len(data) > MAX_PHOTO:
            raise StorageError("Use a JPG or PNG of at most 8 MB.")
        with self.sf() as s:
            r = s.get(MediaNote, note_id)
            if r is None:
                raise LookupError("There is no such disk.")
            folder = self.root / "photos"
            folder.mkdir(parents=True, exist_ok=True)
            name = f"{r.sha256[:24]}-{_sha(data)[:8]}.{ext}"
            (folder / name).write_bytes(data)
            r.photo = name
            s.commit()

    def photo(self, note_id: int) -> Path | None:
        with self.sf() as s:
            r = s.get(MediaNote, note_id)
            path = self.root / "photos" / r.photo if r and r.photo else None
            return path if path and path.is_file() else None

    # ------------------------------------------------------------ bringing a copy in
    async def bring_in(self, title: str, files: list[tuple[str, bytes]], tool: str = "", library: bool = True) -> dict[str, Any]:
        """1 to 8 reads of the same disk. The files are kept as they came; the combined copy is a new file."""
        if not files or len(files) > MAX_READS:
            raise StorageError(f"Choose 1 to {MAX_READS} files that were read from the same disk.")
        names = [re.sub(r"[^\w .()\[\]+-]", "_", Path(n).name)[-120:] for n, _ in files]
        formats = {n.rsplit(".", 1)[-1].lower() for n in names}
        if len(formats) != 1 or not (formats <= LOGICAL | set(RAW)):
            raise StorageError("All reads of a disk must be of one kind: D64, D71, D81, G64, G71, NIB, SCP, KF or HFE.")
        fmt = formats.pop()
        logical = fmt in LOGICAL
        if any(not d or len(d) > (MAX_READ if logical else MAX_FLUX) for _, d in files):
            raise StorageError("One of the files is empty or too large.")
        if (
            fmt == "g64"
            and any(d[:8] != b"GCR-1541" for _, d in files)
            or fmt == "scp"
            and any(d[:3] != b"SCP" for _, d in files)
        ):
            raise StorageError(f"One of the files is not a real {fmt.upper()}.")
        pairs = list(zip(names, (d for _, d in files), strict=True))
        if logical:
            got = combine(pairs, fmt)
        else:
            got = {
                "data": pairs[0][1],
                "bad": [],
                "status": "raw",
                "reads": [{"name": n, "size": len(d), "sha256": _sha(d), "bad": None, "missing": None} for n, d in pairs],
            }
        sha = _sha(got["data"])
        folder = self.root / sha[:24]
        folder.mkdir(parents=True, exist_ok=True)
        for i, (name, data) in enumerate(pairs, 1):
            target = folder / f"read{i}-{name}"
            if not target.exists():
                target.write_bytes(data)
        title = title.strip()[:120] or Path(names[0]).stem
        result = f"{re.sub(r'[^A-Za-z0-9 _()-]+', '', title).strip() or 'disk'}.{fmt}"
        (folder / result).write_bytes(got["data"])
        with self.sf() as s:
            r = s.scalar(select(MediaNote).where(MediaNote.sha256 == sha))
            if r is None:
                r = MediaNote(sha256=sha, name=result, format=fmt, size=len(got["data"]))
                s.add(r)
            r.folder, r.file, r.status, r.tool = folder.name, result, got["status"], tool.strip()[:120] or r.tool
            r.reads, r.bad, r.label = got["reads"], got["bad"], r.label or title
            s.commit()
            out = self._dict(r)
        out["gameId"] = None
        if library and fmt in DISK_FORMATS:
            out["gameId"] = await self.c.imports.import_bytes(result, got["data"], title=title, source="archive")
        return out

    # ------------------------------------------------------------ the list
    def _where(self, s, r: MediaNote) -> Path | None:  # noqa: ANN001
        if r.folder and r.file and (self.root / r.folder / r.file).is_file():
            return self.root / r.folder / r.file
        for m in s.scalars(select(Media).where(Media.format == r.format, Media.size == r.size, Media.storage == "local")):
            if (m.info or {}).get("sha256") == r.sha256 and Path(m.path).is_file():
                return Path(m.path)
        return None

    def list(self) -> list[dict[str, Any]]:
        with self.sf() as s:
            return [
                {**self._dict(r), "here": self._where(s, r) is not None}
                for r in s.scalars(select(MediaNote).order_by(MediaNote.id.desc()))
            ]

    def manifest(self) -> dict[str, Any]:
        """The archive list, without folders of this computer."""
        keep = ("name", "format", "size", "sha256", "label", "dated", "note", "status", "tool", "reads", "bad")
        return {
            "kind": "retropilot-archive",
            "version": 1,
            "made": datetime.now(UTC).isoformat(timespec="seconds"),
            "files": [{k: x[k] for k in keep} for x in reversed(self.list())],
        }

    def verify(self, doc: Any) -> dict[str, Any]:
        """Reads every file on the list again and compares it. Nothing is changed or repaired."""
        files = doc.get("files") if isinstance(doc, dict) and doc.get("kind") == "retropilot-archive" else None
        if not isinstance(files, list) or doc.get("version") != 1 or len(files) > 20_000:
            raise StorageError("This is not an archive list of this console.")
        out: dict[str, list[str]] = {"same": [], "changed": [], "missing": []}
        with self.sf() as s:
            for f in files:
                f = f if isinstance(f, dict) else {}
                sha, name = str(f.get("sha256") or ""), str(f.get("name") or "?")[:255]
                r = s.scalar(select(MediaNote).where(MediaNote.sha256 == sha)) if re.fullmatch(r"[0-9a-f]{64}", sha) else None
                path = self._where(s, r) if r else None
                try:
                    state = "missing" if path is None else "same" if _sha(path.read_bytes()) == sha else "changed"
                except OSError:
                    state = "missing"
                out[state].append(name)
        return {**out, "ok": not out["changed"] and not out["missing"]}


def attach(container) -> Preserve:  # noqa: ANN001
    return Preserve(container)


def dump(doc: dict[str, Any]) -> bytes:
    return json.dumps(doc, ensure_ascii=False, indent=1).encode()
