"""💾 Backups of everything that is yours and can't be downloaded again.

* What: the library database (game list, ratings, profiles, achievements, collection, events you added…), Browser
  Play saves, imported games, screenshots, recordings, box art, recaps, problem reports and settings. Databases are
  copied with SQLite's online backup, so a backup taken while the console runs is consistent.
* Not included (they come back by themselves): the catalog download cache, product photos, magazine covers, logs.
  The magazine search index is big but rebuildable: it goes into the weekly "full" backup only.
* Where: ``BACKUP_DIR`` (default: Documents\\C64 Console Backups); the newest ``BACKUP_KEEP`` daily backups and the
  last 4 full ones are kept. Runs nightly from the 🔄 scheduler, or now from Settings.
* Note: settings.json holds your API keys — keep the backup folder private.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import sqlite3
import tempfile
import zipfile
import zlib
from datetime import datetime
from pathlib import Path
from typing import Any

from app.version import APP_NAME, PACKAGED

log = logging.getLogger("c64.backup")

FOLDERS = ("savestates", "imports", "screenshots", "recordings", "art", "recaps", "issues", "storage", "projects",
           "hardware-settings", "vault", "manuals", "course", "archive", "nfc-art")
FILES = ("settings.json", "recommendations.json", "nfc-cards.json", "disk-plans.json")
DATABASES = ("c64console.db", "manuals.db")
FULL_ONLY = ("magazines.db",)
FULL_KEEP = 4
MANIFEST = "checksums.json"


class BackupError(ValueError):
    pass


def default_dir() -> Path:
    return Path(os.path.expanduser("~")) / "Documents" / "C64 Console Backups"


class BackupService:
    def __init__(self, settings_provider):  # noqa: ANN001
        self._settings = settings_provider

    @property
    def data(self) -> Path:
        return Path(self._settings().data_path)

    @property
    def folder(self) -> Path:
        d = (self._settings().BACKUP_DIR or "").strip()
        return Path(d) if d else default_dir()

    def _db_copy(self, src: Path, dest: Path) -> None:
        """A consistent copy of a live SQLite database (WAL included)."""
        s, d = sqlite3.connect(f"file:{src}?mode=ro", uri=True), sqlite3.connect(dest)
        try:
            s.backup(d)
        finally:                                   # closed, not just committed: Windows locks open files
            d.close()
            s.close()

    def run(self, full: bool | None = None) -> dict[str, Any]:
        full = datetime.now().weekday() == 6 if full is None else full     # Sundays: also the magazine index
        if full is False and not self.backups(kind="full"):
            full = True                                                    # the first backup is a full one
        self.folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        name = f"c64-console-{stamp}{'-full' if full else ''}.zip"
        target = self.folder / name
        part = target.with_suffix(".part")
        files = 0
        with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for db in DATABASES + (FULL_ONLY if full else ()):
                src = self.data / db
                if src.exists():
                    copy = Path(tmp) / db
                    self._db_copy(src, copy)
                    z.write(copy, db)
                    files += 1
            for f in FILES:
                if (self.data / f).exists():
                    z.write(self.data / f, f)
                    files += 1
            for folder in FOLDERS:
                root = self.data / folder
                if not root.exists():
                    continue
                for p in root.rglob("*"):
                    if p.is_file():
                        z.write(p, p.relative_to(self.data).as_posix())
                        files += 1
            z.writestr("README.txt", f"{APP_NAME} backup\n\nTo restore: stop the console, then unzip into "
                                     f"{self.data if PACKAGED else 'backend/data'} (replacing the files there) "
                                     "and start it again.\n")
        try:
            sums = self._sums(part)
            with zipfile.ZipFile(part, "a", zipfile.ZIP_DEFLATED) as z:
                z.writestr(MANIFEST, json.dumps(sums, indent=0))
            self._verify(part)
        except (OSError, zipfile.BadZipFile, sqlite3.Error, BackupError) as exc:
            part.unlink(missing_ok=True)                       # nothing older is removed for a backup that failed
            raise BackupError(f"The backup could not be read back ({exc}). The earlier backups are kept.") from exc
        part.replace(target)
        removed = self._prune()
        size = round(target.stat().st_size / 1_048_576, 1)
        log.info("backup %s: %d files, %.1f MB", name, files, size)
        return {"backup": name, "files": files, "sizeMB": size, "full": full, "removed": removed,
                "folder": str(self.folder), "summary": f"{name} ({size} MB, {files} files)"}

    @staticmethod
    def _sums(path: Path) -> dict[str, str]:
        out = {}
        with zipfile.ZipFile(path) as z:
            for i in z.infolist():
                h = hashlib.sha256()
                with z.open(i) as f:                           # a damaged entry raises here
                    while chunk := f.read(1 << 20):
                        h.update(chunk)
                out[i.filename] = h.hexdigest()
        return out

    def _verify(self, path: Path) -> dict[str, Any]:
        """Every file against the list made with the backup, and the database asked whether it is whole."""
        sums = self._sums(path)
        with zipfile.ZipFile(path) as z:
            listed = json.loads(z.read(MANIFEST)) if MANIFEST in sums else None     # older backups have none
            if listed is not None:
                wrong = [n for n, sha in listed.items() if sums.get(n) != sha]
                if wrong:
                    raise BackupError(f"{len(wrong)} files are damaged or missing, for example {wrong[0]}")
            if DATABASES[0] not in sums:
                raise BackupError("the library is not in it")
            with tempfile.TemporaryDirectory() as tmp:
                db = Path(z.extract(DATABASES[0], tmp))
                con = sqlite3.connect(db)
                try:
                    if con.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                        raise BackupError("the library in it is damaged")
                    games = con.execute("SELECT count(*) FROM games").fetchone()[0]
                finally:
                    con.close()
        return {"files": len(sums) - (listed is not None), "games": games, "listed": listed is not None,
                "saves": sum(n.startswith(("savestates/", "vault/files/")) and not n.endswith((".json", ".png")) for n in sums)}

    def _path(self, name: str) -> Path:
        if name not in {b["name"] for b in self.backups()}:    # only names from our own list: never a path
            raise LookupError("That backup is not in the folder.")
        return self.folder / name

    def check(self, name: str) -> dict[str, Any]:
        path = self._path(name)
        try:
            return {"ok": True, **self._verify(path)}
        except (OSError, zipfile.BadZipFile, sqlite3.Error, ValueError, zlib.error) as exc:
            return {"ok": False, "problem": str(exc)}

    def restore(self, name: str) -> dict[str, Any]:
        """Into a new folder next to the data in use, which is not touched. Using it is a step for a person."""
        path, info = self._path(name), self.check(name)
        if not info["ok"]:
            raise BackupError(f"This backup is not complete: {info['problem']}. Choose another one.")
        home = self.data.resolve()
        with zipfile.ZipFile(path) as z:
            need = sum(i.file_size for i in z.infolist())
            if shutil.disk_usage(home.parent).free < need + 200 * 1024 * 1024:
                raise BackupError("There is too little free space to unpack this backup.")
            target = home.parent / f"{home.name}-restored-{datetime.now():%Y-%m-%d_%H%M%S}"
            part = target.with_name(target.name + ".part")
            part.mkdir()
            try:
                for i in z.infolist():
                    to = (part / i.filename).resolve()
                    if part.resolve() not in to.parents:
                        raise BackupError("The backup has a file with a path outside its folder.")
                    if i.is_dir() or i.filename in ("README.txt", MANIFEST):
                        continue
                    to.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(i) as src, open(to, "wb") as out:
                        shutil.copyfileobj(src, out)
                if MANIFEST in z.namelist():
                    for n, sha in json.loads(z.read(MANIFEST)).items():
                        if n != "README.txt" and hashlib.sha256((part / n).read_bytes()).hexdigest() != sha:
                            raise BackupError(f"{n} was not unpacked correctly")
                part.rename(target)
            except Exception:
                shutil.rmtree(part, ignore_errors=True)        # our own half-made folder
                raise
        return {"folder": str(target), "inUse": str(home), **info}

    def backups(self, kind: str | None = None) -> list[dict[str, Any]]:
        if not self.folder.exists():
            return []
        out = []
        for p in sorted(self.folder.glob("c64-console-*.zip"), reverse=True):
            is_full = p.stem.endswith("-full")
            if kind == "full" and not is_full:
                continue
            st = p.stat()
            out.append({"name": p.name, "sizeMB": round(st.st_size / 1_048_576, 1), "full": is_full,
                        "at": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="minutes")})
        return out

    def _prune(self) -> int:
        keep = max(1, int(self._settings().BACKUP_KEEP or 14))
        daily = [b for b in self.backups() if not b["full"]]
        full = [b for b in self.backups() if b["full"]]
        gone = daily[keep:] + full[FULL_KEEP:]
        for b in gone:
            (self.folder / b["name"]).unlink(missing_ok=True)
        return len(gone)

    def status(self) -> dict[str, Any]:
        items = self.backups()
        return {"folder": str(self.folder), "keep": int(self._settings().BACKUP_KEEP or 14), "backups": items,
                "totalMB": round(sum(b["sizeMB"] for b in items), 1)}
