"""BASIC projects: text on this PC, in DATA_DIR/projects/<id>/. Building only turns text into a PRG; nothing is run here.

Four things that stay apart: the source, the built PRG, a title in the library (only when asked), and a program in the
C64's memory (only when asked; it is loaded, not started, but does replace what was in memory).
"""

from __future__ import annotations

import json
import re
import secrets
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.library import basic

from .storage import StorageError

MAX_SOURCE = 200_000
KEEP_VERSIONS = 30
SAMPLE = '10 PRINT "{clr}HELLO FROM AI STUDIO"\n20 FOR I=1 TO 15\n30 POKE 53280,I\n40 FOR T=1 TO 100:NEXT T\n50 NEXT I\n60 END\n'


class Studio:
    def __init__(self, container):  # noqa: ANN001
        self.c = container

    @property
    def root(self) -> Path:
        return self.c.settings.data_path / "projects"

    def _file(self, pid: str) -> Path:
        if not re.fullmatch(r"[a-f0-9]{12}", pid):
            raise StorageError("There is no such project.")
        return self.root / pid / "project.json"

    def _load(self, pid: str) -> dict[str, Any]:
        try:
            return json.loads(self._file(pid).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise StorageError("There is no such project.") from None

    def _store(self, doc: dict[str, Any]) -> None:
        f = self._file(doc["id"])
        f.parent.mkdir(parents=True, exist_ok=True)
        part = f.with_suffix(".part")
        part.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        part.replace(f)

    def list(self) -> list[dict[str, Any]]:
        out = []
        for f in self.root.glob("*/project.json") if self.root.is_dir() else []:
            try:
                d = self._load(f.parent.name)
                out.append({k: d[k] for k in ("id", "name", "updatedAt")})
            except (StorageError, KeyError):
                continue
        return sorted(out, key=lambda d: d["updatedAt"], reverse=True)

    def get(self, pid: str) -> dict[str, Any]:
        d = self._load(pid)
        return {**d, "history": [{"at": h["at"], "size": len(h["source"])} for h in d["history"]],
                "check": self.check(d["source"])}

    def version(self, pid: str, index: int) -> str:
        h = self._load(pid)["history"]
        if not 0 <= index < len(h):
            raise StorageError("There is no such version.")
        return h[index]["source"]

    def create(self, name: str, source: str | None = None) -> dict[str, Any]:
        source = SAMPLE if source is None else source
        self._check_text(name, source)
        now = datetime.now(UTC).isoformat(timespec="seconds")
        doc = {"id": secrets.token_hex(6), "kind": "c64-basic-project", "name": name.strip(), "language": "basic-v2",
               "source": source, "createdAt": now, "updatedAt": now, "history": [], "gameId": None}
        self._store(doc)
        return self.get(doc["id"])

    @staticmethod
    def _check_text(name: str, source: str) -> None:
        if not name.strip() or len(name) > 60:
            raise StorageError("Give the project a name of at most 60 characters.")
        if len(source) > MAX_SOURCE:
            raise StorageError("That program is too long.")

    def save(self, pid: str, name: str | None, source: str | None) -> dict[str, Any]:
        d = self._load(pid)
        self._check_text(d["name"] if name is None else name, source or "")
        now = datetime.now(UTC).isoformat(timespec="seconds")
        if source is not None and source != d["source"]:
            d["history"] = ([{"at": d["updatedAt"], "source": d["source"]}] + d["history"])[:KEEP_VERSIONS]
            d["source"] = source
        d["name"], d["updatedAt"] = (name or d["name"]).strip(), now
        self._store(d)
        return self.get(pid)

    def import_project(self, doc: Any) -> dict[str, Any]:
        if not isinstance(doc, dict) or doc.get("kind") != "c64-basic-project" or not isinstance(doc.get("source"), str):
            raise StorageError("That file is not a project from this console.")
        return self.create(str(doc.get("name") or "Imported"), doc["source"])

    @staticmethod
    def check(source: str) -> list[dict[str, Any]]:
        return [p.to_dict() for p in basic.check(source)]

    def build(self, pid: str) -> tuple[str, bytes]:
        d = self._load(pid)
        try:
            prg = basic.build(d["source"])
        except ValueError as exc:
            raise StorageError(str(exc)) from exc
        return (re.sub(r"[^A-Za-z0-9 _-]+", "", d["name"]).strip()[:16] or "program") + ".prg", prg

    async def to_library(self, pid: str) -> int:
        """Adds this build to the library, which is also how it is tried in the browser emulator."""
        name, prg = self.build(pid)
        d = self._load(pid)
        game_id = await self.c.imports.import_bytes(name, prg, title=d["name"], source="studio")
        d["gameId"] = game_id
        self._store(d)
        return game_id

    async def load_on_c64(self, pid: str, source: str = "ui") -> dict[str, Any]:
        name, prg = self.build(pid)
        path = self.root / pid / "build.prg"
        path.write_bytes(prg)
        async with self.c.audit.action(source, "studio.load", None, {"project": pid, "bytes": len(prg)}) as rec, \
                self.c.device.coordinator.use("loading a project", source):
            await self.c.device.runners.run("load_prg", local_path=path)
            rec.set_response({"ok": True})
        return {"ok": True, "file": name, "bytes": len(prg), "message": "Loaded. Type RUN on the C64 to start it."}
