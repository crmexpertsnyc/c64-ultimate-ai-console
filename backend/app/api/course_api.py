"""The 30-day programming course in AI Studio."""

from __future__ import annotations

import asyncio
import contextvars

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.container import Container

from .deps import get_container

router = APIRouter(tags=["studio"])


class AnswerBody(BaseModel):
    source: str = Field(..., max_length=20_000)


@router.get("/api/course", summary="The 30 lessons and this person's progress")
def overview(c: Container = Depends(get_container)):
    return c.course.overview()


@router.get("/api/course/{day}", summary="One lesson, with this person's own text")
def lesson(day: int, c: Container = Depends(get_container)):
    return c.course.get(day)


@router.put("/api/course/{day}", summary="Keep the text of an exercise")
def save(day: int, body: AnswerBody, c: Container = Depends(get_container)):
    c.course.save(day, body.source)
    return {"ok": True}


@router.post("/api/course/{day}/check", summary="Test an exercise on this PC")
async def check(day: int, body: AnswerBody, c: Container = Depends(get_container)):
    ctx = contextvars.copy_context()
    return await asyncio.to_thread(ctx.run, c.course.submit, day, body.source)


@router.delete("/api/course", summary="Start the course again (forgets this person's answers)")
def reset(c: Container = Depends(get_container)):
    c.course.reset()
    return {"ok": True}
