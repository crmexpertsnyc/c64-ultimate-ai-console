"""Small pieces for Home: one card per release, dated history, known fixes."""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from app.models.compat import CompatEntry
from app.models.db import Game, GameIssue, Media

SAME_DAYS = 60
_NOISE = re.compile(r"\b(?:v?\d+(?:\.\d+)+|v\d+|c64|commodore ?64|preview|demo version|released?|out now|new)\b", re.I)


def release_key(title: str) -> str:
    """ "Orbit Runner V1.1 (C64)" and "Orbit Runner" are one release; "Orbit Runner 2" is another."""
    return re.sub(r"[^a-z0-9]+", "", _NOISE.sub(" ", title.lower()))


def _names(author: str | None) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", (author or "").lower()) if len(w) > 2 and w not in ("the", "and", "games")}


def same_release(a: Any, b: Any) -> bool:
    """Same title from another site, near in time, and nothing that says the makers differ."""
    if a.source == b.source or a.kind != b.kind or (a.category and b.category and a.category != b.category):
        return False
    key = release_key(a.title)
    if (
        len(key) < 4
        or key != release_key(b.title)
        or abs(_utc(a.published_at) - _utc(b.published_at)) > timedelta(days=SAME_DAYS)
    ):
        return False
    x, y = _names(a.author), _names(b.author)
    return bool(x & y) if x and y else len(key) >= 8


def _utc(d: datetime) -> datetime:
    return d.replace(tzinfo=UTC) if d.tzinfo is None else d


def group(rows: list[Any]) -> list[tuple[Any, list[Any]]]:
    """(shown item, the same release elsewhere), in the order given. A playable source is the one that is shown."""
    out: list[tuple[Any, list[Any]]] = []
    by_key: dict[str, list[int]] = {}
    for r in rows:
        if r.kind == "release":
            key = release_key(r.title)
            hit = next((i for i in by_key.get(key, []) if all(same_release(r, x) for x in (out[i][0], *out[i][1]))), None)
            if hit is not None:
                first, more = out[hit]
                out[hit] = (r, [first, *more]) if r.playable and not first.playable else (first, [*more, r])
                continue
            by_key.setdefault(key, []).append(len(out))
        out.append((r, []))
    return out


@lru_cache(maxsize=1)
def _history() -> list[dict[str, str]]:
    return json.loads((Path(__file__).parents[1] / "data" / "history.json").read_text(encoding="utf-8"))


def on_this_day(today: date) -> dict[str, Any] | None:
    """What happened on this date, else the next one to come. Every entry has its date and its source."""

    def ahead(e: dict[str, str]) -> int:
        y, m, d = map(int, e["date"].split("-"))
        day = date(today.year, m, d)
        return (day - today).days if day >= today else (date(today.year + 1, m, d) - today).days

    past = [e for e in _history() if e["date"] < today.isoformat()]
    if not past:
        return None
    near = min(ahead(e) for e in past)
    items = [e for e in past if ahead(e) == near]
    return {
        "today": near == 0,
        "inDays": near,
        "items": [{**e, "years": (today + timedelta(days=near)).year - int(e["date"][:4])} for e in items],
    }


def known_fixes(c: Any, limit: int = 6) -> list[dict[str, Any]]:
    """Fixed reports, and settings that worked after the game had failed. Only for games that are in the library."""
    out: dict[int, dict[str, Any]] = {}
    hidden = c.hidden.keys("game")
    with c.sf() as s:
        rows = s.execute(
            select(GameIssue, Game)
            .join(Game, Game.id == GameIssue.game_id)
            .where(GameIssue.status == "fixed")
            .order_by(GameIssue.last_seen_at.desc())
        ).all()
        for issue, g in rows:
            if issue.resolution and str(g.id) not in hidden:
                out.setdefault(
                    g.id,
                    {
                        "gameId": g.id,
                        "title": g.title,
                        "coverUrl": g.cover_url,
                        "fix": issue.resolution[:200],
                        "from": "your report",
                    },
                )
        ok = (CompatEntry.withdrawn.is_(False), CompatEntry.kind == "hardware")
        for e, g in s.execute(
            select(CompatEntry, Game)
            .join(Media, func.json_extract(Media.info, "$.sha256") == CompatEntry.sha256)
            .join(Game, Game.id == Media.game_id)
            .where(CompatEntry.worked.is_(True), *ok)
            .order_by(CompatEntry.id.desc())
            .limit(200)
        ):
            if g.id in out or str(g.id) in hidden or not e.settings:
                continue
            failed = s.scalar(
                select(CompatEntry.id).where(
                    CompatEntry.sha256 == e.sha256, CompatEntry.worked.is_(False), CompatEntry.id < e.id, *ok
                )
            )
            if failed:
                what = ", ".join(f"{k}: {v}" for group_ in e.settings.values() for k, v in group_.items())
                out[g.id] = {
                    "gameId": g.id,
                    "title": g.title,
                    "coverUrl": g.cover_url,
                    "fix": f"Worked with {what}"[:200],
                    "from": "your own test",
                }
    return list(out.values())[:limit]
