"""What an AI agent wants to do to storage or hardware waits here until a person says yes in the console.

A request is a plan the console made itself from ids. Approving needs a signed-in console session (a password must be
set): being on this computer, or sending the header that says "ui", is not enough, because an agent can do both. On
approval the plan is made again; if anything about it changed, nothing happens. Each request works once, for ten minutes.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import time
from typing import Any

from app.profiles import current_profile, profile_id

from .storage import StorageError

SECONDS = 600
MAX_WAITING = 20
KINDS = ("copy", "sync", "blank_disk", "mount", "load_project", "retry", "cancel", "cartridge_play")
_VOLATILE = {"plan", "expires"}


def fingerprint(plan: dict[str, Any]) -> str:
    text = json.dumps({k: v for k, v in plan.items() if k not in _VOLATILE}, sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()


class AgentRequests:
    def __init__(self, container):  # noqa: ANN001
        self.c = container
        self._all: dict[str, dict[str, Any]] = {}

    async def _plan(self, kind: str, p: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        """A sentence for the person, and the exact plan."""
        pf = self.c.platform
        if kind in ("copy", "sync"):
            folder = str(p.get("folder") or "C64Console")
            if kind == "copy":
                plan = await pf.plan(int(p["volumeId"]), folder, game_ids=[int(g) for g in p["gameIds"]])
            else:
                plan = await pf.sync_plan(int(p["volumeId"]), folder, "favorites")
            if plan["blocked"] or not plan["files"]:
                raise StorageError(plan["blocked"] or "There is nothing to copy.")
            text = f"Copy {plan['files']} file(s), {plan['bytes']:,} bytes, to {plan['volume']} in “{plan['folder']}”."
            return text + (" This can reset the C64." if plan["interrupts"] else ""), plan
        if kind == "blank_disk":
            plan = await pf.plan_disk(volume_id=int(p["volumeId"]), folder=str(p.get("folder") or "C64Console"),
                                      name=str(p["name"]), fmt=str(p.get("format") or "d64"), tracks=p.get("tracks"),
                                      label=p.get("label"), game_id=p.get("gameId"))
            return f"Create an empty {plan['format'].upper()} disk, “{plan['path']}”, on {plan['volume']}.", plan
        if kind == "mount":
            loc = next((x for x in pf.locations() if x["id"] == int(p["locationId"])), None)
            drive = str(p.get("drive") or "a")
            if loc is None or drive not in ("a", "b"):
                raise StorageError("There is no such disk or drive.")
            now = next((d.image_file for d in self.c.device.drive_list if d.id == drive), "")
            return (f"Insert “{loc['path']}” in drive {drive.upper()}" + (f" (takes out “{now}”)." if now else ".")), \
                {"locationId": loc["id"], "path": loc["path"], "drive": drive, "replaces": now}
        if kind in ("retry", "cancel"):
            job = pf.job(int(p["jobId"]))
            left = [i["path"] for i in job["items"] if i["state"] in
                    (("failed", "interrupted", "canceled") if kind == "retry" else ("queued",))]
            if (job["state"] in ("queued", "running")) != (kind == "cancel"):
                raise StorageError("That copy is still running." if kind == "retry" else "That copy has already ended.")
            return (f"Copy {len(left)} missing file(s) again to {job['volume']}." if kind == "retry"
                    else f"Stop copying to {job['volume']}. Files that arrived stay there."), \
                {"jobId": job["id"], **({"files": left} if kind == "retry" else {})}
        if kind == "cartridge_play":
            loc = next((x for x in pf.locations(only_kind="teensyrom") if x["id"] == int(p["locationId"])), None)
            if loc is None or not loc["available"]:
                raise StorageError("That file is not on a connected TeensyROM.")
            return f"Start “{loc['path']}” from the cartridge. What is running now stops.", \
                {"locationId": loc["id"], "path": loc["path"]}
        if kind == "load_project":
            name, prg = self.c.studio.build(str(p["projectId"]))
            return f"Load the project “{name}” ({len(prg)} bytes) into the C64's memory without starting it. " \
                "The C64 restarts first, so what is running is lost.", \
                {"projectId": p["projectId"], "sha256": hashlib.sha256(prg).hexdigest()}
        raise StorageError(f"Choose one of: {', '.join(KINDS)}.")

    async def ask(self, kind: str, params: dict[str, Any], source: str) -> dict[str, Any]:
        self._tidy()
        if sum(r["state"] == "waiting" for r in self._all.values()) >= MAX_WAITING:
            raise StorageError("Too many requests are waiting for an answer in the console.")
        try:
            text, plan = await self._plan(kind, params)
        except (KeyError, TypeError, ValueError) as exc:
            raise StorageError(f"Something is missing or wrong in the request ({exc}).") from exc
        r = {"id": secrets.token_urlsafe(9), "kind": kind, "params": params, "summary": text, "fingerprint": fingerprint(plan),
             "source": source, "profile": profile_id(), "state": "waiting", "expires": time.time() + SECONDS, "result": None}
        self._all[r["id"]] = r
        await self._note(r, "agent.ask")
        return self.view(r)

    async def _note(self, r: dict[str, Any], what: str) -> None:
        """Every request and every answer is in the activity list, and open pages hear of it."""
        async with self.c.audit.action(r["source"] if what in ("agent.ask", "agent.withdraw") else "ui", what, r["summary"],
                                       {"request": r["id"], "kind": r["kind"]}) as rec:
            rec.set_response({"state": r["state"]})
        self.c.hub.publish("agent-request", self.view(r))

    @staticmethod
    def view(r: dict[str, Any]) -> dict[str, Any]:
        return {k: r[k] for k in ("id", "kind", "summary", "source", "state", "expires", "result")}

    def _tidy(self) -> None:
        now = time.time()
        for r in self._all.values():
            if r["state"] == "waiting" and r["expires"] < now:
                r["state"] = "expired"
        self._all = {k: r for k, r in self._all.items() if r["expires"] > now - 3600}

    def list(self) -> list[dict[str, Any]]:
        self._tidy()
        return [self.view(r) for r in reversed(self._all.values())]

    def get(self, rid: str) -> dict[str, Any]:
        self._tidy()
        if rid not in self._all:
            raise StorageError("There is no such request.")
        return self._all[rid]

    async def decline(self, rid: str, withdraw: bool = False) -> dict[str, Any]:
        """No from a person, or (``withdraw``) taken back by whoever asked."""
        r = self.get(rid)
        if r["state"] == "waiting":
            r["state"] = "withdrawn" if withdraw else "declined"
            await self._note(r, "agent.withdraw" if withdraw else "agent.decline")
        elif withdraw:
            raise StorageError(f"This request was already {r['state']}.")
        return self.view(r)

    async def approve(self, rid: str) -> dict[str, Any]:
        """Only the API route calls this, after it has checked the console session."""
        r = self.get(rid)
        if r["state"] != "waiting":
            raise StorageError(f"This request was already {r['state']}.")
        r["state"] = "running"                      # one use, also for two clicks at once
        token = current_profile.set(r["profile"])   # whose request it was, not who clicked
        try:
            _, plan = await self._plan(r["kind"], r["params"])
            if fingerprint(plan) != r["fingerprint"]:
                raise StorageError("Something changed since it was asked. Nothing was done; ask again.")
            r["result"], r["state"] = await self._do(r["kind"], r["params"], plan), "done"
        except Exception as exc:
            r["state"], r["result"] = "failed", {"error": str(exc)[:300]}
            raise
        finally:
            current_profile.reset(token)
            await self._note(r, "agent.approve")
        return self.view(r)

    async def _do(self, kind: str, p: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
        pf = self.c.platform
        if kind == "copy":
            job = await pf.enqueue(plan["volumeId"], plan["folder"], source="mcp", allow_interrupt=True,
                                   game_ids=[int(g) for g in p["gameIds"]])
            return {"job": job["id"]}
        if kind == "sync":
            job = await pf.sync(plan["volumeId"], plan["folder"], "favorites", source="mcp", allow_interrupt=True)
            return {"job": job["id"] if job else None}
        if kind == "blank_disk":
            return await pf.create_disk(plan["plan"], source="mcp")
        if kind == "mount":
            return await pf.mount(plan["locationId"], plan["drive"], source="mcp")
        if kind in ("retry", "cancel"):
            return {"job": getattr(pf, kind)(plan["jobId"])["id"]}
        if kind == "cartridge_play":
            return await pf.launch_cartridge(plan["locationId"], source="mcp")
        return await self.c.studio.load_on_c64(plan["projectId"], source="mcp")
