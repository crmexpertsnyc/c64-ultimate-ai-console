"""Plain sentences about storage, understood without AI. Everything here answers or previews; the one action (loading a
project) asks first. A sentence that is not matched goes on to the normal command parser."""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select

from app.models.db import Game

from .launcher import library_id
from .storage import NeedsReset, StorageError

NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
ONLY = re.compile(r"(?i)(?:which|what|show|list)\b.*\bgames?\b.*\bonly on (?:my |the )?(cartridge|teensyrom|ultimate|c64|usb)\b")
SAVE_DISK = re.compile(r"(?i)\b(?:prepare|make|create)\b.*\bsave disk\b(?:.*\bfor (.+?))?[.?!]*$")
WHY = re.compile(r"(?i)\bwhy\b.*\bdisk (\w+)\b.*\b(?:won't|wont|doesn't|can't|cannot|not)\b.*\b(?:mount|insert|load)")
FAVORITES = re.compile(r"(?i)\b(?:preview|plan)\b.*\b(?:install|copy|sync)\w*\b.*\bfavou?rites\b")
LOAD = re.compile(r"(?i)^load (?:my |the )?(?:project\s*[“\"']?(.*?)[”\"']?|[“\"'](.+?)[”\"'] project)"
                  r"\s*without (?:running|starting)(?: it)?[.!]*$")


class StorageCommands:
    def __init__(self, container):  # noqa: ANN001
        self.c = container

    async def handle(self, text: str, source: str, confirm: bool) -> dict[str, Any] | None:
        """{"ok", "message", "data"?, "confirm"?} or None when the sentence is about something else."""
        text = text.strip().replace("’", "'")
        try:
            if m := ONLY.search(text):
                return self._only(m[1].lower())
            if m := SAVE_DISK.search(text):
                return self._save_disk(m[1])
            if m := WHY.search(text):
                word = m[1].lower()
                return self._why(int(word) if word.isdigit() else NUMBERS.get(word, 0))
            if FAVORITES.search(text):
                return await self._favorites()
            if m := LOAD.match(text):
                return await self._load((m[1] or m[2] or "").strip(), source, confirm)
        except StorageError as exc:
            return {"ok": False, "message": str(exc)}
        return None

    def _only(self, where: str) -> dict[str, Any]:
        cart = where in ("cartridge", "teensyrom")
        kinds = ["teensyrom"] if cart else ["ultimate", "simulator"]
        games = [g for k in kinds for g in self.c.platform.only_on(k)]
        place = "your cartridge" if cart else "the C64's own storage"
        if not games:
            return {"ok": True, "message": f"No game the console knows about is only on {place}.", "data": {"games": []}}
        return {"ok": True, "message": f"Only on {place}: " + ", ".join(g["title"] for g in games[:15]) + ".",
                "data": {"games": games}}

    def _game(self, name: str | None) -> dict[str, Any]:
        name = (name or "").strip()
        if not name or name.lower() in ("this game", "this", "it", "the current game"):
            s = self.c.launcher.session
            if not library_id(s.game_id):
                raise StorageError("Which game? Start one from your library, or say its name.")
            return {"id": s.game_id, "title": s.title}
        from app.library.repository import LibraryRepository
        with self.c.sf() as s:
            hits = LibraryRepository(s).find_best(name)
            if not hits:
                raise StorageError(f"“{name}” is not in your library.")
            if len(hits) > 1 and hits[0][1] - hits[1][1] < 0.05 and hits[0][0].title.lower() != name.lower():
                raise StorageError("Which one: " + ", ".join(g.title for g, _ in hits[:4]) + "?")
            return {"id": hits[0][0].id, "title": hits[0][0].title}

    def _save_disk(self, name: str | None) -> dict[str, Any]:
        g = self._game(name)
        return {"ok": True, "message": f"Open the page of {g['title']} and choose New save disk: you pick the name there and "
                                       "nothing is made before you confirm.", "data": {"navigate": f"/files?saveDisk={g['id']}"}}

    def _why(self, number: int) -> dict[str, Any]:
        s, dev = self.c.launcher.session, self.c.device
        if not s.game_id:
            return {"ok": True, "message": "No game is running, so there is no disk to insert. Start the game first."}
        why = []
        disk = next((d for d in s.disks if d["diskNumber"] == number), None)
        if disk is None:
            have = ", ".join(str(d["diskNumber"]) for d in s.disks) or "none"
            why.append(f"{s.title} has no disk {number} in your library (it has: {have}).")
        elif disk["storage"] == "local":
            from pathlib import Path
            if not Path(disk["path"]).is_file():
                why.append("Its file is missing on this PC.")
        if not dev.connected:
            why.append("The C64 is not connected.")
        elif not dev.caps.usable("mountDisk"):
            why.append("This firmware can't insert disks from the console.")
        drive = next((d for d in dev.drive_list if d.id == s.drive), None)
        if drive is not None and disk is not None:
            fmt = disk["path"].rpartition(".")[2].lower()
            wants = {"d81": "1581", "d71": "1571", "g71": "1571"}.get(fmt)
            if wants and drive.type and drive.type != wants:
                why.append(f"Drive {drive.id.upper()} is a {drive.type}; a {fmt.upper()} needs a {wants}.")
            if drive.last_error and not drive.last_error.startswith("00"):
                why.append(f"The drive reports: {drive.last_error}.")
        if busy := dev.coordinator.status():
            why.append(f"The C64 is busy ({busy['what']}).")
        return {"ok": True, "message": " ".join(why) or f"I see nothing wrong with disk {number}. Try inserting it again.",
                "data": {"reasons": why}}

    async def _favorites(self) -> dict[str, Any]:
        await self.c.platform.refresh()
        out, notes = [], []
        with self.c.sf() as s:
            if not s.scalar(select(Game.id).where(Game.favorite.is_(True)).limit(1)):
                return {"ok": True, "message": "You have no favorites yet."}
        for v in (await self.c.platform.machines())["volumes"]:
            if v["available"] and v["kind"] != "local" and v["folders"]:
                try:
                    p = await self.c.platform.sync_plan(v["id"], v["folders"][0], "favorites")
                except NeedsReset:
                    notes.append(f"{v['label']}: not looked at, because reading it can reset the C64. Use the Files page.")
                    continue
                skipped = sum(i["state"] in ("unsupported", "conflict") for i in p["items"])
                out.append({"volume": v["label"], "files": p["files"], "bytes": p["bytes"], "already": p["already"],
                            "skipped": skipped, "blocked": p["blocked"]})
        if not out and not notes:
            return {"ok": True, "message": "No storage on the C64 or a cartridge is connected."}
        text = " ".join([f"{o['volume']}: {o['files']} to copy, {o['already']} already there, {o['skipped']} can't be copied."
                         for o in out] + notes)
        return {"ok": True, "message": text + " Nothing was copied.", "data": {"plans": out}}

    async def _load(self, name: str, source: str, confirm: bool) -> dict[str, Any]:
        found = [p for p in self.c.studio.list() if not name or name.lower() in p["name"].lower()]
        if not found:
            raise StorageError("There is no such project in AI Studio.")
        if len(found) > 1:
            raise StorageError("Which project: " + ", ".join(p["name"] for p in found[:5]) + "?")
        if source == "mcp":
            raise StorageError("An AI agent has to ask for this with c64_load_program, and a person approves it in the console.")
        if not confirm:
            return {"ok": False, "confirm": True, "message": f"Load “{found[0]['name']}” into the C64? It is not started, but it "
                                                             "replaces what is in memory now."}
        return {**await self.c.studio.load_on_c64(found[0]["id"], source), "ok": True}
