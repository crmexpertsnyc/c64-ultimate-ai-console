"""Library sync: the page's own calls (this computer or a signed-in device), and what the other RetroPilot asks for
(``/api/sync/v1/…``, each with the key it got when a person connected the two)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.auth import is_local
from app.container import Container
from app.services.library_sync import LARGEST, PROTOCOL, SyncError

from .bbs_api import is_admin
from .deps import get_container


def admin(request: Request, c: Container = Depends(get_container)) -> Container:
    if not is_admin(request.scope, c):
        raise HTTPException(403, "Library sync needs the console password: set one in Settings → Security and sign in, "
                                 "or use this on the console's own computer.")
    return c


router = APIRouter(tags=["library sync"], prefix="/api/sync")


async def _do(what) -> Any:  # noqa: ANN001
    try:
        return await what
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except SyncError as exc:
        raise HTTPException(400, str(exc)) from exc


def _now(fn, *a: Any, **kw: Any) -> Any:  # noqa: ANN001
    try:
        return fn(*a, **kw)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except SyncError as exc:
        raise HTTPException(400, str(exc)) from exc


class Connect(BaseModel):
    url: str = Field(..., min_length=1, max_length=300)
    code: str = Field("", max_length=40)


class Change(BaseModel):
    auto: bool | None = None
    bringBack: bool = False


@router.get("", summary="Connected copies of RetroPilot and the last sync")
def status(c: Container = Depends(admin)):
    return c.library_sync.status()


@router.get("/nearby", summary="Other copies of RetroPilot on this same computer")
async def nearby(c: Container = Depends(admin)):
    return {"items": await c.library_sync.nearby()}


@router.post("/code", summary="A code to connect another copy of RetroPilot to this one (10 minutes, once)")
def code(c: Container = Depends(admin)):
    return c.library_sync.new_code()


@router.post("/connect", summary="Connect to another copy of RetroPilot (copies nothing yet)")
async def connect(body: Connect, c: Container = Depends(admin)):
    peer = await _do(c.library_sync.connect(body.url, body.code))
    return {**c.library_sync.status(), "connected": peer}


@router.get("/peers/{peer_id}/preview", summary="What a sync would copy, both ways (changes nothing)")
async def preview(peer_id: int, c: Container = Depends(admin)):
    return await _do(c.library_sync.preview(peer_id))


@router.post("/peers/{peer_id}/run", summary="Sync now: games, favorites and ratings, both ways; nothing is deleted")
async def run(peer_id: int, c: Container = Depends(admin)):
    _now(c.library_sync.start, peer_id)
    return c.library_sync.status()


@router.patch("/peers/{peer_id}", summary="Sync by itself or not; copy removed games again")
def change(peer_id: int, body: Change, c: Container = Depends(admin)):
    _now(c.library_sync.change, peer_id, body.auto, body.bringBack)
    return c.library_sync.status()


@router.delete("/peers/{peer_id}", summary="Disconnect; the games stay on both sides")
async def remove(peer_id: int, c: Container = Depends(admin)):
    await _do(c.library_sync.remove(peer_id))
    return c.library_sync.status()


# ---------------------------------------------------------------- for the other copy
class Pair(BaseModel):
    code: str = Field(..., max_length=40)
    name: str = Field("", max_length=80)
    me: str = Field(..., max_length=40)


class Favorite(BaseModel):
    shas: list[str] = Field(..., max_length=200)
    value: bool


class Rated(BaseModel):
    title: str = Field(..., max_length=255)
    value: int = Field(..., ge=-1, le=1)


class Marks(BaseModel):
    favorites: list[Favorite] = Field(default_factory=list, max_length=100_000)
    ratings: dict[str, Rated] = Field(default_factory=dict, max_length=100_000)


def peer(c: Container = Depends(get_container), authorization: str = Header("")) -> int:
    found = c.library_sync.known(authorization.removeprefix("Bearer ").strip())
    if found is None:
        raise HTTPException(401, "This RetroPilot is not connected.")
    return found


@router.get("/v1/hello", include_in_schema=False)
def hello(request: Request, c: Container = Depends(get_container)):
    return {"sync": PROTOCOL, "me": c.library_sync.me, "name": c.library_sync.name if is_local(request.scope) else "RetroPilot"}


@router.post("/v1/pair", include_in_schema=False)
def pair(body: Pair, c: Container = Depends(get_container)):
    return _now(c.library_sync.pair, body.code, body.name, body.me)


@router.get("/v1/library", include_in_schema=False)
def library(c: Container = Depends(get_container), _: int = Depends(peer)):
    return c.library_sync.library()


@router.get("/v1/games/{sha}", include_in_schema=False)
def game(sha: str, c: Container = Depends(get_container), _: int = Depends(peer)):
    return Response(_now(c.library_sync.pack_file, sha), media_type="application/zip")


@router.post("/v1/games", include_in_schema=False)
async def receive(request: Request, c: Container = Depends(get_container), _: int = Depends(peer)):
    data = bytearray()
    async for part in request.stream():
        data += part
        if len(data) > LARGEST + 1_000_000:
            raise HTTPException(413, "The game is too large.")
    await _do(c.library_sync.receive(bytes(data)))
    return {"ok": True}


@router.post("/v1/marks", include_in_schema=False)
async def marks(body: Marks, c: Container = Depends(get_container), who: int = Depends(peer)):
    import asyncio
    await asyncio.to_thread(c.library_sync.mark, [f.model_dump() for f in body.favorites],
                            {k: r.model_dump() for k, r in body.ratings.items()})
    c.library_sync.visited(who)
    return {"ok": True}


@router.delete("/v1/me", include_in_schema=False)
async def leave(c: Container = Depends(get_container), who: int = Depends(peer)):
    await _do(c.library_sync.remove(who))
    return {"ok": True}
