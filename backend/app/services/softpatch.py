"""🧩 Try the unofficial Spiffy-style firmware (prkl) from memory — the "SoftPatch".

prkl (github.com/jusii/prkl_ultimate) is a fork of Spiffy for Commodore's official firmware 1.2.1. Its **SoftPatch**
loads into RAM and writes nothing: switching the C64 off and on brings the official firmware back.

What the console does, only when the user asks: download the SoftPatch from the project's GitHub release, compare it
with the SHA-256 GitHub publishes for that file, copy it to the C64's ``/Temp`` folder (RAM as well) over FTP and read
it back to be sure it arrived whole. It never starts it: the patch asks its question on the C64's own screen, and only
the C64's own keyboard can answer.

The project's **FlashPatch**, which overwrites the firmware and can leave a C64 that no longer starts, is never
downloaded or offered here.
"""

from __future__ import annotations

import asyncio
import ftplib
import hashlib
import io
import logging
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

log = logging.getLogger("c64.softpatch")

REPO = "jusii/prkl_ultimate"
PROJECT_URL = f"https://github.com/{REPO}"
RELEASES_API = f"https://api.github.com/repos/{REPO}/releases?per_page=20"
ASSET_PREFIX = f"{PROJECT_URL}/releases/download/"
FIRMWARE, FPGA = "1.2.1", "126"             # the patch refuses anything else, so don't offer it there
FOLDER = "/Temp"
MAX_BYTES = 6 * 1024 * 1024


class SoftPatchError(Exception):
    """A problem in words the user can act on."""


def pick_release(releases: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The newest finished 1.2.1 release that has a SoftPatch .ue2 with a published SHA-256."""
    best: tuple[int, dict[str, Any]] | None = None
    for rel in releases:
        m = re.fullmatch(rf"v?({re.escape(FIRMWARE)}s2p(\d+))", str(rel.get("tag_name") or ""))
        if not m or rel.get("draft") or rel.get("prerelease"):
            continue
        name = f"Prkl_SoftPatch_{m[1]}.ue2"
        for a in rel.get("assets") or []:
            digest = re.fullmatch(r"sha256:([0-9a-f]{64})", str(a.get("digest") or ""))
            url, size = str(a.get("browser_download_url") or ""), int(a.get("size") or 0)
            if a.get("name") == name and digest and url.startswith(ASSET_PREFIX) and 0 < size <= MAX_BYTES \
                    and (best is None or int(m[2]) > best[0]):
                best = int(m[2]), {"version": m[1], "file": name, "size": size, "sha256": digest[1], "url": url,
                                   "date": str(rel.get("published_at") or "")[:10],
                                   "notesUrl": f"{PROJECT_URL}/releases/tag/{rel['tag_name']}"}
    return best[1] if best else None


def _session(host: str, port: int, password: str) -> ftplib.FTP:
    ftp = ftplib.FTP(timeout=20)
    try:
        ftp.connect(host, port)
        ftp.login("anonymous", password or "c64console@")
        ftp.cwd(FOLDER)
    except BaseException:
        ftp.close()
        raise
    return ftp


def copy_and_verify(host: str, name: str, data: bytes, password: str = "", port: int = 21) -> None:
    """Store the file in /Temp, then read it back on a new connection: a cut-off copy must not be started."""
    with _session(host, port, password) as ftp:
        ftp.storbinary(f"STOR {name}", io.BytesIO(data))
    back = io.BytesIO()
    with _session(host, port, password) as ftp:
        ftp.retrbinary(f"RETR {name}", back.write)
        if back.getvalue() != data:
            ftp.delete(name)
            raise SoftPatchError("The copy on the C64 was not complete, so it was removed. Try again.")


class SoftPatch:
    def __init__(self, device, settings: Callable[[], Any], launching: Callable[[], bool] | None = None):  # noqa: ANN001
        self.device, self._settings = device, settings
        self._launching = launching or (lambda: False)
        self._lock = asyncio.Lock()
        self.http: httpx.AsyncClient | None = None      # tests inject a mock
        self.ftp_port = 21

    # ------------------------------------------------------------ status
    async def _info(self) -> Any:
        """Asked fresh: the version changes while the console stays connected."""
        try:
            return await self.device.client.info()
        except Exception:  # noqa: BLE001 - the C64 restarts while the patch starts
            return None

    async def status(self) -> dict[str, Any]:
        out: dict[str, Any] = {"ready": False, "running": None, "firmware": None, "reason": None,
                               "project": PROJECT_URL, "folder": FOLDER.strip("/")}
        info = await self._info() if self.device.connected else None
        if info is None:
            return {**out, "reason": "The C64 is not connected."}
        if self._settings().SIMULATE_C64:
            return {**out, "reason": "Not available in simulation mode."}
        fw, fpga = str(info.firmware_version or ""), str(info.fpga_version or "")
        out["firmware"] = fw
        if re.search(r"s2p\d+$", fw):
            return {**out, "running": fw}
        if "c64 ultimate" not in str(info.product or "").lower():
            return {**out, "reason": "This patch is only for the Commodore 64 Ultimate."}
        if fw != FIRMWARE or fpga != FPGA:
            return {**out, "reason": f"The patch needs Commodore's official firmware {FIRMWARE} (FPGA {FPGA}). "
                                     f"Your C64 has {fw or 'an unknown version'} (FPGA {fpga or 'unknown'})."}
        if self.device.caps.state("ftp") == "unsupported":
            return {**out, "reason": "File transfer is off on the C64. Switch on its FTP File Service in the network settings, "
                                     "then reconnect."}
        return {**out, "ready": True}

    # ------------------------------------------------------------ download
    async def _latest(self, client: httpx.AsyncClient) -> dict[str, Any]:
        r = await client.get(RELEASES_API)
        r.raise_for_status()
        rel = pick_release(r.json())
        if rel is None:
            raise SoftPatchError(f"The project has no SoftPatch for firmware {FIRMWARE} that can be checked right now.")
        return rel

    async def _download(self, client: httpx.AsyncClient, rel: dict[str, Any]) -> bytes:
        cache: Path = self._settings().data_path / "softpatch" / rel["file"]
        if cache.is_file():
            data = cache.read_bytes()
            if hashlib.sha256(data).hexdigest() == rel["sha256"]:
                return data
        buf = bytearray()
        async with client.stream("GET", rel["url"]) as r:
            r.raise_for_status()
            host = (urlparse(str(r.url)).hostname or "").lower()
            if r.url.scheme != "https" or not (host == "github.com" or host.endswith(".githubusercontent.com")):
                raise SoftPatchError("The download was sent to an unexpected website, so it was stopped.")
            async for chunk in r.aiter_bytes():
                buf += chunk
                if len(buf) > rel["size"]:
                    break
        data = bytes(buf)
        if len(data) != rel["size"] or hashlib.sha256(data).hexdigest() != rel["sha256"]:
            raise SoftPatchError("The downloaded file does not match its published checksum, so it was thrown away. "
                                 "Nothing was copied to the C64.")
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(data)
        return data

    async def prepare(self) -> dict[str, Any]:
        """Download, check, copy to the C64 and check again. Starting it is up to the user, on the C64."""
        if self._lock.locked():
            raise SoftPatchError("Already copying the patch. Give it a moment.")
        async with self._lock:
            st = await self.status()
            if not st["ready"]:
                raise SoftPatchError(st["reason"] or f"The C64 already runs {st['running']}.")
            if self._launching():
                raise SoftPatchError("A game is being started. Try again when it has loaded.")
            client = self.http or httpx.AsyncClient(timeout=60, follow_redirects=True,
                                                    headers={"User-Agent": "c64-console"})
            try:
                rel = await self._latest(client)
                data = await self._download(client, rel)
            except (httpx.HTTPError, ValueError) as exc:
                log.warning("softpatch download: %s", exc)
                raise SoftPatchError(f"Could not get the patch from GitHub ({type(exc).__name__}). Try again later.") from exc
            finally:
                if self.http is None:
                    await client.aclose()
            s = self._settings()
            host = s.C64_ULTIMATE_HOST.split(":")[0]
            try:
                await asyncio.to_thread(copy_and_verify, host, rel["file"], data, s.C64_ULTIMATE_PASSWORD, self.ftp_port)
            except (OSError, EOFError, ftplib.Error) as exc:
                log.warning("softpatch copy: %s", exc)
                raise SoftPatchError(f"Could not copy the patch to the C64 ({exc or type(exc).__name__}).") from exc
            log.info("softpatch %s copied to %s", rel["version"], FOLDER)
            return {"version": rel["version"], "file": rel["file"], "folder": FOLDER.strip("/"), "date": rel["date"],
                    "notesUrl": rel["notesUrl"], "sha256": rel["sha256"]}
