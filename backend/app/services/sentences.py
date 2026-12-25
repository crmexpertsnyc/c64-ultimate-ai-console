"""Sentences about one game that need no AI: controls, saves, known fixes, will it run, stop a start.

Typing, speaking, a phone and an AI agent all come through here, and the answers are those of the pages.
"""

from __future__ import annotations

import re
from typing import Any

from .discover import known_fixes

_ON = r"(?:\s+on\s+(?:my|this|the)\s+(?:c64|commodore|ultimate|machine|computer).*)?"
STOP = re.compile(
    r"(?i)^(?:please\s+)?(?:cancel|stop|abort)\s+(?:the\s+|this\s+)?(?:start|launch|starting|launching|loading)(?:\s+(?:the|this)\s+game)?[.!]?$"
)
RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "controls",
        re.compile(r"(?i)^(?:show\s+(?:me\s+)?|what\s+are\s+)?(?:the\s+)?(?:controls|keys)\s+(?:for|of|in)\s+(.+?)[?.!]*$"),
    ),
    ("controls", re.compile(r"(?i)^show\s+(?:me\s+)?(?:the\s+)?(controls)[?.!]*$")),
    ("saves", re.compile(r"(?i)^(?:show|list)\s+(?:me\s+)?(?:my\s+|the\s+)?saves?\s+(?:for|of|in)\s+(.+?)[?.!]*$")),
    (
        "fixes",
        re.compile(
            r"(?i)^(?:show\s+|list\s+|are\s+there\s+(?:any\s+)?)?(?:the\s+|my\s+)?known\s+fixes(?:\s+for\s+(.+?))?[?.!]*$"
        ),
    ),
    ("compat", re.compile(rf"(?i)^(?:will|does|can)\s+(.+?)\s+(?:run|work){_ON}[?.!]*$")),
    ("compat", re.compile(rf"(?i)^is\s+(.+?)\s+compatible(?:\s+with\s+.+?)?{_ON}[?.!]*$")),
    ("settings", re.compile(r"(?i)^compare\s+(?:the\s+)?settings\s+(?:for|of)\s+(.+?)[?.!]*$")),
)
WHICH = "Which game? Open its page, start it, or say its name."


class Sentences:
    def __init__(self, container):  # noqa: ANN001
        self.c = container
        container.router.sentences = self

    async def answer(self, text: str, context: dict[str, Any]) -> dict[str, Any] | None:
        """{"message", "data"}, or None when it is about something else."""
        text = text.strip().replace("’", "'")
        if STOP.match(text):
            job = self.c.launcher.current_job()
            if job is None:
                return {"message": "Nothing is being started right now.", "data": None}
            self.c.launcher.cancel(job.id)
            return {"message": f"Stopping the start of {job.title}. What was already sent to the C64 stays.", "data": None}
        for what, rule in RULES:
            if not (m := rule.match(text)):
                continue
            name = m[1]
            if what == "fixes" and not name:
                return await self.fixes(None)
            named = name.lower() not in ("controls", *self.c.doctor.this)
            gid = self.c.doctor.game_named(name if named else "this", context)
            if gid is None:
                # "Will it rain?" is not about a game; "show the controls" is.
                return None if named else {"message": WHICH, "data": None}
            return await getattr(self, what)(gid)
        return None

    async def controls(self, gid: int) -> dict[str, Any]:
        card = self.c.manuals.card(gid)
        rows = [r for r in card["rows"] if r["answers"] and r["field"] in ("start", "port", "keys", "pause", "players")]
        said = ". ".join(
            f"{r['name']}: {r['answers'][0]['text']}{'' if r['answers'][0]['sure'] else ' (not certain)'}" for r in rows
        )
        return {"message": f"{card['title']}. {said or 'Nothing is known about its controls yet. Add a manual on its page'}.",
                "data": {"gameId": gid, "card": card}}  # fmt: skip

    async def saves(self, gid: int) -> dict[str, Any]:
        v = self.c.vault.of_game(gid)
        n = len(v["versions"])
        newest = f" The newest is from {v['versions'][0]['at'][:10]}." if n else ""
        said = f"{n or 'No'} saved {'version' if n == 1 else 'versions'} here.{newest}"
        return {"message": f"{said} Look at them on the game's page.",
                "data": {"gameId": gid, "versions": v["versions"], "disks": v["disks"]}}  # fmt: skip

    async def fixes(self, gid: int | None) -> dict[str, Any]:
        items = [x for x in known_fixes(self.c, limit=50) if gid in (None, x["gameId"])]
        said = "; ".join(f"{x['title']}: {x['fix']}" for x in items[:3])
        return {"message": f"Known fixes. {said}." if items else "No known fixes, as far as this console has seen.",
                "data": {"fixes": items}}  # fmt: skip

    async def compat(self, gid: int) -> dict[str, Any]:
        r = await self.c.compat.check(gid)
        numbers = self.c.community.numbers(gid)
        return {"message": f"{r['title']}: {r['message']} {numbers['text']}", "data": {"compat": r, "numbers": numbers}}

    async def settings(self, gid: int) -> dict[str, Any]:
        r = await self.c.compat.check(gid)
        if r["needsChoice"]:
            said = "Results differ, so choose the settings on the game's page"
        elif r["changes"]:
            said = "; ".join(f"{x['item']} is {x['now']}, better {x['recommended']}" for x in r["changes"])
        else:
            said = "Nothing to change, as far as is known"
        return {"message": f"{r['title']}: {said}. Nothing was changed.", "data": {"compat": r}}


def attach(container) -> Sentences:  # noqa: ANN001
    return Sentences(container)
