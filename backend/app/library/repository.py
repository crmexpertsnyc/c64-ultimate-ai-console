"""Library queries, fuzzy title matching and serialisation."""

from __future__ import annotations

import difflib
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.models.db import Game, LibraryRoot, Media

from .formats import FITS
from .places import PlaceFilter
from .places import condition as place_condition
from .scanner import SAVE_DISK, normalize_key
from .titles import loose_key
from .years import Sort

EDITABLE_GAME_FIELDS = {
    "title", "alternate_names", "publisher", "year", "genre", "category", "joystick_port", "players",
    "preferred_launch", "load_command", "run_after_load", "reset_before_load", "startup_delay",
    "load_timeout", "needs_fire", "notes", "tags", "cover_url", "favorite",
}
LAUNCH_METHODS = {"auto", "run_prg", "load_prg", "run_crt", "mount_and_load", "mount_only", "dma_first_prg",
                  "t64_extract", "p00_extract", "sid", "mod"}


def media_to_dict(m: Media) -> dict[str, Any]:
    return {"id": m.id, "path": m.path, "storage": m.storage, "format": m.format, "diskNumber": m.disk_number,
            "label": m.label, "size": m.size, "missing": m.missing, "info": m.info or {}}


def game_to_dict(g: Game, include_media: bool = True) -> dict[str, Any]:
    d: dict[str, Any] = {
        "id": g.id, "title": g.title, "alternateNames": g.alternate_names or [], "publisher": g.publisher,
        "year": g.year, "releaseYear": (g.extra or {}).get("releaseYear"),  # of the version they have, when it is a later one
        "genre": g.genre, "category": g.category, "format": g.format, "numDisks": g.num_disks,
        "joystickPort": g.joystick_port, "players": g.players, "preferredLaunch": g.preferred_launch,
        "loadCommand": g.load_command, "runAfterLoad": g.run_after_load, "resetBeforeLoad": g.reset_before_load,
        "startupDelay": g.startup_delay, "loadTimeout": g.load_timeout, "needsFire": g.needs_fire,
        "notes": g.notes, "tags": g.tags or [], "coverUrl": g.cover_url, "favorite": g.favorite,
        "addedAt": g.created_at.replace(tzinfo=g.created_at.tzinfo or UTC).isoformat(),
        "lastPlayed": g.last_played.isoformat() if g.last_played else None, "playCount": g.play_count,
        "sourceRoot": g.source_root,
        "version": (g.extra or {}).get("version"),  # what the file name says: "pal, cr flt"
        "details": (g.extra or {}).get("details"),  # ✨ Fill in details: description, style tags, sources
    }
    if include_media:
        d["media"] = [media_to_dict(m) for m in sorted(g.media, key=lambda m: (m.disk_number, m.path))]
    return d


_API_TO_FIELD = {
    "title": "title", "alternateNames": "alternate_names", "publisher": "publisher", "year": "year",
    "genre": "genre", "category": "category", "joystickPort": "joystick_port", "players": "players",
    "preferredLaunch": "preferred_launch", "loadCommand": "load_command", "runAfterLoad": "run_after_load",
    "resetBeforeLoad": "reset_before_load", "startupDelay": "startup_delay", "loadTimeout": "load_timeout",
    "needsFire": "needs_fire", "notes": "notes", "tags": "tags", "coverUrl": "cover_url", "favorite": "favorite",
}


def correct_disk(g: Game, m: Media, number: int, label: str | None, save: bool) -> str | None:
    """A person's own numbering. Two disks that trade places swap their numbers; every correction survives a scan."""
    role = "save" if save else None
    if save and not any(x.id != m.id and (x.info or {}).get("role") != "save" and not x.missing for x in g.media):
        return "This is the only disk of the game, so it can't be a save disk."
    if save:
        number = SAVE_DISK + sum(x.id != m.id and (x.info or {}).get("role") == "save" for x in g.media)
    for other in g.media if not save else ():
        if other.id != m.id and other.disk_number == number and not other.missing and (other.info or {}).get("role") != "save":
            other.disk_number = m.disk_number if m.disk_number < SAVE_DISK else max(x.disk_number for x in g.media
                                                                                    if x.disk_number < SAVE_DISK) + 1
            other.info = {**(other.info or {}), "mine": {"number": other.disk_number, "label": other.label}}
            break
    m.disk_number, m.label = number, (label or "").strip() or None
    m.info = {**(m.info or {}), "role": role, "mine": {"number": number, "label": m.label}}
    playable = [x for x in g.media if (x.info or {}).get("role") != "save"]
    g.num_disks = max(len(playable), max((x.disk_number for x in playable), default=1), 1)
    return None


class LibraryRepository:
    def __init__(self, session: Session):
        self.s = session

    def get(self, game_id: int) -> Game | None:
        return self.s.get(Game, game_id, options=[selectinload(Game.media)])

    def search(self, q: str = "", *, favorites: bool = False, recent: bool = False, fmt: str | None = None,
               publisher: str | None = None, year: int | None = None, genre: str | None = None,
               category: str | None = None, multiplayer: bool | None = None, joystick_port: int | None = None,
               place: PlaceFilter | None = None, unplayed: bool = False, no_joystick: bool = False,
               year_from: int | None = None, year_to: int | None = None, fits: str | None = None,
               sort: Sort | Literal["added"] | None = None, limit: int = 60, offset: int = 0) -> tuple[list[Game], int]:
        stmt = select(Game).options(selectinload(Game.media))
        if q:
            like = f"%{q.lower()}%"
            nk = normalize_key(q)
            conds = [func.lower(Game.title).like(like), func.lower(Game.publisher).like(like),
                     func.lower(Game.genre).like(like),
                     # ✨ details: style tags + description (SQLite JSON)
                     func.lower(func.coalesce(func.json_extract(Game.extra, "$.details"), "")).like(like)]
            if nk:
                conds.append(Game.normalized_title.like(f"%{nk}%"))
            stmt = stmt.where(or_(*conds))
        if favorites:
            stmt = stmt.where(Game.favorite.is_(True))
        if recent:
            stmt = stmt.where(Game.last_played.is_not(None))
        if fmt:
            stmt = stmt.where(Game.format == fmt)
        if fits:
            stmt = stmt.where(Game.format.in_(sorted(FITS[fits])))
        if publisher:
            stmt = stmt.where(func.lower(Game.publisher) == publisher.lower())
        if year:
            stmt = stmt.where(Game.year == year)
        if genre:
            stmt = stmt.where(func.lower(Game.genre) == genre.lower())
        if category:
            stmt = stmt.where(Game.category == category)
        if unplayed:
            stmt = stmt.where(func.coalesce(Game.play_count, 0) == 0, Game.last_played.is_(None), Game.category == "game")
        if no_joystick:     # only games that are known to work from the keyboard; the port alone is a default, not a fact
            details = func.lower(func.coalesce(func.json_extract(Game.extra, "$.details.tags"), ""))
            stmt = stmt.where(or_(details.like("%keyboard needed%"), func.lower(Game.genre) == "text adventure"))
        if year_from:
            stmt = stmt.where(Game.year >= year_from)
        if year_to:
            stmt = stmt.where(Game.year <= year_to)
        if joystick_port:
            stmt = stmt.where(Game.joystick_port == joystick_port)
        if place:
            stmt = stmt.where(place_condition(place))
        if multiplayer is not None:
            multi = or_(Game.players.like("%2%"), Game.players.like("%3%"), Game.players.like("%4%"),
                        Game.players.like("%-%"))
            stmt = stmt.where(multi if multiplayer else or_(Game.players.is_(None), ~multi))
        total = self.s.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
        order = [Game.last_played.desc()] if recent and not sort else [Game.title.asc()]
        if sort in ("year", "year_desc"):               # not known: last, whichever way it is sorted
            order = [Game.year.is_(None), Game.year.desc() if sort == "year_desc" else Game.year.asc(), *order]
        if sort == "added":
            order = [Game.created_at.desc(), Game.id.desc()]
        games = list(self.s.scalars(stmt.order_by(*order).limit(limit).offset(offset)).unique())
        no_filters = not (favorites or recent or fmt or publisher or year or genre or category or joystick_port or place
                          or multiplayer is not None or unplayed or no_joystick or year_from or year_to)
        if q and not games and offset == 0 and no_filters:
            # nothing contains the text literally: fall back to forgiving title matching
            games = [g for g, sc in self.find_best(q, limit=min(limit, 20)) if sc >= 0.7]
            total = len(games)
        return games, total

    def find_best(self, query: str, category: str | None = None, limit: int = 5) -> list[tuple[Game, float]]:
        """Fuzzy match a spoken/typed title against titles and alternate names."""
        key = normalize_key(query)
        lkey = loose_key(query)
        if not key:
            return []
        stmt = select(Game).options(selectinload(Game.media))
        if category:
            stmt = stmt.where(Game.category == category)
        scored: list[tuple[Game, float]] = []
        for g in self.s.scalars(stmt):
            names = [g.normalized_title] + [normalize_key(a) for a in (g.alternate_names or [])]
            best = 0.0
            if lkey and lkey in {loose_key(t) for t in [g.title, *(g.alternate_names or [])] if t}:
                best = 0.97                   # same title, other spelling ("ghost and goblins" / "Ghosts 'n Goblins")
            for n in names:
                if not n:
                    continue
                if n == key:
                    score = 1.0
                elif n.startswith(key) or key.startswith(n):
                    score = 0.9 * min(len(n), len(key)) / max(len(n), len(key)) + 0.08
                elif key in n:
                    score = 0.75
                else:
                    score = difflib.SequenceMatcher(None, key, n).ratio() * 0.85
                best = max(best, score)
            if best >= 0.55:
                scored.append((g, best))
        scored.sort(key=lambda t: (-t[1], -(t[0].play_count or 0), t[0].title))
        return scored[:limit]

    def update(self, game: Game, changes: dict[str, Any]) -> Game:
        for api_key, value in changes.items():
            field = _API_TO_FIELD.get(api_key, api_key)
            if field not in EDITABLE_GAME_FIELDS:
                raise ValueError(f"field {api_key} is not editable")
            if field == "preferred_launch" and value not in LAUNCH_METHODS:
                raise ValueError(f"preferredLaunch must be one of {sorted(LAUNCH_METHODS)}")
            if field == "joystick_port" and value not in (None, 1, 2):
                raise ValueError("joystickPort must be 1, 2 or null")
            if field == "load_command" and value and (len(value) > 80 or "\n" in value):
                raise ValueError("loadCommand must be a single line of at most 80 characters")
            setattr(game, field, value)
            mine = set((game.extra or {}).get("userFields") or [])
            if field not in mine:                   # set (or emptied) by a person: never filled in automatically again
                game.extra = {**(game.extra or {}), "userFields": sorted(mine | {field})}
            if field == "cover_url":  # a cover chosen by the user is never replaced automatically
                game.extra = {**(game.extra or {}), "coverSource": "user" if value else None}
            if field == "title":
                game.normalized_title = normalize_key(value)
        self.s.commit()
        return game

    def record_play(self, game: Game) -> None:
        game.play_count = (game.play_count or 0) + 1
        game.last_played = datetime.now(UTC)
        self.s.commit()

    def facets(self) -> dict[str, Any]:
        def distinct(col):  # noqa: ANN001
            return [v for v in self.s.scalars(select(col).distinct().where(col.is_not(None)).order_by(col)) if v != ""]
        return {"formats": distinct(Game.format), "publishers": distinct(Game.publisher), "years": distinct(Game.year),
                "genres": distinct(Game.genre), "categories": distinct(Game.category)}

    def stats(self) -> dict[str, Any]:
        return {
            "games": self.s.scalar(select(func.count(Game.id))) or 0,
            "media": self.s.scalar(select(func.count(Media.id))) or 0,
            "favorites": self.s.scalar(select(func.count(Game.id)).where(Game.favorite.is_(True))) or 0,
            "roots": [{"path": r.path, "lastScan": r.last_scan.isoformat() if r.last_scan else None,
                       "fileCount": r.file_count, "lastError": r.last_error}
                      for r in self.s.scalars(select(LibraryRoot))],
        }
