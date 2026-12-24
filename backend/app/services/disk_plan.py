"""Games on more than one disk: what belongs in drive A and B, remembered per C64, person and game.

Drive A always gets the disk the game starts from. For drive B a person can choose another disk of the game (for titles
that read from two drives) or a save disk. Nothing is inserted until it is asked for.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select

from app.models.db import Game, Media
from app.profiles import profile_id

from .storage import StorageError

NEEDS = {"d64": ("1541", "1571"), "g64": ("1541", "1571"), "d71": ("1571",), "g71": ("1571",), "d81": ("1581",)}


class DiskPlans:
    def __init__(self, container):  # noqa: ANN001
        self.c = container

    @property
    def _file(self):  # noqa: ANN202
        return self.c.settings.data_path / "disk-plans.json"

    def _load(self) -> dict[str, Any]:
        try:
            d = json.loads(self._file.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _key(self, game_id: int) -> str:
        with self.c.sf() as s:
            face = self.c.platform.ultimate_interface(s)
            machine = face.machine_id if face else 0
            s.commit()
        return f"{machine}|{profile_id()}|{game_id}"

    def get(self, game_id: int) -> dict[str, Any]:
        with self.c.sf() as s:
            game = s.get(Game, game_id)
            if game is None:
                raise StorageError("There is no such game.")
            title = game.title
            media = [m for m in s.scalars(select(Media).where(Media.game_id == game_id).order_by(Media.disk_number, Media.id))
                     if m.format in NEEDS and not m.missing]
            choices = [{"kind": "disk", "id": m.id, "label": f"Disk {m.disk_number}" + (
                        f", {m.label}" if m.label and m.label != f"Disk {m.disk_number}" else ""),
                        "format": m.format, "number": m.disk_number} for m in media]
        disks = len(choices)
        for loc in self.c.platform.locations(game_id):
            fmt = loc["path"].rpartition(".")[2].lower()
            if loc["role"] == "save" and loc["available"] and loc["kind"] in ("ultimate", "simulator") and fmt in NEEDS:
                choices.append({"kind": "save", "id": loc["id"], "label": loc["path"].rpartition("/")[2], "format": fmt,
                                "number": None})
        drives = {d.id: d for d in self.c.device.drive_list if d.id in ("a", "b")}
        saved = self._load().get(self._key(game_id))
        chosen = next((x for x in choices if saved and (x["kind"], x["id"]) == (saved.get("kind"), saved.get("id"))), None)
        problems = []
        if saved and chosen is None:
            problems.append("The disk chosen for drive B is not there any more.")
        if "b" not in drives and choices:
            problems.append("This C64 has one drive here. Change disks with Next disk when the game asks.")
        if chosen and "b" in drives and drives["b"].type and drives["b"].type not in NEEDS[chosen["format"]]:
            problems.append(f"Drive B is a {drives['b'].type}; "
                            f"a {chosen['format'].upper()} needs a {NEEDS[chosen['format']][0]}.")
        return {"gameId": game_id, "title": title, "disks": disks, "choices": choices, "driveB": chosen, "problems": problems,
                "ready": bool(chosen) and not problems,
                "now": {i: d.image_file for i, d in drives.items()}}

    def choose(self, game_id: int, kind: str | None, item_id: int | None) -> dict[str, Any]:
        plan = self.get(game_id)
        if kind and not any((x["kind"], x["id"]) == (kind, item_id) for x in plan["choices"]):
            raise StorageError("That is not a disk of this game.")
        saved, key = self._load(), self._key(game_id)
        if kind:
            saved[key] = {"kind": kind, "id": item_id}
        else:
            saved.pop(key, None)
        part = self._file.with_suffix(".part")
        part.write_text(json.dumps(saved, indent=1), encoding="utf-8")
        part.replace(self._file)
        return self.get(game_id)

    async def insert(self, game_id: int, source: str) -> dict[str, Any]:
        """Put the chosen disk in drive B. Library disks are read-only, a save disk can be written."""
        plan = self.get(game_id)
        if not plan["ready"]:
            raise StorageError(" ".join(plan["problems"]) or "No disk was chosen for drive B.")
        b = plan["driveB"]
        if b["kind"] == "save":
            await self.c.platform.mount(b["id"], "b", source)
        else:
            with self.c.sf() as s:
                m = s.get(Media, b["id"])
                path, storage = m.path, m.storage
            what = {"drive": "b", "game": plan["title"], "disk": b["number"]}
            async with self.c.audit.action(source, "disks.plan", None, what) as rec, \
                    self.c.device.coordinator.use("inserting a disk in drive B", source):
                await self.c.launcher._mount(path, storage, "b")  # noqa: SLF001 - the launcher's own way to insert
                rec.set_response({"ok": True})
        return self.get(game_id)
