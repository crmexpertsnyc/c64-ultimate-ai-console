"""Get it on itch.io: watch this PC's Downloads folder for the game a person downloads in their own browser."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.auth import is_local
from app.container import Container

from .deps import get_container
from .platform_api import by_person

router = APIRouter(tags=["pickup"], prefix="/api/pickup")


def here(request: Request) -> bool:
    """On another device the browser saves the file there, where this PC can't see it."""
    return is_local(request.scope)


class PickupBody(BaseModel):
    title: str = Field(..., min_length=1, max_length=300)
    url: str = Field(..., max_length=600)
    newsId: int | None = None


@router.get("", summary="Games being picked up from the Downloads folder (this computer only)")
async def pickup(c: Container = Depends(get_container), local: bool = Depends(here)):
    return c.pickup.summary() if local else {"available": False, "folder": None, "waits": [], "c64Why": None}


@router.post("", summary="Watch for the download of one itch.io game")
async def pickup_start(body: PickupBody, c: Container = Depends(get_container), local: bool = Depends(here),
                       _: str = Depends(by_person)):
    if not local:
        raise HTTPException(403, "This works in a browser on the PC that RetroPilot runs on.")
    try:
        c.pickup.start(body.title, body.url, body.newsId)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return c.pickup.summary()


@router.delete("/{wait_id}", summary="Stop waiting for a download, or take it off the list")
async def pickup_forget(wait_id: int, c: Container = Depends(get_container), local: bool = Depends(here)):
    if local:
        c.pickup.forget(wait_id)
    return c.pickup.summary()
