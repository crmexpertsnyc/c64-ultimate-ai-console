"""What is on the C64's own USB sticks and SD card, and on a TeensyROM. Everything here only reads that storage."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.container import Container
from app.library.years import Sort

from .deps import get_container
from .platform_api import by_person

router = APIRouter(tags=["stick"])


class StickRead(BaseModel):
    volumeId: int
    allowInterrupt: bool = False            # a person agreed that reading a TeensyROM can reset the C64


class StickAdd(BaseModel):
    allowInterrupt: bool = False


class StickName(BaseModel):
    name: str = Field("", max_length=40)


class StickCompare(StickRead):
    titleId: int | None = None


@router.get("/api/stick", summary="The C64's storage, when it was last read, and what is running")
async def stick(c: Container = Depends(get_container)):
    return await c.stick.summary()


@router.post("/api/stick/read", summary="List the files on one storage (names, sizes and dates; changes nothing there)")
async def stick_read(body: StickRead, c: Container = Depends(get_container), _: str = Depends(by_person)):
    await c.stick.start("list", body.volumeId, allow_interrupt=body.allowInterrupt)
    return await c.stick.summary()


@router.put("/api/stick/{volume_id}/name", summary="Give a stick a name of your own (kept in the app, not on the stick)")
async def stick_name(volume_id: int, body: StickName, c: Container = Depends(get_container), _: str = Depends(by_person)):
    c.platform.name_stick(volume_id, body.name)
    return await c.stick.summary()


@router.post("/api/stick/compare", summary="Read the files that look like library files and compare them")
async def stick_compare(body: StickCompare, c: Container = Depends(get_container), _: str = Depends(by_person)):
    await c.stick.start("compare", body.volumeId, body.titleId, body.allowInterrupt)
    return await c.stick.summary()


@router.post("/api/stick/cancel", summary="Stop reading")
async def stick_cancel(c: Container = Depends(get_container)):
    c.stick.cancel()
    return {"ok": True}


@router.get("/api/stick/titles", summary="The games on the C64's storage, as last read")
async def stick_titles(volumeId: int | None = None, gameId: int | None = None, q: str = Query("", max_length=80),
                       show: Literal["all", "new", "same", "likely", "version"] = "all", offset: int = Query(0, ge=0),
                       limit: int = Query(50, ge=1, le=200), sort: Sort = "title", c: Container = Depends(get_container)):
    return await c.stick.titles(volumeId, show, q, gameId, offset, limit, sort)


@router.post("/api/stick/titles/{title_id}/play", summary="Start a title on the C64 from its own stick; the stick is only read")
async def stick_play(title_id: int, c: Container = Depends(get_container), source: str = Depends(by_person)):
    if not c.device.connected:
        raise HTTPException(503, "The C64 is not connected.")
    return (await c.stick.play(title_id, source)).to_dict()


@router.post("/api/stick/titles/{title_id}/add", summary="Add a title from the C64's storage to the library")
async def stick_add(title_id: int, body: StickAdd | None = None, c: Container = Depends(get_container),
                    _: str = Depends(by_person)):
    from app.services.imports import ImportError_
    try:
        return {"gameId": await c.stick.add(title_id, bool(body and body.allowInterrupt))}
    except ImportError_ as exc:
        raise HTTPException(400, str(exc)) from exc
