"""Does a release run here: evidence, recommended settings, and one session of changed settings (simulator)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.container import Container
from app.services.compat import CompatError
from app.services.storage import StorageError

from .deps import get_container, get_source
from .platform_api import by_person

router = APIRouter(tags=["compatibility"])


class Result(BaseModel):
    worked: bool
    note: str | None = Field(None, max_length=500)


class Apply(BaseModel):
    confirm: bool = False
    use: int | None = Field(None, description="Which result's settings, when results differ")


class Cfg(BaseModel):
    existing: str = Field("", max_length=60_000, description="Your own .cfg, to keep its lines and comments")
    use: int | None = None


async def _do(what):  # noqa: ANN001, ANN202
    try:
        return await what
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (CompatError, StorageError) as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/api/games/{game_id}/compat", summary="What is known about this file on this C64, with the evidence")
async def compat(game_id: int, use: int | None = None, c: Container = Depends(get_container)):
    return await _do(c.compat.check(game_id, use))


@router.post("/api/games/{game_id}/compat/result", summary="It worked, or it did not (kept for this exact file)")
async def result(game_id: int, body: Result, c: Container = Depends(get_container), _: str = Depends(by_person)):
    return await _do(c.compat.result(game_id, body.worked, body.note))


@router.delete("/api/compat/results/{entry_id}", summary="Take back a result of yours")
async def withdraw(entry_id: int, c: Container = Depends(get_container), _: str = Depends(by_person)):
    try:
        c.compat.withdraw(entry_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"ok": True}


@router.post("/api/games/{game_id}/compat/apply", summary="Use the recommended settings for this session (simulator only)")
async def apply(game_id: int, body: Apply, c: Container = Depends(get_container), source: str = Depends(by_person)):
    return await _do(c.compat.apply(game_id, confirm=body.confirm, use=body.use, source=source))


@router.post("/api/games/{game_id}/compat/cfg", summary="The recommended settings as a .cfg text to check (never installed)")
async def cfg(game_id: int, body: Cfg, c: Container = Depends(get_container)):
    return await _do(c.compat.cfg(game_id, body.existing, body.use))


@router.get("/api/compat/session", summary="Settings that are changed right now")
async def session(c: Container = Depends(get_container), _: str = Depends(get_source)):
    return {"session": c.compat.session()}


@router.post("/api/compat/session/restore", summary="Put back the settings this session changed")
async def restore(c: Container = Depends(get_container), source: str = Depends(by_person)):
    return await _do(c.compat.restore(source))
