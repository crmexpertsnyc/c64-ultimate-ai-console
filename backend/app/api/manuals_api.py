"""Ask My Commodore: quick card, the person's own manuals, and what is sent to AI services."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.container import Container
from app.services.manuals import MAX_BYTES, ManualError

from .deps import get_container
from .platform_api import by_person

router = APIRouter(tags=["manuals"])


def _raise(exc: Exception) -> None:
    raise HTTPException(404 if isinstance(exc, LookupError) else 400, str(exc.args[0])) from exc


@router.get("/api/games/{game_id}/card", summary="Quick card: start, port, keys, pause, save, disks, each with its source")
def card(game_id: int, c: Container = Depends(get_container)):
    try:
        return c.manuals.card(game_id)
    except LookupError as exc:
        _raise(exc)


class CardLine(BaseModel):
    field: str = Field(..., max_length=10)
    text: str | None = Field(None, max_length=400)


@router.put("/api/games/{game_id}/card", summary="Write a line of the quick card yourself (empty: back to what is known)")
def edit_card(game_id: int, body: CardLine, c: Container = Depends(get_container), _: str = Depends(by_person)):
    try:
        return c.manuals.edit(game_id, body.field, body.text)
    except (LookupError, ManualError) as exc:
        _raise(exc)


@router.get("/api/manuals", summary="Your manuals: of one game and of the C64 itself, or all")
def manuals(game: int | None = None, c: Container = Depends(get_container)):
    return {"manuals": c.manuals.list(game)}


@router.post("/api/manuals", summary="Add a manual (raw body). It is read and searched on this computer")
async def add(
    request: Request,
    filename: str = Query(..., max_length=200),
    game: int | None = None,
    title: str = Query("", max_length=160),
    edition: str = Query("", max_length=100),
    platform: str = Query("Commodore 64", max_length=60),
    c: Container = Depends(get_container),
    _: str = Depends(by_person),
):
    import asyncio

    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_BYTES:
            raise HTTPException(413, "The file is larger than 40 MB.")
    try:
        return await asyncio.to_thread(c.manuals.add, filename, bytes(data), game, title, edition, platform)
    except (LookupError, ManualError) as exc:
        _raise(exc)


@router.get("/api/manuals/search", summary="Passages of your manuals, with the page")
def search(q: str = Query(..., max_length=300), game: int | None = None, c: Container = Depends(get_container)):
    return {"hits": c.manuals.search(q, game)}


@router.get("/api/manuals/{manual_id}/file", include_in_schema=False)
def file(manual_id: int, c: Container = Depends(get_container)):
    try:
        path, name, fmt = c.manuals.file(manual_id)
    except LookupError as exc:
        _raise(exc)
    if not path.is_file():
        raise HTTPException(404, "The file of this manual is gone.")
    # Never as a web page: a manual could hold a script.
    kind = "application/pdf" if fmt == "pdf" else "text/plain; charset=utf-8"
    return FileResponse(
        path,
        media_type=kind,
        filename=name,
        content_disposition_type="inline",
        headers={"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox"}
        if fmt != "pdf"
        else {"X-Content-Type-Options": "nosniff"},
    )


class ManualChange(BaseModel):
    title: str | None = Field(None, max_length=160)
    edition: str | None = Field(None, max_length=100)
    platform: str | None = Field(None, max_length=60)
    shareAi: bool | None = None


@router.patch("/api/manuals/{manual_id}", summary="Rename a manual, or allow its passages to be sent to the AI")
def change(manual_id: int, body: ManualChange, c: Container = Depends(get_container), _: str = Depends(by_person)):
    try:
        return c.manuals.change(manual_id, title=body.title, edition=body.edition, platform=body.platform, share_ai=body.shareAi)
    except LookupError as exc:
        _raise(exc)


@router.delete("/api/manuals/{manual_id}", summary="Remove a manual from the app")
def delete(manual_id: int, c: Container = Depends(get_container), _: str = Depends(by_person)):
    try:
        c.manuals.delete(manual_id)
    except LookupError as exc:
        _raise(exc)
    return {"ok": True}


@router.get("/api/ai/privacy", summary="What is sent to AI and search services, when, and to whom")
def privacy(c: Container = Depends(get_container)):
    return c.manuals.privacy()
