"""Sharing results as a file, reviews, challenges, and the exchange point (off unless a person turns it on)."""

from __future__ import annotations

import json
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.container import Container
from app.services.community import MOST_BYTES, CommunityError

from .deps import get_container
from .platform_api import by_person

router = APIRouter(tags=["community"])


def _do(fn, *args: Any, **kw: Any) -> Any:  # noqa: ANN001
    try:
        return fn(*args, **kw)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except CommunityError as exc:
        raise HTTPException(400, str(exc)) from exc


async def _document(request: Request) -> Any:
    size = 0
    parts = []
    async for part in request.stream():
        size += len(part)
        if size > MOST_BYTES:
            raise HTTPException(413, "This file is too big for shared results.")
        parts.append(part)
    try:
        return json.loads(b"".join(parts))
    except (ValueError, RecursionError) as exc:
        raise HTTPException(400, "This is not a file with shared results.") from exc


@router.get("/api/community/share", summary="Exactly what a file with your results holds (nothing is sent)")
def share(notes: bool = False, gameId: int | None = None, c: Container = Depends(get_container)):
    return _do(c.community.share, notes, gameId)


@router.get("/api/community/shared", summary="Files with results of others, and whether they are used")
def shared(c: Container = Depends(get_container)):
    return {"items": c.community.batches(), "pointOn": bool(c.settings.EXCHANGE_POINT)}


@router.post("/api/community/shared", summary="Bring in a file with results of others; it waits for your yes")
async def bring_in(request: Request, name: str = "", c: Container = Depends(get_container), _: str = Depends(by_person)):
    return _do(c.community.bring_in, await _document(request), name)


class AnswerBody(BaseModel):
    use: bool


@router.post("/api/community/shared/{batch_id}", summary="Use these results, or not")
def answer(batch_id: int, body: AnswerBody, c: Container = Depends(get_container), _: str = Depends(by_person)):
    return _do(c.community.answer, batch_id, body.use)


@router.delete("/api/community/shared/{batch_id}", summary="Take a file of results back as a whole")
def undo(batch_id: int, c: Container = Depends(get_container), _: str = Depends(by_person)):
    return _do(c.community.undo, batch_id)


@router.get("/api/games/{game_id}/numbers", summary="How often this game worked, per kind of evidence")
def numbers(game_id: int, c: Container = Depends(get_container)):
    return _do(c.community.numbers, game_id)


class ReviewBody(BaseModel):
    text: str = Field("", max_length=2000)


@router.get("/api/games/{game_id}/reviews", summary="What the people here wrote about a game")
def reviews(game_id: int, c: Container = Depends(get_container)):
    return _do(c.community.reviews, game_id)


@router.put("/api/games/{game_id}/reviews", summary="Write, change or (empty) remove your own review")
def review(game_id: int, body: ReviewBody, c: Container = Depends(get_container), _: str = Depends(by_person)):
    return _do(c.community.review, game_id, body.text)


class ChallengeBody(BaseModel):
    gameId: int
    metric: Literal["score", "level"] = "score"
    days: int = Field(7, ge=1, le=60)
    title: str = Field("", max_length=80)


@router.get("/api/challenges", summary="Challenges between the people of this console")
def challenges(gameId: int | None = None, c: Container = Depends(get_container)):
    return {"items": c.community.challenges(gameId)}


@router.post("/api/challenges", summary="Start a challenge")
def start(body: ChallengeBody, c: Container = Depends(get_container), _: str = Depends(by_person)):
    return _do(c.community.begin, body.gameId, body.metric, body.days, body.title)


@router.delete("/api/challenges/{challenge_id}", summary="End your challenge now, or remove it")
def stop(challenge_id: int, remove: bool = False, c: Container = Depends(get_container), _: str = Depends(by_person)):
    _do(c.community.end, challenge_id, remove)
    return {"ok": True}


# ---------------------------------------------------------- exchange point
def point(c: Container = Depends(get_container)) -> Container:
    if not c.settings.EXCHANGE_POINT:
        raise HTTPException(404, "Not Found")
    return c


@router.get("/api/exchange/v1/results", summary="Results a person here approved (only when the exchange point is on)")
def point_results(c: Container = Depends(point)):
    return c.community.published()


@router.post("/api/exchange/v1/results", summary="Leave a file with results; a person here decides", status_code=202)
async def point_receive(request: Request, c: Container = Depends(point)):
    if not c.community.allowed(request.client.host if request.client else ""):
        raise HTTPException(429, "Too many files from here. Try again in an hour.")
    got = _do(c.community.bring_in, await _document(request), via="point")
    return {k: got[k] for k in ("id", "state", "count", "leftOut", "receipt", "already") if k in got}


@router.delete("/api/exchange/v1/results/{batch_id}", summary="Take back what you left, with its receipt")
def point_revoke(batch_id: int, receipt: str, c: Container = Depends(point)):
    return {"state": _do(c.community.undo, batch_id, receipt)["state"]}
