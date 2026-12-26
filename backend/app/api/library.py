"""Library, games and session endpoints."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.container import Container
from app.library.formats import DISK_FORMATS, EMULATOR_FORMATS
from app.library.places import PlaceFilter, counts, places
from app.library.repository import LibraryRepository, game_to_dict
from app.library.years import Sort

from .deps import get_container, get_source

router = APIRouter(tags=["library"])


class ScanBody(BaseModel):
    paths: list[str] = Field(default_factory=list, description="Directories to scan; empty = LIBRARY_PATHS")
    save: bool = True


class PlayBody(BaseModel):
    disk: int | None = Field(None, ge=1, le=20)
    method: str | None = None
    wait: bool = False


class MountGameBody(BaseModel):
    disk: int = Field(1, ge=1, le=20)


@router.get("/api/library", summary="Search / browse the library")
async def library(
    q: str = "", favorites: bool = False, recent: bool = False, format: str | None = None,
    publisher: str | None = None, year: int | None = None, genre: str | None = None, category: str | None = None,
    multiplayer: bool | None = None, joystick_port: int | None = Query(None, ge=1, le=2),
    place: PlaceFilter | None = Query(None, description="Where the game is, as far as the console knows"),
    fits: Literal["c64u", "teensyrom", "browser"] | None = Query(None, description="Only file types this device can start"),
    unplayed: bool = Query(False, description="Games that were never started from the console"),
    no_joystick: bool = Query(False, description="Only games known to work from the keyboard"),
    year_from: int | None = None, year_to: int | None = None,
    sort: Sort | Literal["added"] | None = Query(
        None, description="By title, by release year (oldest: year, newest: year_desc), or last added to the library first"),
    limit: int = Query(60, ge=1, le=500), offset: int = Query(0, ge=0), c: Container = Depends(get_container),
):
    with c.sf() as s:
        games, total = LibraryRepository(s).search(
            q, favorites=favorites, recent=recent, fmt=format, publisher=publisher, year=year, genre=genre,
            category=category, multiplayer=multiplayer, joystick_port=joystick_port, place=place, unplayed=unplayed,
            no_joystick=no_joystick, fits=fits, year_from=year_from, year_to=year_to, sort=sort, limit=limit, offset=offset)
        where = places(s, games, c.device.connected)
        return {"total": total, "items": [{**game_to_dict(g, include_media=True), "places": where[g.id]} for g in games]}


@router.get("/api/library/places", summary="How many games are in the app, on the C64 and on a TeensyROM")
async def library_places(c: Container = Depends(get_container)):
    await c.stick.refresh_matches()
    volumes = await c.platform.copy_volumes()
    with c.sf() as s:
        return {"counts": counts(s), "volumes": volumes}


@router.get("/api/library/facets")
async def facets(c: Container = Depends(get_container)):
    with c.sf() as s:
        return LibraryRepository(s).facets()


@router.get("/api/library/stats")
async def stats(c: Container = Depends(get_container)):
    with c.sf() as s:
        return LibraryRepository(s).stats()


@router.post("/api/library/scan", summary="Recursively import game folders (never modifies source files)")
async def scan(body: ScanBody, c: Container = Depends(get_container)):
    paths = body.paths or c.settings.library_paths
    if not paths:
        raise HTTPException(400, "no paths given and LIBRARY_PATHS is empty")
    missing = [p for p in paths if not Path(p).expanduser().is_dir()]
    if missing:
        raise HTTPException(400, f"not a directory (or not reachable): {', '.join(missing)}")
    if body.save and body.paths:
        merged = list(dict.fromkeys(c.settings.library_paths + body.paths))
        c.config.update({"LIBRARY_PATHS": ";".join(merged)})
    try:
        return c.start_scan(paths)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/api/library/scan")
async def scan_status(c: Container = Depends(get_container)):
    return c.scan_state


@router.get("/api/fs/dirs", summary="List sub-directories (setup wizard folder picker; read-only)")
async def list_dirs(path: str = "", c: Container = Depends(get_container)):
    if not path:
        if os.name == "nt":
            import string
            roots = [f"{d}:\\" for d in string.ascii_uppercase if Path(f"{d}:\\").exists()]
        else:
            roots = ["/"]
        return {"path": "", "parent": None, "dirs": roots}
    p = Path(path).expanduser()
    if not p.is_dir():
        raise HTTPException(404, "not a directory")
    try:
        dirs = sorted(str(d) for d in p.iterdir() if d.is_dir() and not d.name.startswith("."))[:500]
    except OSError as exc:
        raise HTTPException(403, str(exc)) from exc
    return {"path": str(p), "parent": str(p.parent) if p.parent != p else None, "dirs": dirs}


@router.get("/api/games/{game_id}")
async def get_game(game_id: int, c: Container = Depends(get_container)):
    with c.sf() as s:
        g = LibraryRepository(s).get(game_id)
        if not g:
            raise HTTPException(404, "game not found")
        return {**game_to_dict(g), "places": places(s, [g], c.device.connected)[g.id]}


@router.patch("/api/games/{game_id}", summary="Edit metadata")
async def edit_game(game_id: int, changes: dict[str, Any], c: Container = Depends(get_container)):
    with c.sf() as s:
        repo = LibraryRepository(s)
        g = repo.get(game_id)
        if not g:
            raise HTTPException(404, "game not found")
        try:
            repo.update(g, changes)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return game_to_dict(repo.get(game_id))  # type: ignore[arg-type]


@router.post("/api/games/{game_id}/favorite")
async def toggle_favorite(game_id: int, c: Container = Depends(get_container)):
    with c.sf() as s:
        repo = LibraryRepository(s)
        g = repo.get(game_id)
        if not g:
            raise HTTPException(404, "game not found")
        repo.update(g, {"favorite": not g.favorite})
        if g.favorite:
            c.taste.record("favorite", game_id=g.id, title=g.title)
        return {"favorite": g.favorite}


@router.post("/api/launches/{job_id}/cancel", summary="Stop a start: nothing more is sent to the C64")
async def cancel_start(job_id: str, c: Container = Depends(get_container)):
    try:
        return c.launcher.cancel(job_id).to_dict()
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/api/games/{game_id}/play", summary="Launch a game (returns a launch job)")
async def play(game_id: int, body: PlayBody | None = None, c: Container = Depends(get_container),
               source: str = Depends(get_source)):
    body = body or PlayBody()
    if not c.device.connected:
        raise HTTPException(503, f"C64 Ultimate not connected: {c.device.last_error or 'offline'}")
    job = await c.launcher.launch(game_id, disk=body.disk, method=body.method, source=source, wait=body.wait)
    return job.to_dict()


@router.post("/api/games/{game_id}/mount", summary="Mount a disk of this game without launching")
async def mount_game(game_id: int, body: MountGameBody, c: Container = Depends(get_container),
                     source: str = Depends(get_source)):
    if not c.device.connected:
        raise HTTPException(503, "C64 Ultimate not connected")
    job = await c.launcher.insert_only(game_id, body.disk, source)
    if job and job.status == "failed":
        raise HTTPException(409, job.error or "mount failed")
    return {"job": job.to_dict() if job else None, "session": c.launcher.session.to_dict()}


class DiskBody(BaseModel):
    number: int = Field(..., ge=1, le=60)
    label: str | None = Field(None, max_length=100)
    save: bool = Field(False, description="This is a save disk: the game never starts from it")


@router.patch("/api/games/{game_id}/disks/{media_id}", summary="Correct a disk's number, label or kind (kept after a scan)")
async def correct_disk(game_id: int, media_id: int, body: DiskBody, c: Container = Depends(get_container),
                       _: str = Depends(get_source)):
    from app.library.repository import correct_disk as fix
    with c.sf() as s:
        g = LibraryRepository(s).get(game_id)
        m = next((x for x in g.media if x.id == media_id), None) if g else None
        if m is None:
            raise HTTPException(404, "There is no such disk in this game.")
        if problem := fix(g, m, body.number, body.label, body.save):
            raise HTTPException(409, problem)
        s.commit()
        return game_to_dict(g)


# ------------------------------------------------------------------- session
@router.get("/api/current-session", summary="Current game, disk and launch job")
async def current_session(c: Container = Depends(get_container)):
    job = c.launcher.current_job() or (list(c.launcher.jobs.values())[-1] if c.launcher.jobs else None)
    return {"session": c.launcher.session.to_dict(), "job": job.to_dict() if job else None}


@router.post("/api/session/disk/{number}", summary="Insert disk N of the current game")
async def session_disk(number: int, drive: Literal["a", "b"] | None = None, confirm: bool = False,
                       c: Container = Depends(get_container), source: str = Depends(get_source)):
    return await c.launcher.mount_disk(number, source, drive=drive, confirm=confirm)


class PrintedDisk(BaseModel):
    disk: int | None = Field(None, ge=1, le=60)
    side: Literal["A", "B"] | None = None
    confirm: bool = Field(False, description="The drive light is off, so a save disk may be taken out")


@router.post("/api/session/disk", summary="Insert a disk by what is printed on it (disk 2, side B)")
async def session_printed(body: PrintedDisk, c: Container = Depends(get_container), source: str = Depends(get_source)):
    if body.disk is None and body.side is None:
        raise HTTPException(422, "Say which disk or side.")
    return await c.launcher.mount_named(body.disk, body.side, source, confirm=body.confirm)


@router.post("/api/session/next-disk")
async def session_next(confirm: bool = False, c: Container = Depends(get_container), source: str = Depends(get_source)):
    return await c.launcher.next_disk(source, confirm=confirm)


@router.post("/api/session/previous-disk")
async def session_prev(confirm: bool = False, c: Container = Depends(get_container), source: str = Depends(get_source)):
    return await c.launcher.previous_disk(source, confirm=confirm)


@router.get("/api/jobs")
async def jobs(c: Container = Depends(get_container)):
    return [j.to_dict() for j in reversed(list(c.launcher.jobs.values()))]


@router.get("/api/jobs/{job_id}")
async def job(job_id: str, c: Container = Depends(get_container)):
    j = c.launcher.jobs.get(job_id)
    if not j:
        raise HTTPException(404, "job not found")
    return j.to_dict()


# ------------------------------------------------------------ browser emulator


@router.get("/api/games/{game_id}/emulator", summary="Files for playing a title in the browser emulator")
async def emulator_files(game_id: int, c: Container = Depends(get_container)):
    from app.models.db import Game
    from app.services.launcher import printed

    with c.sf() as s:
        g = s.get(Game, game_id)
        if not g:
            raise HTTPException(404, "game not found")
        def name(m) -> str:  # noqa: ANN001 - a P00 is served as the program inside it
            return Path(m.path).stem + ".prg" if m.format.lower() == "p00" else Path(m.path).name

        files = [{"mediaId": m.id, "name": name(m), "format": m.format.lower(), "disk": m.disk_number,
                  "label": m.label, "role": (m.info or {}).get("role"),
                  **dict(zip(("printedDisk", "side"), printed(m.label, m.disk_number), strict=True)),
                  "url": f"/api/media/{m.id}/file/{name(m)}"}
                 for m in g.media
                 if m.storage == "local" and not m.missing and m.format.lower() in EMULATOR_FORMATS]
        if not files:
            raise HTTPException(409, "this title has no file the browser emulator can run "
                                     f"(formats: {', '.join(sorted(EMULATOR_FORMATS))})")
        files.sort(key=lambda f: (f["disk"], f["name"].lower()))
        # Several disks: one ZIP with an .m3u playlist, so the emulator can swap disks live.
        # ?v= changes with the files, so the emulator's own download cache never serves a stale bundle.
        stamp = sum(int(m.mtime or 0) + m.size for m in g.media) % 1_000_000
        bundle = (f"/api/games/{g.id}/emulator.zip?v={BUNDLE_VERSION}-{stamp}"
                  if len([f for f in files if f["format"] in DISK_FORMATS]) > 1 else None)
        extra = g.extra or {}
        out = {"id": g.id, "title": g.title, "category": g.category, "files": files, "bundleUrl": bundle,
               "joystickPort": g.joystick_port, "smartStart": extra.get("smartStart"), "guide": extra.get("guide"),
               "genre": g.genre, "styleTags": (extra.get("details") or {}).get("tags") or [],
               "hangs": int((extra.get("hangs") or {}).get("count", 0))}
    out["inputProfile"] = c.input_profiles.get(game_id)  # own session (it may cache the file hash)
    open_issues = c.issues.list("active", game_id)  # 🐞 reported problems still open for this game
    out["issues"] = [{"id": i["id"], "category": i["categoryLabel"], "occurrences": i["occurrences"]} for i in open_issues[:5]]
    return out


BUNDLE_VERSION = 2


@router.api_route("/api/games/{game_id}/emulator.zip", methods=["GET", "HEAD"], include_in_schema=False)
async def emulator_bundle(game_id: int, c: Container = Depends(get_container)):
    """All disks of a multi-disk title plus a playlist (disks.m3u), for live disk swapping in the emulator."""
    import io
    import zipfile

    from fastapi.responses import Response

    from app.models.db import Game

    with c.sf() as s:
        g = s.get(Game, game_id)
        if not g:
            raise HTTPException(404, "game not found")
        disks = sorted(((m.disk_number, Path(m.path)) for m in g.media
                        if m.storage == "local" and not m.missing and m.format.lower() in DISK_FORMATS),
                       key=lambda d: (d[0], d[1].name.lower()))
    if not disks:
        raise HTTPException(409, "no disk images")
    buf = io.BytesIO()
    names: list[str] = []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        for n, (_, path) in enumerate(disks, start=1):
            if not path.is_file():
                raise HTTPException(404, f"{path.name} is missing")
            name = f"{n}-{path.name}"  # unique and in disk order
            z.write(path, name)
            names.append(name)
        playlist = "".join(f"{name}\n" for name in names)  # plain names: VICE rejects "file|label" lines
        z.writestr("disks.m3u", playlist)
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Cache-Control": "private, max-age=3600"})


@router.api_route("/api/media/{media_id}/file/{name}", methods=["GET", "HEAD"], include_in_schema=False)
async def media_file(media_id: int, name: str, c: Container = Depends(get_container)):
    """Serve one local game file (read-only) to the browser emulator. Only files the library indexed."""
    from fastapi.responses import FileResponse, Response

    from app.library.media import p00_extract_prg
    from app.models.db import Media

    with c.sf() as s:
        m = s.get(Media, media_id)
        if not m or m.storage != "local" or m.missing or m.format.lower() not in EMULATOR_FORMATS:
            raise HTTPException(404, "not found")
        path, fmt = Path(m.path), m.format.lower()
    if not path.is_file():
        raise HTTPException(404, "file is missing")
    headers = {"Cache-Control": "private, max-age=86400"}
    if fmt == "p00":
        try:
            return Response(p00_extract_prg(path.read_bytes())[1], media_type="application/octet-stream", headers=headers)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
    return FileResponse(path, media_type="application/octet-stream", headers=headers)


# --------------------------------------------------------- browser emulator saves
# One "resume" save per title, kept on the console so any device can continue where another stopped.
MAX_SAVE_BYTES = 16 * 1024 * 1024


def _save_paths(c: Container, game_id: int) -> tuple[Path, Path, Path]:
    from app.profiles import DEFAULT, profile_id
    pid = profile_id()  # 👪 each family member has their own saves (profile 1 keeps the original folder)
    folder = c.settings.data_path / "savestates" / ("" if pid == DEFAULT else f"p{pid}")
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{game_id}.state", folder / f"{game_id}.json", folder / f"{game_id}.png"


def _meta(path: Path) -> dict:
    import json
    try:
        out = json.loads(path.read_text())
        return out if isinstance(out, dict) else {}
    except (OSError, ValueError):
        return {}


def _game_exists(c: Container, game_id: int) -> None:
    from app.models.db import Game
    with c.sf() as s:
        if not s.get(Game, game_id):
            raise HTTPException(404, "game not found")


@router.get("/api/saves", summary="Browser Play: this profile's games with a save to continue (newest first)")
async def list_saves(c: Container = Depends(get_container)):
    from app.models.db import Game
    from app.profiles import DEFAULT, profile_id
    pid = profile_id()
    folder = c.settings.data_path / "savestates" / ("" if pid == DEFAULT else f"p{pid}")
    out = []
    for state in folder.glob("*.state") if folder.is_dir() else []:
        if not state.stem.isdigit():
            continue
        meta = state.with_suffix(".json")
        info = _meta(meta)
        with c.sf() as s:
            g = s.get(Game, int(state.stem))
            if not g:
                continue
            out.append({"gameId": g.id, "title": g.title, "coverUrl": g.cover_url, "savedAt": info.get("savedAt"),
                        "device": info.get("device"), "thumb": f"/api/games/{g.id}/save/thumb"
                        if state.with_suffix(".png").is_file() else None})
    out.sort(key=lambda x: -(x["savedAt"] or 0))
    return {"saves": out}


@router.get("/api/games/{game_id}/save/info", summary="Browser Play: is there a save to resume?")
async def save_info(game_id: int, c: Container = Depends(get_container)):
    state, meta, thumb = _save_paths(c, game_id)
    if not state.is_file():
        return {"exists": False}
    info = _meta(meta)
    return {"exists": True, "fits": c.vault.fits(game_id, info.pop("release", None)),
            "size": state.stat().st_size, "hasThumb": thumb.is_file(), **info}


@router.put("/api/games/{game_id}/save", summary="Browser Play: store the emulator state (raw bytes)")
async def put_save(game_id: int, request: Request, c: Container = Depends(get_container)):
    import asyncio

    from app.services.vault import VaultError
    _game_exists(c, game_id)
    data = await request.body()
    if not data or len(data) > MAX_SAVE_BYTES:
        raise HTTPException(413 if data else 400, "save state missing or too large")
    head = request.headers
    try:
        await asyncio.to_thread(c.vault.save_state, game_id, data, (head.get("x-save-device") or "")[:60],
                                (head.get("x-save-core") or "")[:60], "auto" if head.get("x-save-kind") == "auto" else "manual")
    except VaultError as exc:
        raise HTTPException(507, str(exc)) from exc
    c.vault.sync_soon()
    return {"ok": True, "size": len(data)}


@router.put("/api/games/{game_id}/save/thumb", include_in_schema=False)
async def put_save_thumb(game_id: int, request: Request, c: Container = Depends(get_container)):
    data = await request.body()
    if not data.startswith(b"\x89PNG") or len(data) > 2 * 1024 * 1024:
        raise HTTPException(400, "PNG expected")
    _save_paths(c, game_id)[2].write_bytes(data)
    c.vault.set_thumb(game_id, data)
    return {"ok": True}


@router.get("/api/games/{game_id}/save", include_in_schema=False)
async def get_save(game_id: int, anyway: bool = False, c: Container = Depends(get_container)):
    from fastapi.responses import FileResponse
    state, meta, _ = _save_paths(c, game_id)
    if not state.is_file():
        raise HTTPException(404, "no save")
    if not anyway and c.vault.fits(game_id, _meta(meta).get("release")) is False:
        raise HTTPException(409, "This save was made with other files of the game, so it would probably crash. "
                                 "Your saves are kept on the game's page.")
    return FileResponse(state, media_type="application/octet-stream", headers={"Cache-Control": "no-store"})


@router.get("/api/games/{game_id}/save/thumb", include_in_schema=False)
async def get_save_thumb(game_id: int, c: Container = Depends(get_container)):
    from fastapi.responses import FileResponse
    thumb = _save_paths(c, game_id)[2]
    if not thumb.is_file():
        raise HTTPException(404, "no thumbnail")
    return FileResponse(thumb, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.delete("/api/games/{game_id}/save", summary="Browser Play: forget the save (start fresh)")
async def delete_save(game_id: int, c: Container = Depends(get_container)):
    c.vault.forget_state(game_id)
    return {"ok": True}


# -------------------------------------------------------- games from other sources
@router.post("/api/library/import", summary="Add a game file (raw body; ?filename=…&title=…) to the library")
async def import_file(request: Request, filename: str = Query(..., max_length=200),
                      title: str | None = Query(None, max_length=120),
                      c: Container = Depends(get_container), source: str = Depends(get_source)):
    from app.services.imports import ImportError_
    data = await request.body()
    try:
        async with c.audit.action(source, "library.import", filename) as rec:
            game_id = await c.imports.import_bytes(filename, data, title=title, source="upload")
            rec.set_response({"gameId": game_id})
    except ImportError_ as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"gameId": game_id}


class ImportUrlBody(BaseModel):
    url: str = Field(..., max_length=500)
    title: str | None = Field(None, max_length=120)


@router.post("/api/library/import-url", summary="Add a game from a direct CSDb download link")
async def import_url(body: ImportUrlBody, c: Container = Depends(get_container), source: str = Depends(get_source)):
    from app.services.imports import ImportError_
    try:
        async with c.audit.action(source, "library.import_url", body.url) as rec:
            game_id = await c.imports.import_url(body.url, body.title)
            rec.set_response({"gameId": game_id})
    except ImportError_ as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"gameId": game_id}


@router.get("/api/sources/find", summary="Find a C64 game on itch.io, CSDb and Lemon64 (web search)")
async def find_sources(title: str = Query(..., min_length=1, max_length=120), c: Container = Depends(get_container)):
    from app.services.imports import find_elsewhere
    if not c.settings.BRAVE_API_KEY:
        raise HTTPException(409, "Searching other sources needs a Brave Search API key (Settings → AI assistant)")
    try:
        return {"title": title, "results": await find_elsewhere(title, c.settings.BRAVE_API_KEY, c.catalog)}
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"search failed: {exc}") from exc


@router.get("/api/sources/search", summary="Search online C64 archives")
async def search_sources(q: str = Query(..., min_length=1, max_length=80), c: Container = Depends(get_container)):
    from app.services.sources import SourceError, search_all
    c.taste.record("search", text=q)
    try:
        return await search_all(q)
    except SourceError as exc:
        raise HTTPException(400, str(exc)) from exc


class ImportSourceBody(BaseModel):
    source: str = Field(..., pattern="^(archive|c64com|gtw|pouet|covert)$")
    id: str = Field(..., min_length=1, max_length=128)
    title: str | None = Field(None, max_length=120)


@router.post("/api/library/import-source", summary="Add a game from an online archive search result")
async def import_source(body: ImportSourceBody, c: Container = Depends(get_container), source: str = Depends(get_source)):
    from app.services.imports import ImportError_
    from app.services.sources import SourceError, fetch
    try:
        async with c.audit.action(source, "library.import_source", f"{body.source}:{body.id}") as rec:
            name, data, page = await fetch(body.source, body.id)
            game_id = await c.imports.import_bytes(name, data, title=body.title, source=body.source, url=page)
            rec.set_response({"gameId": game_id})
    except (SourceError, ImportError_) as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - network trouble at the archive
        raise HTTPException(502, f"the archive could not be reached: {type(exc).__name__}") from exc
    return {"gameId": game_id}


# ------------------------------------------------------------- how-to-play guides
@router.get("/api/games/{game_id}/guide", summary="The title's how-to-play guide (if researched)")
async def get_guide(game_id: int, c: Container = Depends(get_container)):
    try:
        guide = c.guides.get(game_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"guide": guide}


@router.post("/api/games/{game_id}/guide", summary="Research a how-to-play guide (web + AI) and store it")
async def make_guide(game_id: int, c: Container = Depends(get_container), source: str = Depends(get_source)):
    from app.services.ask import AskError
    try:
        async with c.audit.action(source, "guide.generate", str(game_id)):
            return {"guide": await c.guides.generate(game_id)}
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except AskError as exc:
        raise HTTPException(409, str(exc)) from exc


# ------------------------------------------------------------------- smart start
class StartStep(BaseModel):
    key: str = Field(..., max_length=20)          # KeyboardEvent.key, or FIRE for the joystick button
    code: str = Field("", max_length=20)          # KeyboardEvent.code
    keyCode: int = Field(0, ge=0, le=255)
    at: int = Field(0, ge=0, le=600_000)          # ms after the game started (recorded) or 0 (step-by-step)
    shift: bool = False


class SmartStartBody(BaseModel):
    steps: list[StartStep] = Field(..., max_length=60)
    auto: bool = True                              # play automatically when the game starts in Browser Play
    source: str = Field("recorded", pattern="^(recorded|guide)$")


@router.put("/api/games/{game_id}/smart-start", summary="Store a start key sequence (skips intros/trainers)")
async def put_smart_start(game_id: int, body: SmartStartBody, c: Container = Depends(get_container)):
    from app.models.db import Game
    with c.sf() as s:
        g = s.get(Game, game_id)
        if not g:
            raise HTTPException(404, "game not found")
        g.extra = {**(g.extra or {}), "smartStart": body.model_dump()}
        s.commit()
    return {"ok": True}


@router.delete("/api/games/{game_id}/smart-start")
async def delete_smart_start(game_id: int, c: Container = Depends(get_container)):
    from app.models.db import Game
    with c.sf() as s:
        g = s.get(Game, game_id)
        if not g:
            raise HTTPException(404, "game not found")
        g.extra = {k: v for k, v in (g.extra or {}).items() if k != "smartStart"}
        s.commit()
    return {"ok": True}


class LearnBody(BaseModel):
    sha256: str = Field(..., min_length=64, max_length=64)
    startupSequence: list[dict] | None = Field(None, max_length=8)
    joystickPort: int | None = Field(None, ge=1, le=2)


@router.get("/api/games/{game_id}/input-profile", summary="How to start this game and which joystick port it uses")
async def input_profile(game_id: int, c: Container = Depends(get_container)):
    try:
        return c.input_profiles.get(game_id)
    except LookupError:
        raise HTTPException(404, "game not found") from None


@router.put("/api/games/{game_id}/input-profile/learned", summary="Remember a startup key / port that worked")
async def learn_input_profile(game_id: int, body: LearnBody, c: Container = Depends(get_container)):
    try:
        return c.input_profiles.learn(game_id, body.sha256, body.startupSequence, body.joystickPort)
    except LookupError:
        raise HTTPException(404, "game not found") from None
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None


@router.delete("/api/games/{game_id}/input-profile/learned")
async def forget_input_profile(game_id: int, c: Container = Depends(get_container)):
    try:
        c.input_profiles.forget(game_id)
    except LookupError:
        raise HTTPException(404, "game not found") from None
    return {"ok": True}
