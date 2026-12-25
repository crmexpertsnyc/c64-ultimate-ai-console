"""Game Doctor: checks before a start and guided troubleshooting. Everything here only reads."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.container import Container
from app.services.doctor import SYMPTOMS

from .deps import get_container

router = APIRouter(tags=["troubleshooting"])


class Ask(BaseModel):
    symptom: str = Field(..., max_length=20)
    gameId: int | None = None
    tried: list[str] = Field(default_factory=list, max_length=40)


async def _do(what):  # noqa: ANN001, ANN202
    try:
        return await what
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/api/games/{game_id}/preflight", summary="Look at everything a start needs, without starting anything")
async def preflight(game_id: int, c: Container = Depends(get_container)):
    return await _do(c.doctor.preflight(game_id))


@router.get("/api/doctor/symptoms", summary="What can be diagnosed")
async def symptoms():
    return [{"id": k, "label": v[0]} for k, v in SYMPTOMS.items()]


@router.post("/api/doctor", summary="Facts about a symptom and one next thing to try")
async def diagnose(body: Ask, c: Container = Depends(get_container)):
    return await _do(c.doctor.diagnose(body.symptom, body.gameId, body.tried))


@router.get("/api/doctor/tests", summary="Connection, control, picture, sound and files, each on its own")
async def tests(c: Container = Depends(get_container)):
    return {"tests": c.doctor.tests()}


@router.get("/api/doctor/report", summary="A report for asking others, without names, addresses or passwords")
async def report(gameId: int | None = None, c: Container = Depends(get_container)):
    return await _do(c.doctor.report(gameId))
