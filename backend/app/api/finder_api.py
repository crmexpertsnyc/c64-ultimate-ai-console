"""Games on this PC: search for folders with C64 files, and add one to the library when a person says yes. The list holds
file paths, so it is for this computer or a signed-in device, like "Tidy my games"."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.container import Container

from .platform_api import by_person
from .tidy_api import admin

router = APIRouter(tags=["finder"], dependencies=[Depends(by_person)])


class FoundFolder(BaseModel):
    path: str = Field(..., min_length=1, max_length=1000)


class FoundAdd(FoundFolder):
    cloudToo: bool = False


class FoundHide(FoundFolder):
    hidden: bool = True


@router.get("/api/finder", summary="Folders with C64 files that were found on this PC")
def finder(c: Container = Depends(admin)):
    return c.finder.summary()


@router.post("/api/finder/search", summary="Search this PC's own drives (names and sizes only; never the network)")
def finder_search(c: Container = Depends(admin)):
    try:
        c.finder.start_search()
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    return c.finder.summary()


@router.post("/api/finder/cancel", summary="Stop searching; the last list stays")
def finder_cancel(c: Container = Depends(admin)):
    c.finder.cancel()
    return {"ok": True}


@router.post("/api/finder/hide", summary="Not this folder (or show it again)")
def finder_hide(body: FoundHide, c: Container = Depends(admin)):
    c.finder.hide(body.path, body.hidden)
    return c.finder.summary()


@router.post("/api/finder/add", summary="Add a found folder to the library (its files stay where they are)")
async def finder_add(body: FoundAdd, c: Container = Depends(admin)):
    try:
        c.finder.add(body.path, body.cloudToo)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(409, "The library is being read already. Try again in a moment.") from exc
    return c.finder.summary()
