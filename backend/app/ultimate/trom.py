"""Client for the TeensyROM service (github.com/MetalHexx/TeensyROM-Suite, MIT), read from its source at
revision 2f103dd (December 2026). Only documented calls, and none that searches the network, deletes, or changes its
settings.

Two things about that service shape this file:
* Its "auto-launch after copy" setting is on by default and a single job cannot switch it off, so while it is on nothing
  is copied: a copy must never start a program.
* The first uploaded file resets the C64 if it is busy, so a copy counts as interrupting whatever is running.
"""

from __future__ import annotations

import asyncio
import re
import time
from typing import Any
from urllib.parse import quote

import httpx

DEVICE_ID = re.compile(r"[A-Za-z0-9_-]{1,32}")
STORAGE = ("SD", "USB")
FINISHED = {"Completed", "Cancelled", "Abandoned", "Aborted"}
MAX_READ_BACK = 10 * 1024 * 1024        # the service refuses to return larger files


class TeensyError(Exception):
    pass


class TeensyRom:
    def __init__(self, base_url: str, transport: httpx.AsyncBaseTransport | None = None):
        self.base_url = base_url.rstrip("/")
        self._transport = transport

    async def _send(self, method: str, path: str, timeout: float = 20, **kw) -> httpx.Response:
        try:
            async with httpx.AsyncClient(base_url=self.base_url, timeout=timeout, transport=self._transport) as client:
                r = await client.request(method, path, **kw)        # redirects are not followed
        except httpx.HTTPError as exc:
            raise TeensyError(f"the TeensyROM service at {self.base_url} did not answer ({type(exc).__name__})") from exc
        if r.status_code >= 300:
            try:
                data = r.json()
                why = data if isinstance(data, str) else data.get("detail") or data.get("title")
            except ValueError:
                why = None
            raise TeensyError(str(why or f"the TeensyROM service answered {r.status_code}")[:300])
        return r

    async def _json(self, method: str, path: str, **kw) -> dict[str, Any]:
        try:
            data = (await self._send(method, path, **kw)).json()
        except ValueError as exc:
            raise TeensyError("the answer did not come from a TeensyROM service") from exc
        if not isinstance(data, dict):
            raise TeensyError("the answer did not come from a TeensyROM service")
        return data

    @staticmethod
    def _at(device: str, storage: str) -> str:
        if not DEVICE_ID.fullmatch(device) or storage not in STORAGE:
            raise ValueError("unknown TeensyROM storage")
        return f"/api/devices/{device}/storage/{storage}"

    async def version(self) -> str:
        return str((await self._json("GET", "/api/version")).get("version") or "")

    async def devices(self) -> list[dict[str, Any]]:
        """Cartridges the service already knows. fullScan stays off: it would disconnect them all for a moment."""
        try:
            found = (await self._json("GET", "/api/devices/", params={"fullScan": "false"})).get("devices") or []
        except TeensyError as exc:
            if "no teensyrom devices" in str(exc).lower():
                return []
            raise
        return [d for d in found if isinstance(d, dict) and DEVICE_ID.fullmatch(str(d.get("deviceId") or ""))]

    async def auto_launch(self) -> bool:
        data = (await self._json("GET", "/api/settings/file-transfer")).get("fileTransferSettings") or {}
        return data.get("autoLaunchOnCopyEnabled") is not False         # missing means the default, which is on

    async def directory(self, device: str, storage: str, path: str) -> dict[str, Any]:
        data = await self._json("GET", self._at(device, storage) + "/directories", params={"path": path})
        return data.get("storageItem") or {}

    async def read(self, device: str, storage: str, path: str) -> bytes:
        return (await self._send("GET", self._at(device, storage) + "/files/content", params={"path": path}, timeout=120)).content

    async def launch(self, device: str, storage: str, path: str) -> dict[str, Any]:
        return await self._json("POST", self._at(device, storage) + "/launch", params={"filePath": path}, timeout=60)

    async def copy(self, device: str, storage: str, folder: str, name: str, data: bytes, timeout: float = 600) -> None:
        if await self.auto_launch():
            raise TeensyError("TeensyROM starts a file as soon as it is copied. Switch off “auto-launch” in the "
                              "TeensyROM app's file transfer settings first; the console does not change that for you.")
        job = await self._json("POST", self._at(device, storage) + "/transfers",
                               json={"destinationDirectory": folder, "expectedArchiveCount": 0, "launch": False})
        job_id = quote(str(job.get("jobId") or ""), safe="")
        if not job_id:
            raise TeensyError("the TeensyROM service did not start a transfer")
        try:
            await self._send("POST", f"/api/transfers/{job_id}/files", params={"path": name}, content=data,
                             headers={"Content-Type": "application/octet-stream"}, timeout=timeout)
            await self._json("POST", f"/api/transfers/{job_id}/seal")
            deadline = time.monotonic() + timeout
            while True:
                state = (await self._json("GET", f"/api/transfers/{job_id}")).get("job") or {}
                if state.get("state") in FINISHED:
                    break
                if time.monotonic() > deadline:
                    raise TeensyError("the copy did not finish in time")
                await asyncio.sleep(0.3)
        except BaseException:
            try:                                            # otherwise the job keeps the cartridge locked
                await asyncio.shield(self._json("POST", f"/api/transfers/{job_id}/cancel"))
            except (TeensyError, asyncio.CancelledError):
                pass
            raise
        if state["state"] != "Completed" or state.get("filesFailed"):
            failed = (state.get("failures") or [{}])[0]
            raise TeensyError(str(state.get("error") or failed.get("error") or f"the copy ended as {state['state']}"))
