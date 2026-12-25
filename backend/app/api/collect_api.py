"""Automatic downloads: settings, wish list, rules and activity. For this computer or a signed-in device only: it decides
what this PC downloads and shows file locations."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.container import Container
from app.services.storage import StorageError

from .bbs_api import is_admin
from .deps import get_container


def admin(request: Request, c: Container = Depends(get_container)) -> Container:
    if not is_admin(request.scope, c):
        raise HTTPException(403, "Automatic downloads need the console password: set one in Settings → Security and sign in, "
                                 "or use this on the console's own computer.")
    return c


router = APIRouter(tags=["collect"], prefix="/api/collect")


class CollectSources(BaseModel):
    csdb: bool | None = None
    catalog: bool | None = None
    folder: bool | None = None


class CollectChanges(BaseModel):
    enabled: bool | None = None
    sources: CollectSources | None = None
    folder: str | None = Field(None, max_length=1000)
    perDay: int | None = Field(None, ge=1, le=50)
    mbPerDay: int | None = Field(None, ge=1, le=1000)
    mbTotal: int | None = Field(None, ge=10, le=100_000)
    hourFrom: int | None = Field(None, ge=0, le=23)
    hourTo: int | None = Field(None, ge=0, le=23)


class CollectC64(BaseModel):
    enabled: bool
    volumeId: int | None = None
    folder: str | None = Field(None, max_length=300)


class CollectCopyAnswer(BaseModel):
    do: Literal["retry", "rename", "skip"]


class CollectWishBody(BaseModel):
    title: str = Field(..., min_length=1, max_length=80)


class CollectChoice(BaseModel):
    key: str | None = Field(None, max_length=120)


class CollectRuleBody(BaseModel):
    category: Literal["game", "demo", "music"]
    words: str = Field("", max_length=80)


def _do(c: Container, fn, *args):  # noqa: ANN001, ANN002, ANN202
    try:
        fn(*args)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, "That is no longer there.") from exc
    return c.collect.summary()


@router.get("", summary="Automatic downloads: settings, limits used, wish list and rules")
async def collect_status(c: Container = Depends(admin)):
    return c.collect.summary()


@router.patch("", summary="Switch automatic downloads or a source on or off, set the folder and the limits")
async def collect_change(body: CollectChanges, c: Container = Depends(admin)):
    return _do(c, c.collect.configure, body.model_dump(exclude_none=True))


@router.get("/c64", summary="Approved folders on the sticks in the C64 now, for automatic copies")
async def collect_c64_places(c: Container = Depends(admin)):
    return await c.collect.copy.places()


@router.put("/c64", summary="Copy new downloads to one folder on the C64's stick, or stop doing that")
async def collect_c64(body: CollectC64, c: Container = Depends(admin)):
    try:
        await c.collect.copy.change(body.enabled, body.volumeId, body.folder)
    except StorageError as exc:
        raise HTTPException(400, str(exc)) from exc
    return c.collect.summary()


@router.post("/activity/{item_id}/copy", summary="One download's copy: try again, use another name, or don't copy it")
async def collect_copy_answer(item_id: int, body: CollectCopyAnswer, c: Container = Depends(admin)):
    return _do(c, c.collect.copy.answer, item_id, body.do)


@router.post("/run", summary="Check now (within the limits)")
async def collect_run(c: Container = Depends(admin)):
    return _do(c, c.collect.start_run)


@router.post("/wishes", summary="Add a title to the wish list")
async def collect_wish(body: CollectWishBody, c: Container = Depends(admin)):
    return _do(c, c.collect.add_wish, body.title)


@router.delete("/wishes/{wish_id}", summary="Take a title off the wish list (games stay)")
async def collect_wish_delete(wish_id: int, c: Container = Depends(admin)):
    return _do(c, c.collect.remove, "wish", wish_id)


@router.post("/wishes/{wish_id}/choose", summary="Answer an unsure match; no key = none of them")
async def collect_choose(wish_id: int, body: CollectChoice, c: Container = Depends(admin)):
    return _do(c, c.collect.choose, wish_id, body.key)


@router.post("/rules", summary="Add a rule for new CSDb releases")
async def collect_rule(body: CollectRuleBody, c: Container = Depends(admin)):
    return _do(c, c.collect.add_rule, body.category, body.words)


@router.delete("/rules/{rule_id}", summary="Remove a rule (games stay)")
async def collect_rule_delete(rule_id: int, c: Container = Depends(admin)):
    return _do(c, c.collect.remove, "rule", rule_id)


@router.get("/activity", summary="What was fetched, refused or is waiting, and why")
async def collect_activity(offset: int = Query(0, ge=0), limit: int = Query(30, ge=1, le=100), c: Container = Depends(admin)):
    return c.collect.activity(offset, limit)


@router.post("/activity/{item_id}/retry", summary="Try a failed download again")
async def collect_retry(item_id: int, c: Container = Depends(admin)):
    return _do(c, c.collect.retry, item_id)


@router.post("/activity/{item_id}/skip", summary="Don't fetch this one")
async def collect_skip(item_id: int, c: Container = Depends(admin)):
    return _do(c, c.collect.retry, item_id, True)
