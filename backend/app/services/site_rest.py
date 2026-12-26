"""Leaving a website alone after it said "too many requests" (HTTP 429, or 503).

One pause per site, shared by everything the console does there by itself (popularity numbers, event pages, pictures,
automatic downloads), and kept over a restart. What a person clicks still goes through, one request at a time.
"""

from __future__ import annotations

import json
import logging
import time
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx

log = logging.getLogger("c64.sites")
REST = 12 * 3600                # seconds without automatic requests after a refusal
LONGEST = 7 * 86400             # a site may ask for longer, but not forever
TOO_MANY = (429, 503)
SLOW_DOWN = "CSDb is limiting requests right now. Try again later."


def _asked(value: str | None) -> float:
    """Retry-After: seconds, or a date."""
    if not value:
        return 0.0
    try:
        return float(value)
    except ValueError:
        try:
            return parsedate_to_datetime(value).timestamp() - time.time()
        except (TypeError, ValueError):
            return 0.0


class SiteRest:
    def __init__(self, data_path=None):  # noqa: ANN001 - a function that gives the data folder
        self._data_path = data_path
        self._until: dict[str, float] = {}
        try:
            d = json.loads(self._file.read_text(encoding="utf-8")) if self._file else {}
            self._until = {str(k): min(float(v), time.time() + LONGEST) for k, v in d.items()}
        except (OSError, ValueError, TypeError, AttributeError):
            pass

    @property
    def _file(self) -> Path | None:
        return self._data_path() / "site-rest.json" if self._data_path else None

    def resting(self, site: str) -> bool:
        return self._until.get(site, 0) > time.time()

    def refused(self, site: str, answer: httpx.Response | BaseException) -> bool:
        """Note a refusal. False when this answer was something else."""
        r = answer.response if isinstance(answer, httpx.HTTPStatusError) else answer
        if not isinstance(r, httpx.Response) or r.status_code not in TOO_MANY:
            return False
        pause = min(max(REST, _asked(r.headers.get("retry-after"))), LONGEST)
        log.info("%s says too many requests: nothing automatic there for %.0f hours", site, pause / 3600)
        self._until[site] = time.time() + pause
        if self._file:
            try:
                self._file.write_text(json.dumps(self._until), encoding="utf-8")
            except OSError as exc:
                log.info("the pause was not kept: %s", exc)
        return True
