"""Versions of the same game: which library entries belong together, why, and which one a person prefers.

Nothing is ever joined or deleted. Every entry keeps its id, files, favorites and history; a group is only a view over
them, worked out from titles, years, publishers and file contents. A person's decisions are kept as a list of rules that
are applied on top, so each can be undone.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import stat
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from app.library.query import SearchFilters, describe, parse_search
from app.library.repository import LibraryRepository, game_to_dict
from app.library.scanner import variant_of
from app.models.db import Game, Media
from app.models.releases import LibraryRule

from .catalog import LANGUAGE_MARKERS
from .tidy import exact_key

log = logging.getLogger("c64.releases")

CLOUD_ONLY = getattr(stat, "FILE_ATTRIBUTE_OFFLINE", 0x1000) | 0x400000  # reading one would download it
CANT_START = {"tap", "x64"}  # the C64 Ultimate has no start command for these
RELATIONS = {
    "release": "Release",
    "copy": "Exact copy",
    "translation": "Translation",
    "trainer": "With trainer",
    "crack": "Cracked version",
    "dump": "Other dump",
    "format": "Other file type",
}
_LANG_CODES = {"de": "german", "fr": "french", "it": "italian", "es": "spanish", "nl": "dutch", "se": "swedish", "pl": "polish"}
_key = lru_cache(maxsize=60_000)(exact_key)


class NothingToUndo(ValueError):
    pass


def stamp(m: Media) -> str:
    return f"{m.size}:{int(m.mtime or 0)}"


def fingerprint_all(sf, stopped=lambda: False) -> int:  # noqa: ANN001
    """SHA-256 of every file that has none yet. Unchanged files are not read again; no lock is held while reading."""
    with sf() as s:
        here = s.scalars(select(Media).where(Media.storage == "local", Media.missing.is_(False)))
        todo = [
            (m.id, m.path, stamp(m))
            for m in here
            if (m.info or {}).get("sha256Stamp") != stamp(m) or not (m.info or {}).get("sha256")
        ]
    done = 0
    for at in range(0, len(todo), 40):
        found: dict[int, tuple[str, str]] = {}
        for mid, path, mark in todo[at : at + 40]:
            if stopped():
                return done
            try:
                if getattr(os.stat(path), "st_file_attributes", 0) & CLOUD_ONLY:
                    continue
                found[mid] = (hashlib.sha256(Path(path).read_bytes()).hexdigest(), mark)
            except OSError:
                continue
        with sf() as s:
            for mid, (sha, mark) in found.items():
                m = s.get(Media, mid)
                if m is not None and stamp(m) == mark:  # changed meanwhile: next time
                    m.info = {**(m.info or {}), "sha256": sha, "sha256Stamp": mark}
                    done += 1
            s.commit()
    return done


def _file(m: Media) -> str:
    return re.split(r"[\\/]", m.path)[-1]


def _marks(game: Game) -> tuple[str, ...]:
    first = _first(game)
    return variant_of(_file(first)) if first else ()


def _first(game: Game) -> Media | None:
    media = [m for m in game.media if (m.info or {}).get("role") != "save"]
    return min(media, key=lambda m: (m.missing, m.disk_number, m.id), default=None)


def _contents(game: Game) -> tuple[str, ...]:
    return tuple(sorted((m.info or {}).get("sha256") or f"?{m.id}" for m in game.media if (m.info or {}).get("role") != "save"))


def relation(marks: Iterable[str], title: str, name: str) -> tuple[str, str]:
    marks = list(marks)
    for mark in marks:
        words = set(re.findall(r"[a-zà-ÿ]+", mark))
        lang = next(
            (k for k, v in LANGUAGE_MARKERS.items() if words & {k, *(x.strip(" ()[]") for x in v if len(x) > 4)}), None
        ) or _LANG_CODES.get(mark)
        if lang and lang != "english":
            return "translation", f"The file name says {lang.capitalize()}"
    if re.search(r"\+\s*\d+[a-z]?\b", f"{title} {name}", re.I) or any(re.match(r"t(?:\s|\d|$)|.*\btrain", m) for m in marks):
        return "trainer", "The file name shows a trainer"
    if any(re.match(r"cr(?:\s|$)|.*\bcrack", m) for m in marks):
        return "crack", "The file name shows a crack"
    if any(re.fullmatch(r"[abo]\d*|m(?:\s.*)?|!|alt.*|bad dump", m) for m in marks):
        return "dump", "The file name shows another dump"
    return "release", "Same title"


class Releases:
    def __init__(self, container):  # noqa: ANN001
        self.c = container
        self.sf = container.sf
        self._cache: tuple[tuple, dict[int, list[int]], dict[int, int], set[frozenset[int]]] | None = None

    def refresh(self) -> int:
        self._cache = None
        return fingerprint_all(self.sf)

    # ------------------------------------------------------------ groups
    def _groups(self) -> tuple[dict[int, list[int]], dict[int, int], set[frozenset[int]]]:
        """(every game id → the ids of its group, → the preferred id a person chose, pairs that stay apart)."""
        with self.sf() as s:
            rules = [
                (r.id, r.kind, r.data or {})
                for r in s.scalars(select(LibraryRule).where(LibraryRule.undone.is_(False)).order_by(LibraryRule.id))
            ]
            sign = (
                *s.execute(select(func.count(Game.id), func.max(Game.id), func.max(Game.updated_at))).one(),
                tuple(r[0] for r in rules),
            )
            if self._cache and self._cache[0] == sign:
                return self._cache[1:]
            rows = s.execute(select(Game.id, Game.title, Game.category, Game.year, Game.publisher).order_by(Game.id)).all()
        found: dict[tuple, list[tuple[list[int], int | None, str | None]]] = {}
        groups: dict[int, list[int]] = {}
        for gid, title, category, year, publisher in rows:
            key = _key(title)
            pub = re.sub(r"[^a-z0-9]", "", (publisher or "").lower()) or None
            places = found.setdefault((key or f"#{gid}", category), [])
            for n, (ids, y, p) in enumerate(places):
                if y and year and p and pub and y != year and p != pub:
                    continue  # another game with the same name
                ids.append(gid)
                places[n] = (ids, y or year, p or pub)
                groups[gid] = ids
                break
            else:
                groups[gid] = [gid]
                places.append((groups[gid], year, pub))
        preferred: dict[int, int] = {}
        apart: set[frozenset[int]] = set()
        for _, kind, data in rules:
            ids = [i for i in data.get("ids", []) if i in groups]
            if kind == "split" and ids and len(groups[ids[0]]) > 1:
                groups[ids[0]].remove(ids[0])
                groups[ids[0]] = [ids[0]]
            elif kind == "merge" and len(ids) > 1:
                target = groups[ids[0]]
                for i in ids[1:]:
                    if i not in target:
                        groups[i].remove(i)
                        target.append(i)
                        groups[i] = target
            elif kind == "ignore" and len(ids) > 1:
                apart.add(frozenset(ids))
        for _, kind, data in rules:
            if kind == "prefer" and data.get("ids") and data["ids"][0] in groups:
                for i in groups[data["ids"][0]]:
                    preferred[i] = data["ids"][0]
        self._cache = (sign, groups, preferred, apart)
        return groups, preferred, apart

    def versions(self, game_id: int) -> dict[str, Any]:
        groups, preferred, _ = self._groups()
        if game_id not in groups:
            raise LookupError("game not found")
        with self.sf() as s:
            by_hand = {
                i
                for r in s.scalars(select(LibraryRule).where(LibraryRule.undone.is_(False), LibraryRule.kind == "merge"))
                for i in (r.data or {}).get("ids", [])
            }
            games = list(s.scalars(select(Game).where(Game.id.in_(groups[game_id])).order_by(Game.id)))
            rows = []
            for g in games:
                first = _first(g)
                name = _file(first) if first else g.title
                kind, why = relation(_marks(g), g.title, name)
                rows.append({"g": g, "first": first, "file": name, "relation": kind, "reason": why, "contents": _contents(g)})
            order = list(RELATIONS)
            rows.sort(
                key=lambda r: (
                    order.index(r["relation"]),
                    r["first"] is None or r["first"].missing,
                    -(r["g"].play_count or 0),
                    len(_marks(r["g"])),
                    r["g"].id,
                )
            )
            main = rows[0]
            seen: dict[tuple, str] = {}
            members = []
            for r in rows:
                g, sure = r["g"], 100
                if r["contents"] in seen and not any(x.startswith("?") for x in r["contents"]):
                    r["relation"], r["reason"] = "copy", f"The same contents as {seen[r['contents']]}"
                elif g.id in by_hand:
                    r["reason"] = "You put these together"
                elif r is not main:
                    same = [
                        w
                        for w, a, b in (("year", g.year, main["g"].year), ("publisher", g.publisher, main["g"].publisher))
                        if a and b and str(a).lower() == str(b).lower()
                    ]
                    differ = [
                        w
                        for w, a, b in (("year", g.year, main["g"].year), ("publisher", g.publisher, main["g"].publisher))
                        if a and b and str(a).lower() != str(b).lower()
                    ]
                    sure = 60 if differ else 70 + 12 * len(same)
                    if r["relation"] == "release" and g.format != main["g"].format:
                        r["relation"] = "format"
                    r["reason"] += (f", {' and '.join(same)}" if same else "") + (f"; the {differ[0]} differs" if differ else "")
                seen.setdefault(r["contents"], r["file"])
                marks = " ".join(_marks(g))
                region = [x for x in ("PAL", "NTSC") if re.search(rf"(?i)\b{x}\b", marks)]
                members.append(
                    {
                        "gameId": g.id,
                        "title": g.title,
                        "file": r["file"],
                        "format": g.format,
                        "year": g.year,
                        "publisher": g.publisher,
                        "relation": r["relation"],
                        "label": RELATIONS[r["relation"]],
                        "region": "/".join(region) or None,
                        "version": (g.extra or {}).get("version"),
                        "confidence": sure,
                        "reason": r["reason"],
                        "disks": g.num_disks,
                        "playCount": g.play_count,
                        "missing": r["first"] is None or r["first"].missing,
                    }
                )
            me = next(g for g in games if g.id == game_id)
            mixed = self._mixed(me)
        chosen = preferred.get(game_id)
        auto = next((m["gameId"] for m in members if not m["missing"]), members[0]["gameId"])
        return {
            "gameId": game_id,
            "members": members,
            "preferred": chosen or auto,
            "preferredBy": "you" if chosen else "auto",
            "mixed": mixed,
            "undo": self._last(),
        }

    @staticmethod
    def _mixed(g: Game) -> list[dict[str, Any]]:
        """Files that sit in one entry although two of them claim to be the same disk (older versions joined them)."""
        here = [m for m in g.media if not m.missing and (m.info or {}).get("role") != "save"]
        numbers = [m.disk_number for m in here]
        if len(set(numbers)) == len(numbers):
            return []
        return [
            {"mediaId": m.id, "file": _file(m), "disk": m.disk_number, "version": ", ".join(variant_of(_file(m)))}
            for m in sorted(here, key=lambda m: (variant_of(_file(m)), m.disk_number))
        ]

    def preferred(self, game_id: int) -> int:
        """The version a person chose for this game, or the game itself."""
        return self._groups()[1].get(game_id, game_id)

    # ------------------------------------------------------------ decisions
    def _rule(self, kind: str, data: dict[str, Any]) -> None:
        with self.sf() as s:
            s.add(LibraryRule(kind=kind, data=data))
            s.commit()

    def _check(self, ids: list[int]) -> None:
        groups = self._groups()[0]
        if not ids or any(i not in groups for i in ids):
            raise LookupError("game not found")

    def merge(self, ids: list[int]) -> dict[str, Any]:
        ids = list(dict.fromkeys(ids))
        self._check(ids)
        if len(ids) < 2:
            raise ValueError("Choose at least two games.")
        self._rule("merge", {"ids": ids})
        return self.versions(ids[0])

    def split(self, game_id: int) -> dict[str, Any]:
        self._check([game_id])
        if len(self._groups()[0][game_id]) < 2:
            raise ValueError("This game is on its own already.")
        self._rule("split", {"ids": [game_id]})
        return self.versions(game_id)

    def prefer(self, game_id: int) -> dict[str, Any]:
        self._check([game_id])
        self._rule("prefer", {"ids": [game_id]})
        return self.versions(game_id)

    def ignore(self, ids: list[int]) -> dict[str, Any]:
        """Two entries that may stay as they are: they leave the duplicate report."""
        ids = sorted(set(ids))
        self._check(ids)
        if len(ids) < 2:
            raise ValueError("Choose at least two games.")
        self._rule("ignore", {"ids": ids})
        return {"ok": True}

    def split_files(self, game_id: int, media_ids: list[int]) -> dict[str, Any]:
        """Some files of one entry become an entry of their own. The files stay where they are."""
        with self.sf() as s:
            g = s.get(Game, game_id)
            if g is None:
                raise LookupError("game not found")
            move = [m for m in g.media if m.id in set(media_ids)]
            if not move or len(move) == len(g.media) or len(move) != len(set(media_ids)):
                raise ValueError("Choose some of this game's files, not all of them.")
            new = Game(
                group_key=f"{g.group_key}|f{min(m.id for m in move)}",
                title=g.title,
                normalized_title=g.normalized_title,
                alternate_names=list(g.alternate_names or []),
                publisher=g.publisher,
                year=g.year,
                genre=g.genre,
                category=g.category,
                format=move[0].format,
                players=g.players,
                joystick_port=g.joystick_port,
                tags=list(g.tags or []),
                source_root=g.source_root,
                cover_url=g.cover_url,
                num_disks=len(move),
                extra={"version": ", ".join(variant_of(_file(move[0])))},
                media=[],
            )
            while s.scalar(select(Game.id).where(Game.group_key == new.group_key)):
                new.group_key += "x"
            s.add(new)
            before = {"numDisks": g.num_disks, "disks": {str(m.id): m.disk_number for m in g.media}}
            for m in move:
                m.game = new
            s.flush()
            s.expire(g, ["media"])
            for game in (g, new):
                numbers = [m.disk_number for m in game.media]
                if len(set(numbers)) != len(numbers):
                    for n, m in enumerate(sorted(game.media, key=lambda m: (m.disk_number, _file(m).lower())), 1):
                        m.disk_number = n
                game.num_disks = len(game.media)
            s.add(LibraryRule(kind="split_files", data={"from": g.id, "to": new.id, "media": [m.id for m in move], **before}))
            s.commit()
            return {"gameId": new.id, "title": new.title}

    def _last(self) -> dict[str, Any] | None:
        with self.sf() as s:
            r = s.scalar(select(LibraryRule).where(LibraryRule.undone.is_(False)).order_by(LibraryRule.id.desc()).limit(1))
            return {"kind": r.kind, "at": r.at.isoformat()} if r else None

    def undo(self) -> dict[str, Any]:
        """Takes back the last decision."""
        with self.sf() as s:
            r = s.scalar(select(LibraryRule).where(LibraryRule.undone.is_(False)).order_by(LibraryRule.id.desc()).limit(1))
            if r is None:
                raise NothingToUndo("There is nothing to undo.")
            if r.kind == "split_files":
                old, new = s.get(Game, r.data["from"]), s.get(Game, r.data["to"])
                if old is not None and new is not None:
                    if new.play_count or new.favorite or new.notes or {m.id for m in new.media} != set(r.data["media"]):
                        raise NothingToUndo(
                            f"The separated {new.title} has been used since, so it stays. "
                            "Use Keep together to show both as versions of one game."
                        )
                    for m in list(new.media):
                        m.game = old
                    s.flush()
                    s.expire(new, ["media"])
                    s.expire(old, ["media"])
                    for m in old.media:
                        m.disk_number = r.data["disks"].get(str(m.id), m.disk_number)
                    old.num_disks = r.data["numDisks"]
                    s.delete(new)
            r.undone = True
            kind = r.kind
            s.commit()
        self._cache = None
        return {"undone": kind, "undo": self._last()}

    # ------------------------------------------------------------ duplicates and search
    def duplicates(self) -> list[list[dict[str, Any]]]:
        """Library entries with exactly the same contents, without the pairs a person wants to keep."""
        apart = self._groups()[2]
        same: dict[tuple, list[dict[str, Any]]] = {}
        with self.sf() as s:
            media: dict[int, list[str | None]] = {}
            for gid, info in s.execute(select(Media.game_id, Media.info).where(Media.missing.is_(False))):
                media.setdefault(gid, []).append((info or {}).get("sha256"))
            titles = dict(s.execute(select(Game.id, Game.title)).all())
        for gid, shas in media.items():
            if all(shas):
                same.setdefault(tuple(sorted(shas)), []).append({"id": gid, "title": titles.get(gid, "?")})  # type: ignore[type-var]
        return [
            sorted(v, key=lambda x: x["id"])
            for v in same.values()
            if len(v) > 1 and not any(frozenset(x["id"] for x in v) <= a for a in apart)
        ]

    def similar(self, game_id: int, limit: int = 20) -> list[tuple[Game, list[str]]]:
        """Games that share something known with this one, with the reasons. No guess when nothing is known."""
        group = set(self._groups()[0].get(game_id, []))
        with self.sf() as s:
            me = s.get(Game, game_id)
            if me is None:
                raise LookupError("game not found")

            def tags(g: Game) -> set[str]:
                return set(((g.extra or {}).get("details") or {}).get("tags") or [])

            mine, out = tags(me), []
            for g in LibraryRepository(s).search(category=me.category, limit=100_000)[0]:
                if g.id in group:
                    continue
                score, why = 0, []
                if me.genre and g.genre and me.genre.lower() == g.genre.lower():
                    score, why = score + 4, [*why, f"also {g.genre}"]
                if shared := mine & tags(g):
                    score, why = score + 2 * len(shared), [*why, ", ".join(sorted(shared))]
                if me.publisher and g.publisher and me.publisher.lower() == g.publisher.lower():
                    score, why = score + 2, [*why, f"also by {g.publisher}"]
                if me.year and g.year and abs(me.year - g.year) <= 1:
                    score, why = score + 1, [*why, f"from {g.year}"]
                if me.players and g.players and me.players == g.players:
                    score, why = score + 1, [*why, f"{g.players} players"]
                if score:
                    out.append((score, g, why))
            out.sort(key=lambda x: (-x[0], x[1].title.lower()))
            return [(g, why) for _, g, why in out[:limit]]

    def can_start(self, g: Game) -> bool:
        first = _first(g)
        return first is not None and not first.missing and first.format not in CANT_START

    def find(self, f: dict[str, Any], limit: int = 40) -> dict[str, Any]:
        """Runs checked filters. {"items", "total", "filters", "text", "duplicates"?}."""
        f = SearchFilters(**f).given()
        if f.get("duplicates"):
            pairs = self.duplicates()
            return {
                "items": [],
                "total": len(pairs),
                "filters": f,
                "duplicates": pairs[:100],
                "text": f"{len(pairs)} games are in your library more than once with the same contents."
                if pairs
                else "No game is in your library twice with the same contents.",
            }
        if f.get("similar_to"):
            with self.sf() as s:
                hit = next((g for g, sc in LibraryRepository(s).find_best(f["similar_to"], limit=1) if sc >= 0.7), None)
                gid, title = (hit.id, hit.title) if hit else (None, f["similar_to"])
            if gid is None:
                return {"items": [], "total": 0, "filters": f, "text": f"“{title}” is not in your library."}
            found = self.similar(gid, limit)
            items = [{**game_to_dict(g, include_media=False), "why": "; ".join(why)} for g, why in found]
            return {
                "items": items,
                "total": len(items),
                "filters": f,
                "text": f"Games like {title}:"
                if items
                else f"Nothing in your library shares a known genre, style, publisher or year with {title}. "
                "Fill in details on its page to compare more.",
            }
        args = {
            k: v
            for k, v in f.items()
            if k
            in (
                "favorites",
                "recent",
                "unplayed",
                "multiplayer",
                "no_joystick",
                "year",
                "year_from",
                "year_to",
                "genre",
                "publisher",
                "joystick_port",
            )
        }
        with self.sf() as s:
            games, total = LibraryRepository(s).search(f.get("q") or "", limit=100_000 if f.get("compatible") else limit, **args)
            if f.get("compatible"):
                games = [g for g in games if self.can_start(g)]
                total = len(games)
            items = [game_to_dict(g, include_media=False) for g in games[:limit]]
        return {
            "items": items,
            "total": total,
            "filters": f,
            "text": f"{total} {'game' if total == 1 else 'games'} — {describe(f)}."
            if total
            else f"No game in your library is {describe(f)}, as far as its details are filled in.",
        }

    def genres(self) -> list[str]:
        with self.sf() as s:
            return [g for g in s.scalars(select(Game.genre).distinct().where(Game.genre.is_not(None))) if g]

    def sentence(self, text: str) -> dict[str, Any] | None:
        f = parse_search(text, self.genres())
        return self.find(f) if f else None


def attach(container) -> Releases:  # noqa: ANN001
    return Releases(container)
