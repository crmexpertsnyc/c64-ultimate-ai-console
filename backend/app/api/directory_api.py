"""🧭 Web directory: C64 and Amiga sites and communities, and shelves of titles to load with one click."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.container import Container

from .deps import get_container

router = APIRouter(tags=["directory"])


@router.get("/api/directory", summary="Every site in the directory: section, news / downloads / shop, and the last check")
async def listing(c: Container = Depends(get_container)):
    return c.directory.listing()


@router.get("/api/directory/shelves", summary="Popular C64 titles that can be loaded with one click")
async def shelves(c: Container = Depends(get_container)):
    return c.directory.shelves()


@router.post("/api/directory/refresh", summary="Check every site again now (queued)")
async def refresh(c: Container = Depends(get_container)):
    for job in ("directory", "shelves", "news-directory"):
        c.scheduler.request(job)
    return {"queued": True}
