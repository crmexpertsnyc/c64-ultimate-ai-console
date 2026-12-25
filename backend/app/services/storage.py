"""Where files can live: a managed folder on this PC, the Ultimate's USB sticks, a TeensyROM cartridge, the simulator.

Every provider has the same four operations (list, read, write, make a folder) on paths relative to one volume. None can
delete, move or rename. ``clean_path`` is the only way in for a path, and writes also pass ``check_writable``.
"""

from __future__ import annotations

import asyncio
import contextvars
import ftplib
import io
import os
import re
import unicodedata
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.ultimate.trom import MAX_READ_BACK, STORAGE, TeensyError, TeensyRom

MAX_FILE = 17 * 1024 * 1024             # a full-size DNP (255 tracks) is just under 16 MB
WINDOWS_RESERVED = re.compile(r"(?i)(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?")
PROTECTED = {"flash", "boot", "system", "firmware", "update", "updates", "roms", "temp", "system volume information"}
ULTIMATE_VOLUME = re.compile(r"(?i)(usb|sd)\w{0,6}")
TEENSY_FOLDER = "C64Console"            # the only place on a cartridge the console writes to


class StorageError(Exception):
    """A problem in words the user can act on."""


class NeedsReset(StorageError):
    """Nothing was read: it could have reset the C64, and nobody agreed to that."""

    def __init__(self) -> None:
        super().__init__("Reading a TeensyROM can reset the C64 and stop what is running. A person has to agree to that first.")


_reset_ok: contextvars.ContextVar[bool] = contextvars.ContextVar("reset_ok", default=False)


@contextmanager
def may_reset(agreed: bool) -> Iterator[None]:
    """For the reads inside: a person agreed that the C64 may be reset. Without it a cartridge refuses to be read."""
    token = _reset_ok.set(agreed)
    try:
        yield
    finally:
        _reset_ok.reset(token)


@dataclass
class Entry:
    name: str
    size: int
    folder: bool = False
    modified: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "size": self.size, "folder": self.folder, "modified": self.modified}


def clean_path(path: str, device: bool = False) -> str:
    """A relative path in one normal form, or StorageError. "" is the top of the volume."""
    if not isinstance(path, str) or len(path) > 900:
        raise StorageError("That path is too long.")
    path = unicodedata.normalize("NFC", path).strip("/")
    if not path:
        return ""
    parts = path.split("/")
    for p in parts:
        if p in ("", ".", "..") or p != p.strip() or p.endswith(".") or len(p) > 200:
            raise StorageError(f"“{p}” can't be part of a path.")
        if any(ord(ch) < 32 or ord(ch) == 127 or ch in '\\:*?"<>|' for ch in p):
            raise StorageError("Names can't contain \\ : * ? \" < > | or control characters.")
        if WINDOWS_RESERVED.fullmatch(p):
            raise StorageError(f"“{p}” is a reserved name on Windows.")
        if device and not p.isascii():
            raise StorageError("The C64's storage only takes names with plain letters (no accents or emoji).")
    return "/".join(parts)


def device_name(name: str) -> str:
    """The same name, in letters the C64's storage can hold."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    plain = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]+', "_", plain).strip(" .")
    stem, dot, ext = plain.rpartition(".")
    if dot and len(plain) > 100:
        plain = f"{stem[:100 - len(ext) - 1].rstrip()}.{ext}"
    return f"_{plain}" if WINDOWS_RESERVED.fullmatch(plain) else plain or "file"


def approved_folders(text: str) -> list[str]:
    """HARDWARE_FOLDERS as absolute device paths; /USB/x means folder x on every USB stick.
    A whole stick or a protected folder is never accepted."""
    out = []
    for raw in text.split(","):
        if not raw.strip():
            continue
        path = clean_path(raw.strip(), device=True)
        parts = path.split("/")
        if len(parts) < 2 or not ULTIMATE_VOLUME.fullmatch(parts[0]) or any(p.lower() in PROTECTED for p in parts):
            raise StorageError(f"“{raw.strip()}” can't be used: name a folder on a USB stick or SD card, like /USB/C64Console.")
        out.append("/" + path)
    return out


def folders_on(root: str, folders: list[str]) -> list[str]:
    """The approved folders on one volume. Sticks are Usb0, USB1…, depending on the port and the firmware."""
    heads = {root.lower()} | ({"usb"} if root.lower().startswith("usb") else set())
    split = [f.strip("/").partition("/") for f in folders]
    return list(dict.fromkeys(rest for head, _, rest in split if head.lower() in heads))


class Volume:
    """One storage device. ``root`` identifies it at its provider."""
    kind = ""
    interrupts = False                  # reading or writing can stop the program that is running
    device_names = True

    def __init__(self, root: str, label: str):
        self.root, self.label = root, label

    def writable_folders(self) -> list[str]:
        """Folders (relative to the volume) that may be written to; "" = everywhere."""
        return []

    def check_writable(self, path: str) -> None:
        low = path.lower()
        if any(p in PROTECTED for p in low.split("/")):
            raise StorageError("That folder belongs to the hardware, so the console never writes there.")
        if not any(f == "" or low == f.lower() or low.startswith(f.lower() + "/") for f in self.writable_folders()):
            raise StorageError("That folder is not in the list of folders the console may write to (Settings → Storage).")

    async def list(self, path: str) -> list[Entry]:
        raise NotImplementedError

    async def read(self, path: str) -> bytes:
        raise NotImplementedError

    async def write(self, path: str, data: bytes) -> None:
        raise NotImplementedError

    async def make_folder(self, path: str) -> None:
        raise NotImplementedError

    async def find(self, path: str) -> Entry | None:
        """The entry at a path. Compared without case: FAT keeps one of Game.d64 and GAME.D64."""
        folder, _, name = path.rpartition("/")
        try:
            entries = await self.list(folder)
        except FileNotFoundError:
            return None
        return next((e for e in entries if e.name.casefold() == name.casefold()), None)

    async def ensure_folder(self, path: str) -> None:
        done = ""
        for part in path.split("/") if path else []:
            done = f"{done}/{part}".strip("/")
            there = await self.find(done)
            if there is None:
                self.check_writable(done)
                await self.make_folder(done)
            elif not there.folder:
                raise StorageError(f"“{done}” is a file, not a folder.")


class LocalVolume(Volume):
    kind, device_names = "local", False

    def __init__(self, base: Path):
        super().__init__("files", "This PC (console folder)")
        self.base = base

    def writable_folders(self) -> list[str]:
        return [""]

    def _at(self, path: str) -> Path:
        self.base.mkdir(parents=True, exist_ok=True)
        base = self.base.resolve()
        full = (base / clean_path(path)).resolve()          # follows links and junctions, so an escape shows here
        if full != base and base not in full.parents:
            raise StorageError("That path leaves the console's folder.")
        return full

    async def list(self, path: str) -> list[Entry]:
        def run() -> list[Entry]:
            at = self._at(path)
            if not at.is_dir():
                raise FileNotFoundError(path)
            out = []
            for e in os.scandir(at):
                if e.is_symlink() or e.is_junction():
                    continue
                st = e.stat()
                out.append(Entry(e.name, 0 if e.is_dir() else st.st_size, e.is_dir(), str(int(st.st_mtime))))
            return out
        return await asyncio.to_thread(run)

    async def read(self, path: str) -> bytes:
        def run() -> bytes:
            at = self._at(path)
            if at.stat().st_size > MAX_FILE:
                raise StorageError("That file is too large to copy.")
            return at.read_bytes()
        return await asyncio.to_thread(run)

    async def write(self, path: str, data: bytes) -> None:
        def run() -> None:
            at = self._at(path)
            part = at.with_name(at.name + ".part")
            part.write_bytes(data)
            try:
                os.link(part, at)               # fails if the name exists: nothing is ever replaced
            except FileExistsError:
                raise StorageError(f"“{at.name}” already exists.") from None
            except OSError:                     # exFAT and network drives have no hard links
                with open(at, "xb") as f:
                    f.write(data)
            finally:
                part.unlink(missing_ok=True)
        await asyncio.to_thread(run)

    async def make_folder(self, path: str) -> None:
        await asyncio.to_thread(lambda: self._at(path).mkdir(exist_ok=True))


_LIST_LINE = re.compile(r"([-dl])[rwxsStT-]{9}\S*\s+\d+\s+\S+\s+\S+\s+(\d+)\s+(\w{3}\s+\d+\s+[\d:]+)\s(.+)")


def _utf8(line: str) -> str:
    try:
        return line.encode("latin-1").decode("utf-8")
    except UnicodeDecodeError:
        return line


def parse_listing(lines: list[str]) -> list[Entry]:
    out = []
    for line in lines:
        m = _LIST_LINE.fullmatch(line.rstrip("\r\n"))
        if m and m[1] != "l" and m[4] not in (".", ".."):
            out.append(Entry(m[4], 0 if m[1] == "d" else int(m[2]), m[1] == "d", m[3]))
        elif line.strip() and not line.startswith("total") and not m:
            raise StorageError("The C64 answered with a folder list the console can't read, so it was not used.")
    return out


class FtpVolume(Volume):
    """A stick in the Ultimate, through its own FTP service. One short connection per operation."""
    kind = "ultimate"

    def __init__(self, root: str, host: str, password: str, folders: list[str], port: int = 21):
        super().__init__(root, f"C64 Ultimate – {root}")
        self.host, self.password, self.port = host, password, port
        self.folders = folders_on(root, folders)

    def writable_folders(self) -> list[str]:
        return self.folders

    async def _run(self, work: Callable[[ftplib.FTP], Any]) -> Any:
        def run() -> Any:
            ftp = ftplib.FTP(timeout=20)
            try:
                ftp.connect(self.host, self.port)
                ftp.login("anonymous", self.password or "c64console@")
                result = work(ftp)
                try:
                    ftp.quit()
                except (OSError, EOFError, ftplib.Error):
                    pass
                return result
            finally:
                ftp.close()
        try:
            return await asyncio.to_thread(run)
        except ftplib.error_perm as exc:
            if str(exc).startswith("550"):
                raise FileNotFoundError(str(exc)) from exc
            raise StorageError(f"The C64 refused: {exc}") from exc
        except (OSError, EOFError, ftplib.Error) as exc:
            raise StorageError(f"The C64's file transfer service did not answer ({type(exc).__name__}). "
                               "Check that FTP File Service is on in its network settings.") from exc

    def _abs(self, path: str) -> str:
        return f"/{self.root}/{clean_path(path, device=True)}".rstrip("/")

    async def list(self, path: str) -> list[Entry]:
        def work(ftp: ftplib.FTP) -> list[str]:
            ftp.cwd(self._abs(path))
            ftp.encoding = "latin-1"            # one name in another encoding must not hide the whole folder
            lines: list[str] = []
            ftp.dir(lines.append)
            return lines
        return parse_listing([_utf8(line) for line in await self._run(work)])

    async def read(self, path: str) -> bytes:
        folder, _, name = self._abs(path).rpartition("/")

        def work(ftp: ftplib.FTP) -> bytes:
            ftp.cwd(folder)
            buf = io.BytesIO()

            def take(chunk: bytes) -> None:
                buf.write(chunk)
                if buf.tell() > MAX_FILE:
                    raise StorageError("That file is too large to copy.")
            ftp.retrbinary(f"RETR {name}", take)
            return buf.getvalue()
        return await self._run(work)

    async def write(self, path: str, data: bytes) -> None:
        self.check_writable(clean_path(path, device=True))
        folder, _, name = self._abs(path).rpartition("/")

        def work(ftp: ftplib.FTP) -> None:
            ftp.cwd(folder)
            ftp.storbinary(f"STOR {name}", io.BytesIO(data))
        await self._run(work)

    async def make_folder(self, path: str) -> None:
        self.check_writable(clean_path(path, device=True))
        folder, _, name = self._abs(path).rpartition("/")

        def work(ftp: ftplib.FTP) -> None:
            ftp.cwd(folder)
            ftp.mkd(name)
        await self._run(work)

    @classmethod
    async def roots(cls, host: str, password: str, port: int = 21) -> list[str]:
        def work(ftp: ftplib.FTP) -> list[str]:
            lines: list[str] = []
            ftp.cwd("/")
            ftp.dir(lines.append)
            there = []
            for e in parse_listing(lines):
                if e.folder and ULTIMATE_VOLUME.fullmatch(e.name):
                    try:
                        ftp.cwd(f"/{e.name}")       # an empty SD slot is listed too, but can't be opened
                        there.append(e.name)
                    except ftplib.error_perm:
                        pass
            return there
        return await cls("", host, password, [], port)._run(work)


class SimVolume(Volume):
    kind = "simulator"

    def __init__(self, root: str, sim, folders: list[str]):  # noqa: ANN001
        super().__init__(root, f"Simulated C64 – {root}")
        self.sim = sim
        self.folders = folders_on(root, folders)

    def writable_folders(self) -> list[str]:
        return self.folders

    def _abs(self, path: str) -> str:
        return f"/{self.root}/{clean_path(path, device=True)}".rstrip("/")

    async def list(self, path: str) -> list[Entry]:
        at = self._abs(path)
        if at not in self.sim.folders:
            raise FileNotFoundError(at)
        inside = [f for f in self.sim.folders if f.rpartition("/")[0] == at]
        return [Entry(f.rpartition("/")[2], 0, True) for f in inside] + \
            [Entry(p.rpartition("/")[2], len(d)) for p, d in self.sim.files.items() if p.rpartition("/")[0] == at]

    async def read(self, path: str) -> bytes:
        try:
            return self.sim.files[self._abs(path)]
        except KeyError:
            raise FileNotFoundError(path) from None

    async def write(self, path: str, data: bytes) -> None:
        self.check_writable(clean_path(path, device=True))
        self.sim.files[self._abs(path)] = data

    async def make_folder(self, path: str) -> None:
        self.check_writable(clean_path(path, device=True))
        self.sim.folders.add(self._abs(path))


class TeensyVolume(Volume):
    """The TeensyROM service resets a C64 that runs a program before it lists a folder or reads a file, and it can't be asked
    whether one runs (CommunicationPortBehavior.cs at revision 2f103dd). So every read needs ``may_reset``. Folders that the
    service read before come from its memory: changes made on the card since then don't show until it indexes them again."""
    kind, interrupts = "teensyrom", True

    def __init__(self, api: TeensyRom, device: str, storage: str, name: str):
        if storage not in STORAGE:
            raise StorageError("unknown TeensyROM storage")
        super().__init__(storage, f"{name or 'TeensyROM'} – {storage}")
        self.api, self.device = api, device

    def writable_folders(self) -> list[str]:
        return [TEENSY_FOLDER]

    async def _run(self, work: Awaitable) -> Any:
        try:
            return await work
        except TeensyError as exc:
            low = str(exc).lower()
            if "not found" in low or "does not exist" in low:
                raise FileNotFoundError(str(exc)) from exc
            raise StorageError(str(exc)) from exc

    @staticmethod
    def _agreed() -> None:
        if not _reset_ok.get():
            raise NeedsReset

    async def list(self, path: str) -> list[Entry]:
        self._agreed()
        item = await self._run(self.api.directory(self.device, self.root, "/" + clean_path(path, device=True)))
        return [Entry(str(d.get("name")), 0, True) for d in item.get("directories") or [] if d.get("name")] + \
            [Entry(str(f.get("name")), int(f.get("size") or 0)) for f in item.get("files") or [] if f.get("name")]

    async def read(self, path: str) -> bytes:
        self._agreed()
        return await self._run(self.api.read(self.device, self.root, "/" + clean_path(path, device=True)))

    async def write(self, path: str, data: bytes) -> None:
        path = clean_path(path, device=True)
        self.check_writable(path)
        if len(data) > MAX_READ_BACK:
            raise StorageError("Files over 10 MB can't be checked on a TeensyROM, so they are not copied.")
        folder, _, name = path.rpartition("/")
        await self._run(self.api.copy(self.device, self.root, "/" + folder, name, data))

    async def ensure_folder(self, path: str) -> None:
        self.check_writable(path)           # the TeensyROM service makes missing folders itself
