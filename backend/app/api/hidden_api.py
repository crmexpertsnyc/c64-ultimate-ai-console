"""Hide and show again; known fixes for the person's games."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.container import Container
from app.services.discover import known_fixes

from .deps import get_container

router = APIRouter(tags=["home"])


class HideBody(BaseModel):
    kind: Literal["news", "source", "game", "copies"]
    key: str = Field(..., min_length=1, max_length=400)
    label: str = Field("", max_length=300)


@router.get("/api/hidden", summary="What this person hid")
def hidden(c: Container = Depends(get_container)):
    return {"items": c.hidden.list()}


@router.post("/api/hidden", summary="Don't show this again (a news item, a source, a suggested game, a pair of copies)")
def hide(body: HideBody, c: Container = Depends(get_container)):
    try:
        c.hidden.add(body.kind, body.key, body.label)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True}


@router.delete("/api/hidden", summary="Show again: one item, one kind, or everything")
def show(kind: str | None = None, key: str | None = None, c: Container = Depends(get_container)):
    return {"shown": c.hidden.remove(kind, key)}


@router.get("/api/home/fixes", summary="Games in the library that had a problem and now have a known fix")
def fixes(c: Container = Depends(get_container)):
    return {"items": known_fixes(c)}


@router.get("/api/news/week", summary="This week's items by kind, without AI")
def week(c: Container = Depends(get_container)):
    return c.news.week()
