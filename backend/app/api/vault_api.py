"""Save Vault: versions of saves, working copies of disks, the synced folder."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.api.bbs_api import is_admin
from app.api.platform_api import by_person
from app.container import Container
from app.services.storage import StorageError
from app.services.vault import VaultError

from .deps import get_container

router = APIRouter(tags=["vault"])


def _raise(exc: Exception) -> None:
    raise HTTPException(404 if isinstance(exc, LookupError) else 409, str(exc.args[0] if exc.args else exc)) from exc


def admin(request: Request, c: Container = Depends(get_container)) -> Container:
    if not is_admin(request.scope, c):
        raise HTTPException(
            403,
            "This needs the console password: set one in Settings → Security and sign in, "
            "or use this on the console's own computer.",
        )
    return c


@router.get("/api/games/{game_id}/vault", summary="Versions of this person's saves for a game, and how it can save")
def game_vault(game_id: int, c: Container = Depends(get_container)):
    try:
        return c.vault.of_game(game_id)
    except LookupError as exc:
        _raise(exc)


class KeepDisk(BaseModel):
    label: str | None = Field(None, max_length=100)


@router.post("/api/games/{game_id}/vault/disks/{location_id}", summary="Keep a version of a save disk (read twice, checked)")
async def keep_disk(
    game_id: int, location_id: int, body: KeepDisk, c: Container = Depends(get_container), source: str = Depends(by_person)
):
    try:
        return await c.vault.keep_disk(game_id, location_id, source, body.label)
    except (LookupError, VaultError, StorageError) as exc:
        _raise(exc)


class WorkingCopy(BaseModel):
    mediaId: int
    volumeId: int
    folder: str = Field(..., min_length=1, max_length=300)


@router.post("/api/games/{game_id}/vault/working-copy", summary="Writable copy of a game's disk; the original stays as it is")
async def working_copy(game_id: int, body: WorkingCopy, c: Container = Depends(get_container), source: str = Depends(by_person)):
    try:
        return await c.vault.working_copy(game_id, body.mediaId, body.volumeId, body.folder, source)
    except (LookupError, VaultError, StorageError) as exc:
        _raise(exc)


@router.get("/api/vault", summary="Storage used by saves, the synced folder, saves of removed people")
def overview(c: Container = Depends(get_container)):
    return c.vault.overview()


@router.get("/api/vault/versions/{version_id}/preview", summary="What putting this version back would do (changes nothing)")
def preview(version_id: int, c: Container = Depends(get_container)):
    try:
        return c.vault.preview(version_id)
    except (LookupError, VaultError) as exc:
        _raise(exc)


@router.post(
    "/api/vault/versions/{version_id}/restore", summary="Put a version back: a disk as a new file, a browser save with undo"
)
async def restore(version_id: int, c: Container = Depends(get_container), source: str = Depends(by_person)):
    try:
        return await c.vault.restore(version_id, source)
    except (LookupError, VaultError, StorageError) as exc:
        _raise(exc)


@router.get("/api/vault/versions/{version_id}/file", include_in_schema=False)
def version_file(version_id: int, c: Container = Depends(get_container)):
    try:
        data, name = c.vault.file(version_id)
    except (LookupError, VaultError) as exc:
        _raise(exc)
    name = name.encode("ascii", "replace").decode().replace('"', "").replace("?", "_")
    return Response(
        data, media_type="application/octet-stream", headers={"Content-Disposition": f'attachment; filename="{name}"'}
    )


@router.get("/api/vault/versions/{version_id}/thumb", include_in_schema=False)
def version_thumb(version_id: int, c: Container = Depends(get_container)):
    try:
        return Response(
            c.vault.file(version_id, thumb=True)[0], media_type="image/png", headers={"Cache-Control": "private, max-age=86400"}
        )
    except (LookupError, VaultError) as exc:
        _raise(exc)


class Label(BaseModel):
    label: str | None = Field(None, max_length=100)


@router.patch("/api/vault/versions/{version_id}", summary="Name a version (named versions are never removed by themselves)")
def rename(version_id: int, body: Label, c: Container = Depends(get_container), _: str = Depends(by_person)):
    try:
        return c.vault.change(version_id, body.label)
    except LookupError as exc:
        _raise(exc)


@router.delete("/api/vault/versions/{version_id}", summary="Delete one version of a save")
def delete(version_id: int, c: Container = Depends(get_container), _: str = Depends(by_person)):
    try:
        c.vault.delete(version_id)
    except (LookupError, VaultError) as exc:
        _raise(exc)
    return {"ok": True}


class SyncFolder(BaseModel):
    folder: str | None = Field(None, max_length=500)


@router.put("/api/vault/sync", summary="Also keep this person's saves in a folder of their choice (off unless chosen)")
async def set_folder(body: SyncFolder, c: Container = Depends(admin), _: str = Depends(by_person)):
    try:
        c.vault.set_folder(body.folder)
        return await c.vault.sync()
    except VaultError as exc:
        _raise(exc)


@router.post("/api/vault/sync", summary="Compare with the chosen folder now")
async def sync_now(c: Container = Depends(get_container), _: str = Depends(by_person)):
    return await c.vault.sync()


@router.post("/api/vault/former/{former_id}", summary="Take over the saves of a removed person, as versions")
def take_over(former_id: int, c: Container = Depends(admin), _: str = Depends(by_person)):
    try:
        return {"versions": c.vault.take_over(former_id)}
    except LookupError as exc:
        _raise(exc)
