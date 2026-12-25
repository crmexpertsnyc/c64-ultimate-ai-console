"""Which stick is this? The C64 only gives a port name ("USB1"), and two sticks get the same one when they are swapped.

A stick is recognized by what is in its top folder: names, sizes and dates. Files come and go, so half of the smaller
set is enough; the date in each entry keeps two sticks with the same folder names apart. Nothing is written on a stick
to mark it.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from .storage import Entry

Top = list[list[Any]]                   # [name, size, date], sorted
KEEP = 500
EVERYWHERE = {"system volume information", "$recycle.bin", "found.000", ".trashes", ".spotlight-v100", ".fseventsd"}


def family(root: str) -> str:
    """A stick can move to another USB port, but never into the SD slot."""
    return "usb" if root.lower().startswith("usb") else root.partition("#")[0].lower()


def top_of(entries: Iterable[Entry]) -> Top:
    return sorted([e.name.casefold(), e.size, " ".join(e.modified.split())] for e in entries
                  if e.name.casefold() not in EVERYWHERE)[:KEEP]


def _same_day(a: str, b: str) -> bool:
    """ "Dec 24 04:12", and half a year later "Dec 24 2026": the C64 shows a time or a year."""
    x, y = a.split(), b.split()
    if x[:2] != y[:2]:
        return False
    return x == y or (len(x) == len(y) == 3 and (":" in x[2]) != (":" in y[2]))


def shared(a: Top, b: Top) -> float:
    """How much of the smaller top folder is also in the other: 0 to 1."""
    if not a or not b:
        return 0.0
    there = {(name, size): date for name, size, date in b}
    hits = sum(1 for name, size, date in a if (name, size) in there and _same_day(date, there[name, size]))
    return hits / min(len(a), len(b))


def recognize(now: dict[str, Top], known: list[tuple[int, str, str, Top | None]]) -> dict[str, int]:
    """{port: top folder} and [(id, first port, last port, top folder or None if never looked at)] → {port: id}.
    A port that is left out holds a stick that was not seen before."""
    out: dict[str, int] = {}
    used: set[int] = set()

    def take(port: str, stick: int) -> None:
        out[port] = stick
        used.add(stick)

    pairs = sorted(((shared(top, old), last == port, port, i) for port, top in now.items()
                    for i, first, last, old in known if old is not None and family(first) == family(port)),
                   key=lambda p: (-p[0], not p[1], p[3]))
    for score, _, port, i in pairs:
        if score >= 0.5 and port not in out and i not in used:
            take(port, i)
    for port in now:
        if port in out:
            continue
        for i, first, last, old in known:
            # known by its port only (from before sticks were told apart), or empty at the last look and still or no longer so
            if i not in used and ((old is None and first == port) or (old == [] and last == port)):
                take(port, i)
                break
    return out
