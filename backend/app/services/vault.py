"""Save Vault: every version of a save, checked, and put back without losing the one that is there.

What it keeps: saves of the browser player, and copies of writable disks on the C64's storage. What it does not have: a
save state of a real C64, which does not exist. A version's file never changes after it was written; a restored disk is
always a new file, and the save that a restore replaces is kept as a version first.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from app.library.media import DiskImage
from app.library.scanner import DISK_FORMATS
from app.models.db import Game, Media, Profile
from app.models.platform import MediaLocation
from app.models.vault import FormerProfile, SaveVersion
from app.profiles import DEFAULT, profile_id

from .input_profiles import media_sha256
from .storage import StorageError, clean_path, device_name

log = logging.getLogger("c64.vault")

KEEP_AUTO = 12  # automatic saves kept per game; saves made by hand stay until a person deletes them
SPARE = 200 * 1024 * 1024  # never fill the disk further than this
MAX_SAVE = 16 * 1024 * 1024
SHA = re.compile(r"[0-9a-f]{64}")
DISK_SIZES = {"d64": (174848, 175531, 196608, 197376), "d71": (349696, 351062), "d81": (819200, 822400)}
CARTRIDGE_SAVES = {32: "EasyFlash", 60: "GMod2", 62: "GMod3", 19: "Magic Desk"}


class VaultError(ValueError):
    pass


class Damaged(VaultError):
    pass


def _iso(d: datetime | None) -> str | None:
    return d.replace(tzinfo=d.tzinfo or UTC).isoformat() if d else None


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_checked(path: Path, data: bytes) -> None:
    """All of it or nothing: a new file beside it, read back, then moved into place."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}-{time.monotonic_ns()}.part")
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if tmp.read_bytes() != data:
            raise VaultError("The save could not be written correctly. The earlier one is unchanged.")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def disk_summary(data: bytes, fmt: str) -> dict[str, Any]:
    img = DiskImage(data, fmt)
    return {"files": [{"name": e.name, "blocks": e.blocks, "type": e.type} for e in img.directory()]}


def cartridge_kind(path: str) -> int | None:
    try:
        with open(path, "rb") as f:
            head = f.read(0x20)
    except OSError:
        return None
    return int.from_bytes(head[0x16:0x18], "big") if head.startswith(b"C64 CARTRIDGE") else None


class Vault:
    PAUSE = 0.5  # between the two readings of a disk

    def __init__(self, container):  # noqa: ANN001
        self.c, self.sf = container, container.sf
        self._lock = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()
        self.last_sync: dict[int, dict[str, Any]] = {}

    @property
    def root(self) -> Path:
        return self.c.settings.data_path / "vault"

    def start(self) -> None:
        """People removed by an earlier version left a folder: their number must not be given out again."""
        base = self.c.settings.data_path / "savestates"
        with self.sf() as s:
            known = set(s.scalars(select(Profile.id))) | set(s.scalars(select(FormerProfile.id)))
            for p in base.glob("p*") if base.is_dir() else []:
                if p.name[1:].isdigit() and int(p.name[1:]) not in known:
                    s.add(FormerProfile(id=int(p.name[1:]), name="Removed person"))
            s.commit()

    # ---------------------------------------------------------------- files
    def _file(self, sha: str) -> Path:
        return self.root / "files" / sha[:2] / sha

    def free(self) -> int:
        self.root.mkdir(parents=True, exist_ok=True)
        return shutil.disk_usage(self.root).free

    def _store(self, data: bytes) -> str:
        sha = _sha(data)
        path = self._file(sha)
        if path.is_file() and path.stat().st_size == len(data) and _sha(path.read_bytes()) == sha:
            return sha  # the same contents are kept once
        if self.free() < len(data) + SPARE:
            raise VaultError("There is too little free space on this computer. The save was not kept as a version.")
        write_checked(path, data)
        return sha

    def read(self, sha: str) -> bytes:
        try:
            data = self._file(sha).read_bytes()
        except OSError:
            raise Damaged("The file of this version is gone.") from None
        if _sha(data) != sha:
            raise Damaged("This version is damaged, so it is not used. Choose another one.")
        return data

    def _sweep(self, s) -> None:  # noqa: ANN001
        """Files that no version uses any more."""
        used = set(s.scalars(select(SaveVersion.sha256))) | set(s.scalars(select(SaveVersion.thumb)))
        for p in (self.root / "files").glob("??/*"):
            if SHA.fullmatch(p.name) and p.name not in used:
                p.unlink(missing_ok=True)

    # ------------------------------------------------------------- versions
    @staticmethod
    def release(g: Game) -> str | None:
        """The exact files of a game as one fingerprint. The save disks are not part of it."""
        media = [m for m in g.media if m.storage == "local" and not m.missing and (m.info or {}).get("role") != "save"]
        shas = sorted(filter(None, (media_sha256(m) for m in media)))
        return _sha("\n".join(shas).encode()) if shas and len(shas) == len(media) else None

    def _rows(self, s, pid: int, game_id: int, kind: str | None = None, slot: str | None = None):  # noqa: ANN001, ANN202
        q = select(SaveVersion).where(SaveVersion.profile_id == pid, SaveVersion.game_id == game_id)
        if kind:
            q = q.where(SaveVersion.kind == kind)
        if slot is not None:
            q = q.where(SaveVersion.slot == slot)
        return list(s.scalars(q.order_by(SaveVersion.at.desc(), SaveVersion.id.desc())))

    def add(
        self,
        pid: int,
        game_id: int,
        kind: str,
        data: bytes,
        *,
        slot: str = "",
        current: bool = True,
        made: str = "manual",
        fmt: str = "state",
        core: str = "",
        device: str = "",
        at: datetime | None = None,
        thumb: bytes | None = None,
        release: str | None = None,
    ) -> int:
        """Keep these contents as the newest version. The same contents again are not a new version."""
        sha = self._store(data)
        pic = self._store(thumb) if thumb else None
        with self.sf() as s:
            g = s.get(Game, game_id)
            if g is None:
                raise VaultError("That game is not in the library.")
            rows = self._rows(s, pid, game_id, kind, slot)
            head = next((r for r in rows if r.current), None)
            row = head if head and head.sha256 == sha else None
            if row is None:
                row = SaveVersion(
                    profile_id=pid,
                    game_id=game_id,
                    title=g.title,
                    kind=kind,
                    slot=slot,
                    sha256=sha,
                    size=len(data),
                    format=fmt,
                    release=release,
                    core=core,
                    device=device,
                    made=made,
                    parent=head.sha256 if head and current else None,
                    current=current,
                    at=at or datetime.now(UTC),
                )
                s.add(row)
                if current and head:
                    head.current = False
            elif made == "manual":
                row.made = "manual"
            row.thumb = pic or row.thumb
            s.flush()
            for old in [
                r
                for r in self._rows(s, pid, game_id, kind, slot)
                if r.made == "auto" and not r.current and not r.label and not r.conflict
            ][KEEP_AUTO:]:
                s.delete(old)
            s.commit()
            self._sweep(s)
            return row.id

    # ------------------------------------------------------- browser player
    def _live(self, pid: int, game_id: int) -> tuple[Path, Path, Path]:
        folder = self.c.settings.data_path / "savestates" / ("" if pid == DEFAULT else f"p{pid}")
        return folder / f"{game_id}.state", folder / f"{game_id}.json", folder / f"{game_id}.png"

    def adopt(self, pid: int, game_id: int) -> None:
        """The save in use, and the one before it, made before versions existed (or by an older app)."""
        state, meta, thumb = self._live(pid, game_id)
        with self.sf() as s:
            rows = self._rows(s, pid, game_id, "state")
            head = next((r.sha256 for r in rows if r.current), None)
            first = not rows
        for p, now in ([(state.with_name(f"{game_id}.prev.state"), False)] if first else []) + [(state, True)]:
            if not p.is_file():
                continue
            data = p.read_bytes()
            if not data or _sha(data) == head:
                continue
            try:
                info = json.loads(p.with_suffix(".json").read_text())
            except (OSError, ValueError):
                info = {}
            pic = p.with_suffix(".png")
            self.add(
                pid,
                game_id,
                "state",
                data,
                current=now,
                made=str(info.get("kind") or "manual"),
                core=str(info.get("core") or ""),
                device=str(info.get("device") or ""),
                release=info.get("release"),
                at=datetime.fromtimestamp(info.get("savedAt") or p.stat().st_mtime, UTC),
                thumb=pic.read_bytes() if pic.is_file() else None,
            )

    def save_state(self, game_id: int, data: bytes, device: str, core: str, made: str) -> None:
        """A save from the browser player: kept as a version, then made the one in use."""
        pid = profile_id()
        self.adopt(pid, game_id)
        with self.sf() as s:
            g = s.get(Game, game_id)
            release = self.release(g) if g else None
            s.commit()
        self.add(pid, game_id, "state", data, device=device, core=core, made=made, release=release)
        self._use_state(
            pid, game_id, data, {"savedAt": time.time(), "device": device, "core": core, "kind": made, "release": release}, None
        )

    def _use_state(self, pid: int, game_id: int, data: bytes, info: dict[str, Any], thumb: bytes | None) -> None:
        state, meta, pic = self._live(pid, game_id)
        state.parent.mkdir(parents=True, exist_ok=True)
        for p in (state, meta, pic):  # an older app still finds the save before this one
            if p.is_file():
                shutil.copyfile(p, p.with_name(p.stem + ".prev" + p.suffix))
        write_checked(state, data)
        write_checked(meta, json.dumps(info).encode())
        pic.unlink(missing_ok=True)
        if thumb:
            write_checked(pic, thumb)

    def set_thumb(self, game_id: int, png: bytes) -> None:
        with self.sf() as s:
            row = next((r for r in self._rows(s, profile_id(), game_id, "state") if r.current), None)
            if row is not None:
                row.thumb, row.synced = self._store(png), False
                s.commit()

    def forget_state(self, game_id: int) -> None:
        """Starting fresh: nothing to continue from, but the versions stay."""
        pid = profile_id()
        self.adopt(pid, game_id)
        with self.sf() as s:
            for r in self._rows(s, pid, game_id, "state"):
                r.current = False
            s.commit()
        for p in self._live(pid, game_id):
            p.unlink(missing_ok=True)

    def fits(self, game_id: int, release: str | None) -> bool | None:
        """Was the save made with the files the game has now? None: not known (an old save)."""
        with self.sf() as s:
            g = s.get(Game, game_id)
            now = self.release(g) if g else None
            s.commit()
        return None if not release or not now else release == now

    # ---------------------------------------------------------------- disks
    def _disk_free(self, volume_root: str, path: str) -> None:
        full = f"/{volume_root}/{path}".casefold()
        name = path.rpartition("/")[2].casefold()
        for d in self.c.device.drive_list:
            inside = (d.image_file or "").replace("\\", "/").casefold()
            if inside and (inside == full or inside.rpartition("/")[2] == name):
                raise VaultError(
                    f"This disk is in drive {d.id.upper()}. The C64 may not have written everything yet. "
                    "Eject it, wait until the light is off, then try again."
                )

    def _location(self, location_id: int, game_id: int) -> dict[str, Any]:
        loc = next((x for x in self.c.platform.locations(game_id) if x["id"] == location_id and x["role"] == "save"), None)
        if loc is None:
            raise LookupError("That save disk is not there.")
        if not loc["available"]:
            raise VaultError("That storage is not connected right now.")
        return loc

    async def keep_disk(self, game_id: int, location_id: int, source: str = "ui", label: str | None = None) -> dict[str, Any]:
        """Copy a save disk from the C64's storage into the vault. Read twice: a disk that is still changing is refused."""
        pid = profile_id()
        loc = self._location(location_id, game_id)
        vol = await self.c.platform.volume(loc["volumeId"], sure=True)
        fmt = loc["path"].rpartition(".")[2].lower()
        async with (
            self._lock,
            self.c.audit.action(source, "vault.keep_disk", None, {"game": game_id}) as rec,
            self.c.device.coordinator.use("copying a save disk", source),
        ):
            if self.c.device.caps.usable("driveStatus") and self.c.device.connected:
                await self.c.device.refresh_drives()
            self._disk_free(vol.root, loc["path"])
            try:
                first = await vol.read(loc["path"])
                await asyncio.sleep(self.PAUSE)
                again = await vol.read(loc["path"])
            except (StorageError, OSError) as exc:
                raise VaultError(f"The disk could not be read ({exc}). Nothing was changed.") from exc
            if first != again:
                raise VaultError("The disk changed while it was read. Wait until nothing uses it, then try again.")
            if len(first) not in DISK_SIZES.get(fmt, (len(first),)):
                raise VaultError(f"The disk has {len(first):,} bytes. That is no complete {fmt.upper()}, so it was not kept.")
            try:
                listing = disk_summary(first, fmt)
            except (ValueError, IndexError) as exc:
                raise VaultError("The disk can't be read as a C64 disk, so it was not kept.") from exc
            slot = f"{loc['volumeId']}:{loc['path'].casefold()}"
            with self.sf() as s:
                release = self.release(s.get(Game, game_id))
                s.commit()
            vid = await asyncio.to_thread(
                self.add, pid, game_id, "disk", first, slot=slot, fmt=fmt, device=loc["volume"], release=release
            )
            if label:
                self.change(vid, label)
            rec.set_response({"version": vid, "files": len(listing["files"])})
        await self.sync_quietly(pid)
        return self.version(vid)

    async def _new_disk(self, vol, folder: str, name: str, fmt: str, data: bytes, game_id: int, volume_id: int) -> dict[str, Any]:  # noqa: ANN001
        self.c.platform.need_writes()
        folder = clean_path(folder, vol.device_names)
        vol.check_writable(folder)
        base = device_name(name)[:80].rstrip(". ")
        path = ""
        for n in range(1, 100):
            path = f"{folder}/{base}{'' if n == 1 else f' {n}'}.{fmt}"
            if await vol.find(path) is None:
                break
        else:
            raise VaultError("There are too many copies with that name.")
        await vol.ensure_folder(folder)
        await vol.write(path, data)
        if _sha(await vol.read(path)) != _sha(data):
            raise VaultError(f"{path} was not written correctly. Don't use it. The original is unchanged.")
        loc = self.c.platform.remember_save(volume_id, path, len(data), _sha(data), game_id)
        self.c.platform.list_again(volume_id)
        return {"locationId": loc, "path": path, "volume": vol.label}

    async def working_copy(self, game_id: int, media_id: int, volume_id: int, folder: str, source: str = "ui") -> dict[str, Any]:
        """A writable copy of a game's disk on the C64's storage, for games that save on their own disk."""
        with self.sf() as s:
            m = s.get(Media, media_id)
            if m is None or m.game_id != game_id or m.missing or m.storage != "local":
                raise LookupError("That disk is not on this computer.")
            path, fmt, title, label = Path(m.path), m.format.lower(), m.game.title, m.label
        if fmt not in DISK_SIZES:
            raise VaultError(f"The C64 can't write to a {fmt.upper()}, so a working copy would not help.")
        data = await asyncio.to_thread(path.read_bytes)
        vol = await self.c.platform.volume(volume_id, sure=True)
        if vol.kind not in ("ultimate", "simulator"):
            raise VaultError("A working copy must be on the C64's own storage.")
        async with (
            self._lock,
            self.c.audit.action(source, "vault.working_copy", None, {"game": game_id}) as rec,
            self.c.device.coordinator.use("making a working copy", source),
        ):
            out = await self._new_disk(
                vol, folder, f"{title} {label or ''} my copy".replace("  ", " "), fmt, data, game_id, volume_id
            )
            if await asyncio.to_thread(path.read_bytes) != data:
                raise VaultError("The original file changed meanwhile. Check it before you play.")
            rec.set_response({"path": out["path"]})
        self.c.launcher.refresh_disks()
        return out

    # ------------------------------------------------------------- the list
    def _own(self, s, version_id: int) -> SaveVersion:  # noqa: ANN001
        r = s.get(SaveVersion, version_id)
        if r is None or r.profile_id != profile_id():  # somebody else's save is not even confirmed to exist
            raise LookupError("That version is not there.")
        return r

    @staticmethod
    def _dict(r: SaveVersion) -> dict[str, Any]:
        return {
            "id": r.id,
            "gameId": r.game_id,
            "title": r.title,
            "kind": r.kind,
            "size": r.size,
            "format": r.format,
            "device": r.device,
            "made": r.made,
            "label": r.label,
            "current": r.current,
            "conflict": r.conflict,
            "synced": r.synced,
            "at": _iso(r.at),
            "slot": r.slot,
            "sha256": r.sha256,
            "thumb": f"/api/vault/versions/{r.id}/thumb" if r.thumb else None,
        }

    def version(self, version_id: int) -> dict[str, Any]:
        with self.sf() as s:
            return self._dict(self._own(s, version_id))

    def file(self, version_id: int, thumb: bool = False) -> tuple[bytes, str]:
        with self.sf() as s:
            r = self._own(s, version_id)
            sha, name = (r.thumb if thumb else r.sha256), f"{device_name(r.title)[:60]} {r.at:%Y-%m-%d %H%M}.{r.format}"
        if not sha:
            raise LookupError("There is no picture.")
        return self.read(sha), name

    def change(self, version_id: int, label: str | None) -> dict[str, Any]:
        with self.sf() as s:
            r = self._own(s, version_id)
            r.label = (label or "").strip()[:100] or None
            s.commit()
            return self._dict(r)

    def delete(self, version_id: int) -> None:
        with self.sf() as s:
            r = self._own(s, version_id)
            if r.current and r.kind == "state":
                raise VaultError("This is the save in use. Choose another one first, or start fresh in the player.")
            s.delete(r)
            s.commit()
            self._sweep(s)

    def of_game(self, game_id: int) -> dict[str, Any]:
        pid = profile_id()
        self.adopt(pid, game_id)
        with self.sf() as s:
            rows = self._rows(s, pid, game_id)
            g = s.get(Game, game_id)
            if g is None:
                raise LookupError("game not found")
            now = self.release(g)
            out = [{**self._dict(r), "fits": None if not r.release or not now else r.release == now} for r in rows]
            kinds = self._kinds(g)
            sizes = {r.sha256: r.size for r in rows}
            s.commit()
        disks = [
            {"id": x["id"], "path": x["path"], "volume": x["volume"], "available": x["available"]}
            for x in self.c.platform.locations(game_id)
            if x["role"] == "save"
        ]
        return {"versions": out, "kinds": kinds, "disks": disks, "bytes": sum(sizes.values()), "keepAuto": KEEP_AUTO}

    def _kinds(self, g: Game) -> list[dict[str, Any]]:
        """The ways this game can keep progress, and which of them the app looks after."""
        fmts = {m.format.lower() for m in g.media if not m.missing}
        web = bool(fmts & {"d64", "d71", "d81", "g64", "prg", "p00", "crt", "t64", "tap"})
        out = [
            {
                "kind": "state",
                "name": "Browser player",
                "kept": web,
                "text": "Saves the whole game at any moment. The app keeps each version. It works only in the browser player."
                if web
                else "This file can't be played in the browser.",
            }
        ]
        if fmts & DISK_FORMATS:
            out.append(
                {
                    "kind": "disk",
                    "name": "Save disk",
                    "kept": True,
                    "text": "If the game can save to disk, give it a save disk or a "
                    "working copy on the C64's storage. Eject the disk, then keep a version of it here.",
                }
            )
        for m in (m for m in g.media if m.format.lower() == "crt" and not m.missing):
            k = cartridge_kind(m.path)
            out.append(
                {
                    "kind": "cartridge",
                    "name": "Cartridge",
                    "kept": False,
                    "text": (f"This is a {CARTRIDGE_SAVES[k]} cartridge. " if k in CARTRIDGE_SAVES else "")
                    + "Some cartridges keep progress in their own memory. The app can't copy that. If the game saves, use the "
                    "C64's own menu to store the cartridge before you switch it off.",
                }
            )
            break
        if "tap" in fmts or "t64" in fmts:
            out.append(
                {"kind": "tape", "name": "Tape", "kept": False, "text": "The app can't record a tape that the game saves to."}
            )
        out.append(
            {
                "kind": "real",
                "name": "Real C64",
                "kept": False,
                "text": "A real C64 can't save a game at any moment. Only what "
                "the game itself writes to a disk, tape or cartridge is kept.",
            }
        )
        return out

    # -------------------------------------------------------------- restore
    def preview(self, version_id: int) -> dict[str, Any]:
        with self.sf() as s:
            r = self._own(s, version_id)
            v, now = (
                self._dict(r),
                next((x for x in self._rows(s, r.profile_id, r.game_id or 0, r.kind, r.slot) if x.current), None),
            )
            now_sha, now_at, release, sha, gid = now and now.sha256, now and now.at, r.release, r.sha256, r.game_id
        data = self.read(sha)
        out: dict[str, Any] = {
            "version": v,
            "same": now_sha == sha,
            "currentAt": _iso(now_at),
            "fits": self.fits(gid, release) if gid else None,
        }
        if v["kind"] == "disk":
            files = disk_summary(data, v["format"])["files"]
            old = disk_summary(self.read(now_sha), v["format"])["files"] if now_sha and now_sha != sha else files
            names, before = {f["name"] for f in files}, {f["name"] for f in old}
            out |= {
                "files": files,
                "back": sorted(names - before),
                "gone": sorted(before - names),
                "text": "A new disk is made on the C64's storage. The disk that is there stays as it is.",
            }
        else:
            out["text"] = "The save in use is kept as a version first, so you can go back."
        if out["fits"] is False and v["kind"] == "disk":
            out["text"] += " This disk was made with other files of the game. It may not work with the ones you have now."
        elif out["fits"] is False:
            out["text"] = "This save was made with other files of the game. It would probably crash, so it is refused."
        return out

    async def restore(self, version_id: int, source: str = "ui") -> dict[str, Any]:
        plan = await asyncio.to_thread(self.preview, version_id)
        if plan["fits"] is False and plan["version"]["kind"] == "state":
            raise VaultError(plan["text"])
        with self.sf() as s:
            r = self._own(s, version_id)
            sha, thumb, kind, pid, gid = r.sha256, r.thumb, r.kind, r.profile_id, r.game_id
            info = {
                "savedAt": r.at.replace(tzinfo=UTC).timestamp(),
                "device": r.device,
                "core": r.core,
                "kind": r.made,
                "release": r.release,
            }
            fmt, slot, title, at = r.format, r.slot, r.title, r.at
        if gid is None:
            raise VaultError("The game of this save is no longer in the library.")
        data = self.read(sha)
        if kind == "disk":
            if not slot:  # it came from another computer
                home = await self.c.platform.home_volume()
                slot = f"{home[0]}:{home[1]}/x"
            vid, _, path = slot.partition(":")
            vol = await self.c.platform.volume(int(vid), sure=True)
            folder = path.rpartition("/")[0]
            with self.sf() as s:  # the real spelling of the folder
                spelled = s.scalar(
                    select(MediaLocation.path).where(MediaLocation.volume_id == int(vid), MediaLocation.path_key == path)
                )
                folder = (spelled or path).rpartition("/")[0] or folder
            async with (
                self._lock,
                self.c.audit.action(source, "vault.restore_disk", None, {"game": gid}) as rec,
                self.c.device.coordinator.use("putting a save disk back", source),
            ):
                out = await self._new_disk(vol, folder, f"{title} restored {at:%Y-%m-%d}", fmt, data, gid, int(vid))
                rec.set_response({"path": out["path"]})
            self.c.launcher.refresh_disks()
            return {"ok": True, "kind": kind, **out}
        async with self._lock, self.c.audit.action(source, "vault.restore_state", None, {"game": gid}):
            self.adopt(pid, gid)
            pic = None
            if thumb:
                try:
                    pic = self.read(thumb)
                except Damaged:
                    pic = None
            await asyncio.to_thread(self._use_state, pid, gid, data, info, pic)
            with self.sf() as s:
                back = None
                for x in self._rows(s, pid, gid, "state"):
                    if x.current and x.id != version_id:
                        back = x.id
                    x.current = x.id == version_id
                    if x.current:
                        x.conflict = False
                s.commit()
        return {"ok": True, "kind": kind, "undo": back}

    def overview(self) -> dict[str, Any]:
        pid = profile_id()
        with self.sf() as s:
            per = {}
            for r in s.scalars(select(SaveVersion).where(SaveVersion.profile_id == pid)):
                x = per.setdefault(r.game_id, {"gameId": r.game_id, "title": r.title, "versions": 0, "files": {}})
                x["versions"] += 1
                x["files"][r.sha256] = r.size
            games = sorted(({**x, "bytes": sum(x.pop("files").values())} for x in per.values()), key=lambda x: -x["bytes"])
            former = [{"id": f.id, "name": f.name, "versions": self._count(s, f.id)} for f in s.scalars(select(FormerProfile))]
            waiting = s.scalar(
                select(func.count()).select_from(SaveVersion).where(SaveVersion.profile_id == pid, SaveVersion.synced.is_(False))
            )
            conflicts = [
                self._dict(r)
                for r in s.scalars(select(SaveVersion).where(SaveVersion.profile_id == pid, SaveVersion.conflict.is_(True)))
            ]
        used = sum(p.stat().st_size for p in (self.root / "files").glob("??/*") if p.is_file())
        folder = self._folders().get(str(pid))
        return {
            "games": games,
            "bytes": used,
            "free": self.free(),
            "former": [f for f in former if f["versions"]],
            "sync": {
                "folder": folder,
                "waiting": waiting if folder else 0,
                "conflicts": conflicts,
                "there": bool(folder and Path(folder).is_dir()),
                "last": self.last_sync.get(pid),
            },
        }

    # ------------------------------------------------------- removed people
    def _count(self, s, pid: int) -> int:  # noqa: ANN001
        n = s.scalar(select(func.count()).select_from(SaveVersion).where(SaveVersion.profile_id == pid)) or 0
        folder = self.c.settings.data_path / "savestates" / f"p{pid}"
        return n + (0 if n else len(list(folder.glob("*[0-9].state"))) if folder.is_dir() else 0)

    def take_over(self, former_id: int) -> int:
        """Give a removed person's saves to who is playing now, as versions. Nothing in use changes."""
        with self.sf() as s:
            if s.get(FormerProfile, former_id) is None:
                raise LookupError("That person is not in the list.")
            games = set(s.scalars(select(Game.id)))
        folder = self.c.settings.data_path / "savestates" / f"p{former_id}"
        for p in folder.glob("*.state") if folder.is_dir() else []:
            if p.stem.isdigit() and int(p.stem) in games:
                self.adopt(former_id, int(p.stem))
        with self.sf() as s:
            rows = list(s.scalars(select(SaveVersion).where(SaveVersion.profile_id == former_id)))
            for r in rows:
                r.profile_id, r.current, r.synced, r.made = profile_id(), False, False, "manual"
            for loc in s.scalars(select(MediaLocation).where(MediaLocation.profile_id == former_id)):
                loc.profile_id = profile_id()
            s.commit()
            return len(rows)

    # -------------------------------------------------------- synced folder
    @property
    def _folders_file(self) -> Path:
        return self.root / "folders.json"

    def _folders(self) -> dict[str, str]:
        try:
            return {str(k): str(v) for k, v in json.loads(self._folders_file.read_text(encoding="utf-8")).items()}
        except (OSError, ValueError, AttributeError):
            return {}

    def set_folder(self, folder: str | None) -> None:
        """Off until a person chooses a folder. The app only writes there; whoever looks after the folder does the uploading."""
        all_, pid = self._folders(), str(profile_id())
        if not folder:
            all_.pop(pid, None)
        else:
            path = Path(folder.strip())
            if not path.is_absolute() or not path.is_dir():
                raise VaultError("Choose a folder that exists, with its whole path.")
            path, data = path.resolve(), self.c.settings.data_path.resolve()
            if path == data or data in path.parents or path in data.parents:
                raise VaultError("Choose a folder outside the app's own data.")
            if any(Path(v) == path for k, v in all_.items() if k != pid):
                raise VaultError("Another person uses that folder. Each person needs their own, so saves don't get mixed.")
            probe = path / f".retropilot-{time.monotonic_ns()}"
            try:
                probe.write_bytes(b"ok")
                probe.unlink()
            except OSError as exc:
                raise VaultError("The app can't write in that folder.") from exc
            if all_.get(pid) != str(path):
                with self.sf() as s:
                    for r in s.scalars(select(SaveVersion).where(SaveVersion.profile_id == int(pid))):
                        r.synced = False
                    s.commit()
            all_[pid] = str(path)
        write_checked(self._folders_file, json.dumps(all_).encode())

    def sync_soon(self) -> None:
        pid = profile_id()
        if str(pid) in self._folders():
            task = asyncio.get_running_loop().create_task(self.sync_quietly(pid))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def sync_quietly(self, pid: int | None = None) -> None:
        for p in [pid] if pid else [int(k) for k in self._folders()]:
            try:
                await self.sync(p)
            except Exception as exc:  # noqa: BLE001 - the folder may be away; the versions wait
                log.info("saves wait for their folder: %s", exc)

    async def sync(self, pid: int | None = None) -> dict[str, Any]:
        pid = pid or profile_id()
        folder = self._folders().get(str(pid))
        if not folder:
            return {"on": False}
        out = await asyncio.to_thread(self._sync, pid, Path(folder))
        self.last_sync[pid] = {**out, "at": _iso(datetime.now(UTC))}
        return {"on": True, **out}

    def _sync(self, pid: int, folder: Path) -> dict[str, Any]:
        """Every version is its own file that never changes, so two computers never write the same one."""
        with self.sf() as s:
            waiting = [
                r.id for r in s.scalars(select(SaveVersion).where(SaveVersion.profile_id == pid, SaveVersion.synced.is_(False)))
            ]
        if not folder.is_dir():
            return {"sent": 0, "received": 0, "waiting": len(waiting), "message": "The folder is not there now. The saves wait."}
        sent = received = conflicts = skipped = 0
        problems: list[str] = []
        for rid in waiting:
            with self.sf() as s:
                r = s.get(SaveVersion, rid)
                if r is None:
                    continue
                try:
                    data = self.read(r.sha256)
                    if shutil.disk_usage(folder).free < len(data) + SPARE:
                        problems.append("The folder's disk is almost full.")
                        break
                    note = {
                        "v": 1,
                        "sha256": r.sha256,
                        "size": r.size,
                        "kind": r.kind,
                        "format": r.format,
                        "title": r.title,
                        "core": r.core,
                        "release": r.release,
                        "parent": r.parent,
                        "made": r.made,
                        "label": r.label,
                        "device": r.device,
                        "at": _iso(r.at),
                    }
                    write_checked(folder / f"{r.sha256}.{r.format}", data)
                    write_checked(folder / f"{r.sha256}.json", json.dumps(note, indent=1).encode())
                except (OSError, VaultError) as exc:
                    problems.append(str(exc)[:120])
                    continue
                r.synced = True
                sent += 1
                s.commit()
        for p in sorted(folder.glob("*.json"))[:5000]:
            got = self._receive(pid, folder, p)
            received += got in ("new", "conflict")
            conflicts += got == "conflict"
            skipped += got == "unknown"
            if got == "damaged":
                problems.append(f"{p.stem[:12]} is damaged or not complete yet.")
        return {
            "sent": sent,
            "received": received,
            "conflicts": conflicts,
            "otherGames": skipped,
            "waiting": len(waiting) - sent,
            "problems": problems[:5],
        }

    def _receive(self, pid: int, folder: Path, note: Path) -> str:
        """A version that another computer put there. Its text is only data: the file is found by its checksum alone."""
        if not SHA.fullmatch(note.stem):
            return "other"
        with self.sf() as s:
            if s.scalar(select(SaveVersion.id).where(SaveVersion.profile_id == pid, SaveVersion.sha256 == note.stem)):
                return "have"
        try:
            if note.stat().st_size > 20_000:
                return "damaged"
            n = json.loads(note.read_text(encoding="utf-8"))
            kind, fmt = n["kind"], n["format"]
            if n["sha256"] != note.stem or (kind, fmt) != ("state", "state") and not (kind == "disk" and fmt in DISK_SIZES):
                return "damaged"
            blob = folder / f"{note.stem}.{fmt}"
            if blob.stat().st_size > MAX_SAVE:
                return "damaged"
            data = blob.read_bytes()
            at = min(datetime.fromisoformat(str(n["at"])), datetime.now(UTC))
        except (OSError, ValueError, KeyError, TypeError):
            return "damaged"
        release = n.get("release")
        if _sha(data) != note.stem or not isinstance(release, str) or not SHA.fullmatch(release):
            return "damaged" if _sha(data) != note.stem else "unknown"
        with self.sf() as s:
            gid = next((g.id for g in s.scalars(select(Game)) if g.media and self._cached_release(g) == release), None)
            if gid is None:
                return "unknown"
            heads = [r for r in self._rows(s, pid, gid, kind) if r.current]
            head = heads[0] if heads else None
        self._store(data)
        parent = n.get("parent") if isinstance(n.get("parent"), str) else None
        follows = head is None or self._follows(folder, parent, head.sha256)
        behind = head is not None and not follows and self._follows(folder, head.parent, note.stem)
        use = follows and kind == "state"
        if use:
            self.adopt(pid, gid)
        with self.sf() as s:
            for r in self._rows(s, pid, gid, "state") if use else []:
                r.current = False
            s.add(
                SaveVersion(
                    profile_id=pid,
                    game_id=gid,
                    title=s.get(Game, gid).title,
                    kind=kind,
                    format=fmt,
                    sha256=note.stem,
                    slot=head.slot if head and kind == "disk" else "",
                    size=len(data),
                    release=release,
                    core=str(n.get("core") or "")[:60],
                    device=str(n.get("device") or "")[:60],
                    made="auto" if n.get("made") == "auto" else "manual",
                    label=str(n.get("label") or "")[:100] or None,
                    parent=parent,
                    current=use,
                    conflict=not follows and not behind,
                    synced=True,
                    at=at,
                )
            )
            s.commit()
        if use:
            self._use_state(
                pid,
                gid,
                data,
                {
                    "savedAt": at.timestamp(),
                    "device": str(n.get("device") or "")[:60],
                    "core": "",
                    "kind": "manual",
                    "release": release,
                },
                None,
            )
        return "new" if follows or behind else "conflict"

    def _cached_release(self, g: Game) -> str | None:
        """Without reading files: a game whose files have no fingerprint yet is matched later."""
        if any(not (m.info or {}).get("sha256") for m in g.media if not m.missing):
            return None
        return self.release(g)

    def _follows(self, folder: Path, parent: Any, wanted: str) -> bool:
        """Does the chain of earlier versions lead to this one?"""
        for _ in range(500):
            if parent == wanted:
                return True
            if not isinstance(parent, str) or not SHA.fullmatch(parent):
                return False
            with self.sf() as s:
                known = s.scalar(select(SaveVersion).where(SaveVersion.sha256 == parent, SaveVersion.parent.is_not(None)))
                nxt = known.parent if known else None
            if nxt is None:
                try:
                    nxt = json.loads((folder / f"{parent}.json").read_text(encoding="utf-8")).get("parent")
                except (OSError, ValueError, AttributeError):
                    return False
            parent = nxt
        return False


def attach(container) -> Vault:  # noqa: ANN001
    return Vault(container)
