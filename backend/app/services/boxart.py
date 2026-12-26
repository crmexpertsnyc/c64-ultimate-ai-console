"""Box art from the libretro thumbnails collection (as used by RetroArch).

Its public GitHub repository has folders of PNGs named after the game (No-Intro style, e.g.
"Last Ninja, The (Europe).png"): Named_Boxarts – box scans, Named_Titles – title screens.
(thumbnails.libretro.com, used before, no longer lists or serves them.)
The folder listings are cached for a week; matched images are downloaded once into DATA_DIR/art.
Images remain the property of their publishers; they are shown only in your own library.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import urllib.parse
from pathlib import Path
from typing import Any

import httpx

from app.library.scanner import normalize_key

log = logging.getLogger("c64.boxart")

REPO = "libretro-thumbnails/Commodore_-_64"
TREES = f"https://api.github.com/repos/{REPO}/git/trees"
IMAGES = f"https://raw.githubusercontent.com/{REPO}/master"
KINDS = {"boxart": "Named_Boxarts", "title": "Named_Titles"}
INDEX_MAX_AGE = 7 * 86400
RETRY_AFTER = 60                                    # seconds before a failed listing is asked for again
_TRAINER = re.compile(r"\s*\+\s*\d+\s*[a-z]*\s*$", re.I)     # "Mayhem in Monsterland +5"
MAX_BYTES = 4 * 1024 * 1024

# Prefer the plain original release over variants.
_REGION_RANK = {"(usa, europe)": 0, "(europe)": 1, "(usa)": 2, "(world)": 0}
_VARIANT_WORDS = ("budget", "compilation", "collection", "b-", "beta", "proto", "demo", "sample", "hack",
                  "alt", "bonus", "re-release", "rerelease")


def base_title(filename: str) -> str:
    """'Last Ninja, The (Europe) (Budget).png' → 'The Last Ninja'."""
    name = re.sub(r"\.png$", "", filename, flags=re.I)
    name = re.sub(r"\s*[\(\[][^\)\]]*[\)\]]", "", name).strip()
    m = re.match(r"^(.*),\s*(The|A|An)$", name, flags=re.I)
    if m:
        name = f"{m.group(2)} {m.group(1)}"
    return name.replace("_", " ").strip()


def variant_rank(filename: str) -> tuple[int, int, int]:
    low = filename.lower()
    tags = re.findall(r"\([^)]*\)", low)
    region = min((_REGION_RANK.get(t, 3) for t in tags), default=3)
    variant = sum(1 for t in tags if any(w in t for w in _VARIANT_WORDS))
    return (variant, region, len(tags))


def safe_art_name(kind: str, filename: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", filename.lower().removesuffix(".png")).strip("-")[:90]
    return f"libretro-{kind}-{slug}.png"


class BoxArtService:
    def __init__(self, data_dir_provider):  # noqa: ANN001
        self._data_dir = data_dir_provider
        self._index: dict[str, dict[str, list[str]]] | None = None
        self._failed_at: float | None = None
        self._lock = asyncio.Lock()

    @property
    def folder(self) -> Path:
        p = self._data_dir() / "art"
        p.mkdir(parents=True, exist_ok=True)
        return p

    async def index(self) -> dict[str, dict[str, list[str]]]:
        """{kind: {normalized title: [filenames]}}, cached on disk for a week. A failure is never kept as "no covers"."""
        async with self._lock:
            if self._index:
                return self._index
            cache, old = self.folder / "libretro-index.json", {}
            try:
                old = json.loads(cache.read_text(encoding="utf-8"))
                if old and time.time() - cache.stat().st_mtime < INDEX_MAX_AGE:
                    self._index = old
                    return old
            except (OSError, ValueError):
                pass
            if self._failed_at is not None and time.monotonic() - self._failed_at < RETRY_AFTER:
                return old
            try:
                index = await self._listing()
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                log.warning("the cover collection could not be read: %s", exc)
                self._failed_at = time.monotonic()
                return old
            self._failed_at = None
            cache.write_text(json.dumps(index), encoding="utf-8")
            self._index = index
            return index

    async def _listing(self) -> dict[str, dict[str, list[str]]]:
        index: dict[str, dict[str, list[str]]] = {}
        async with httpx.AsyncClient(timeout=40, follow_redirects=True) as c:
            async def tree(ref: str) -> list[dict[str, Any]]:
                r = await c.get(f"{TREES}/{ref}")
                r.raise_for_status()
                return r.json()["tree"]
            folders = {e["path"]: e["sha"] for e in await tree("master")}
            for kind, folder in KINDS.items():
                by_title: dict[str, list[str]] = {}
                for e in await tree(folders[folder]):
                    if e["path"].lower().endswith(".png"):
                        by_title.setdefault(normalize_key(base_title(e["path"])), []).append(e["path"])
                index[kind] = by_title
        if not all(index.values()):
            raise ValueError("an empty listing")
        return index

    @property
    def out_of_reach(self) -> bool:
        """The last try to read the collection failed, and there is no older listing to go by."""
        return self._failed_at is not None and not self._index

    async def find(self, title: str, kinds: tuple[str, ...] = ("boxart", "title")) -> tuple[str, str] | None:
        """Best (kind, filename) for a game title, or None."""
        key = normalize_key(title)
        if not key:
            return None
        idx = await self.index()
        for kind in kinds:
            names = idx.get(kind, {}).get(key)
            if names:
                return kind, sorted(names, key=variant_rank)[0]
        return None

    async def fetch(self, kind: str, filename: str) -> Path | None:
        target = self.folder / safe_art_name(kind, filename)
        if target.exists():
            return target
        url = f"{IMAGES}/{KINDS[kind]}/{urllib.parse.quote(filename)}"
        try:
            async with httpx.AsyncClient(timeout=30, follow_redirects=True) as c:
                r = await c.get(url)
        except httpx.HTTPError as exc:
            log.info("box art download failed: %s", exc)
            return None
        if r.status_code != 200 or not r.content.startswith(b"\x89PNG") or len(r.content) > MAX_BYTES:
            return None
        target.write_bytes(r.content)
        return target

    async def art_for(self, title: str, alternates: list[str] | None = None) -> tuple[str, Path] | None:
        """Find and download art for a title (or one of its alternate names)."""
        names = [title, *(alternates or [])]
        for name in dict.fromkeys([*names, *(_TRAINER.sub("", base_title(n)) for n in names)]):
            found = await self.find(name)
            if found:
                path = await self.fetch(*found)
                if path:
                    return found[0], path
        return None

    def describe(self) -> dict[str, Any]:
        idx = self._index or {}
        return {kind: len(v) for kind, v in idx.items()}
