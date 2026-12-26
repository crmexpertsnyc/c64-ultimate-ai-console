"""Original release years: look them up, and accept or decline each suggestion."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.container import Container

from .deps import get_container
from .platform_api import by_person

router = APIRouter(tags=["years"])


class YearAnswer(BaseModel):
    keys: list[str] = Field(..., min_length=1, max_length=5000)
    accept: bool


@router.get("/api/years", summary="Suggested original release years, and the running look-up")
async def years(c: Container = Depends(get_container)):
    return c.years.summary()


@router.post("/api/years/look-up", summary="Look up original release years in the online catalog; changes no game")
async def years_look_up(c: Container = Depends(get_container), _: str = Depends(by_person)):
    try:
        c.years.look_up()
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    return c.years.summary()


@router.post("/api/years/cancel", summary="Stop looking up; what was found stays")
async def years_cancel(c: Container = Depends(get_container)):
    await c.years.cancel()
    return c.years.summary()


@router.post("/api/years/answer", summary="Use suggested years, or don't suggest them again")
async def years_answer(body: YearAnswer, c: Container = Depends(get_container), _: str = Depends(by_person)):
    changed = c.years.answer(body.keys, body.accept)
    return {**c.years.summary(), "changed": changed}
