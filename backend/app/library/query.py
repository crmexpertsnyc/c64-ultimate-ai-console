"""Plain sentences about the library → checked filters, without AI ("two player games from 1986").

A sentence only counts when every word of it is understood: "find bruce lee" and "find 1942" stay title searches.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

_START = re.compile(
    r"^(?:please\s+)?(?:(?:can|could) you\s+)?(?:search(?: for)?|find(?: me)?|show(?: me)?|list|look for|give me|"
    r"what|which|do i have)\s+",
    re.I,
)
_YEAR = r"(19[89]\d|20[0-4]\d)"
_FILLER = re.compile(
    r"\b(?:games?|titles?|that|which|i|i've|have|has|do|does|are|is|for|from|made|released|in|the|with|can|be|"
    r"played|play|by|on|and|some|any|all|my|to|of|a|an|me|only|need|needs|using|it|there|please)\b|[,.?!]",
    re.I,
)
_RULES: tuple[tuple[re.Pattern[str], dict[str, Any]], ...] = tuple(
    (re.compile(p, re.I), v)
    for p, v in (
        (r"\b(?:two|2|multi)[\s-]?players?\b|\bfor (?:two|2)(?: players| people)?\b|\bmultiplayer\b", {"multiplayer": True}),
        (r"\b(?:one|1|single)[\s-]?players?\b", {"multiplayer": False}),
        (r"\b(?:without|no|not needing|don't need|do not need) (?:a |any )?joystick\b|\bkeyboard only\b", {"no_joystick": True}),
        (
            r"\bnever (?:been )?(?:played|started|tried)\b|\b(?:haven't|have not|not yet) (?:yet )?(?:played|started|tried)\b|"
            r"\bunplayed\b",
            {"unplayed": True},
        ),
        (r"\bfavou?rites?\b", {"favorites": True}),
        (r"\brecently played\b|\bplayed (?:recently|lately)\b", {"recent": True}),
        (
            r"\b(?:that )?(?:work|works|run|runs|compatible)(?: (?:on|with))? (?:this|my) (?:machine|c64|commodore|ultimate)\b|"
            r"\bcompatible(?: games)?\b",
            {"compatible": True},
        ),
        (r"\bduplicates?\b|\btwice\b|\bdouble (?:games|copies)\b", {"duplicates": True}),
    )
)


class SearchFilters(BaseModel):
    """Everything a search may ask for. An AI answer has to fit this too: anything else is refused."""

    model_config = ConfigDict(extra="forbid")

    q: str | None = Field(None, max_length=80)
    favorites: bool | None = None
    recent: bool | None = None
    unplayed: bool | None = None
    multiplayer: bool | None = None
    no_joystick: bool | None = None
    joystick_port: int | None = Field(None, ge=1, le=2)
    year: int | None = Field(None, ge=1980, le=2049)
    year_from: int | None = Field(None, ge=1980, le=2049)
    year_to: int | None = Field(None, ge=1980, le=2049)
    genre: str | None = Field(None, max_length=60)
    publisher: str | None = Field(None, max_length=120)
    similar_to: str | None = Field(None, max_length=120)
    compatible: bool | None = None
    duplicates: bool | None = None

    def given(self) -> dict[str, Any]:
        return self.model_dump(exclude_none=True)


def parse_search(text: str, genres: Iterable[str] = ()) -> dict[str, Any] | None:
    """The filters a sentence asks for, or None when it is not (only) about filters."""
    t = re.sub(r"\s+", " ", (text or "").strip().replace("’", "'"))
    if re.match(r"(?i)(?:play|load|launch|start|run)\b", t):
        return None
    body = _START.sub("", t)
    if m := re.fullmatch(r"(?i)(?:other |more |some )?(?:games?|titles?) (?:like|similar to) (.{2,80}?)[.?!]*", body):
        return {"similar_to": m[1].strip(" \"“”'")}
    rest, out = f" {body} ", {}
    for rx, value in _RULES:
        if rx.search(rest):
            rest = rx.sub(" ", rest)
            out.update(value)
    clear = bool(out)  # these phrases say by themselves that a search is meant
    for rx, make in (
        (rf"\bbetween {_YEAR} and {_YEAR}\b|\b{_YEAR}\s?(?:-|to)\s?{_YEAR}\b", None),
        (r"\b(?:19|')?([89])0'?s\b", lambda m: {"year_from": 1900 + int(m[1]) * 10, "year_to": 1909 + int(m[1]) * 10}),
        (rf"\bbefore {_YEAR}\b", lambda m: {"year_to": int(m[1]) - 1}),
        (rf"\b(?:after|since) {_YEAR}\b", lambda m: {"year_from": int(m[1]) + 1}),
        (rf"\b(?:from|of|in|year) (?:the year )?{_YEAR}\b", lambda m: {"year": int(m[1])}),
    ):
        if m := re.search(rx, rest, re.I):
            years = [int(g) for g in m.groups() if g] if make is None else []
            out.update(make(m) if make else {"year_from": min(years), "year_to": max(years)})
            rest = rest[: m.start()] + " " + rest[m.end() :]
            break
    for g in sorted(genres, key=len, reverse=True):
        if m := re.search(rf"(?i)\b{re.escape(g)}\b", rest):
            out["genre"] = g
            rest = rest[: m.start()] + " " + rest[m.end() :]
            break
    if not out or _FILLER.sub(" ", rest).strip():
        return None
    return out if clear or re.search(r"(?i)\b(?:games?|titles?)\b", body) else None


def describe(f: dict[str, Any]) -> str:
    """ "two or more players, from 1986" for the answer, so a person can see how the sentence was understood."""
    out = []
    if f.get("multiplayer") is not None:
        out.append("two or more players" if f["multiplayer"] else "one player")
    for key, words in (
        ("no_joystick", "known to work without a joystick"),
        ("unplayed", "never played"),
        ("favorites", "favorites"),
        ("recent", "played recently"),
        ("compatible", "that should work on this machine"),
    ):
        if f.get(key):
            out.append(words)
    if f.get("genre"):
        out.append(f["genre"])
    if f.get("publisher"):
        out.append(f"by {f['publisher']}")
    if f.get("year"):
        out.append(f"from {f['year']}")
    if f.get("year_from") and f.get("year_to"):
        out.append(f"from {f['year_from']} to {f['year_to']}")
    elif f.get("year_from"):
        out.append(f"from {f['year_from']} on")
    elif f.get("year_to"):
        out.append(f"up to {f['year_to']}")
    if f.get("q"):
        out.append(f"“{f['q']}”")
    return ", ".join(out)
