"""Versions of a game, exact duplicates and searching the library with a sentence."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.container import Container
from app.services.releases import NothingToUndo

from .deps import get_container, get_source

router = APIRouter(tags=["library"])


class Ids(BaseModel):
    gameIds: list[int] = Field(..., min_length=2, max_length=50)


class One(BaseModel):
    gameId: int


class Files(BaseModel):
    gameId: int
    mediaIds: list[int] = Field(..., min_length=1, max_length=50)


async def _do(c: Container, source: str, what: str, fn, *args):  # noqa: ANN001, ANN002, ANN202
    try:
        async with c.audit.action(source, f"library.{what}", None, {"args": str(args)[:200]}) as rec:
            out = fn(*args)
            rec.set_response({"ok": True})
            return out
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except NothingToUndo as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/api/games/{game_id}/versions", summary="Other versions of this game in the library, with reasons")
async def versions(game_id: int, c: Container = Depends(get_container)):
    try:
        return c.releases.versions(game_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/api/games/{game_id}/prefer", summary="Play this version when the game is asked for by name")
async def prefer(game_id: int, c: Container = Depends(get_container), source: str = Depends(get_source)):
    return await _do(c, source, "prefer", c.releases.prefer, game_id)


@router.post("/api/versions/merge", summary="These entries are versions of one game (no file or entry is joined)")
async def merge(body: Ids, c: Container = Depends(get_container), source: str = Depends(get_source)):
    return await _do(c, source, "merge", c.releases.merge, body.gameIds)


@router.post("/api/versions/split", summary="This entry is another game")
async def split(body: One, c: Container = Depends(get_container), source: str = Depends(get_source)):
    return await _do(c, source, "split", c.releases.split, body.gameId)


@router.post("/api/versions/split-files", summary="Give some files of an entry an entry of their own")
async def split_files(body: Files, c: Container = Depends(get_container), source: str = Depends(get_source)):
    return await _do(c, source, "split-files", c.releases.split_files, body.gameId, body.mediaIds)


@router.post("/api/versions/ignore", summary="Keep these duplicates: they leave the report")
async def ignore(body: Ids, c: Container = Depends(get_container), source: str = Depends(get_source)):
    return await _do(c, source, "ignore", c.releases.ignore, body.gameIds)


@router.post("/api/versions/undo", summary="Take back the last decision about versions")
async def undo(c: Container = Depends(get_container), source: str = Depends(get_source)):
    return await _do(c, source, "undo", c.releases.undo)


@router.get("/api/games/{game_id}/similar", summary="Games in the library that share something known with this one")
async def similar(game_id: int, c: Container = Depends(get_container)):
    try:
        return c.releases.find({"similar_to": c.releases.versions(game_id)["members"][0]["title"]})
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/api/library/ask", summary="Search the library with a sentence (works without AI)")
async def ask(q: str = Query(..., min_length=2, max_length=200), c: Container = Depends(get_container)):
    found = c.releases.sentence(q)
    return found or {"items": [], "total": 0, "filters": None, "text": None}


@router.post("/api/library/archives", summary="Add the ZIP files the last scan found (copies go to the app's folder)")
async def add_archives(c: Container = Depends(get_container)):
    try:
        return c.start_archives()
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/api/library/archives", summary="Progress of adding ZIP files")
async def archives(c: Container = Depends(get_container)):
    return c.archive_state
