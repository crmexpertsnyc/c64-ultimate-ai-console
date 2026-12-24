"""🛍 Commodore 64 games for sale: publishers and developers worldwide. Buying happens on their own sites."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.container import Container

from .deps import get_container

router = APIRouter(tags=["store"])


@router.get("/api/store", summary="C64 games on sale, with prices, covers and shops")
async def store(c: Container = Depends(get_container)):
    return c.game_store.catalog()


@router.post("/api/store/refresh", summary="Read every shop again now")
async def refresh(c: Container = Depends(get_container)):
    return await c.game_store.refresh()
