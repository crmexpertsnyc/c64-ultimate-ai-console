"""Your games on the C64 itself: make the program, start it, see and stop its copies."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from app.api.deps import get_container
from app.api.platform_api import by_person
from app.container import Container
from app.library.c64client import ClientError

router = APIRouter(tags=["C64 program"])


class MakeBody(BaseModel):
    name: str = Field("", max_length=60)
    days: int = Field(30, ge=1, le=365)
    mayStart: bool = True


@router.get("/api/c64-program", summary="Copies of the C64 program, and whether the console waits for a request")
async def copies(c: Container = Depends(get_container)):
    return c.native.list()


@router.post("/api/c64-program/file", summary="Make a copy to keep on a disk or USB stick (.prg)")
async def make(body: MakeBody, source: str = Depends(by_person), c: Container = Depends(get_container)):
    try:
        out = c.native.make(body.name, body.days, body.mayStart)
    except ClientError as exc:
        raise HTTPException(409, str(exc)) from exc
    return Response(
        out["prg"],
        media_type="application/octet-stream",
        headers={"Content-Disposition": 'attachment; filename="retropilot.prg"', "Cache-Control": "no-store"},
    )


@router.post("/api/c64-program/start", summary="Make a copy and start it on the C64")
async def start(body: MakeBody, source: str = Depends(by_person), c: Container = Depends(get_container)):
    try:
        return await c.native.start_on_c64(body.name, body.days, source)
    except ClientError as exc:
        raise HTTPException(409, str(exc)) from exc


class WaitBody(BaseModel):
    on: bool = True


@router.post("/api/c64-program/wait", summary="Wait for a request from a copy you started yourself, or stop waiting")
async def wait(body: WaitBody, source: str = Depends(by_person), c: Container = Depends(get_container)):
    c.native.listen(body.on)
    return c.native.list()


@router.delete("/api/c64-program/{copy_id}", summary="This copy may no longer start games")
async def revoke(copy_id: int, source: str = Depends(by_person), c: Container = Depends(get_container)):
    try:
        c.native.revoke(copy_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return c.native.list()
