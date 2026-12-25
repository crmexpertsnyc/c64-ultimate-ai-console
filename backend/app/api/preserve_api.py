"""Old disks: guide, checked copies, notes, listing of BASIC programs, and the archive list."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.container import Container
from app.services import preserve

from .deps import get_container
from .platform_api import by_person

router = APIRouter(tags=["preservation"])


async def _body(request: Request, limit: int) -> bytes:
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > limit:
            raise HTTPException(413, "That is too large.")
    return bytes(data)


async def _run(fn, *args):  # noqa: ANN001, ANN202
    try:
        return await asyncio.to_thread(fn, *args)
    except LookupError as exc:
        raise HTTPException(404, str(exc.args[0])) from exc


@router.get("/api/preserve/guide", summary="How to read an old disk, and whether the drive numbers are right")
def guide(
    tool: str = "cable",
    source: int = 8,
    target: int | None = None,
    others: list[int] = Query(default=[]),
    c: Container = Depends(get_container),
):
    return {
        **preserve.guide(tool, source, target, others[:8]),
        "tools": [{"id": k, "name": v["name"]} for k, v in preserve.TOOLS.items()],
    }


@router.get("/api/media/{media_id}/look", summary="Files on a disk image, its bad sectors, and what kind of copy it is")
async def look(media_id: int, c: Container = Depends(get_container)):
    return await _run(c.preserve.look, media_id)


@router.get("/api/media/{media_id}/listing", summary="The text of a BASIC program on a disk image")
async def listing(media_id: int, index: int = Query(0, ge=0, le=400), c: Container = Depends(get_container)):
    return await _run(c.preserve.listing, media_id, index)


class NoteBody(BaseModel):
    mediaId: int | None = None
    noteId: int | None = None
    label: str = Field("", max_length=200)
    dated: str = Field("", max_length=40)
    note: str = Field("", max_length=4000)


@router.put("/api/archive/note", summary="Label, date and notes of one disk (kept with its content)")
async def write_note(body: NoteBody, c: Container = Depends(get_container), _: str = Depends(by_person)):
    return await _run(c.preserve.write, body.mediaId, body.noteId, body.label, body.dated, body.note)


@router.post("/api/archive/{note_id}/photo", summary="A photo of the disk (raw JPG or PNG)")
async def add_photo(note_id: int, request: Request, c: Container = Depends(get_container), _: str = Depends(by_person)):
    await _run(c.preserve.add_photo, note_id, await _body(request, preserve.MAX_PHOTO))
    return {"ok": True}


@router.get("/api/archive/{note_id}/photo", include_in_schema=False)
def photo(note_id: int, c: Container = Depends(get_container)):
    path = c.preserve.photo(note_id)
    if path is None:
        raise HTTPException(404, "There is no photo.")
    return FileResponse(path, headers={"X-Content-Type-Options": "nosniff"})


@router.get("/api/archive", summary="Disks that were brought in, or that have notes")
async def archive(c: Container = Depends(get_container)):
    return {"items": await _run(c.preserve.list)}


@router.post("/api/archive/import", summary="1 to 8 reads of the same disk (raw bodies one after the other), compared by sector")
async def bring_in(
    request: Request,
    name: list[str] = Query(..., max_length=preserve.MAX_READS),
    size: list[int] = Query(..., max_length=preserve.MAX_READS),
    title: str = Query("", max_length=120),
    tool: str = Query("", max_length=120),
    c: Container = Depends(get_container),
    _: str = Depends(by_person),
):
    raw = await _body(request, preserve.MAX_FLUX)
    if len(name) != len(size) or min(size) < 0 or sum(size) != len(raw):
        raise HTTPException(400, "The files did not arrive whole. Try again.")
    files, at = [], 0
    for n, length in zip(name, size, strict=True):
        files.append((n, raw[at : at + length]))
        at += length
    return await c.preserve.bring_in(title, files, tool)


@router.get("/api/archive/manifest", summary="The archive list with checksums, notes and bad sectors (JSON)")
async def manifest(c: Container = Depends(get_container)):
    doc = await _run(c.preserve.manifest)
    return Response(
        preserve.dump(doc),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="archive-list.json"'},
    )


@router.post("/api/archive/verify", summary="Read every file on an archive list again and compare")
async def verify(doc: dict[str, Any], c: Container = Depends(get_container)):
    return await _run(c.preserve.verify, doc)
