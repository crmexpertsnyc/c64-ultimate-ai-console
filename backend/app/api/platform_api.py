"""Devices, Files, blank disks, sync, hardware settings, AI Studio, agent requests and NFC cards."""

from __future__ import annotations

import asyncio
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app import auth
from app.container import Container
from app.library.formats import fits_table
from app.services.ask import AskError
from app.services.nfc import CardsDamaged
from app.services.storage import StorageError

from .deps import get_container, get_source

router = APIRouter(tags=["devices and files"])


def by_person(source: str = Depends(get_source)) -> str:
    """Agents use /api/agent/requests, where a person decides. (The header is no proof of identity; it keeps our own MCP
    tools honest. The real gate is the sign-in that approving needs.)"""
    if source == "mcp":
        raise HTTPException(403, "An AI agent can't do this directly. Use a request that a person approves in the console.")
    return source


def agreed(allow: bool, source: str) -> bool:
    """Whether a person agreed that the C64 may be reset for this. An agent can't agree."""
    return allow and by_person(source) != ""


# ---------------------------------------------------------------- machines
class NameBody(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)


@router.get("/api/machines", summary="Machines, how they are connected, and their storage")
async def machines(c: Container = Depends(get_container)):
    return await c.platform.machines()


@router.post("/api/machines/refresh", summary="Look again which devices and storage are there")
async def refresh_machines(c: Container = Depends(get_container)):
    return await c.platform.machines(force=True)


@router.patch("/api/machines/{machine_id}", summary="Give a machine a name")
async def rename_machine(machine_id: int, body: NameBody, c: Container = Depends(get_container), _: str = Depends(by_person)):
    c.platform.rename_machine(machine_id, body.name)
    return await c.platform.machines()


@router.put("/api/machines/{machine_id}/interfaces/{interface_id}", summary="This cartridge is in that C64")
async def move_interface(machine_id: int, interface_id: int, c: Container = Depends(get_container), _: str = Depends(by_person)):
    c.platform.move_interface(interface_id, machine_id)
    return await c.platform.machines()


@router.get("/api/hardware/capabilities", summary="What the C64 can do, with the reason and the evidence")
async def capabilities(c: Container = Depends(get_container)):
    return c.hardware.capabilities()


@router.post("/api/hardware/capabilities/recheck", summary="Look again (nothing is reset, started or written)")
async def recheck(c: Container = Depends(get_container)):
    if c.device.streams.active:         # part of the check is a stream stop
        raise StorageError("The picture or sound of the C64 is on. Stop it first; checking would cut it off.")
    await c.device.connect()
    return c.hardware.capabilities()


@router.get("/api/hardware/report", summary="Status for a problem report: no addresses, names, paths or titles")
async def status_report(c: Container = Depends(get_container)):
    return c.hardware.status_report()


@router.get("/api/hardware/input", summary="Held inputs: what the console asked for and what the C64 reports")
async def input_state(c: Container = Depends(get_container)):
    dev = c.device
    observed = None
    if dev.connected and dev.caps.supported("directKeyboard"):
        observed = await dev.client.input_state()
        observed = {k: observed[k] for k in ("keyboard", "joystick", "joystick1", "joystick2", "joysticks", "mouse")
                    if k in observed}
    return {"requested": dev.inputs.status()["held"], "observed": observed}


# --------------------------------------------------------- hardware settings
@router.get("/api/hardware/settings", summary="Groups of settings on the C64 (read only)")
async def setting_groups(c: Container = Depends(get_container)):
    return {"groups": await c.hardware.categories(), "snapshots": c.hardware.snapshots()}


@router.get("/api/hardware/settings/group", summary="One group, private values hidden")
async def setting_group(name: str, c: Container = Depends(get_container)):
    return await c.hardware.category(name)


@router.post("/api/hardware/settings/snapshots", summary="Save the current settings on this PC, without private values")
async def take_snapshot(c: Container = Depends(get_container), _: str = Depends(by_person)):
    return await c.hardware.snapshot()


@router.post("/api/hardware/settings/snapshots/import", summary="Add a snapshot exported earlier")
async def import_snapshot(body: dict[str, Any], c: Container = Depends(get_container), _: str = Depends(by_person)):
    return {"id": c.hardware.import_snapshot(body)}


@router.get("/api/hardware/settings/snapshots/{snapshot_id}", summary="Export a snapshot")
async def export_snapshot(snapshot_id: str, c: Container = Depends(get_container)):
    return c.hardware.load(snapshot_id)


@router.get("/api/hardware/settings/snapshots/{snapshot_id}/compare", summary="What differs from now")
async def compare_snapshot(snapshot_id: str, c: Container = Depends(get_container)):
    return await c.hardware.compare(snapshot_id)


# ------------------------------------------------------------------- files
class FolderBody(BaseModel):
    volumeId: int
    path: str = Field(..., max_length=900)


class FileRef(BaseModel):
    volumeId: int
    path: str = Field(..., max_length=900)


class ImportBody(FileRef):
    allowInterrupt: bool = False


class CopyBody(BaseModel):
    volumeId: int
    folder: str = Field("C64Console", max_length=900)
    gameIds: list[int] = Field(default_factory=list, max_length=500)
    mediaIds: list[int] = Field(default_factory=list, max_length=500)
    files: list[FileRef] = Field(default_factory=list, max_length=500)
    rename: bool = False
    allowInterrupt: bool = False

    def what(self) -> dict[str, Any]:
        return {"game_ids": self.gameIds, "media_ids": self.mediaIds, "files": [f.model_dump() for f in self.files]}


@router.get("/api/files", summary="A folder on one storage device")
async def browse(volumeId: int, path: str = "", allowInterrupt: bool = False,  # noqa: N803
                 c: Container = Depends(get_container), source: str = Depends(get_source)):
    return await c.platform.browse(volumeId, path, agreed(allowInterrupt, source))


@router.post("/api/files/folder", summary="Make a folder (only inside approved folders)")
async def make_folder(body: FolderBody, c: Container = Depends(get_container), _: str = Depends(by_person)):
    await c.platform.make_folder(body.volumeId, body.path)
    return {"ok": True}


@router.post("/api/files/import", summary="Add a file from any storage to the library")
async def import_file(body: ImportBody, c: Container = Depends(get_container), _: str = Depends(by_person)):
    from app.services.imports import ImportError_
    try:
        return {"gameId": await c.platform.import_to_library(body.volumeId, body.path, body.allowInterrupt)}
    except ImportError_ as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/api/transfers/plan", summary="What a copy would do; changes nothing")
async def plan_copy(body: CopyBody, c: Container = Depends(get_container), source: str = Depends(get_source)):
    return await c.platform.plan(body.volumeId, body.folder, allow_interrupt=agreed(body.allowInterrupt, source), **body.what())


@router.post("/api/transfers", summary="Copy files; never replaces or deletes one")
async def start_copy(body: CopyBody, c: Container = Depends(get_container), source: str = Depends(by_person)):
    return await c.platform.enqueue(body.volumeId, body.folder, source=source, rename=body.rename,
                                    allow_interrupt=body.allowInterrupt, **body.what())


@router.get("/api/transfers", summary="Copy jobs, newest first")
async def list_copies(limit: int = 30, offset: int = 0, c: Container = Depends(get_container)):
    return {"items": c.platform.jobs(max(1, min(limit, 100)), max(0, offset))}


@router.get("/api/transfers/{job_id}")
async def get_copy(job_id: int, c: Container = Depends(get_container)):
    return c.platform.job(job_id)


@router.post("/api/transfers/{job_id}/cancel", summary="Stop after the file being written")
async def cancel_copy(job_id: int, c: Container = Depends(get_container), _: str = Depends(by_person)):
    return c.platform.cancel(job_id)


@router.post("/api/transfers/{job_id}/retry", summary="Try only the files that did not arrive")
async def retry_copy(job_id: int, c: Container = Depends(get_container), _: str = Depends(by_person)):
    return c.platform.retry(job_id)


# --------------------------------------------------------- copies and disks
class DriveBody(BaseModel):
    drive: Literal["a", "b"] = "a"


class RestoreBody(BaseModel):
    allowInterrupt: bool = False


class DiskBody(BaseModel):
    volumeId: int
    folder: str = Field("C64Console", max_length=900)
    name: str = Field(..., min_length=1, max_length=120)
    format: Literal["d64", "d71", "d81", "dnp"] = "d64"
    tracks: int | None = Field(None, ge=1, le=255)
    label: str | None = Field(None, max_length=16)
    gameId: int | None = None


class PlanBody(BaseModel):
    plan: str = Field(..., max_length=40)


@router.get("/api/games/{game_id}/locations", summary="Where copies and save disks of a game are")
async def locations(game_id: int, c: Container = Depends(get_container)):
    return {"locations": c.platform.locations(game_id)}


@router.get("/api/duplicates", summary="The same file twice on one storage, and titles that are in the library twice")
async def duplicates(c: Container = Depends(get_container)):
    return c.platform.duplicates()


class DriveBBody(BaseModel):
    kind: Literal["disk", "save"] | None = None
    id: int | None = None


@router.get("/api/games/{game_id}/disk-plan", summary="Which disks go in drive A and B")
async def disk_plan(game_id: int, c: Container = Depends(get_container)):
    return c.disk_plans.get(game_id)


@router.put("/api/games/{game_id}/disk-plan", summary="Remember a disk for drive B; no kind = forget")
async def choose_disk(game_id: int, body: DriveBBody, c: Container = Depends(get_container), _: str = Depends(by_person)):
    return c.disk_plans.choose(game_id, body.kind, body.id)


@router.post("/api/games/{game_id}/disk-plan/insert", summary="Put the remembered disk in drive B")
async def insert_disk(game_id: int, c: Container = Depends(get_container), source: str = Depends(by_person)):
    return await c.disk_plans.insert(game_id, source)


@router.get("/api/locations", summary="Every known copy, for badges in the library")
async def all_locations(c: Container = Depends(get_container)):
    return {"locations": c.platform.locations()}


@router.post("/api/locations/{location_id}/mount", summary="Insert a disk that is on the C64's own storage")
async def mount_location(location_id: int, body: DriveBody, c: Container = Depends(get_container),
                         source: str = Depends(by_person)):
    return await c.platform.mount(location_id, body.drive, source)


@router.post("/api/locations/{location_id}/play", summary="Start a copy from the TeensyROM cartridge")
async def play_location(location_id: int, c: Container = Depends(get_container), source: str = Depends(by_person)):
    return await c.platform.launch_cartridge(location_id, source)


@router.post("/api/locations/{location_id}/restore", summary="Add a missing library file back from a known copy")
async def restore_location(location_id: int, body: RestoreBody | None = None, c: Container = Depends(get_container),
                           _: str = Depends(by_person)):
    from app.services.imports import ImportError_
    try:
        return {"gameId": await c.platform.restore(location_id, bool(body and body.allowInterrupt))}
    except ImportError_ as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/api/disks/plan", summary="Check a new blank disk; changes nothing")
async def plan_disk(body: DiskBody, c: Container = Depends(get_container)):
    return await c.platform.plan_disk(volume_id=body.volumeId, folder=body.folder, name=body.name, fmt=body.format,
                                      tracks=body.tracks, label=body.label, game_id=body.gameId)


@router.post("/api/disks", summary="Create the disk from a plan (once)")
async def create_disk(body: PlanBody, c: Container = Depends(get_container), source: str = Depends(by_person)):
    return await c.platform.create_disk(body.plan, source)


# -------------------------------------------------------------------- sync
class SyncBody(BaseModel):
    volumeId: int
    folder: str = Field("C64Console", max_length=900)
    selection: Literal["favorites", "all"] = "favorites"
    automatic: bool = False
    trigger: Literal["daily", "connect", "import"] = "daily"
    allowInterrupt: bool = False


@router.post("/api/sync/plan", summary="What a one-way sync would copy")
async def sync_plan(body: SyncBody, c: Container = Depends(get_container), source: str = Depends(get_source)):
    return await c.platform.sync_plan(body.volumeId, body.folder, body.selection,
                                      allow_interrupt=agreed(body.allowInterrupt, source))


@router.post("/api/sync", summary="Copy what is missing; never deletes")
async def sync(body: SyncBody, c: Container = Depends(get_container), source: str = Depends(by_person)):
    return {"job": await c.platform.sync(body.volumeId, body.folder, body.selection, source, body.allowInterrupt)}


@router.get("/api/sync/rules")
async def sync_rules(c: Container = Depends(get_container)):
    return {"rules": c.platform.rules()}


@router.post("/api/sync/rules", summary="Remember a sync; automatic = daily, on connect or on import, while nothing is playing")
async def add_rule(body: SyncBody, c: Container = Depends(get_container), _: str = Depends(by_person)):
    return {"id": await c.platform.add_rule(body.volumeId, body.folder, body.selection, body.automatic, body.trigger)}


@router.delete("/api/sync/rules/{rule_id}")
async def remove_rule(rule_id: int, c: Container = Depends(get_container), _: str = Depends(by_person)):
    c.platform.remove_rule(rule_id)
    return {"ok": True}


# ------------------------------------------------------------------ studio
class ProjectBody(BaseModel):
    name: str | None = Field(None, max_length=60)
    source: str | None = Field(None, max_length=200_000)
    language: Literal["basic-v2", "asm6502"] = "basic-v2"
    blocks: list[dict[str, Any]] | None = Field(None, max_length=50)
    seen: str | None = Field(None, max_length=40)


class RenumberBody(BaseModel):
    source: str = Field(..., max_length=200_000)
    start: int = 10
    step: int = 10


class DrawBody(BaseModel):
    kind: Literal["sprite", "characters", "screen"]
    data: dict[str, Any]
    line: int = Field(1000, ge=0, le=63999)


class TryBody(BaseModel):
    source: str = Field(..., max_length=200_000)
    language: Literal["basic-v2", "asm6502"] = "basic-v2"
    inputs: list[str] = Field(default_factory=list, max_length=50)


class AssistBody(BaseModel):
    source: str = Field(..., max_length=200_000)
    language: Literal["basic-v2", "asm6502"] = "basic-v2"
    question: str = Field(..., min_length=1, max_length=500)


@router.get("/api/projects", summary="AI Studio: BASIC projects on this PC")
async def projects(c: Container = Depends(get_container)):
    return {"projects": c.studio.list()}


@router.post("/api/projects")
async def create_project(body: ProjectBody, c: Container = Depends(get_container)):
    return c.studio.create(body.name or "New project", body.source, body.language)


@router.post("/api/projects/check", summary="Check BASIC text without saving it")
async def check_source(body: ProjectBody, c: Container = Depends(get_container)):
    return c.studio.details(body.source or "", body.language, body.blocks or [])


@router.post("/api/projects/renumber", summary="New line numbers, also behind GOTO, GOSUB and THEN (nothing is saved)")
async def renumber(body: RenumberBody, c: Container = Depends(get_container)):
    return c.studio.renumber(body.source, body.start, body.step)


@router.post("/api/projects/draw", summary="A sprite, characters or a screen as BASIC lines (nothing is saved)")
async def draw(body: DrawBody, c: Container = Depends(get_container)):
    return c.studio.draw(body.kind, body.data, body.line)


@router.post("/api/projects/try", summary="Quick test on this PC with a step limit; the C64 is not used")
async def try_project(body: TryBody, c: Container = Depends(get_container)):
    return await asyncio.to_thread(c.studio.try_out, body.source, body.language, body.inputs)


@router.post("/api/projects/assist", summary="Ask the AI about a program (sends its text; never runs or saves anything)")
async def assist(body: AssistBody, c: Container = Depends(get_container), _: str = Depends(by_person)):
    try:
        return await c.studio.assist(body.source, body.language, body.question)
    except AskError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/api/projects/import-file", summary="A .prg, .p00, .bas or .asm file as a new project (raw body)")
async def import_program(request: Request, name: str, c: Container = Depends(get_container)):
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > 400_000:
            raise HTTPException(413, "That file is too large to be a program.")
    return c.studio.import_file(name, bytes(data))


@router.post("/api/projects/import")
async def import_project(body: dict[str, Any], c: Container = Depends(get_container)):
    return c.studio.import_project(body)


@router.get("/api/projects/{pid}")
async def project(pid: str, c: Container = Depends(get_container)):
    return c.studio.get(pid)


@router.put("/api/projects/{pid}")
async def save_project(pid: str, body: ProjectBody, c: Container = Depends(get_container)):
    return c.studio.save(pid, body.name, body.source, body.blocks, body.seen)


@router.get("/api/projects/{pid}/versions/{index}")
async def project_version(pid: str, index: int, c: Container = Depends(get_container)):
    return {"source": c.studio.version(pid, index)}


@router.get("/api/projects/{pid}/build.prg", summary="Build and download the PRG")
async def build_project(pid: str, c: Container = Depends(get_container)):
    name, prg = c.studio.build(pid)
    return Response(prg, media_type="application/octet-stream", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/api/projects/{pid}/library", summary="Add the build to the library (to play it in the browser)")
async def project_to_library(pid: str, c: Container = Depends(get_container)):
    return {"gameId": await c.studio.to_library(pid)}


@router.post("/api/projects/{pid}/load", summary="Load it into the C64 without starting it")
async def load_project(pid: str, c: Container = Depends(get_container), source: str = Depends(by_person)):
    return await c.studio.load_on_c64(pid, source)


# ---------------------------------------------------------- agent requests
class AgentBody(BaseModel):
    kind: Literal["copy", "sync", "blank_disk", "mount", "load_project", "retry", "cancel", "cartridge_play"]
    params: dict[str, Any] = Field(default_factory=dict)


@router.get("/api/agent/requests", summary="What AI agents asked for")
async def agent_requests(c: Container = Depends(get_container)):
    return {"requests": c.agent_requests.list(), "passwordSet": bool(c.settings.APP_PASSWORD_HASH)}


@router.post("/api/agent/requests", summary="Ask for something a person has to approve")
async def ask(body: AgentBody, c: Container = Depends(get_container), source: str = Depends(get_source)):
    return await c.agent_requests.ask(body.kind, body.params, source)


@router.get("/api/agent/requests/{rid}")
async def agent_request(rid: str, c: Container = Depends(get_container)):
    return c.agent_requests.view(c.agent_requests.get(rid))


@router.post("/api/agent/requests/{rid}/approve", summary="Approve: needs a signed-in console session")
async def approve(rid: str, request: Request, c: Container = Depends(get_container), _: str = Depends(by_person)):
    if not c.settings.APP_PASSWORD_HASH:
        raise HTTPException(403, "Set a console password first (Settings). Without one, an AI agent on this PC could approve "
                                 "its own request.")
    if not auth.session_valid(c.config, auth.cookie_from(request.scope)):
        raise HTTPException(401, "Sign in with the console password to approve this.")
    return await c.agent_requests.approve(rid)


@router.post("/api/agent/requests/{rid}/decline")
async def decline(rid: str, c: Container = Depends(get_container)):
    return await c.agent_requests.decline(rid)


@router.delete("/api/agent/requests/{rid}", summary="Take a request back (by whoever asked)")
async def withdraw(rid: str, c: Container = Depends(get_container)):
    return await c.agent_requests.decline(rid, withdraw=True)


# --------------------------------------------------------------------- NFC
class CardBody(BaseModel):
    locationId: int
    label: str = Field("", max_length=60)


@router.get("/api/nfc/cards", summary="Cards for a TeensyROM's NFC reader")
async def cards(c: Container = Depends(get_container)):
    try:
        return {"cards": c.nfc.list(), "damaged": None}
    except CardsDamaged as exc:
        return {"cards": [], "damaged": str(exc)}


@router.post("/api/nfc/cards/start-new", summary="Set a damaged list of cards aside and start a new one")
async def new_cards(c: Container = Depends(get_container), _: str = Depends(by_person)):
    return {"kept": c.nfc.start_new()}


class ReadBody(BaseModel):
    text: str = Field(..., max_length=1000)
    how: Literal["teensyrom", "c64u"] | None = None


@router.post("/api/nfc/scan", summary="What the text read from a card means here (starts nothing)")
async def scan_card(body: ReadBody, c: Container = Depends(get_container)):
    return c.nfc.scan(body.text)


@router.post("/api/nfc/tap", summary="Start the game of a known card; an unknown card starts nothing")
async def tap_card(body: ReadBody, c: Container = Depends(get_container), source: str = Depends(by_person)):
    return await c.nfc.tap(body.text, body.how, source)


class CardChange(BaseModel):
    label: str | None = Field(None, max_length=60)
    locationId: int | None = None
    collectionId: int | None = None


@router.patch("/api/nfc/cards/{card_id}", summary="Rename a card, point it at another file, or link it to your collection")
async def change_card(card_id: int, body: CardChange, c: Container = Depends(get_container), _: str = Depends(by_person)):
    return c.nfc.change(card_id, label=body.label, location_id=body.locationId, collection_id=body.collectionId)


@router.post("/api/nfc/cards/{card_id}/check", summary="Compare what was read from a card with what belongs on it")
async def check_card(card_id: int, body: ReadBody, c: Container = Depends(get_container), _: str = Depends(by_person)):
    return c.nfc.check(card_id, body.text)


@router.put("/api/nfc/cards/{card_id}/picture", summary="Your own picture for a card (raw body; empty removes it)")
async def card_picture(card_id: int, request: Request, c: Container = Depends(get_container), _: str = Depends(by_person)):
    data = bytearray()
    async for part in request.stream():
        data += part
        if len(data) > 15_000_000:
            raise HTTPException(413, "This picture is too big (15 MB at most).")
    return c.nfc.set_picture(card_id, bytes(data))


@router.get("/api/nfc/cards/{card_id}/picture", include_in_schema=False)
async def get_card_picture(card_id: int, c: Container = Depends(get_container)):
    return FileResponse(c.nfc.picture(card_id), media_type="image/jpeg", headers={"Cache-Control": "no-cache"})


@router.get("/api/formats", summary="Which file types run where: C64 Ultimate, TeensyROM, browser")
async def formats():
    return {"formats": fits_table()}


@router.post("/api/nfc/cards")
async def add_card(body: CardBody, c: Container = Depends(get_container), _: str = Depends(by_person)):
    return c.nfc.add(body.locationId, body.label)


@router.post("/api/nfc/cards/import")
async def import_cards(body: list[dict[str, Any]], c: Container = Depends(get_container), _: str = Depends(by_person)):
    return {"added": c.nfc.import_cards(body)}


@router.delete("/api/nfc/cards/{card_id}")
async def remove_card(card_id: int, c: Container = Depends(get_container), _: str = Depends(by_person)):
    c.nfc.remove(card_id)
    return {"ok": True}
