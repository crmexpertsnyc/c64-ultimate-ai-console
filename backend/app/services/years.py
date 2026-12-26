"""Original release years. The year of a file is often that of a later version: a crack, a compilation, an upload. The earliest
release of the same title in CSDb (through the Assembly64 catalog) is a good sign of when a game first came out.

Nothing changes until a person accepts a suggestion, and a year that a person typed is never suggested against. The year of the
version they have is kept, as ``extra.releaseYear``."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.library.titles import loose_key
from app.models.db import Game
from app.models.stick import StickTitle
from app.models.years import FirstYear

from .assembly64 import Assembly64AuthError, Assembly64Error
from .tidy import exact_key

log = logging.getLogger("c64.years")
PAUSE = 0.3                                 # seconds between titles: the catalog is a hobby server
FOUND_GOOD_FOR, NOT_FOUND_GOOD_FOR = timedelta(days=180), timedelta(days=30)
FIRST_C64 = 1982
MAX_ERRORS = 3                              # in a row, before the look-up stops

_ROMAN = {"2": "II", "3": "III", "4": "IV", "5": "V"}
_NOT_THE_GAME = re.compile(r"(?i)\b(preview|demo|intro|trailer|docs?|cheats?|remake)\b")
_TRAINER = re.compile(r"\s*\+\s*\d+\s*[a-z]*\s*$", re.I)
_EDITION = re.compile(r"(?i)[\s,-]+(REU|PAL|NTSC|EasyFlash|cartridge|tape|disk|fixed)$")


def names_for(title: str) -> list[str]:
    """What to look for, best first: the title without trainer and edition, then without its subtitle."""
    t = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", title)
    t = re.sub(r"\s+", " ", _TRAINER.sub("", t)).strip()
    if t.endswith("+"):                     # "International Karate +" is a game of its own, "Commando +" is not: no telling
        return []
    out = [t]
    while (short := _EDITION.sub("", out[-1])) != out[-1]:
        out.append(short)
    main = re.split(r":\s|\s-\s", out[-1])[0].strip()
    if len(main) >= 4:
        out.append(main)
    return list(dict.fromkeys(n for n in out if n))


def spellings(name: str) -> list[str]:
    """The catalog finds names as they are written: "Last Ninja 2" is in it as "Last Ninja II"."""
    out = [re.sub(r"(?i)^the\s+", "", name).replace(":", "")]
    if m := re.search(r" ([2-5])$", out[0]):
        out.append(f"{out[0][:m.start()]} {_ROMAN[m[1]]}")
    elif m := re.search(r" (II|III|IV|V)$", out[0]):
        out.append(f"{out[0][:m.start()]} {next(k for k, v in _ROMAN.items() if v == m[1])}")
    return out


def first_year(name: str, found: Iterable[dict[str, Any]]) -> tuple[int, int, int] | None:
    """(year, releases with that title, how many of them are from that year or the next)"""
    key, now = loose_key(exact_key(name)), datetime.now(UTC).year
    years = [int(r["year"]) for r in found if str(r.get("year") or "").isdigit() and FIRST_C64 <= int(r["year"]) <= now
             and not _NOT_THE_GAME.search(r["name"]) and not re.search(r"\+\s*$|\+\s*\+", r["name"])
             and loose_key(exact_key(r["name"])) == key]
    return (min(years), len(years), sum(y <= min(years) + 1 for y in years)) if years else None


def accepted(s) -> dict[str, int]:  # noqa: ANN001
    return dict(s.execute(select(FirstYear.key, FirstYear.year).where(FirstYear.answer == "yes",
                                                                     FirstYear.year.is_not(None))).all())


class YearService:
    def __init__(self, container):  # noqa: ANN001
        self.c, self.sf = container, container.sf
        self.job: dict[str, Any] = {"running": False, "done": 0, "total": 0, "current": None, "error": None}
        self._task: asyncio.Task | None = None

    # ------------------------------------------------------------ what there is
    def _titles(self, s) -> dict[str, dict[str, Any]]:  # noqa: ANN001
        """Every title whose year could be missing or that of a later version. The library's own comes before the stick's."""
        out: dict[str, dict[str, Any]] = {}
        typed: set[str] = set()
        games = s.execute(select(Game.id, Game.title, Game.year, Game.extra).where(Game.category != "music")
                          .order_by(Game.id)).all()
        for g in games:
            key = exact_key(g.title)
            if not key:
                continue
            if "year" in ((g.extra or {}).get("userFields") or []):
                typed.add(key)
                continue
            row = out.setdefault(key, {"key": key, "title": g.title, "year": g.year, "gameIds": [], "where": "app"})
            row["gameIds"].append(g.id)
            if g.year and (not row["year"] or g.year > row["year"]):
                row["year"] = g.year
        ids = {g.id for g in games}
        rows = list(s.scalars(select(StickTitle).where(StickTitle.match != "save", StickTitle.named.is_(True))
                              .order_by(StickTitle.title)))
        years = self.c.stick.years(s, rows)
        for t in rows:
            key = exact_key(t.title)
            if key and key not in typed and t.game_id not in ids and key not in out:
                out[key] = {"key": key, "title": t.title, "year": years[t.id], "gameIds": [], "where": "stick"}
        return out

    def summary(self) -> dict[str, Any]:
        with self.sf() as s:
            titles = self._titles(s)
            looked = {r.key: r for r in s.scalars(select(FirstYear))}
            wanted = self._to_look_up(titles, looked)
        rows = []
        for key, t in titles.items():
            r = looked.get(key)
            if r and r.year and r.answer != "no" and (not t["year"] or r.year < t["year"]):
                rows.append({**{k: t[k] for k in ("key", "title", "year", "where")}, "first": r.year, "releases": r.releases,
                             "sure": r.near >= 2})
        return {"job": dict(self.job), "ready": self.c.catalog.configured, "titles": len(titles), "toLookUp": len(wanted),
                "unknown": sum(1 for k, t in titles.items() if not t["year"] and k in looked and not looked[k].year),
                "suggestions": sorted(rows, key=lambda x: x["title"].lower())}

    @staticmethod
    def _to_look_up(titles: dict[str, dict[str, Any]], looked: dict[str, FirstYear]) -> list[tuple[str, str]]:
        now = datetime.now(UTC)

        def fresh(r: FirstYear) -> bool:
            at = r.at if r.at.tzinfo else r.at.replace(tzinfo=UTC)
            return bool(r.answer) or now - at < (FOUND_GOOD_FOR if r.year else NOT_FOUND_GOOD_FOR)
        return [(k, t["title"]) for k, t in titles.items() if k not in looked or not fresh(looked[k])]

    # ------------------------------------------------------------ looking up
    def look_up(self) -> None:
        if self.job["running"]:
            raise RuntimeError("The years are being looked up already.")
        if not self.c.catalog.configured:
            raise ValueError("This needs the online catalog. Set it up at the bottom of the page Find games.")
        with self.sf() as s:
            todo = self._to_look_up(self._titles(s), {r.key: r for r in s.scalars(select(FirstYear))})
        self.job = {"running": True, "done": 0, "total": len(todo), "current": None, "error": None}
        self._task = asyncio.create_task(self._run(todo), name="first-years")

    async def cancel(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def stop(self) -> None:                       # the console is closing
        await self.cancel()

    async def find(self, title: str) -> tuple[int, int, int] | None:
        client = self.c.catalog.client()
        for name in names_for(title):
            pool: dict[tuple, dict[str, Any]] = {}
            got = None
            for the in ("", "The "):        # names are found by how they start; most games need the first round only
                for text in spellings(name):
                    pool |= {(r["category"], r["id"]): r for r in await client.search(the + text, kind="games", count=100)}
                got = first_year(name, pool.values())
                if got and got[2] >= 2 and not (the == "" and name.lower().startswith("the ")):
                    break
            if got:
                return got
        return None

    async def _run(self, todo: list[tuple[str, str]]) -> None:
        errors = 0
        try:
            for key, title in todo:
                self.job["current"] = title
                try:
                    got = await self.find(title)
                    errors = 0
                except Assembly64Error as exc:
                    errors += 1
                    if errors >= MAX_ERRORS or isinstance(exc, Assembly64AuthError):
                        self.job["error"] = f"The online catalog doesn't answer ({exc}). What was found so far is kept."
                        return
                else:
                    year, releases, near = got or (None, 0, 0)
                    with self.sf() as s:
                        s.merge(FirstYear(key=key, year=year, releases=releases, near=near, at=datetime.now(UTC), answer=""))
                        s.commit()
                self.job["done"] += 1
                await asyncio.sleep(PAUSE)
        except Exception as exc:  # noqa: BLE001 - shown to the person, details in the log
            log.exception("looking up years failed")
            self.job["error"] = f"Looking up the years stopped because of a problem ({type(exc).__name__})."
        finally:
            self.job.update(running=False, current=None)

    # ------------------------------------------------------------ the person's answer
    def answer(self, keys: list[str], yes: bool) -> int:
        """Only what is suggested right now can be accepted, so a year typed in the meantime stays."""
        wanted = {r["key"] for r in self.summary()["suggestions"]} & set(keys)
        with self.sf() as s:
            titles = self._titles(s)
            for key in wanted:
                r = s.get(FirstYear, key)
                r.answer = "yes" if yes else "no"
                for g in s.scalars(select(Game).where(Game.id.in_(titles[key]["gameIds"]))) if yes else ():
                    if g.year != r.year and (not g.year or g.year > r.year):
                        if g.year:
                            g.extra = {**(g.extra or {}), "releaseYear": g.year}
                        g.year = r.year
            s.commit()
        return len(wanted)


def attach(container) -> YearService:  # noqa: ANN001
    return YearService(container)
