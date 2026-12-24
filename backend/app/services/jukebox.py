"""🎵 SID jukebox: C64 music from the High Voltage SID Collection, played on the real SID chip.

* Search: Assembly64 mirrors HVSC (categories 18 music, 19 games, 20 demos; CSDb music is 4). A title
  search is ``(name:"…") & (category:music)``; a composer search is a group-only query (``(group:"Hubbard")``
  matches HVSC's ``Hubbard_Rob``) — combining ``name:"*"`` with a group returns nothing.
* Play: the ``.sid`` is downloaded once into ``DATA_DIR/sidcache/<category>-<id>/`` and uploaded to the
  Ultimate's sidplay runner (``POST /v1/runners:sidplay``). Nothing else on the device is touched.
* Stations: the AI names tunes and composers; each pick is looked up on Assembly64 and only ids that the
  catalog returned are kept (the model never supplies ids or URLs).
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import struct
from datetime import UTC
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select

from app.library.titles import title_key
from app.models.db import Game, Media
from app.models.jukebox import JukeboxList, JukeboxPlay, JukeboxStation
from app.profiles import profile_id
from app.ultimate.client import UltimateError
from app.ultimate.coordinator import MachineBusy
from app.ultimate.input import InputUnsupported

from .ai_json import ask_json, strs
from .ask import AskError
from .assembly64 import Assembly64Client, Assembly64Error, category_info, safe_cache_path

log = logging.getLogger("c64.jukebox")

OWN = 0                                     # a .sid file in the library; its id is the id of the file
MUSIC_CATEGORIES = (18, 19, 20, 4)          # HVSC music / games / demos, CSDb music
CATEGORY_PREF = {c: n for n, c in enumerate(MUSIC_CATEGORIES)}
DEFAULT_DURATION = 180                      # seconds per track when HVSC's song length isn't known
MAX_SID_BYTES = 512 * 1024
MAX_PICKS = 20
MAX_TRACKS = 30
HISTORY = 30
SUGGESTIONS = [
    "Rob Hubbard classics",
    "Martin Galway's best",
    "Chill demo tunes",
    "Epic game title themes",
    "Jeroen Tel and Maniacs of Noise",
    "Chris Huelsbeck on the SID",
]
_ID = re.compile(r"[A-Za-z0-9_\-]{1,64}")


class JukeboxError(Exception):
    """A user-facing failure with the HTTP status the API should answer with."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------- PSID header
def parse_psid(data: bytes) -> dict[str, Any]:
    """PSID / RSID header → {format, version, title, author, released, songs, startSong, load/init/play}.
    Raises ValueError for anything that isn't a SID file."""
    if len(data) < 0x76 or data[:4] not in (b"PSID", b"RSID"):
        raise ValueError("not a PSID/RSID file")
    version, data_offset, load, init, play, songs, start = struct.unpack(">HHHHHHH", data[4:0x12])

    def text(at: int) -> str:
        return data[at:at + 32].split(b"\0", 1)[0].decode("latin-1").strip()

    if data_offset < 0x76 or data_offset > len(data):
        raise ValueError("bad PSID data offset")
    songs = max(1, min(songs, 256))
    return {"format": data[:4].decode("ascii"), "version": version, "dataOffset": data_offset,
            "loadAddress": load, "initAddress": init, "playAddress": play, "songs": songs,
            "startSong": start if 1 <= start <= songs else 1,
            "title": text(0x16), "author": text(0x36), "released": text(0x56), **_chip(data, version)}


def _chip(data: bytes, version: int) -> dict[str, Any]:
    """Which SID chip and which clock the tune was made for (header version 2 and later). None: it doesn't say."""
    flags = struct.unpack(">H", data[0x76:0x78])[0] if version >= 2 and len(data) >= 0x78 else 0
    return {"chip": {1: "6581", 2: "8580", 3: "both"}.get(flags >> 4 & 3),
            "clock": {1: "PAL", 2: "NTSC", 3: "both"}.get(flags >> 2 & 3)}


def year_in(text: str | None) -> int | None:
    m = re.search(r"\b(19[89]\d|20[0-4]\d)\b", text or "")
    return int(m[1]) if m else None


# ---------------------------------------------------------------- names
def pretty_title(name: str) -> str:
    return re.sub(r"\s+", " ", (name or "").replace("_", " ")).strip()


def pretty_composer(group: str | None) -> str | None:
    """HVSC 'Hubbard_Rob' → 'Rob Hubbard', 'van_Rijn_Ramiro' → 'Ramiro van Rijn'; group names
    ('Maniacs_of_Noise', 'Booze Design') just lose their underscores."""
    if not group:
        return None
    parts = [p for p in str(group).split("_") if p]
    if len(parts) == 2 or (len(parts) > 2 and parts[0][:1].islower()):
        return " ".join([parts[-1], *parts[:-1]])
    return " ".join(parts) or None


def group_token(composer: str) -> str | None:
    """What goes into ``(group:"…")``: an HVSC group name as is, otherwise the surname of 'Rob Hubbard'."""
    c = re.sub(r"[^A-Za-z0-9_\- ]", "", composer or "").strip()[:40]
    if not c:
        return None
    return c if "_" in c else c.split()[-1]


def composer_matches(group: str | None, composer: str | None) -> bool:
    token = group_token(composer or "")
    if not token or not group:
        return False
    return token.split("_")[0].lower() in str(group).lower()


def _aql_text(v: str) -> str:
    return re.sub(r'["()&|]', "", v or "").strip()[:60]


def to_tune(item: dict[str, Any]) -> dict[str, Any]:
    return {"id": str(item["id"]), "category": int(item["category"]), "title": pretty_title(item.get("name", "")),
            "composer": pretty_composer(item.get("group")), "group": item.get("group"),
            "year": item.get("year"), "source": item.get("source"), "rating": item.get("rating") or 0}


def _music_only(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[int, str]] = set()
    out = []
    for it in items:
        if it.get("category") in MUSIC_CATEGORIES and it.get("id") not in (None, "None"):
            key = (int(it["category"]), str(it["id"]))
            if key not in seen:
                seen.add(key)
                out.append(to_tune(it))
    return out


class JukeboxService:
    def __init__(self, container):  # noqa: ANN001
        self.c = container
        self._locks: dict[str, asyncio.Lock] = {}
        self.now_playing: dict[str, Any] | None = None
        self._turn = asyncio.Lock()
        container.audit.watchers.append(self._saw)

    def _saw(self, call: dict[str, Any]) -> None:
        """Music ends when the C64 is reset or starts something else, whoever asked for it."""
        what = str(call.get("operation") or "")
        if self.now_playing and call.get("ok") and (what.startswith("runners.") or what in
                                                    ("machine.reset", "machine.reboot", "machine.poweroff")):
            self.now_playing = None
            self.c.hub.publish("jukebox", {"nowPlaying": None})

    @property
    def cache_root(self) -> Path:
        return self.c.settings.data_path / "sidcache"

    def _client(self) -> Assembly64Client:
        if not self.c.catalog.configured:
            raise JukeboxError(409, "The Assembly64 catalog isn't set up — add it under Settings → Online catalog")
        return self.c.catalog.client()

    def status(self) -> dict[str, Any]:
        d = self.c.device
        return {"connected": bool(d.connected), "sidPlayback": bool(d.connected and d.caps.usable("sidPlayback")),
                "catalog": self.c.catalog.configured,
                "nowPlaying": self.now_playing and self.now_playing | {"mine": self.now_playing["profileId"] == profile_id()}}

    # ------------------------------------------------------------ search
    async def _name_search(self, client: Assembly64Client, name: str, group: str | None = None,
                           count: int = 40) -> list[dict[str, Any]]:
        return _music_only(await client.search(_aql_text(name), kind="music", group=group, count=count))

    async def _group_search(self, client: Assembly64Client, group: str, count: int = 60) -> list[dict[str, Any]]:
        r = await client._get(f"/leet/search/aql/0/{max(1, min(count, 100))}", {"query": f'(group:"{_aql_text(group)}")'})
        data = r.json()
        items = data if isinstance(data, list) else data.get("entries", data.get("results", []))
        raw = []
        for it in items:
            info = category_info(it.get("category"))
            raw.append({"id": it.get("id"), "category": info["id"], "name": it.get("name") or "",
                        "group": it.get("group") or it.get("handle"), "year": it.get("year") or None,
                        "source": info["source"], "rating": it.get("rating") or 0})
        return _music_only(raw)

    async def search(self, q: str = "", composer: str = "", chip: str = "", first: int | None = None, last: int | None = None,
                     own: bool = False) -> list[dict[str, Any]]:
        """Your own files first, then the online collection. ``chip`` and years only keep tunes that are known to match."""
        q, composer = (q or "").strip()[:60], (composer or "").strip()[:40]
        filtered = bool(chip or first or last)
        if not q and not composer and not own and not filtered:
            return []

        def fits(t: dict[str, Any]) -> bool:
            year = t.get("year")
            return (not chip or t.get("chip") in (chip, "both")) and (not (first or last) or bool(
                year and (first or 0) <= int(year) <= (last or 9999)))
        mine = [t for t in await asyncio.to_thread(self.own_tunes, q, composer) if fits(t)]
        if own or not (q or composer) or (mine and not self.c.catalog.configured):
            return mine
        return mine + [t for t in map(self._known, await self._search_online(q, composer)) if fits(t)]

    def _known(self, t: dict[str, Any]) -> dict[str, Any]:
        """Adds what a file that was played before says about itself."""
        folder = self.cache_root / f"{t['category']}-{t['id']}"
        for f in sorted(folder.glob("*.sid")) if _ID.fullmatch(t["id"]) and folder.is_dir() else []:
            try:
                info = parse_psid(f.read_bytes())
                return t | {"chip": info["chip"], "songs": info["songs"], "year": t["year"] or year_in(info["released"])}
            except (OSError, ValueError):
                break
        return t

    def own_tunes(self, q: str = "", composer: str = "") -> list[dict[str, Any]]:
        out = []
        with self.c.sf() as s:
            rows = s.execute(select(Media.id, Media.path, Game.title, Game.id).join(Game, Game.id == Media.game_id).where(
                Media.format == "sid", Media.missing.is_(False), Media.storage == "local").order_by(Game.title).limit(5000)).all()
        for mid, path, title, gid in rows:
            try:
                with open(path, "rb") as f:
                    info = parse_psid(f.read(0x7C).ljust(0x7C, b"\0"))
            except (OSError, ValueError):
                continue
            name = info["title"] or title
            if q.lower() not in f"{name} {title}".lower() or composer.lower() not in info["author"].lower():
                continue
            out.append({"id": str(mid), "category": OWN, "title": name, "composer": info["author"] or None, "group": None,
                        "year": year_in(info["released"]), "released": info["released"] or None,
                        "source": "Your library", "rating": 0,
                        "songs": info["songs"], "chip": info["chip"], "clock": info["clock"], "gameId": gid})
            if len(out) >= 300:
                break
        return out

    async def _search_online(self, q: str, composer: str) -> list[dict[str, Any]]:
        client = self._client()
        token = group_token(composer) if composer else None
        try:
            if q:
                tunes = await self._name_search(client, q, token, count=60)
            else:
                tunes = await self._group_search(client, token or composer)
        except Assembly64Error as exc:
            raise JukeboxError(502, str(exc)) from exc
        return sorted(tunes, key=lambda t: (CATEGORY_PREF.get(t["category"], 9), t["title"].lower()))

    # ------------------------------------------------------------ files
    async def fetch_sid(self, entry_id: str, category: int) -> Path:
        """The entry's .sid file, downloaded once (later plays come from the cache)."""
        if category == OWN:
            with self.c.sf() as s:
                m = s.get(Media, int(entry_id)) if entry_id.isdigit() else None
                path = Path(m.path) if m and m.format == "sid" and m.storage == "local" else None
            if path is None or not path.is_file():
                raise JukeboxError(404, "this file is no longer in your library")
            if path.stat().st_size > MAX_SID_BYTES:
                raise JukeboxError(413, "the .sid file is too large")
            return path
        folder = self.cache_root / f"{category}-{entry_id}"
        cached = sorted(folder.glob("*.sid")) if folder.is_dir() else []
        if cached:
            return cached[0]
        lock = self._locks.setdefault(f"{category}-{entry_id}", asyncio.Lock())
        async with lock:
            cached = sorted(folder.glob("*.sid")) if folder.is_dir() else []
            if cached:
                return cached[0]
            client = self._client()
            try:
                entries = await client.entries(entry_id, category)
                sids = sorted((e for e in entries if str(e.get("path", "")).lower().endswith(".sid")),
                              key=lambda e: (str(e["path"]).count("/"), str(e["path"]).lower()))
                if not sids:
                    raise JukeboxError(404, "this entry has no .sid file")
                pick = sids[0]
                if int(pick.get("size") or 0) > MAX_SID_BYTES:
                    raise JukeboxError(413, "the .sid file is too large")
                dl = await client.download(entry_id, category, pick["id"], fallback_name=Path(str(pick["path"])).name)
            except Assembly64Error as exc:
                raise JukeboxError(502, str(exc)) from exc
            if len(dl.data) > MAX_SID_BYTES:
                raise JukeboxError(413, "the .sid file is too large")
            try:
                parse_psid(dl.data)
            except ValueError as exc:
                raise JukeboxError(502, f"the download is not a SID tune ({exc})") from exc
            folder.mkdir(parents=True, exist_ok=True)
            name = Path(str(pick["path"])).name
            path = safe_cache_path(folder, name if name.lower().endswith(".sid") else f"{name}.sid")
            path.write_bytes(dl.data)
            return path

    # ------------------------------------------------------------ play / stop
    async def play(self, entry_id: str, category: int, *, title: str | None = None, composer: str | None = None,
                   song: int | None = None, station_id: int | None = None, source: str = "api",
                   after: str | None = None) -> dict[str, Any]:
        """``after``: the turn this one follows (the next track of a list). When something else was started since, nothing
        happens: a list that still runs on an old page must not end another person's game."""
        entry_id = str(entry_id).strip()
        if not _ID.fullmatch(entry_id):
            raise JukeboxError(400, "invalid entry id")
        if category not in (*MUSIC_CATEGORIES, OWN):
            raise JukeboxError(400, "only HVSC / CSDb music entries can be played here")
        dev = self.c.device
        if not dev.connected or dev.client is None:
            raise JukeboxError(503, f"C64 Ultimate not connected: {dev.last_error or 'offline'}")
        if not dev.caps.usable("sidPlayback"):
            raise JukeboxError(409, "this Ultimate's firmware doesn't offer SID playback over its REST API")
        path = await self.fetch_sid(entry_id, category)
        try:
            info = parse_psid(path.read_bytes())
        except ValueError as exc:
            raise JukeboxError(409, f"“{path.name}” is not a SID tune") from exc
        if song is not None and not 1 <= song <= info["songs"]:
            raise JukeboxError(400, f"this tune has {info['songs']} song(s)")
        title = (title or info["title"] or path.stem).strip()[:200]
        composer = (composer or pretty_composer(info["author"]) or info["author"] or "").strip()[:120] or None
        try:
            async with self._turn:
                if after is not None and (self.now_playing or {}).get("turn") != after:
                    raise JukeboxError(409, "Something else was started on the C64, so this list stopped.")
                async with self.c.audit.action(source, "jukebox.play", title,
                                               {"id": entry_id, "category": category, "song": song}) as rec:
                    await dev.runners.run("sid", local_path=path, songnr=song)
                    rec.set_response({"ok": True, "file": path.name})
                turn = secrets.token_hex(6)
                self.now_playing = {"turn": turn, "profileId": profile_id(), "title": title}
        except (InputUnsupported, MachineBusy) as exc:
            raise JukeboxError(409, str(exc)) from exc
        except UltimateError as exc:
            raise JukeboxError(502, str(exc)) from exc
        track = {"id": entry_id, "category": category, "title": title, "composer": composer,
                 "released": info["released"] or None, "songs": info["songs"], "startSong": info["startSong"],
                 "song": song or info["startSong"], "durationS": DEFAULT_DURATION, "stationId": station_id,
                 "chip": info["chip"], "clock": info["clock"], "profileId": profile_id(), "turn": turn,
                 "by": self.c.profiles.get(profile_id())["name"]}
        with self.c.sf() as s:
            s.add(JukeboxPlay(profile_id=profile_id(), entry_id=entry_id, category=category, title=title, composer=composer,
                              released=(info["released"] or None) and info["released"][:120], song=track["song"],
                              songs=info["songs"], station_id=station_id))
            s.commit()
        if (self.now_playing or {}).get("turn") == turn:
            self.now_playing = track
        self.c.hub.publish("jukebox", {"nowPlaying": track})
        return {"ok": True, "track": track, "sid": {k: info[k] for k in ("title", "author", "released", "songs",
                                                                          "startSong", "format")}}

    async def stop_playback(self, source: str = "api") -> dict[str, Any]:
        """SID playback has no "stop" route: the only safe stop is the existing machine reset."""
        dev = self.c.device
        if not dev.connected or dev.client is None:
            raise JukeboxError(503, f"C64 Ultimate not connected: {dev.last_error or 'offline'}")
        if not dev.caps.usable("machineReset"):
            raise JukeboxError(409, "This Ultimate can't be reset over the network — press the C64's reset button "
                                    "to stop the music")
        if self.now_playing is None:
            raise JukeboxError(409, "No music from here is playing, so the C64 was not reset.")
        await dev.release_all_inputs("jukebox stop")
        async with self.c.audit.action(source, "machine.reset", "stop the music", {"reason": "jukebox stop"}) as rec:
            await dev.client.reset()
            rec.set_response({"ok": True})
        dev.caps.record_use("machineReset", True)
        self.now_playing = None
        self.c.hub.publish("jukebox", {"nowPlaying": None})
        return {"ok": True, "reset": True}

    # ------------------------------------------------------------ history
    def history(self, limit: int = HISTORY) -> list[dict[str, Any]]:
        with self.c.sf() as s:
            rows = s.scalars(select(JukeboxPlay).where(JukeboxPlay.profile_id == profile_id())
                             .order_by(JukeboxPlay.played_at.desc(), JukeboxPlay.id.desc())
                             .limit(limit)).all()
            return [{"id": r.entry_id, "category": r.category, "title": r.title, "composer": r.composer,
                     "released": r.released, "song": r.song, "songs": r.songs, "stationId": r.station_id,
                     "playedAt": _iso(r.played_at)} for r in rows]

    def forget_history(self) -> int:
        with self.c.sf() as s:
            n = s.execute(delete(JukeboxPlay).where(JukeboxPlay.profile_id == profile_id())).rowcount
            s.commit()
            return n

    # ------------------------------------------------------------ favorites, queue and playlists
    @staticmethod
    def _track(t: dict[str, Any]) -> dict[str, Any]:
        """Only an id and texts are kept; the file is looked up again when it is played."""
        if not _ID.fullmatch(str(t.get("id") or "")) or t.get("category") not in (*MUSIC_CATEGORIES, OWN):
            raise JukeboxError(400, "this is not a tune from here")
        text = {k: (str(t[k])[:n] if t.get(k) else None) for k, n in (("title", 200), ("composer", 120), ("source", 60))}
        year, song = t.get("year"), t.get("song")
        return {"id": str(t["id"]), "category": t["category"], **text, "title": text["title"] or "Tune",
                "durationS": DEFAULT_DURATION,
                "year": int(year) if str(year or "").isdigit() else None,
                "song": song if isinstance(song, int) and 1 <= song <= 256 else None}

    def _row(self, s, list_id: int | None = None, kind: str | None = None) -> JukeboxList:  # noqa: ANN001
        if kind:
            row = s.scalar(select(JukeboxList).where(JukeboxList.profile_id == profile_id(), JukeboxList.kind == kind))
            if row is None:
                row = JukeboxList(profile_id=profile_id(), kind=kind, name={"queue": "Queue"}.get(kind, "Favorites"), tracks=[])
                s.add(row)
                s.flush()
            return row
        row = s.get(JukeboxList, list_id)
        if row is None or row.profile_id != profile_id():
            raise JukeboxError(404, "no such list")
        return row

    @staticmethod
    def _list(r: JukeboxList) -> dict[str, Any]:
        return {"id": r.id, "kind": r.kind, "name": r.name, "tracks": list(r.tracks or [])}

    def lists(self) -> list[dict[str, Any]]:
        with self.c.sf() as s:
            for kind in ("favorites", "queue"):
                self._row(s, kind=kind)
            s.commit()
            rows = s.scalars(select(JukeboxList).where(JukeboxList.profile_id == profile_id()).order_by(JukeboxList.id)).all()
            order = {"favorites": 0, "queue": 1}
            return [self._list(r) for r in sorted(rows, key=lambda r: (order.get(r.kind, 2), r.name.lower()))]

    def make_list(self, name: str) -> dict[str, Any]:
        with self.c.sf() as s:
            if len(s.scalars(select(JukeboxList.id).where(JukeboxList.profile_id == profile_id())).all()) >= 100:
                raise JukeboxError(409, "You have 100 lists. Remove one first.")
            row = JukeboxList(profile_id=profile_id(), kind="list", name=name.strip()[:80] or "New list", tracks=[])
            s.add(row)
            s.commit()
            return self._list(row)

    def save_list(self, list_id: int, name: str | None, tracks: list[dict[str, Any]] | None) -> dict[str, Any]:
        with self.c.sf() as s:
            row = self._row(s, list_id)
            if name is not None and row.kind == "list" and name.strip():
                row.name = name.strip()[:80]
            if tracks is not None:
                row.tracks = [self._track(t) for t in tracks[:500]]
            s.commit()
            return self._list(row)

    def add_tune(self, list_id: int, tune: dict[str, Any], on: bool = True) -> dict[str, Any]:
        """Adds a tune at the end, once. ``on=False`` takes it out."""
        new = self._track(tune)
        with self.c.sf() as s:
            row = self._row(s, list_id)
            rest = [t for t in row.tracks or [] if (t["id"], t["category"]) != (new["id"], new["category"])]
            if on and len(rest) >= 500:
                raise JukeboxError(409, "This list is full (500 tunes).")
            if not on or len(rest) == len(row.tracks or []):
                row.tracks = [*rest, new] if on else rest
            s.commit()
            return self._list(row)

    def drop_list(self, list_id: int) -> None:
        with self.c.sf() as s:
            row = self._row(s, list_id)
            if row.kind != "list":
                row.tracks = []
            else:
                s.delete(row)
            s.commit()

    # ------------------------------------------------------------ 🤖 stations
    async def _resolve(self, client: Assembly64Client, sem: asyncio.Semaphore, title: str,
                       composer: str, expand: int = 3) -> list[dict[str, Any]]:
        """One AI pick → catalog tunes (a titled pick → its best match; a composer-only pick → a few tunes)."""
        async with sem:
            try:
                if not title:
                    token = group_token(composer)
                    tunes = await self._group_search(client, token) if token else []
                    tunes.sort(key=lambda t: (CATEGORY_PREF.get(t["category"], 9), -t["rating"]))
                    return tunes[:expand]
                results = await self._name_search(client, title)
            except Assembly64Error as exc:
                log.info("station pick %r not found: %s", title, exc)
                return []
        key = title_key(title)
        if not key:
            return []
        exact = [t for t in results if title_key(t["title"]) == key]
        loose = [t for t in results if t not in exact and key in title_key(t["title"])
                 and composer_matches(t["group"], composer)]

        def rank(t: dict[str, Any]) -> tuple:
            return (0 if composer_matches(t["group"], composer) else 1, CATEGORY_PREF.get(t["category"], 9),
                    -t["rating"])

        best = sorted(exact, key=rank) + sorted(loose, key=rank)
        return best[:1]

    async def make_station(self, prompt: str) -> dict[str, Any]:
        prompt = (prompt or "").strip()[:200]
        if not prompt:
            raise JukeboxError(400, "describe the station you'd like")
        client = self._client()
        system = (
            "You are a DJ for Commodore 64 SID music from the High Voltage SID Collection (HVSC). Build a themed "
            "radio station for the listener's request. Only name real, well-known SID tunes. Reply with one JSON "
            "object: {\"name\": str (max 50 chars), \"description\": str (1-2 sentences), "
            "\"picks\": [{\"title\": str (the tune's HVSC title, e.g. \"Commando\"), \"composer\": str "
            "(e.g. \"Rob Hubbard\")}] (10-20 picks; a pick with an empty title means \"some tunes by this composer\"), "
            "\"composers\": [str] (HVSC composer folder names in Lastname_Firstname form, e.g. \"Hubbard_Rob\", "
            "\"Galway_Martin\"; max 6)}.")
        data, _ = await ask_json(self.c.ask, system, f"Station request: {prompt}", max_tokens=2500, what="station")
        picks = []
        for p in (data.get("picks") or [])[:MAX_PICKS]:
            if isinstance(p, dict):
                title = strs([p.get("title")], 1, 80)
                composer = strs([p.get("composer")], 1, 60)
                if title or composer:
                    picks.append((title[0] if title else "", composer[0] if composer else ""))
        composers = strs(data.get("composers"), 6, 40)
        sem = asyncio.Semaphore(4)
        batches = await asyncio.gather(*(self._resolve(client, sem, t, c) for t, c in picks))
        tracks: list[dict[str, Any]] = []
        seen: set[tuple[int, str]] = set()

        def add(tunes: list[dict[str, Any]]) -> None:
            for t in tunes:
                if (t["category"], t["id"]) not in seen and len(tracks) < MAX_TRACKS:
                    seen.add((t["category"], t["id"]))
                    tracks.append({k: t[k] for k in ("id", "category", "title", "composer", "year", "source")}
                                  | {"durationS": DEFAULT_DURATION})

        for b in batches:
            add(b)
        if len(tracks) < 8 and composers:           # thin result: top up from the named composers
            extra = await asyncio.gather(*(self._resolve(client, sem, "", c, expand=4) for c in composers))
            for b in extra:
                add(b)
        if not tracks:
            raise AskError("None of the AI's picks could be found in the HVSC catalog — try another idea")
        name = strs([data.get("name")], 1, 60)
        desc = strs([data.get("description")], 1, 400)
        with self.c.sf() as s:
            st = JukeboxStation(name=name[0] if name else prompt[:60], prompt=prompt,
                                description=desc[0] if desc else None, tracks=tracks)
            s.add(st)
            s.commit()
            return self._station(st, full=True) | {"dropped": sum(1 for b in batches if not b)}

    @staticmethod
    def _station(st: JukeboxStation, full: bool = False) -> dict[str, Any]:
        out = {"id": st.id, "name": st.name, "prompt": st.prompt, "description": st.description,
               "trackCount": len(st.tracks or []), "createdAt": _iso(st.created_at)}
        if full:
            out["tracks"] = list(st.tracks or [])
        return out

    def stations(self) -> dict[str, Any]:
        with self.c.sf() as s:
            rows = s.scalars(select(JukeboxStation).order_by(JukeboxStation.created_at.desc(),
                                                             JukeboxStation.id.desc())).all()
            return {"stations": [self._station(r) for r in rows], "suggestions": SUGGESTIONS}

    def station(self, station_id: int) -> dict[str, Any] | None:
        with self.c.sf() as s:
            st = s.get(JukeboxStation, station_id)
            return self._station(st, full=True) if st else None

    def delete_station(self, station_id: int) -> bool:
        with self.c.sf() as s:
            st = s.get(JukeboxStation, station_id)
            if st is None:
                return False
            s.delete(st)
            s.commit()
            return True


def _iso(d) -> str | None:  # noqa: ANN001
    if d is None:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=UTC)).isoformat()


def attach(container) -> JukeboxService:  # noqa: ANN001
    return JukeboxService(container)
