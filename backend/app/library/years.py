"""Release years: read from names, and lists put in order by them. A year that is not known stays unknown and sorts last."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from typing import Any, Literal

Sort = Literal["title", "year", "year_desc"]

_YEAR = re.compile(r"\((19[7-9]\d|20[0-2]\d)\)")


def year_in(path: str) -> int | None:
    """"Games/Out Run (1987)(US Gold).d64" → 1987: from the file's name, else from the folder it is in."""
    for part in path.replace("\\", "/").split("/")[:-3:-1]:
        if m := _YEAR.search(part):
            return int(m.group(1))
    return None


def in_order(rows: Iterable[Any], sort: Sort, year: Callable[[Any], int | None]) -> list[Any]:
    """``rows`` come in title order, and keep it within a year."""
    rows = list(rows)
    if sort == "title":
        return rows
    sign = -1 if sort == "year_desc" else 1
    return sorted(rows, key=lambda r: (not year(r), sign * (year(r) or 0)))
