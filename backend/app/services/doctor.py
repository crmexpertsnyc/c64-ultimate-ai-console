"""Game Doctor: why a game doesn't start, without AI and without touching anything.

Every fact says whether it was observed or could not be. There is always at most one next thing to try, with the way
back, and a point where trying more here makes no sense. All checks only read.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.library.media import DiskImage
from app.models.db import Game, GameIssue

from .disk_plan import NEEDS
from .launcher import library_id
from .releases import CANT_START

NEEDS_CAPABILITY = {
    "run_prg": "runPrg",
    "load_prg": "loadPrg",
    "run_crt": "runCrt",
    "sid": "sidPlayback",
    "mod": "modPlayback",
    "t64_extract": "runPrg",
    "p00_extract": "runPrg",
    "mount_and_load": "mountDisk",
    "mount_only": "mountDisk",
    "dma_first_prg": "mountDisk",
}
WHY_LOAD = re.compile(
    r"(?i)\bwhy\s+(?:won't|wont|doesn't|doesnt|can't|cant|isn't|does not|will not|is not)\s+(.+?)\s+"
    r"(?:load|start|run|work|boot|play|loading|starting|running|working)\b"
)
THIS = {"this game", "this", "it", "the game", "the current game", "my game"}

# symptom → (label, [(id, what to try, way back)], when to stop and ask someone)
_REPORT = "Download the report below and ask on a Commodore forum. It holds no names, addresses or passwords."
SYMPTOMS: dict[str, tuple[str, list[tuple[str, str, str]], str]] = {
    "black_screen": (
        "Black screen",
        [
            ("wait", "Wait two minutes with the sound on. Many disks load that long with a dark screen.", "Nothing changes."),
            ("plain_start", "Reset the C64 and start the game again without touching a key.", "Reset the C64."),
            ("other_version", "Start another version of this game from its page.", "Your first version stays in the library."),
            (
                "region",
                "Set System Mode in the C64's menu to the game's video standard, and note what it was.",
                "Set System Mode back to what you noted.",
            ),
        ],
        _REPORT,
    ),
    "glitches": (
        "Wrong graphics",
        [
            (
                "compare_tv",
                "Look at the TV and at the C64 Screen page. If only one of them is wrong, the game is fine.",
                "Nothing changes.",
            ),
            (
                "region",
                "Set System Mode in the C64's menu to the game's video standard, and note what it was.",
                "Set System Mode back to what you noted.",
            ),
            ("speed", "Check that the processor speed in the C64's menu is 1 MHz.", "Set the speed back."),
        ],
        _REPORT,
    ),
    "no_sound": (
        "No sound",
        [
            ("volume", "Turn up the TV, then the sound button on the C64 Screen page.", "Turn it down again."),
            (
                "sid_test",
                "Play a tune on the Jukebox page. If you hear it, the sound chip works and the game is the cause.",
                "Stop the tune.",
            ),
            (
                "mixer",
                "Look at Audio Mixer in the C64's menu: the SID volumes should not be off.",
                "Note the old values and set them back.",
            ),
        ],
        _REPORT,
    ),
    "joystick": (
        "Joystick does nothing",
        [
            ("other_port", "Try the other joystick port with the switch on the Controller page.", "Switch the port back."),
            (
                "pad_test",
                "Test the joystick on the Controller page. If nothing lights up there, the computer doesn't see it.",
                "Nothing changes.",
            ),
            (
                "keys",
                "Look at the game's keys on its page. Some games ask for keyboard or joystick at the start.",
                "Nothing changes.",
            ),
        ],
        _REPORT,
    ),
    "network": (
        "App can't reach the C64",
        [
            ("menu_open", "Close the C64's own menu, then wait ten seconds.", "Open the menu again."),
            (
                "find",
                "Open Settings and choose Find my C64. Its address may be new.",
                "Your old address stays until you choose the new one.",
            ),
            ("power", "Switch the C64 off and on. Unsaved work on it is lost.", "There is no way back for unsaved work."),
        ],
        "Check the network cable or Wi-Fi settings in the C64's own menu.",
    ),
    "storage": (
        "Stick or card not found",
        [
            ("look_again", "Open Devices and choose Look again.", "Nothing changes."),
            (
                "replug",
                "Switch the C64 off, take the stick out, put it back and switch on.",
                "There is no way back for unsaved work.",
            ),
            ("other_stick", "Try another stick that is formatted as FAT32.", "Put the first stick back."),
        ],
        "If no stick is ever found, the USB socket or its cable may be the cause.",
    ),
    "mount": (
        "Disk can't be inserted",
        [
            ("drive_on", "Switch drive A on under Devices.", "Switch it off again."),
            ("again", "Insert the disk again from the game's page.", "Take the disk out under Devices."),
            ("other_version", "Try another version of this game from its page.", "Your first version stays in the library."),
        ],
        _REPORT,
    ),
    "boot_file": (
        "Wrong program starts",
        [
            (
                "directory",
                'Type LOAD"$",8 and LIST on the C64 to see what is on the disk. This replaces the program in memory.',
                "Reset the C64.",
            ),
            ("load_command", 'Edit the game and enter the right load command, like LOAD"GAME",8,1.', "Empty the field again."),
            ("first_disk", "Check that the game starts from its first disk.", "Nothing changes."),
        ],
        _REPORT,
    ),
    "drives": (
        "Two drives in conflict",
        [
            ("bus_ids", "Look under Devices: two drives that are on may not have the same number.", "Set the number back."),
            ("drive_b_off", "Switch drive B off and start the game again.", "Switch drive B on again."),
            ("external", "Unplug real drives from the C64 and start again.", "Plug them in again with the C64 switched off."),
        ],
        _REPORT,
    ),
    "cartridge": (
        "Cartridge in the way",
        [
            (
                "remove",
                "Switch off, take the cartridge out, switch on and start the game again.",
                "Switch off and put the cartridge back.",
            ),
            (
                "setting",
                "Look at Cartridge in the C64's menu. It should be empty for disk games.",
                "Choose the old cartridge again.",
            ),
            ("reu", "Switch the RAM Expansion Unit off in the C64's menu for this game.", "Switch it on again."),
        ],
        _REPORT,
    ),
    "region": (
        "PAL or NTSC",
        [
            ("compare", "Compare the game's version on its page with System Mode in the C64's menu.", "Nothing changes."),
            (
                "region",
                "Set System Mode to the game's video standard, and note what it was.",
                "Set System Mode back to what you noted.",
            ),
            ("other_version", "Look for a version made for your video standard on the game's page.", "Your first version stays."),
        ],
        _REPORT,
    ),
    "loader": (
        "Stops while loading",
        [
            ("wait", "Wait two minutes. Without a fast loader a disk side takes that long.", "Nothing changes."),
            (
                "no_view",
                "Close the C64 Screen page while it loads. Reading the picture can disturb fast loaders.",
                "Open the page again.",
            ),
            ("fast_loader", "Switch off fast loader cartridges and JiffyDOS for this game.", "Switch them on again."),
            ("drive_type", "Set drive A to 1541 in the C64's menu if the disk is a D64.", "Set the drive type back."),
        ],
        _REPORT,
    ),
}


class Doctor:
    def __init__(self, container):  # noqa: ANN001
        self.c = container
        container.router.doctor = self

    def _game(self, game_id: int) -> dict[str, Any]:
        with self.c.sf() as s:
            g = s.get(Game, game_id)
            if g is None:
                raise LookupError("game not found")
            media = [
                {
                    "path": m.path,
                    "storage": m.storage,
                    "format": m.format,
                    "number": m.disk_number,
                    "missing": m.missing,
                    "role": (m.info or {}).get("role"),
                }
                for m in sorted(g.media, key=lambda m: (m.disk_number, m.id))
            ]
            return {
                "title": g.title,
                "disks": g.num_disks,
                "load": g.load_command,
                "media": media,
                "tags": g.tags or [],
                "version": (g.extra or {}).get("version") or "",
                "port": g.joystick_port,
            }

    async def preflight(self, game_id: int) -> dict[str, Any]:
        """Everything that can be looked at before a start. Nothing is started, inserted or changed."""
        g, dev = self._game(game_id), self.c.device
        checks: list[dict[str, Any]] = []

        def add(name: str, state: str, text: str, fix: str = "") -> None:
            checks.append({"name": name, "state": state, "text": text, "fix": fix})

        boot = next((m for m in g["media"] if m["role"] != "save"), None)
        here = boot is not None and (boot["storage"] != "local" or Path(boot["path"]).is_file())
        if here:
            add("file", "pass", "The game's file is there.")
        else:
            add(
                "file",
                "fail",
                "The file of this game is missing on this PC.",
                "Put the file back, or add it again from a copy under Where this game is.",
            )
        fmt = boot["format"] if boot else ""
        if fmt in CANT_START:
            add(
                "format",
                "fail",
                f"This app can't start {fmt.upper()} files on the C64.",
                "Play it in the browser, or find a disk version.",
            )
        elif here and boot and boot["storage"] == "local" and fmt in ("d64", "d71", "d81"):
            try:
                found = DiskImage(Path(boot["path"]).read_bytes(), fmt).boot_prg()
                add(
                    "format",
                    "pass" if found else "warn",
                    "The disk can be read and has a program to start."
                    if found
                    else "No program to start was found on this disk.",
                    "" if found else "Check that this is the first disk of the game.",
                )
            except (OSError, ValueError, IndexError) as exc:
                add("format", "fail", f"The disk image is damaged: {exc}.", "Get another copy of the file.")
        elif boot:
            add("format", "pass" if here else "unknown", f"The file is a {fmt.upper()}." if here else "The file can't be read.")
        numbers = {m["number"] for m in g["media"] if m["role"] != "save" and not m["missing"]}
        if gaps := [n for n in range(1, (g["disks"] or 1) + 1) if n not in numbers] if fmt in NEEDS and here else []:
            add(
                "disks",
                "warn",
                f"Missing: disk {', '.join(map(str, gaps[:6]))}.",
                "The game starts, but stops when it asks for that disk.",
            )
        if not dev.connected:
            add(
                "connection",
                "fail",
                "The C64 is not connected.",
                "Switch the C64 on. If it is on, open Settings and choose Find my C64.",
            )
            for name in ("firmware", "drive"):
                add(name, "unknown", "This can only be checked while the C64 is connected.")
        else:
            add("connection", "pass", "The C64 answers.")
            method = self.c.compat._facts(game_id)["method"]
            need = NEEDS_CAPABILITY.get(method or "")
            fw = dev.info.firmware_version if dev.info else ""
            ok = need is None or dev.caps.usable(need)
            add(
                "firmware",
                "pass" if ok else "fail",
                f"Firmware {fw or 'unknown'} " + ("can start this kind of file." if ok else "can't start this kind of file."),
                "" if ok else "Play it in the browser, or choose another launch method.",
            )
            self._drives(add, fmt)
            if busy := dev.coordinator.status():
                add("busy", "warn", f"The C64 is busy: {busy['what']}.", "Wait until that is done.")
        since = await self.c.compat.since_it_worked(game_id) if dev.connected else []
        if since:
            add(
                "settings",
                "warn",
                "Set differently than when it last worked: " + ", ".join(x["item"] for x in since) + ".",
                "Set "
                + "; ".join(f"{x['item']} back to {x['then']}" for x in since if x["category"] != "Firmware")
                + " in the C64's menu."
                if any(x["category"] != "Firmware" for x in since)
                else "The firmware changed since then.",
            )
        bad = next((x for x in checks if x["state"] == "fail"), None) or next((x for x in checks if x["state"] == "warn"), None)
        return {
            "gameId": game_id,
            "title": g["title"],
            "ok": not any(x["state"] == "fail" for x in checks),
            "checks": checks,
            "sinceItWorked": since,
            "next": {"id": f"check-{bad['name']}", "text": bad["fix"] or bad["text"], "undo": "Nothing changes."}
            if bad
            else None,
            "message": f"{bad['text']} {bad['fix']}".strip() if bad else "Everything that can be checked looks right.",
        }

    def _drives(self, add, fmt: str) -> None:  # noqa: ANN001
        drives = [d for d in self.c.device.drive_list if len(d.id) == 1]
        a = next((d for d in drives if d.id == "a"), None)
        if a is None:
            add("drive", "unknown", "The C64 did not say anything about its drives.")
            return
        wants = NEEDS.get(fmt)
        if wants is None:
            add("drive", "pass", "This game does not need a drive.")
        elif not a.enabled:
            add("drive", "warn", "Drive A is off. It is switched on when the game starts.")
        elif a.type and a.type not in wants:
            add(
                "drive",
                "fail",
                f"Drive A is a {a.type}; a {fmt.upper()} needs a {' or '.join(wants)}.",
                f"Set the type of drive A to {wants[0]} in the C64's menu.",
            )
        elif a.last_error and not a.last_error.startswith("00"):
            add("drive", "warn", f"Drive A reports: {a.last_error}.", "Insert the disk again.")
        else:
            add("drive", "pass", f"Drive A is on ({a.type or 'type not reported'}).")
        on = [d.bus_id for d in drives if d.enabled]
        if len(set(on)) != len(on):
            add("drives", "fail", "Two drives have the same number.", "Switch drive B off, or give it another number.")

    def tests(self) -> list[dict[str, Any]]:
        """Five separate parts, so one that works is not taken for another. Reports what was seen; starts nothing."""
        dev = self.c.device
        st = dev.streams.status() if hasattr(dev.streams, "status") else {}
        video, audio = st.get("video") or {}, st.get("audio") or {}

        def cap(*names: str) -> str:
            states = [dev.caps.state(n) for n in names]
            return (
                "unknown"
                if not dev.connected
                else "pass"
                if "supported" in states
                else "fail"
                if set(states) == {"unsupported"}
                else "unknown"
            )

        def said(state: str, yes: str, no: str) -> str:
            return yes if state == "pass" else no if state == "fail" else "This can only be checked while the C64 is connected."

        keys, disks = cap("directKeyboard", "directJoystick", "legacyKeyboard"), cap("mountDisk", "driveStatus")
        fresh = video.get("lastFrameAge")
        return [
            {
                "id": "connection",
                "label": "Connection",
                "state": "pass" if dev.connected else "fail",
                "text": "The C64 answers." if dev.connected else "The C64 does not answer.",
                "how": "Settings, Find my C64",
            },
            {
                "id": "control",
                "label": "Keys and joystick",
                "state": keys,
                "text": said(keys, "The C64 takes keys from here.", "This firmware takes no keys from here."),
                "how": "Press SPACE on the Controller page and watch the TV",
            },
            {
                "id": "picture",
                "label": "Picture",
                "state": "pass" if fresh is not None and fresh < 5 else "fail" if video.get("active") else "unknown",
                "text": "A picture arrived just now."
                if fresh is not None and fresh < 5
                else "The picture was asked for, but none arrives."
                if video.get("active")
                else "The picture is not switched on.",
                "how": "Open the C64 Screen page",
            },
            {
                "id": "sound",
                "label": "Sound",
                "state": "pass" if audio.get("active") and audio.get("packets") else "fail" if audio.get("active") else "unknown",
                "text": "Sound arrives."
                if audio.get("packets")
                else "The sound was asked for, but none arrives."
                if audio.get("active")
                else "The sound is not switched on.",
                "how": "Turn the sound on in the C64 Screen page",
            },
            {
                "id": "files",
                "label": "Disks and files",
                "state": disks,
                "text": said(disks, "The C64 takes disks from here.", "This firmware takes no disks from here."),
                "how": "Insert a disk from a game's page",
            },
        ]

    async def diagnose(self, symptom: str, game_id: int | None = None, tried: list[str] | None = None) -> dict[str, Any]:
        if symptom not in SYMPTOMS:
            raise ValueError("unknown symptom")
        label, steps, escalate = SYMPTOMS[symptom]
        dev, tried = self.c.device, set(tried or [])
        facts = [
            {"text": t["text"], "observed": t["state"] != "unknown", "state": t["state"], "about": t["label"]}
            for t in self.tests()
        ]
        candidates: list[dict[str, str]] = []
        sure = "low"
        if game_id:
            p = await self.preflight(game_id)
            facts = [
                {"text": x["text"], "observed": x["state"] != "unknown", "state": x["state"], "about": x["name"]}
                for x in p["checks"]
            ] + [f for f in facts if f["about"] != "Connection"]
            for x in p["checks"]:
                if x["state"] in ("fail", "warn"):
                    candidates.append({"id": f"check-{x['name']}", "text": x["fix"] or x["text"], "undo": "Nothing changes."})
                    sure = "high" if x["state"] == "fail" else max(sure, "medium", key=("low", "medium", "high").index)
            g = self._game(game_id)
            marks = {r for r in ("PAL", "NTSC") if re.search(rf"(?i)\b{r}\b", f"{g['version']} {' '.join(g['tags'])}")}
            mode = (
                next(
                    (
                        i["current"]
                        for cat in (await self.c.compat.setup_now()).values()
                        for n, i in cat.items()
                        if n == "System Mode"
                    ),
                    None,
                )
                if dev.connected
                else None
            )
            if len(marks) == 1 and mode and next(iter(marks)) not in str(mode).upper():
                facts.append(
                    {
                        "text": f"The game is marked {next(iter(marks))}; the C64 is set to {mode}.",
                        "observed": True,
                        "state": "warn",
                        "about": "Video standard",
                    }
                )
                if symptom in ("black_screen", "glitches", "region"):
                    sure = "medium" if sure == "low" else sure
                    steps = sorted(steps, key=lambda x: x[0] != "region")
            if symptom == "joystick" and g["port"]:
                facts.append(
                    {
                        "text": f"The game's page says joystick port {g['port']}. That may only be the usual setting.",
                        "observed": True,
                        "state": "pass",
                        "about": "Port",
                    }
                )
            if other := len(self.c.releases.versions(game_id)["members"]) - 1:
                facts.append(
                    {
                        "text": f"You have {other} other {'version' if other == 1 else 'versions'} of this game.",
                        "observed": True,
                        "state": "pass",
                        "about": "Versions",
                    }
                )
            else:
                steps = [x for x in steps if x[0] != "other_version"]
        elif not dev.connected:
            candidates.append(
                {
                    "id": "check-connection",
                    "text": "Switch the C64 on. If it is on, open Settings and choose Find my C64.",
                    "undo": "Nothing changes.",
                }
            )
            sure = "high"
        facts.append(
            {
                "text": "Cartridges in the slot and real drives on the cable can't be seen from here.",
                "observed": False,
                "state": "unknown",
                "about": "Hardware",
            }
        )
        candidates += [{"id": i, "text": t, "undo": u} for i, t, u in steps]
        return {
            "symptom": symptom,
            "label": label,
            "facts": facts,
            "confidence": sure,
            "next": next((x for x in candidates if x["id"] not in tried), None),
            "left": sum(x["id"] not in tried for x in candidates),
            "escalate": escalate,
        }

    async def report(self, game_id: int | None = None) -> dict[str, Any]:
        """For asking others: no title, file name, path, address, account or password."""
        out: dict[str, Any] = {
            "kind": "retropilot-report",
            "version": 1,
            "hardware": self.c.hardware.status_report(),
            "tests": [{"id": t["id"], "state": t["state"]} for t in self.tests()],
            "settings": {
                c: {k: v["current"] for k, v in items.items()} for c, items in (await self.c.compat.setup_now()).items()
            },
        }
        if game_id:
            p, f = await self.preflight(game_id), await self.c.compat.check(game_id)
            with self.c.sf() as s:
                issues = [r.category for r in s.scalars(select(GameIssue).where(GameIssue.game_id == game_id).limit(20))]
            out["game"] = {
                "sha256": f["sha256"],
                "format": f["format"],
                "method": f["method"],
                "verdict": f["verdict"],
                "checks": [{"name": x["name"], "state": x["state"]} for x in p["checks"]],
                "sinceItWorked": p["sinceItWorked"],
                "browserProblems": sorted(set(issues)),
            }
        out["made"] = datetime.now(UTC).isoformat(timespec="seconds")
        return out

    this = THIS

    def game_named(self, name: str, context: dict[str, Any]) -> int | None:
        """The library game someone means: by name, or "this game" for the open page or the running game."""
        name = name.strip(" \"'“”")
        if name.lower() in THIS:
            return context.get("selectedGameId") or library_id(self.c.launcher.session.game_id)
        from app.library.repository import LibraryRepository

        with self.c.sf() as s:
            hit = next((g for g, score in LibraryRepository(s).find_best(name, limit=1) if score >= 0.8), None)
            return hit.id if hit else None

    async def sentence(self, text: str, context: dict[str, Any]) -> dict[str, Any] | None:
        """ "Why won't Orbit load?" → the check in words, or None when it is about something else."""
        m = WHY_LOAD.search(text.replace("’", "'"))
        if not m or re.match(r"(?i)(?:my |the )?(?:disk|drive|side)\b", m[1]):
            return None
        gid = self.game_named(m[1], context)
        if gid is None:
            if m[1].strip(" \"'“”").lower() not in THIS:
                return None
            return {"message": "Which game? Open its page, start it, or say its name.", "data": None}
        try:
            p = await self.preflight(int(gid))
        except (LookupError, ValueError):
            return {"message": "Which game? Open its page, start it, or say its name.", "data": None}
        tail = "" if p["next"] else " Open Troubleshooting and choose what you see on the screen."
        return {"message": f"{p['title']}: {p['message']}{tail}", "data": {"preflight": p, "gameId": int(gid)}}


def attach(container) -> Doctor:  # noqa: ANN001
    return Doctor(container)
