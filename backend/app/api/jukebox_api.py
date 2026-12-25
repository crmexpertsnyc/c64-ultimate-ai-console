"""🎵 SID jukebox: search HVSC, play tunes on the C64's real SID chip, 🤖 AI-built stations, history."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.container import Container
from app.services.ask import AskError
from app.services.jukebox import JukeboxError

from .deps import get_container, get_source

router = APIRouter(tags=["jukebox"])


class PlayBody(BaseModel):
    id: str = Field(..., min_length=1, max_length=64, examples=["123456"])
    category: int = Field(..., examples=[18])
    title: str | None = Field(None, max_length=200)
    composer: str | None = Field(None, max_length=120)
    song: int | None = Field(None, ge=1, le=256, description="sub-tune (1-based); default: the tune's start song")
    stationId: int | None = None
    after: str | None = Field(None, max_length=20, description="next in a list: the turn it follows")


class StationBody(BaseModel):
    prompt: str = Field(..., min_length=2, max_length=200, examples=["Rob Hubbard classics"])


def _http(exc: JukeboxError) -> HTTPException:
    return HTTPException(exc.status, str(exc))


@router.get("/api/jukebox/status", summary="Is the C64 ready for SID playback? What's playing?")
async def status(c: Container = Depends(get_container)):
    return c.jukebox.status()


@router.get("/api/jukebox/search", summary="Search HVSC tunes by title and/or composer")
async def search(q: str = Query("", max_length=60), composer: str = Query("", max_length=40),
                 chip: Literal["", "6581", "8580"] = "", first: int | None = Query(None, ge=1980, le=2100),
                 last: int | None = Query(None, ge=1980, le=2100), own: bool = False, c: Container = Depends(get_container)):
    try:
        return {"tunes": await c.jukebox.search(q, composer, chip, first, last, own)}
    except JukeboxError as exc:
        raise _http(exc) from exc


@router.post("/api/jukebox/play", summary="Play a tune on the C64's SID chip (sidplay runner)")
async def play(body: PlayBody, c: Container = Depends(get_container), source: str = Depends(get_source)):
    try:
        return await c.jukebox.play(body.id, body.category, title=body.title, composer=body.composer,
                                    song=body.song, station_id=body.stationId, source=source, after=body.after)
    except JukeboxError as exc:
        raise _http(exc) from exc


@router.post("/api/jukebox/stop", summary="Stop the music (resets the C64)")
async def stop(c: Container = Depends(get_container), source: str = Depends(get_source)):
    try:
        return await c.jukebox.stop_playback(source)
    except JukeboxError as exc:
        raise _http(exc) from exc


@router.get("/api/jukebox/history", summary="The last 30 tunes played")
async def history(c: Container = Depends(get_container)):
    return {"plays": c.jukebox.history()}


@router.delete("/api/jukebox/history", summary="Forget what you played")
async def forget_history(c: Container = Depends(get_container)):
    return {"removed": c.jukebox.forget_history()}


class ListBody(BaseModel):
    name: str | None = Field(None, max_length=80)
    tracks: list[dict[str, Any]] | None = Field(None, max_length=500)


class TuneBody(BaseModel):
    tune: dict[str, Any]
    on: bool = True


def _do(fn, *args):  # noqa: ANN001, ANN202
    try:
        return fn(*args)
    except JukeboxError as exc:
        raise _http(exc) from exc


@router.get("/api/jukebox/lists", summary="Your favorites, queue and playlists")
async def lists(c: Container = Depends(get_container)):
    return {"lists": c.jukebox.lists()}


@router.post("/api/jukebox/lists", summary="Make a playlist")
async def make_list(body: ListBody, c: Container = Depends(get_container)):
    return _do(c.jukebox.make_list, body.name or "")


@router.put("/api/jukebox/lists/{list_id}", summary="Rename a list, or save its tunes in a new order")
async def save_list(list_id: int, body: ListBody, c: Container = Depends(get_container)):
    return _do(c.jukebox.save_list, list_id, body.name, body.tracks)


@router.post("/api/jukebox/lists/{list_id}/tune", summary="Add a tune to a list, or take it out")
async def list_tune(list_id: int, body: TuneBody, c: Container = Depends(get_container)):
    return _do(c.jukebox.add_tune, list_id, body.tune, body.on)


@router.delete("/api/jukebox/lists/{list_id}", summary="Remove a playlist (favorites and queue are emptied)")
async def drop_list(list_id: int, c: Container = Depends(get_container)):
    _do(c.jukebox.drop_list, list_id)
    return {"ok": True}


@router.get("/api/jukebox/stations", summary="Saved stations, plus suggested prompts")
async def stations(c: Container = Depends(get_container)):
    return c.jukebox.stations()


@router.post("/api/jukebox/stations", summary="🤖 Make a themed station from a prompt")
async def make_station(body: StationBody, c: Container = Depends(get_container)):
    try:
        return await c.jukebox.make_station(body.prompt)
    except JukeboxError as exc:
        raise _http(exc) from exc
    except AskError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/api/jukebox/stations/{station_id}", summary="A station with its tracks")
async def station(station_id: int, c: Container = Depends(get_container)):
    st = c.jukebox.station(station_id)
    if st is None:
        raise HTTPException(404, "no such station")
    return st


@router.delete("/api/jukebox/stations/{station_id}", summary="Delete a station")
async def delete_station(station_id: int, c: Container = Depends(get_container)):
    if not c.jukebox.delete_station(station_id):
        raise HTTPException(404, "no such station")
    return {"ok": True}
