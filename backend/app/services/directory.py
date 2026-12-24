"""🧭 Web directory: C64 and Amiga sites, communities, archives and channels, kept fresh by the scheduler.

* ``app/data/directory.json`` holds the sites. One entry = name, address, section, and optionally a ``feed`` that
  What's new reads (see ``feeds()``), so adding a site or a news source is one line in that file.
* ``refresh()`` (weekly) opens every site once: is it still there, has the address turned into a gambling site or a
  parked page, and does it offer a news feed we don't read yet? Those feeds are used from then on, limited to
  Commodore stories. It also reads a few community link lists and lists the sites we don't have ("Newly found").
* ``refresh_shelves()`` (daily) lists popular titles that can be loaded with one click (see ``sources``).

Only public pages are read, one visit per site. Facebook, Reddit, YouTube and sites that refuse automatic readers
are plain links. The results live in DATA_DIR/directory.json.
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import re
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from . import sources

log = logging.getLogger("c64.directory")

DATA = Path(__file__).parent.parent / "data" / "directory.json"
AT_ONCE = 8
MAX_PAGE = 2_000_000
MAX_FOUND = 400                       # newly found sites kept
# Community pages that list many C64 sites; their robots.txt allows reading them.
LINK_LISTS = [
    {"label": "AMID64", "url": "https://amid64.de/links?view=list"},
    {"label": "HVSC", "url": "https://hvsc.c64.org/links"},
]
LINK_ONLY = re.compile(r"(^|\.)(facebook|reddit|youtube|meetup|discord|twitter|x|instagram)\.(com|gg)$")
_GAMBLING = re.compile(r"\b(casinos?|gambling|betting|sportsbook|slots?|togel|judi)\b", re.I)
_PARKED = re.compile(r"domain (?:name )?(?:is|may be) for sale|buy this domain|domain parking", re.I)
_LINK = re.compile(r"<link\b[^>]+>", re.I)
_ANCHOR = re.compile(r'<a\b[^>]*\bhref="(https?://[^"]+)"[^>]*>(.*?)</a>', re.I | re.S)


@lru_cache(maxsize=1)
def entries() -> tuple[dict[str, Any], ...]:
    return tuple(json.loads(DATA.read_text(encoding="utf-8")))


def feeds() -> list[dict[str, Any]]:
    """The news, video and release feeds of the directory's sites, as What's new reads them."""
    return [{"label": e["name"], **e["feed"]} for e in entries() if e.get("feed")]


def host(url: str) -> str:
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


def _title(page: str) -> str:
    m = re.search(r"<title[^>]*>(.*?)</title>", page, re.I | re.S)
    return re.sub(r"\s+", " ", html.unescape(m.group(1))).strip()[:120] if m else ""


def judge(status: int, page: str) -> str:
    """ok · blocked (refuses automatic readers; opens fine in a browser) · down · taken (now something else)."""
    if status in (401, 403, 405, 406, 429, 503):
        return "blocked"
    if status >= 400:
        return "down"
    if _GAMBLING.search(_title(page)) or _PARKED.search(page[:20000]):
        return "taken"
    return "ok"


def find_feed(page: str, base: str) -> str | None:
    """The site's own news feed, as announced in its page (never one on another site, never a comments feed)."""
    for tag in _LINK.findall(page[:200_000]):
        if not re.search(r"application/(rss|atom)\+xml", tag, re.I) or re.search("comment", tag, re.I):
            continue
        m = re.search(r'href=["\']([^"\']+)', tag)
        url = urljoin(base, html.unescape(m.group(1))) if m else ""
        if urlparse(url).scheme in ("http", "https") and host(url) == host(base) and not re.search(r"sess|sid=", url, re.I):
            return url[:500]
    return None


def new_links(page: str, base: str, known: set[str], label: str) -> list[dict[str, str]]:
    """Sites a link list has and we don't, one per host."""
    out = []
    for url, text in _ANCHOR.findall(page):
        url, name = html.unescape(url), re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text))).strip()
        h = host(url)
        if not h or h in known or h == host(base) or LINK_ONLY.search(h) or not 3 <= len(name) <= 80:
            continue
        if _GAMBLING.search(f"{name} {h}"):
            continue
        known.add(h)
        out.append({"name": h if name.startswith("http") else name, "url": url[:500], "via": label})
    return out


class DirectoryService:
    def __init__(self, data_path, client=None):  # noqa: ANN001
        self.data_path = data_path
        self._client = client or (lambda: sources._client(timeout=20))
        self._data: dict[str, Any] | None = None
        self._lock = asyncio.Lock()
        self._shelf_lock = asyncio.Lock()

    # ------------------------------------------------------------ what we know
    @property
    def _file(self) -> Path:
        return Path(self.data_path()) / "directory.json"

    @property
    def data(self) -> dict[str, Any]:
        if self._data is None:
            try:
                self._data = json.loads(self._file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._data = {}
            for k, empty in (("sites", {}), ("found", []), ("shelves", []), ("checkedAt", None), ("shelvesAt", None)):
                self._data.setdefault(k, empty)
        return self._data

    def _save(self) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self._file)

    def feeds(self) -> list[dict[str, Any]]:
        """Shipped feeds (minus sites that were taken over) plus the ones found by the weekly check."""
        sites = self.data["sites"]
        out = []
        for e in entries():
            seen = sites.get(e["url"]) or {}
            if seen.get("state") == "taken":
                continue
            if e.get("feed"):
                out.append({"label": e["name"], **e["feed"]})
            elif seen.get("feed"):
                amiga = "Amiga" in e["section"]
                out.append({"label": e["name"], "source": f"site:{host(e['url'])}"[:40], "kind": "news", "url": seen["feed"],
                            "max": 5, **({"topic": "amiga"} if amiga else {"filter": True})})
        return out

    def listing(self) -> dict[str, Any]:
        sites = self.data["sites"]
        out = []
        for e in entries():
            seen = sites.get(e["url"]) or {}
            out.append({"section": e["section"], "name": e["name"], "url": e["url"], "note": e.get("note"),
                        "news": bool(e.get("source") or e.get("feed") or seen.get("feed")) and seen.get("state") != "taken",
                        "loads": bool(e.get("loads")), "store": bool(e.get("store")), "state": seen.get("state")})
        out += [{"section": "Newly found", "name": f["name"], "url": f["url"], "note": f"Listed by {f['via']}", "news": False,
                 "loads": False, "store": False, "state": None} for f in self.data["found"]]
        return {"entries": out, "checkedAt": self.data["checkedAt"], "checking": self._lock.locked()}

    def shelves(self) -> dict[str, Any]:
        return {"shelves": self.data["shelves"] or [sources.covert_shelf()], "updatedAt": self.data["shelvesAt"]}

    # ------------------------------------------------------------ weekly: the sites
    async def _open(self, client: httpx.AsyncClient, url: str) -> tuple[int, str, str]:
        async with client.stream("GET", url) as r:
            body = bytearray()
            async for chunk in r.aiter_bytes():
                body.extend(chunk)
                if len(body) > MAX_PAGE:
                    break
            return r.status_code, bytes(body).decode(r.charset_encoding or "utf-8", "replace"), str(r.url)

    async def _check(self, client: httpx.AsyncClient, gate: asyncio.Semaphore, e: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {"state": "down", "at": datetime.now(UTC).isoformat()}
        async with gate:
            try:
                status, page, final = await self._open(client, e["url"])
            except (httpx.HTTPError, OSError, ValueError):
                return out
            out["state"] = judge(status, page)
            wanted = out["state"] == "ok" and not (e.get("feed") or e.get("source") or e.get("noFeed"))
            if wanted and (url := find_feed(page, final)):
                try:
                    status, body, _ = await self._open(client, url)
                    if status == 200 and re.search(r"<(rss|feed|rdf:RDF)\b", body[:3000]) and re.search(r"<(item|entry)\b", body):
                        out["feed"] = url
                except (httpx.HTTPError, OSError, ValueError):
                    pass
        return out

    async def refresh(self) -> dict[str, Any]:
        async with self._lock:
            before = {u: s.get("feed") for u, s in self.data["sites"].items()}
            todo = {e["url"]: e for e in entries() if not LINK_ONLY.search(host(e["url"]))}
            gate = asyncio.Semaphore(AT_ONCE)
            async with self._client() as client:
                results = await asyncio.gather(*(self._check(client, gate, e) for e in todo.values()))
                sites = dict(zip(todo, results, strict=True))
                if results and all(r["state"] == "down" for r in results):
                    raise RuntimeError("no site answered: is this computer online?")     # keep what we know
                known = {host(e["url"]) for e in entries()}
                found: list[dict[str, str]] = []
                errors = []
                for lst in LINK_LISTS:
                    try:
                        status, page, _ = await self._open(client, lst["url"])
                        if status != 200:
                            raise ValueError(f"HTTP {status}")
                        found += new_links(page, lst["url"], known, lst["label"])
                    except (httpx.HTTPError, OSError, ValueError) as exc:
                        log.info("link list %s failed: %s", lst["label"], exc)
                        errors.append(lst["label"])
                        kept = [f for f in self.data["found"] if f["via"] == lst["label"] and host(f["url"]) not in known]
                        known |= {host(f["url"]) for f in kept}
                        found += kept
            self.data.update(sites=sites, found=found[:MAX_FOUND], checkedAt=datetime.now(UTC).isoformat())
            self._save()
            fresh = sum(1 for u, s in sites.items() if s.get("feed") and not before.get(u))
            return {"checked": len(sites), "found": len(self.data["found"]), "new": fresh, "errors": errors}

    # ------------------------------------------------------------ daily: titles to load
    async def refresh_shelves(self) -> dict[str, Any]:
        async with self._shelf_lock:
            shelves, errors = await sources.read_shelves({s["key"]: s for s in self.data["shelves"]})
            self.data.update(shelves=shelves, shelvesAt=datetime.now(UTC).isoformat())
            self._save()
            return {"items": sum(len(s["items"]) for s in shelves), "errors": errors}


def attach(container) -> DirectoryService:  # noqa: ANN001
    service = DirectoryService(lambda: container.config.settings.data_path)
    container.news.directory = service
    return service
