"""Two copies of RetroPilot share one library: on one computer, or in one home network. No account and no cloud.

One copy connects to the other with a code and then does all the work: it asks what the other has, copies the games that
are missing on either side and evens out favorites and ratings. Games are recognised by the contents of their files, so
other names or folders do not make duplicates.

Nothing is ever deleted or overwritten. A game that a person removed on one side after a sync stays away there, and stays
where it is on the other. Only game files on the computers are copied; nothing is sent to a C64 and nothing is started.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import ipaddress
import json
import logging
import secrets
import shutil
import socket
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select

from app.library.scanner import LIBRARY_EXTENSIONS
from app.library.titles import title_key
from app.models.db import Game, Media, Profile, Rating, utcnow
from app.models.library_sync import SyncFile, SyncPeer
from app.profiles import DEFAULT
from app.version import PACKAGED

from .assembly64 import safe_name

log = logging.getLogger("c64.sync")

PROTOCOL = 1
CODE_LETTERS = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"        # nothing that looks like something else
CODE_SECONDS, CODE_TRIES = 600, 5
LARGEST = 64 * 1024 * 1024                                # one game with all its files
MOST_FILES = 60
LONGEST_LIST = 60 * 1024 * 1024
KEEP_FREE = 500 * 1024 * 1024
NEARBY_PORTS = (8064, 8065, 8074, 8075, 8076)             # where a copy on this computer usually is
SHARED_NET = ipaddress.ip_network("100.64.0.0/10")        # Tailscale
TEXTS = {"publisher": 255, "genre": 100, "players": 20}
CATEGORIES = {"game", "music", "demo", "tool"}


class SyncError(Exception):
    """Something the person can be told as it is."""


class Unreachable(SyncError):
    pass


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def same_game(a: set[str], b: set[str]) -> int:
    """How many files two games share, or 0. More than half: an empty save disk is in many games."""
    n = len(a & b)
    return n if n * 2 > min(len(a), len(b)) else 0


def best(files: set[str], games: list[dict[str, Any]], by_file: dict[str, list[int]]) -> dict[str, Any] | None:
    near = {i for f in files for i in by_file.get(f, [])}
    score, i = max(((same_game(files, games[i]["shas"]), -i) for i in near), default=(0, 0))
    return games[-i] if score else None


def merged(here: Any, there: Any, before: Any, nothing: Any, newer_there: bool = False) -> Any:
    """The side that changed since the last sync wins. Never synced: whoever has something."""
    if here == there:
        return here
    if before is None:
        return there if here == nothing or (there != nothing and newer_there) else here
    if here == before:
        return there
    if there == before:
        return here
    return there if newer_there else here


async def home_address(url: str) -> str:
    """http://host:port of a copy in this home. Addresses on the internet are refused: the library is not sent there."""
    url = url.strip()
    u = urlsplit(url if "://" in url else f"http://{url}")
    try:
        port = u.port
    except ValueError:
        port = -1
    if u.scheme not in ("http", "https") or not u.hostname or u.username or port == -1:
        raise SyncError("This is not an address. It looks like 192.168.1.20:8064.")
    port = port or (443 if u.scheme == "https" else 8064)
    try:
        found = await asyncio.to_thread(socket.getaddrinfo, u.hostname, port, 0, socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise Unreachable(f"There is no computer called {u.hostname} in this network.") from None
    for *_, addr in found:
        ip = ipaddress.ip_address(addr[0].split("%")[0])
        if not (ip.is_loopback or ip.is_private or ip in SHARED_NET) or ip.is_unspecified:
            raise SyncError("Only a computer in your home network can be connected, not one on the internet.")
    host = f"[{u.hostname}]" if ":" in u.hostname else u.hostname
    return f"{u.scheme}://{host}:{port}"


def _local(url: str) -> bool:
    return urlsplit(url).hostname in ("127.0.0.1", "localhost", "::1")


class LibrarySync:
    transport: httpx.AsyncBaseTransport | None = None      # tests connect two apps without a network

    def __init__(self, container):  # noqa: ANN001
        self.c, self.sf = container, container.sf
        self.me = secrets.token_hex(8)                      # new with every start: only tells "that is myself"
        self._code: dict[str, Any] | None = None
        self._task: asyncio.Task | None = None
        self._new: list[int] = []                           # arrived here, still without a cover
        self.progress: dict[str, Any] | None = None

    async def stop(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    @property
    def name(self) -> str:
        kind = "Windows app" if PACKAGED else "browser version"
        return f"RetroPilot on {socket.gethostname()} ({kind})"[:80]

    # ------------------------------------------------------------------ what is here
    def _fingerprints(self, paths: list[str]) -> dict[str, tuple[str, int]]:
        """File → (SHA-256, size). A file is read again only when its size or date changed."""
        out: dict[str, tuple[str, int]] = {}
        with self.sf() as s:
            known = {r.path: r for r in s.scalars(select(SyncFile))}
        fresh = []
        for path in paths:
            try:
                st = Path(path).stat()
                k = known.get(path)
                if k and (k.size, k.mtime) == (st.st_size, st.st_mtime):
                    out[path] = (k.sha, k.size)
                elif 0 < st.st_size <= LARGEST:
                    sha = hashlib.sha256(Path(path).read_bytes()).hexdigest()
                    out[path] = (sha, st.st_size)
                    fresh.append(SyncFile(path=path, size=st.st_size, mtime=st.st_mtime, sha=sha))
            except OSError:
                continue
        gone = known.keys() - set(paths)
        with self.sf() as s:
            for r in fresh:
                s.merge(r)
            for path in gone:
                if (r := s.get(SyncFile, path)) is not None:
                    s.delete(r)
            s.commit()
        return out

    def games(self) -> list[dict[str, Any]]:
        """Every game with files on this computer. Without paths: they are nobody else's business."""
        with self.sf() as s:
            rows = [(g, [m for m in g.media if m.storage == "local" and not m.missing]) for g in s.scalars(select(Game))]
        prints = self._fingerprints([m.path for _, media in rows for m in media])
        out = []
        for g, media in rows:
            files = [{"sha": prints[m.path][0], "name": Path(m.path).name, "size": prints[m.path][1], "disk": m.disk_number,
                      "label": m.label, "path": m.path} for m in media if m.path in prints]
            if not files or len(files) != len(media) or len(files) > MOST_FILES or sum(f["size"] for f in files) > LARGEST:
                continue
            out.append({"id": g.id, "title": g.title, "year": g.year, "category": g.category, "joystickPort": g.joystick_port,
                        **{k: getattr(g, k) for k in TEXTS}, "favorite": bool(g.favorite), "files": files,
                        "shas": {f["sha"] for f in files}})
        return out

    def ratings(self) -> dict[str, dict[str, Any]]:
        """Per person: the first one here is the first one there, the others go by name."""
        with self.sf() as s:
            who = {p.id: "" if p.id == DEFAULT else p.name.casefold() for p in s.scalars(select(Profile))}
            return {f"{who[r.profile_id]}|{r.title_key}": {"title": r.title, "value": r.value, "at": _time(r.updated_at)}
                    for r in s.scalars(select(Rating)) if r.profile_id in who}

    def library(self) -> dict[str, Any]:
        with self.sf() as s:
            people = ["" if p.id == DEFAULT else p.name.casefold() for p in s.scalars(select(Profile))]
        return {"sync": PROTOCOL, "name": self.name, "people": people, "ratings": self.ratings(), "games": [
            {**{k: v for k, v in g.items() if k not in ("id", "shas")},
             "files": [{k: v for k, v in f.items() if k != "path"} for f in g["files"]]} for g in self.games()]}

    # ------------------------------------------------------------------ one game as a parcel
    def pack(self, game: dict[str, Any]) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            facts = {k: v for k, v in game.items() if k not in ("id", "shas", "files", "favorite")}
            facts["files"] = [{k: v for k, v in f.items() if k != "path"} for f in game["files"]]
            z.writestr("game.json", json.dumps(facts))
            for n, f in enumerate(game["files"]):
                data = Path(f["path"]).read_bytes()
                if hashlib.sha256(data).hexdigest() != f["sha"]:
                    raise SyncError(f"{f['name']} changed while it was copied")
                z.writestr(str(n), data)
        return buf.getvalue()

    def pack_file(self, sha: str) -> bytes:
        game = next((g for g in self.games() if sha in g["shas"]), None)
        if game is None:
            raise LookupError("This game is no longer here.")
        return self.pack(game)

    @staticmethod
    def unpack(data: bytes) -> tuple[dict[str, Any], list[tuple[str, bytes]]]:
        """Checked before anything is written: sizes, file types, names and contents."""
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                sizes = {i.filename: i.file_size for i in z.infolist()}
                if len(sizes) > MOST_FILES + 1 or sizes["game.json"] > 200_000 or sum(sizes.values()) > LARGEST + 200_000:
                    raise SyncError("The game is too large.")
                facts = json.loads(z.read("game.json"))
                files, used = [], set()
                for n, f in enumerate(facts["files"]):
                    name = safe_name(Path(str(f["name"]).replace("\\", "/")).name[-120:])
                    if Path(name).suffix.lower() not in LIBRARY_EXTENSIONS:
                        raise SyncError(f"{name} is not a C64 file.")
                    if name.casefold() in used:
                        name = f"{n + 1}-{name}"
                    used.add(name.casefold())
                    content = z.read(str(n))
                    if hashlib.sha256(content).hexdigest() != f["sha"]:
                        raise SyncError(f"{name} arrived damaged.")
                    files.append((name, content))
                if not files or not str(facts["title"]).strip():
                    raise SyncError("The game has no files.")
                return facts, files
        except (zipfile.BadZipFile, KeyError, ValueError, TypeError, AttributeError, RuntimeError, NotImplementedError) as exc:
            raise SyncError("The game arrived damaged.") from exc

    async def receive(self, data: bytes) -> int:
        """Add a game from the other copy. One that is here already stays as it is."""
        facts, files = await asyncio.to_thread(self.unpack, data)
        here = await asyncio.to_thread(self.games)
        there = best({hashlib.sha256(d).hexdigest() for _, d in files}, here, _by_file(here))
        if there:
            return there["id"]
        data_path = self.c.settings.data_path
        if shutil.disk_usage(data_path).free < KEEP_FREE + sum(len(d) for _, d in files):
            raise SyncError("There is not enough room on this computer's disk.")
        title = str(facts["title"]).strip()[:255]
        gid = await self.c.imports.add_files(files, title, "sync")
        await asyncio.to_thread(self._describe, gid, title, facts, [n for n, _ in files])
        self._new.append(gid)
        return gid

    def _describe(self, gid: int, title: str, facts: dict[str, Any], names: list[str]) -> None:
        with self.sf() as s:
            g = s.get(Game, gid)
            if g is None:
                return
            g.title, g.normalized_title = title, title_key(title)
            for k, most in TEXTS.items():
                if isinstance(facts.get(k), str):
                    setattr(g, k, facts[k][:most])
            if isinstance(facts.get("year"), int) and 1970 < facts["year"] < 2100:
                g.year = facts["year"]
            if facts.get("category") in CATEGORIES:
                g.category = facts["category"]
            if facts.get("joystickPort") in (1, 2):
                g.joystick_port = facts["joystickPort"]
            media = {Path(m.path).name: m for m in s.scalars(select(Media).where(Media.game_id == gid))}
            for name, f in zip(names, facts["files"], strict=True):
                m = media.get(name)
                if m and isinstance(f.get("disk"), int) and 0 < f["disk"] <= MOST_FILES:
                    m.disk_number = f["disk"]
                if m and isinstance(f.get("label"), str):
                    m.label = f["label"][:100]
            s.commit()

    def covers(self) -> None:
        """Covers for what just arrived, in the background and only when online pictures are allowed."""
        ids, self._new = self._new, []
        if ids and self.c.settings.COVER_ART_ONLINE:
            try:
                self.c.start_cover_refresh(ids)
            except RuntimeError:
                pass                                        # one is running; the library's own button gets the rest

    # ------------------------------------------------------------------ favorites and ratings
    def mark(self, favorites: list[dict[str, Any]], ratings: dict[str, dict[str, Any]]) -> None:
        here = self.games() if favorites else []
        by_file = _by_file(here)
        with self.sf() as s:
            for f in favorites:
                g = best(set(f["shas"]), here, by_file)
                row = s.get(Game, g["id"]) if g else None
                if row is not None:
                    row.favorite = bool(f["value"])
            who = {"" if p.id == DEFAULT else p.name.casefold(): p.id for p in s.scalars(select(Profile))}
            for key, r in ratings.items():
                pid, title = who.get(key.partition("|")[0]), str(r["title"])[:255]
                if pid is None or r["value"] not in (-1, 0, 1) or not title_key(title):
                    continue
                row = s.scalar(select(Rating).where(Rating.profile_id == pid, Rating.title_key == title_key(title)))
                if r["value"] == 0:
                    if row is not None:
                        s.delete(row)
                elif row is not None:
                    row.value = r["value"]
                else:
                    s.add(Rating(profile_id=pid, title_key=title_key(title), title=title, value=r["value"]))
            s.commit()

    # ------------------------------------------------------------------ being connected to
    def new_code(self) -> dict[str, Any]:
        code = "".join(secrets.choice(CODE_LETTERS) for _ in range(8))
        self._code = {"code": code, "until": time.time() + CODE_SECONDS, "tries": CODE_TRIES}
        return {"code": f"{code[:4]}-{code[4:]}", "minutes": CODE_SECONDS // 60}

    def pair(self, code: str, name: str, me: str) -> dict[str, Any]:
        if me == self.me:
            raise SyncError("That is this same RetroPilot.")
        c = self._code
        if c is None or c["until"] < time.time() or c["tries"] <= 0:
            raise SyncError("The code is no longer valid. Make a new one on the other RetroPilot.")
        c["tries"] -= 1
        if not secrets.compare_digest(_plain(code).encode(), c["code"].encode()):
            raise SyncError("The code is not right.")
        self._code = None
        token = secrets.token_urlsafe(32)
        with self.sf() as s:
            s.add(SyncPeer(name=name.strip()[:80] or "RetroPilot", token_hash=_hash(token)))
            s.commit()
        return {"token": token, "name": self.name}

    def known(self, token: str) -> int | None:
        with self.sf() as s:
            return s.scalar(select(SyncPeer.id).where(SyncPeer.token_hash == _hash(token))) if token else None

    def visited(self, peer_id: int) -> None:
        with self.sf() as s:
            p = s.get(SyncPeer, peer_id)
            if p is not None:
                p.last_at = utcnow()
                s.commit()
        self.covers()

    # ------------------------------------------------------------------ connecting
    async def _ask(self, method: str, url: str, token: str | None = None, most: int = LARGEST + 1_000_000,
                   timeout: float = 120, **kw: Any) -> bytes:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=5), trust_env=False, follow_redirects=False,
                                         transport=self.transport) as client, \
                    client.stream(method, url, headers=headers, **kw) as r:
                data = bytearray()
                async for part in r.aiter_bytes():
                    data += part
                    if len(data) > most:
                        raise SyncError("The other RetroPilot sent too much.")
        except httpx.HTTPError as exc:
            log.info("%s: %s", url, exc)
            raise Unreachable("The other RetroPilot does not answer. Is it running?") from None
        if r.status_code == 401:
            raise SyncError("The other RetroPilot no longer knows this one. Remove it here and connect again.")
        if r.status_code >= 300:
            why = None
            try:
                why = json.loads(data)["detail"]
            except (ValueError, KeyError, TypeError):
                pass
            raise SyncError(why[:300] if isinstance(why, str) and r.status_code in (400, 403)
                            else f"The other RetroPilot reported a problem (HTTP {r.status_code}).")
        return bytes(data)

    async def _json(self, *a: Any, **kw: Any) -> dict[str, Any]:
        try:
            d = json.loads(await self._ask(*a, **kw))
        except ValueError:
            d = None
        if not isinstance(d, dict):
            raise SyncError("There is something else at this address, or a RetroPilot that is too old for syncing.")
        return d

    async def nearby(self) -> list[dict[str, Any]]:
        """Other copies on this same computer. Nothing else in the network is looked at."""
        with self.sf() as s:
            have = set(s.scalars(select(SyncPeer.url)))

        async def look(port: int) -> dict[str, Any] | None:
            url = f"http://127.0.0.1:{port}"
            try:
                d = await self._json("GET", f"{url}/api/sync/v1/hello", most=10_000, timeout=2)
                return None if d["me"] == self.me else {"url": url, "name": str(d["name"])[:80], "connected": url in have}
            except (SyncError, KeyError):
                pass
            try:
                h = await self._json("GET", f"{url}/api/health", most=10_000, timeout=2)
                return {"url": url, "name": f"RetroPilot {h['version']}"[:80], "tooOld": True} if "frontendBuild" in h else None
            except (SyncError, KeyError):
                return None
        return [x for x in await asyncio.gather(*(look(p) for p in NEARBY_PORTS)) if x]

    async def connect(self, url: str, code: str) -> int:
        url = await home_address(url)
        if self.running:
            raise SyncError("Wait until the sync that is running has finished.")
        if not _plain(code):
            if not _local(url):
                raise SyncError("Enter the code that the other RetroPilot shows.")
            # Another copy on this same computer trusts requests from here anyway, so nobody has to type its code.
            code = str((await self._json("POST", f"{url}/api/sync/code", most=10_000, timeout=20, json={})).get("code", ""))
        got = await self._json("POST", f"{url}/api/sync/v1/pair", most=10_000, timeout=20,
                               json={"code": code, "name": self.name, "me": self.me})
        if not isinstance(got.get("token"), str):
            raise SyncError("There is something else at this address.")
        with self.sf() as s:
            p = s.scalar(select(SyncPeer).where(SyncPeer.url == url)) or SyncPeer(url=url)
            p.name, p.token = str(got.get("name") or "RetroPilot")[:80], got["token"][:100]
            s.add(p)
            s.commit()
            return p.id

    async def remove(self, peer_id: int) -> None:
        p = self._peer(peer_id)
        if self.running and self.progress and self.progress["peer"] == peer_id:
            raise SyncError("Wait until the sync has finished.")
        with self.sf() as s:
            s.delete(s.get(SyncPeer, peer_id))
            s.commit()
        if p.url and p.token:
            try:
                await self._ask("DELETE", f"{p.url}/api/sync/v1/me", p.token, most=10_000, timeout=5)
            except SyncError as exc:
                log.info("the other copy was not told: %s", exc)

    def change(self, peer_id: int, auto: bool | None = None, forget: bool = False) -> None:
        self._peer(peer_id)
        with self.sf() as s:
            p = s.get(SyncPeer, peer_id)
            if auto is not None:
                p.auto = auto and bool(p.url)
            if forget:
                p.seen = []
            s.commit()

    def _peer(self, peer_id: int) -> SyncPeer:
        with self.sf() as s:
            p = s.get(SyncPeer, peer_id)
            if p is None:
                raise LookupError("This connection no longer exists.")
            return p

    # ------------------------------------------------------------------ syncing
    @property
    def running(self) -> bool:
        return bool(self._task and not self._task.done())

    async def _compare(self, p: SyncPeer) -> dict[str, Any]:
        if not p.url:
            raise SyncError("Start the sync on the other RetroPilot: that one connected to this one.")
        there = await self._json("GET", f"{p.url}/api/sync/v1/library", p.token, most=LONGEST_LIST)
        try:
            theirs = [{**g, "title": str(g["title"]), "favorite": bool(g["favorite"]),
                       "shas": {str(f["sha"]) for f in g["files"]},
                       "size": sum(int(f["size"]) for f in g["files"])} for g in there["games"]]
            ratings = {str(k): {"title": str(r["title"]), "value": int(r["value"]), "at": float(r["at"])}
                       for k, r in there["ratings"].items()}
            people = {str(x) for x in there["people"]}
            if there["sync"] != PROTOCOL:
                raise SyncError("The two versions of RetroPilot do not fit together. Update the older one.")
        except (KeyError, TypeError, ValueError, AttributeError):
            raise SyncError("The other RetroPilot sent something this one does not understand. Update the older one.") from None
        here = await asyncio.to_thread(self.games)
        by_file, seen = _by_file(here), set(p.seen or [])
        both, met, plan = [], set(), {"get": [], "put": [], "goneHere": [], "goneThere": []}
        for g in theirs:
            mine = best(g["shas"], here, by_file) if g["shas"] else None
            if mine:
                both.append((mine, g))
                met.add(mine["id"])
            elif g["shas"]:
                plan["goneHere" if same_game(g["shas"], seen) else "get"].append(g)
        for g in here:
            if g["id"] not in met:
                plan["goneThere" if same_game(g["shas"], seen) else "put"].append(g)
        return {**plan, "both": both, "ratings": ratings, "people": people}

    async def preview(self, peer_id: int) -> dict[str, Any]:
        d = await self._compare(self._peer(peer_id))

        def part(games: list[dict[str, Any]]) -> dict[str, Any]:
            return {"count": len(games), "bytes": sum(f["size"] for g in games for f in g["files"]),
                    "titles": sorted(g["title"] for g in games)[:200]}
        return {**{k: part(d[k]) for k in ("get", "put", "goneHere", "goneThere")}, "both": len(d["both"])}

    def start(self, peer_id: int) -> None:
        self._peer(peer_id)
        if self.running:
            raise SyncError("A sync is running already.")
        self.progress = {"peer": peer_id, "done": 0, "total": 0, "title": None}
        self._task = asyncio.create_task(self._run(peer_id), name="library-sync")

    async def _run(self, peer_id: int) -> str:
        self.progress = {"peer": peer_id, "done": 0, "total": 0, "title": None}
        ok, problems = True, []
        try:
            async with self.c.audit.action("system", "library.sync", self._peer(peer_id).name) as rec:
                text, problems = await self._sync(peer_id)
                rec.set_response({"result": text})
        except SyncError as exc:
            ok, text = False, str(exc)
        except Exception:  # noqa: BLE001 - shown on the page, details in the log
            log.exception("library sync failed")
            ok, text = False, "The sync stopped because of a problem. Try again; nothing was lost."
        finally:
            self.progress = None
            self.covers()
        with self.sf() as s:
            p = s.get(SyncPeer, peer_id)
            if p is not None:
                p.last = {"ok": ok, "text": text, "problems": problems[:20], "at": datetime.now(UTC).isoformat()}
                if ok:
                    p.last_at = utcnow()
                s.commit()
        return text

    async def _sync(self, peer_id: int) -> tuple[str, list[str]]:
        p = self._peer(peer_id)
        d = await self._compare(p)
        self.progress["total"] = len(d["get"]) + len(d["put"])
        problems: list[str] = []
        both, came, went = list(d["both"]), 0, 0
        for way, games in (("get", d["get"]), ("put", d["put"])):
            for g in games:
                self.progress["title"] = g["title"]
                try:
                    if way == "get":
                        data = await self._ask("GET", f"{p.url}/api/sync/v1/games/{min(g['shas'])}", p.token)
                        await self.receive(data)
                        came += 1
                        both.append(({**g, "favorite": False}, g))
                    else:
                        data = await asyncio.to_thread(self.pack, g)
                        await self._ask("POST", f"{p.url}/api/sync/v1/games", p.token, content=data)
                        went += 1
                        both.append((g, {**g, "favorite": False}))
                except Unreachable:
                    self._remember(peer_id, both)
                    raise
                except (SyncError, OSError) as exc:
                    problems.append(f"{g['title']}: {exc}")
                self.progress["done"] += 1
        self.progress["title"] = None
        self._remember(peer_id, both)
        marks = await self._marks(p, both, d)
        text = f"{_n(came, 'game')} came here, {_n(went, 'game')} went there"
        if marks:
            text += f", {_n(marks, 'favorite or rating', 'favorites and ratings')} updated"
        if problems:
            text += f", {_n(len(problems), 'game')} could not be copied"
        return text, problems

    def _remember(self, peer_id: int, both: list[tuple[dict[str, Any], dict[str, Any]]]) -> None:
        with self.sf() as s:
            p = s.get(SyncPeer, peer_id)
            if p is not None:
                p.seen = sorted(set(p.seen or []).union(*(a["shas"] | b["shas"] for a, b in both)))
                s.commit()

    async def _marks(self, p: SyncPeer, both: list, d: dict[str, Any]) -> int:
        """Favorites and ratings, compared with how they were after the last sync."""
        fav_here, fav_there, favorites = [], [], {}
        for mine, theirs in both:
            shared = min((mine["shas"] & theirs["shas"]) or mine["shas"])
            want = merged(mine["favorite"], theirs["favorite"], (p.favorites or {}).get(shared), False)
            favorites[shared] = want
            for side, now in ((fav_here, mine["favorite"]), (fav_there, theirs["favorite"])):
                if now != want:
                    side.append({"shas": sorted(mine["shas"] & theirs["shas"]), "value": want})
        here = await asyncio.to_thread(self.ratings)
        with self.sf() as s:
            people = {"" if x.id == DEFAULT else x.name.casefold() for x in s.scalars(select(Profile))} & d["people"]
        rate_here, rate_there, ratings = {}, {}, {}
        for key in here.keys() | d["ratings"].keys() | (p.ratings or {}).keys():
            if key.partition("|")[0] not in people:
                continue
            a, b, before = here.get(key), d["ratings"].get(key), (p.ratings or {}).get(key)
            if a is None and b is None:
                continue
            va, vb = a["value"] if a else 0, b["value"] if b else 0
            want = merged(va, vb, before, 0, newer_there=bool(b and (not a or b["at"] > a["at"])))
            if want:
                ratings[key] = want
            change = {"title": (a or b)["title"], "value": want}
            if va != want:
                rate_here[key] = change
            if vb != want:
                rate_there[key] = change
        await self._ask("POST", f"{p.url}/api/sync/v1/marks", p.token, most=10_000,
                        json={"favorites": fav_there, "ratings": rate_there})
        await asyncio.to_thread(self.mark, fav_here, rate_here)
        with self.sf() as s:
            row = s.get(SyncPeer, p.id)
            if row is not None:
                row.favorites, row.ratings = favorites, ratings
                s.commit()
        return len({tuple(f["shas"]) for f in fav_here + fav_there}) + len(rate_here.keys() | rate_there.keys())

    # ------------------------------------------------------------------ by itself
    def why_not(self) -> str | None:
        with self.sf() as s:
            on = s.scalar(select(SyncPeer.id).where(SyncPeer.auto.is_(True), SyncPeer.url.is_not(None)).limit(1))
        return None if on else "off: connect another RetroPilot and switch it on (Play → Library sync)"

    async def run_auto(self) -> str:
        if self.running:
            return "one is running already"
        with self.sf() as s:
            ids = list(s.scalars(select(SyncPeer.id).where(SyncPeer.auto.is_(True), SyncPeer.url.is_not(None))))
        out = []
        for i in ids:
            self._task = asyncio.create_task(self._run(i), name="library-sync")
            out.append(await self._task)
        return "; ".join(out)[:300] or "nothing to sync"

    def status(self) -> dict[str, Any]:
        with self.sf() as s:
            peers = [{"id": p.id, "name": p.name, "url": p.url, "auto": p.auto, "last": p.last or None,
                      "lastAt": datetime.fromtimestamp(_time(p.last_at), UTC).isoformat() if p.last_at else None}
                     for p in s.scalars(select(SyncPeer).order_by(SyncPeer.id))]
        return {"name": self.name, "running": self.running, "progress": self.progress if self.running else None, "peers": peers,
                "timetable": bool(self.c.settings.NEWS_MONITOR)}


def _by_file(games: list[dict[str, Any]]) -> dict[str, list[int]]:
    out: dict[str, list[int]] = {}
    for i, g in enumerate(games):
        for sha in g["shas"]:
            out.setdefault(sha, []).append(i)
    return out


def _plain(code: str) -> str:
    return "".join(x for x in code.upper() if x.isalnum())


def _time(at: datetime) -> float:
    return (at if at.tzinfo else at.replace(tzinfo=UTC)).timestamp()


def _n(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def attach(container) -> LibrarySync:  # noqa: ANN001
    return LibrarySync(container)
