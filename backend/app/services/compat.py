"""Does this release run here, and with which settings?

Every answer names its evidence: tried on a real C64, tried on the simulator, reported by others, or only a guess. A
result belongs to the exact file (its SHA-256). Settings are changed on the simulator only: whether the Commodore
firmware keeps a change made over the network out of its flash memory is not proven, so a real C64 gets the list and a
settings file to check, and the person changes it in the C64's own menu.
"""

from __future__ import annotations

import difflib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import or_, select

from app.library.titles import title_key
from app.models.compat import CompatEntry, SettingsSession
from app.models.db import Game

from .hardware_report import HIDDEN, is_private
from .input_profiles import boot_media, media_sha256
from .launcher import LaunchError, resolve_method

KINDS = {
    "hardware": "Tried on a real C64",
    "simulator": "Tried on the simulator",
    "community": "Reported by others",
    "guess": "Unconfirmed guess",
}
RANK = list(KINDS)
# The only settings a recommendation may name, with what changing them does. Everything else is refused.
_DRIVE = r"Drive [AB] Settings"
ALLOWED: tuple[tuple[str, str, str, str], ...] = (
    (
        r"U64 Specific Settings",
        r"System Mode",
        "The game was made for this video standard.",
        "The picture may roll or go dark on a screen that can't show it. Games for the other standard run too fast or slow.",
    ),
    (
        r"U64 Specific Settings",
        r"Joystick Swapper",
        "The game expects the joystick in the other port.",
        "Other games then read the joystick from the wrong port.",
    ),
    (
        r"U64 Specific Settings",
        r"Turbo Control|CPU Speed|Badline Timing",
        "The game needs this processor speed.",
        "Most games go wrong at another speed.",
    ),
    (_DRIVE, r"Drive", "The game needs this drive on or off.", "Another drive with the same number would conflict."),
    (_DRIVE, r"Drive Type", "The disk needs this drive type.", "Fast loaders written for a 1541 fail on another type."),
    (
        _DRIVE,
        r"Drive Bus ID",
        "The game looks for its disk at this number.",
        "Two drives with the same number stop each other from working.",
    ),
    (
        r"C64 and Cartridge Settings",
        r"RAM Expansion Unit|REU Size",
        "The game uses, or can't stand, extra memory.",
        "Programs in the extra memory are lost.",
    ),
    (
        r"SID Addressing|SID Sockets Configuration|UltiSID Configuration",
        r"(?!.*(?:ROM|Curve)).*",
        "The music was written for this sound chip.",
        "Other music may sound different.",
    ),
)


def rule_for(category: str, item: str) -> tuple[str, str] | None:
    for cat, name, reason, risk in ALLOWED:
        if re.fullmatch(cat, category) and re.fullmatch(name, item) and not is_private(category, item, None):
            return reason, risk
    return None


class CompatError(Exception):
    """Something the person can act on."""


class Compat:
    def __init__(self, container):  # noqa: ANN001
        self.c = container
        self.sf = container.sf
        with self.sf() as s:  # the console stopped while settings were being changed
            for row in s.scalars(select(SettingsSession).where(SettingsSession.state == "applying")):
                row.state = "interrupted"
            s.commit()

    def is_simulated(self) -> bool:
        return self.c.device.simulator is not None

    # ------------------------------------------------------------ knowledge
    def add(
        self,
        *,
        title: str,
        kind: str,
        worked: bool | None,
        sha256: str | None = None,
        settings: dict | None = None,
        source: str = "you",
        **more: Any,
    ) -> int:
        if kind not in KINDS:
            raise ValueError("unknown kind of evidence")
        with self.sf() as s:
            row = CompatEntry(
                title=title[:255],
                title_key=title_key(title)[:255],
                kind=kind,
                worked=worked,
                sha256=sha256,
                settings=settings or {},
                source=source[:160],
                **more,
            )
            s.add(row)
            s.commit()
            return row.id

    def _facts(self, game_id: int) -> dict[str, Any]:
        with self.sf() as s:
            g = s.get(Game, game_id)
            if g is None:
                raise LookupError("game not found")
            m = boot_media(g)
            sha = media_sha256(m) if m else None
            s.commit()
            try:
                method = resolve_method(g, m) if m else None
            except LaunchError:
                method = None
            rows = list(
                s.scalars(
                    select(CompatEntry).where(
                        CompatEntry.withdrawn.is_(False),
                        or_(
                            CompatEntry.sha256 == sha if sha else False,
                            CompatEntry.sha256.is_(None) & (CompatEntry.title_key == title_key(g.title)),
                        ),
                    )
                )
            )
            rows.sort(key=lambda r: (r.sha256 is None, RANK.index(r.kind), -r.id))
            return {
                "title": g.title,
                "sha": sha,
                "format": m.format if m else g.format,
                "method": method,
                "rows": rows,
                "file": Path(m.path).name if m else None,
            }

    async def setup_now(self) -> dict[str, dict[str, Any]]:
        """The settings a game can depend on, as they are now. Nothing private, nothing outside the list."""
        if not self.c.device.connected or not self.c.device.caps.usable("configApi"):
            return {}
        out: dict[str, dict[str, Any]] = {}
        for cat in await self.c.hardware.categories():
            if any(re.fullmatch(a[0], cat["name"]) for a in ALLOWED):
                items = (await self.c.hardware.category(cat["name"]))["items"]
                keep = {i["name"]: i for i in items if rule_for(cat["name"], i["name"])}
                if keep:
                    out[cat["name"]] = keep
        return out

    async def check(self, game_id: int, use: int | None = None) -> dict[str, Any]:
        f = self._facts(game_id)
        rows: list[CompatEntry] = f["rows"]
        evidence = [
            {
                "id": r.id,
                "kind": r.kind,
                "label": KINDS[r.kind],
                "exact": r.sha256 is not None,
                "worked": r.worked,
                "product": r.product,
                "firmware": r.firmware,
                "method": r.method,
                "note": r.note,
                "source": r.source,
                "at": r.at.isoformat(),
            }
            for r in rows
        ]
        top = [r for r in rows if (r.sha256 is None, r.kind) == (rows[0].sha256 is None, rows[0].kind)] if rows else []
        said = {r.worked for r in top if r.worked is not None}
        verdict = (
            "unknown"
            if not top or not said or top[0].kind == "guess"
            else "mixed"
            if len(said) > 1
            else "worked"
            if said == {True}
            else "failed"
        )

        def same(a: dict, b: dict) -> bool:
            return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)

        wanted = [r for r in top if r.settings and r.worked is not False]
        options: list[CompatEntry] = []
        for r in wanted:
            if not any(same(r.settings, o.settings) for o in options):
                options.append(r)
        needs_choice = len(options) > 1
        chosen = next((o for o in options if o.id == use), None) if needs_choice else options[0] if options else None
        lower = [r for r in rows if r not in top]
        disagreement = (
            needs_choice
            or len(said) > 1
            or any(
                (r.worked is not None and said and r.worked not in said)
                or (r.settings and chosen is not None and not same(r.settings, chosen.settings))
                for r in lower
            )
        )
        now = await self.setup_now() if self.c.device.connected else {}
        changes, refused, recommended = [], [], {}
        for cat, items in (chosen.settings if chosen else {}).items():
            for item, value in items.items():
                rule = rule_for(cat, item)
                if rule is None:
                    refused.append({"category": cat, "item": item, "reason": "This app never changes this setting."})
                    continue
                recommended.setdefault(cat, {})[item] = value
                cur = (now.get(cat) or {}).get(item)
                if cur is None:
                    refused.append(
                        {
                            "category": cat,
                            "item": item,
                            "reason": "This C64 has no such setting."
                            if now
                            else "The C64 is not connected, so its setting is not known.",
                        }
                    )
                elif cur.get("values") and value not in cur["values"]:
                    refused.append({"category": cat, "item": item, "reason": "This C64 does not offer that value."})
                elif str(cur["current"]) != str(value):
                    changes.append(
                        {
                            "category": cat,
                            "item": item,
                            "now": cur["current"],
                            "recommended": value,
                            "reason": rule[0],
                            "risk": rule[1],
                        }
                    )
        fw = self.c.device.info.firmware_version if self.c.device.info else None
        other_fw = bool(top and fw and top[0].firmware and top[0].firmware != fw)
        message = {
            "unknown": "This file was not tried yet. It may work as it is.",
            "worked": f"{KINDS[top[0].kind]}: it worked." if top else "",
            "failed": f"{KINDS[top[0].kind]}: it did not work." if top else "",
            "mixed": "Results differ: it worked sometimes.",
        }[verdict]
        if other_fw:
            message += f" That was with firmware {top[0].firmware}; this C64 has {fw}."
        return {
            "gameId": game_id,
            "title": f["title"],
            "sha256": f["sha"],
            "format": f["format"],
            "method": f["method"],
            "verdict": verdict,
            "message": message,
            "evidence": evidence,
            "recommended": recommended,
            "changes": changes,
            "refused": refused,
            "disagreement": disagreement,
            "needsChoice": needs_choice and chosen is None,
            "options": [
                {
                    "id": o.id,
                    "at": o.at.isoformat(),
                    "settings": {c: {i: v for i, v in x.items() if rule_for(c, i)} for c, x in o.settings.items()},
                }
                for o in options
            ]
            if needs_choice
            else [],
            "canPlayAsIs": f["sha"] is not None,
            "liveChanges": self.is_simulated(),
            "otherVersions": self._others(game_id),
        }

    def _others(self, game_id: int) -> int:
        """How many other versions of this game worked: a hint, never evidence for this file."""
        ids = [m["gameId"] for m in self.c.releases.versions(game_id)["members"] if m["gameId"] != game_id]
        if not ids:
            return 0
        with self.sf() as s:
            shas = {
                (boot.info or {}).get("sha256")
                for g in s.scalars(select(Game).where(Game.id.in_(ids)))
                if (boot := boot_media(g))
            } - {None}
            return len(
                set(
                    s.scalars(
                        select(CompatEntry.sha256).where(
                            CompatEntry.sha256.in_(shas), CompatEntry.worked.is_(True), CompatEntry.withdrawn.is_(False)
                        )
                    )
                )
            )

    async def result(self, game_id: int, worked: bool, note: str | None = None) -> dict[str, Any]:
        """The person says whether it worked. Kept for this exact file with the machine as it is set now."""
        f, dev = self._facts(game_id), self.c.device
        if not f["sha"]:
            raise CompatError("The file of this game is missing, so the result can't be kept for it.")
        if not dev.connected or dev.info is None:
            raise CompatError("The C64 is not connected. Results are kept together with its firmware and settings.")
        setup = {c: {k: v["current"] for k, v in items.items()} for c, items in (await self.setup_now()).items()}
        used = self._open()
        settings: dict[str, dict] = {}
        if worked and used and used["gameId"] == game_id and used["state"] == "applied":
            for i in used["items"]:
                settings.setdefault(i["category"], {})[i["item"]] = i["want"]
        self.add(
            sha256=f["sha"],
            title=f["title"],
            kind="simulator" if self.is_simulated() else "hardware",
            worked=worked,
            settings=settings,
            setup=setup,
            product=dev.info.product,
            firmware=dev.info.firmware_version,
            method=f["method"],
            format=f["format"],
            note=(note or "").strip()[:500] or None,
        )
        return await self.check(game_id)

    def withdraw(self, entry_id: int) -> None:
        with self.sf() as s:
            row = s.get(CompatEntry, entry_id)
            if row is None or row.source != "you":
                raise LookupError("There is no such result of yours.")
            row.withdrawn = True
            s.commit()

    async def since_it_worked(self, game_id: int) -> list[dict[str, Any]]:
        """Settings that differ from the last time this file worked on this kind of machine."""
        kind = "simulator" if self.is_simulated() else "hardware"
        last = next((r for r in self._facts(game_id)["rows"] if r.worked and r.setup and r.kind == kind), None)
        if last is None:
            return []
        now = await self.setup_now()
        out = [
            {"category": c, "item": i, "then": v, "now": now[c][i]["current"]}
            for c, items in last.setup.items()
            for i, v in items.items()
            if i in now.get(c, {}) and str(now[c][i]["current"]) != str(v)
        ]
        info = self.c.device.info
        if info and last.firmware and last.firmware != info.firmware_version:
            out.append({"category": "Firmware", "item": "Firmware", "then": last.firmware, "now": info.firmware_version})
        return out

    # ------------------------------------------------------------ one session of changed settings
    def _machine(self) -> str:
        with self.sf() as s:
            row = self.c.platform.ultimate_interface(s)
            key = row.key if row is not None else ""
            s.commit()
            return key[:160]

    def _open(self) -> dict[str, Any] | None:
        with self.sf() as s:
            r = s.scalar(select(SettingsSession).where(SettingsSession.state != "restored").order_by(SettingsSession.id.desc()))
            return (
                None
                if r is None
                else {
                    "id": r.id,
                    "gameId": r.game_id,
                    "title": r.title,
                    "state": r.state,
                    "items": r.items,
                    "machine": r.machine,
                    "needsRestore": any(i["state"] != "planned" for i in r.items),
                    "at": r.at.isoformat(),
                }
            )

    def session(self) -> dict[str, Any] | None:
        s = self._open()
        return {k: v for k, v in s.items() if k != "machine"} if s else None

    def _save(self, sid: int, **changes: Any) -> None:
        with self.sf() as s:
            row = s.get(SettingsSession, sid)
            for k, v in changes.items():
                setattr(row, k, [dict(i) for i in v] if k == "items" else v)
            s.commit()

    async def _current(self, category: str, item: str) -> Any:
        data = (await self.c.device.client.config_item(category, item)).get(category, {})
        v = data.get(item)
        return v.get("current") if isinstance(v, dict) else v

    async def apply(self, game_id: int, *, confirm: bool, use: int | None = None, source: str = "api") -> dict[str, Any]:
        if not confirm:
            raise CompatError("Changing settings needs your confirmation.")
        if not self.is_simulated():
            raise CompatError(
                "Change these settings by hand in the C64's menu. Whether a change made from here stays out of its "
                "permanent memory is not proven, so the app does not send it."
            )
        if self._open():
            raise CompatError("Settings are changed already. Restore them first.")
        plan = await self.check(game_id, use)
        if plan["needsChoice"]:
            raise CompatError("Results differ. Choose which settings to use.")
        if not plan["changes"]:
            raise CompatError("There is nothing to change.")
        items = [
            {"category": x["category"], "item": x["item"], "before": x["now"], "want": x["recommended"], "state": "planned"}
            for x in plan["changes"]
        ]
        client = self.c.device.client
        async with (
            self.c.device.coordinator.use("changing settings for a game", source),
            self.c.audit.action(source, "compat.apply", None, {"game": game_id, "items": len(items)}) as rec,
        ):
            with self.sf() as s:
                row = SettingsSession(game_id=game_id, title=plan["title"], machine=self._machine(), items=items)
                s.add(row)
                s.commit()
                sid = row.id
            for i in items:
                try:
                    if str(await self._current(i["category"], i["item"])) != str(i["before"]):
                        raise CompatError(f"{i['item']} was changed meanwhile.")
                    i["state"] = "sent"  # noted before it is sent: the outcome may stay unknown
                    self._save(sid, items=items)
                    await client.config_set(i["category"], i["item"], str(i["want"]))
                    if str(await self._current(i["category"], i["item"])) != str(i["want"]):
                        raise CompatError(f"The C64 did not take {i['item']}.")
                    i["state"] = "ok"
                    self._save(sid, items=items)
                except Exception as exc:
                    self._save(sid, items=items, state="interrupted")
                    raise CompatError(
                        f"Stopped at {i['item']}: {exc}. Nothing was sent twice. Use Restore settings to go back."
                    ) from exc
            self._save(sid, state="applied")
            rec.set_response({"changed": len(items)})
        return {"state": "applied", "items": items}

    async def restore(self, source: str = "api") -> dict[str, Any]:
        """Puts back what this session changed, and only where the value is still the one it set."""
        open_ = self._open()
        if open_ is None:
            raise CompatError("There is nothing to restore.")
        if not self.c.device.connected:
            raise CompatError("The C64 is not connected. The settings can be restored when it is back.")
        if not self.is_simulated() or open_["machine"] != self._machine():
            raise CompatError("These settings were changed on another machine. Connect that one to restore them.")
        kept, back = [], []
        async with (
            self.c.device.coordinator.use("restoring settings", source),
            self.c.audit.action(source, "compat.restore", None, {"items": len(open_["items"])}) as rec,
        ):
            for i in reversed(open_["items"]):
                if i["state"] == "planned":
                    continue
                now = await self._current(i["category"], i["item"])
                if str(now) == str(i["want"]):
                    await self.c.device.client.config_set(i["category"], i["item"], str(i["before"]))
                    if str(await self._current(i["category"], i["item"])) != str(i["before"]):
                        raise CompatError(f"The C64 did not take {i['item']} back. Try again.")
                    back.append(i["item"])
                elif str(now) != str(i["before"]):
                    kept.append(
                        {"category": i["category"], "item": i["item"], "reason": "You changed it meanwhile, so it stays."}
                    )
            self._save(open_["id"], state="restored", ended_at=datetime.now(UTC))
            rec.set_response({"restored": len(back), "kept": len(kept)})
        return {"state": "restored", "items": back, "kept": kept}

    # ------------------------------------------------------------ a settings file to look at
    async def cfg(self, game_id: int, existing: str = "", use: int | None = None) -> dict[str, Any]:
        """The recommended settings as text for a .cfg next to the game. Only shown and downloaded, never installed."""
        plan, f = await self.check(game_id, use), self._facts(game_id)
        if not plan["recommended"]:
            raise CompatError("No settings are known for this game, so there is nothing to write.")
        lines = existing.splitlines()
        for cat, items in plan["recommended"].items():
            head = next((n for n, x in enumerate(lines) if x.strip().lower() == f"[{cat}]".lower()), None)
            if head is None:
                lines += [f"[{cat}]"]
                head = len(lines) - 1
            for item, value in items.items():
                end = next((n for n in range(head + 1, len(lines)) if lines[n].lstrip().startswith("[")), len(lines))
                at = next((n for n in range(head + 1, end) if lines[n].partition("=")[0].strip().lower() == item.lower()), None)
                if at is None:
                    lines.insert(end, f"{item}={value}")
                else:
                    lines[at] = f"{item}={value}"
        diff, cat = [], ""
        for x in difflib.unified_diff(existing.splitlines(), lines, "before", "after", lineterm="", n=0):
            if x[1:].strip().startswith("["):
                cat = x[1:].strip(" []")
            name, eq, value = x[1:].partition("=")
            diff.append(f"{x[0]}{name}={HIDDEN}" if eq and x[:1] in "+-" and is_private(cat, name.strip(), value) else x)
        return {
            "name": f"{Path(f['file'] or plan['title']).stem}.cfg",
            "text": "\n".join(lines) + "\n",
            "diff": diff,
            "installed": False,
            "note": "This file was not tried on a real C64. Firmware 1.2.0 and later loads a .cfg with the same name before a "
            "disk or program started from its own menu; whether it does so for games started from here, and how to "
            "go back afterwards, is not proven. Compare it with a file saved by your own C64 first.",
        }


def attach(container) -> Compat:  # noqa: ANN001
    return Compat(container)
