"""Tidy my games: scan folders and read the report. The report holds file paths, so it is for this computer or a
signed-in device, like other admin pages. Nothing here writes to the scanned folders."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from app.container import Container
from app.library.years import Sort

from .bbs_api import is_admin
from .deps import get_container


def admin(request: Request, c: Container = Depends(get_container)) -> Container:
    if not is_admin(request.scope, c):
        raise HTTPException(403, "Scanning folders needs the console password: set one in Settings → Security and sign in, "
                                 "or use this on the console's own computer.")
    return c


router = APIRouter(tags=["tidy"])


class TidyScan(BaseModel):
    folders: list[str] = Field(..., min_length=1, max_length=50)
    region: Literal["PAL", "NTSC"] | None = None


@router.get("/api/tidy", summary="Tidy my games: the running scan and a summary of the last report")
async def tidy_status(c: Container = Depends(admin)):
    return c.tidy.summary()


@router.post("/api/tidy/scan", summary="Read folders and report games, copies and versions (never changes a file)")
async def tidy_scan(body: TidyScan, c: Container = Depends(admin)):
    try:
        c.tidy.start_scan(body.folders, body.region)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    return c.tidy.summary()


@router.post("/api/tidy/cancel", summary="Stop the scan; the last report stays")
async def tidy_cancel(c: Container = Depends(admin)):
    c.tidy.cancel()
    return {"ok": True}


@router.get("/api/tidy/games", summary="The report's games, questions or unreadable files")
def tidy_games(show: Literal["all", "versions", "maybe", "questions", "unreadable"] = "all", q: str = Query("", max_length=80),
               offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200), sort: Sort = "title",
               c: Container = Depends(admin)):
    return c.tidy.games(show, q, offset, limit, sort)


@router.get("/api/tidy/report.csv", summary="The whole report as a spreadsheet")
def tidy_csv(c: Container = Depends(admin)):
    if c.tidy.report() is None:
        raise HTTPException(404, "There is no report yet.")
    return Response("\ufeff" + c.tidy.csv(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="my-c64-files.csv"'})
