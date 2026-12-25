"""Optional MCP server exposing SAFE C64 actions to LLM agents.

It is a thin client of the console's own developer API (so there is one owner of the
device connection, every action is audited with source=mcp, and all capability checks
apply). Deliberately NOT exposed: memory read/write, configuration writes, drive ROM
loading, power off, vision control, raw REST passthrough.

Run (stdio, for Claude Desktop / Claude Code / other MCP clients):
    python -m app.mcp.server
Streamable HTTP instead:
    python -m app.mcp.server --http --port 8065
Point at a non-default console with MCP_API_BASE=http://host:8064
"""

from __future__ import annotations

import argparse
import os
from typing import Any, Literal

import httpx
from mcp.server import MCPServer
from mcp.server.mcpserver import Image

API_BASE = os.environ.get("MCP_API_BASE", "http://127.0.0.1:8064").rstrip("/")
HEADERS = {"X-C64-Source": "mcp"}

mcp = MCPServer(
    name="c64-ultimate",
    instructions="Control a Commodore 64 Ultimate through safe, capability-checked actions. "
                 "Use c64_screenshot to see the screen, c64_play_game or c64_command to start games. "
                 "Check c64_device_info first. Joystick/keyboard injection may be unavailable on older firmware.",
)


async def _call(method: str, path: str, json: Any = None, params: dict[str, Any] | None = None) -> Any:
    async with httpx.AsyncClient(base_url=API_BASE, timeout=120, headers=HEADERS) as client:
        r = await client.request(method, path, json=json, params=params)
    try:
        data = r.json()
    except ValueError:
        data = {"detail": r.text[:500]}
    if r.status_code >= 400:
        detail = data.get("detail") if isinstance(data, dict) else data
        raise RuntimeError(f"{r.status_code}: {detail}")
    return data


@mcp.tool(description="Connection status, product, firmware, capabilities and input mode of the C64 Ultimate.")
async def c64_device_info() -> dict[str, Any]:
    st = await _call("GET", "/api/device")
    caps = st.get("capabilities", {})
    return {"connected": st.get("connected"), "info": st.get("info"), "apiVersion": st.get("apiVersion"),
            "inputMode": st.get("inputMode"), "drives": st.get("drives"), "session": st.get("session"),
            "capabilities": caps.get("capabilities"), "usable": caps.get("usable")}


@mcp.tool(description="Search the local game/music library by title or publisher.")
async def c64_search_games(query: str, limit: int = 20) -> list[dict[str, Any]]:
    data = await _call("GET", "/api/library", params={"q": query, "limit": max(1, min(limit, 50))})
    return [{k: g.get(k) for k in ("id", "title", "publisher", "year", "format", "numDisks", "category")}
            for g in data["items"]]


@mcp.tool(description="Play a game by library id, or by title (fuzzy matched). Returns the launch job.")
async def c64_play_game(title: str | None = None, game_id: int | None = None) -> dict[str, Any]:
    if game_id is not None:
        return await _call("POST", f"/api/games/{int(game_id)}/play", json={})
    if not title:
        raise ValueError("title or game_id required")
    return await _call("POST", "/api/intent", json={"intent": {"intent": "PLAY_GAME", "game": title}})


@mcp.tool(description="Reset the C64 (all injected inputs are released first).")
async def c64_reset() -> dict[str, Any]:
    return await _call("POST", "/api/device/reset")


@mcp.tool(description="Insert a disk of the currently running multi-disk game into drive A, by its number and, when the game "
                      "asks for one, its side. The game keeps running.")
async def c64_mount_disk(disk: int, side: Literal["A", "B"] | None = None) -> dict[str, Any]:
    return await _call("POST", "/api/session/disk", json={"disk": int(disk), "side": side})


@mcp.tool(description="Insert the next disk of the current multi-disk game.")
async def c64_next_disk() -> dict[str, Any]:
    return await _call("POST", "/api/session/next-disk")


@mcp.tool(description="Tap, press or release a C64 key (return, space, run_stop, f1, cursor_down, a, 1, ...).")
async def c64_press_key(key: str, transition: Literal["tap", "press", "release"] = "tap") -> dict[str, Any]:
    return await _call("POST", "/api/device/input", json={"key": key, "transition": transition})


@mcp.tool(description="Type text on the C64 keyboard (max 200 chars); optionally press RETURN afterwards.")
async def c64_type_text(text: str, press_return: bool = False) -> dict[str, Any]:
    if len(text) > 200:
        raise ValueError("text too long (max 200)")
    return await _call("POST", "/api/device/type", json={"text": text, "press_return": press_return})


@mcp.tool(description="Joystick input. inputs: up/down/left/right/fire/fire2/fire3; port 1 or 2.")
async def c64_joystick(inputs: list[str], port: int = 2,
                       transition: Literal["tap", "press", "release"] = "tap") -> dict[str, Any]:
    return await _call("POST", "/api/device/joystick", json={"inputs": inputs, "port": port, "transition": transition})


@mcp.tool(description="Mouse on control port 1 (GEOS, C64 OS, mouse games; needs firmware 1.2.1). Moves are relative: dx right, "
                      "dy down, one step is about one pixel of the 320x200 screen. Then the button (left/right/middle), "
                      "then wheel clicks (positive = up). There is no absolute position: move -1000,-1000 first to reach "
                      "the top left corner, or look at a screenshot between moves.")
async def c64_mouse(dx: int = 0, dy: int = 0, button: Literal["left", "right", "middle"] | None = None,
                    transition: Literal["tap", "press", "release"] = "tap", wheel: int = 0) -> dict[str, Any]:
    return await _call("POST", "/api/device/mouse",
                       json={"dx": dx, "dy": dy, "button": button, "transition": transition, "wheel": wheel})


@mcp.tool(description="Release every injected key and joystick input (emergency stop).")
async def c64_release_all() -> dict[str, Any]:
    return await _call("POST", "/api/device/release-all")


@mcp.tool(description="Open the Ultimate menu (verified by reading the menu screen when supported).")
async def c64_open_menu() -> dict[str, Any]:
    return await _call("POST", "/api/device/menu", json={"action": "open"})


@mcp.tool(description="Read the Ultimate menu as text with the selected row; null when the menu is closed.")
async def c64_read_menu() -> dict[str, Any]:
    data = await _call("GET", "/api/device/menu")
    screen = data.get("screen")
    if not screen:
        return {"open": False}
    return {"open": True, "text": screen["text"], "selectedRow": screen["selectedRow"],
            "selectedText": screen["selectedText"]}


@mcp.tool(description="Navigate the open Ultimate menu one step: up, down, left, right, return, back, exit, "
                      "home, page_up, page_down. Each step is verified; nothing is auto-repeated.")
async def c64_menu_navigate(action: str) -> dict[str, Any]:
    return await _call("POST", "/api/device/menu", json={"action": action})


@mcp.tool(description="Play a SID tune from the library by title.")
async def c64_play_sid(title: str) -> dict[str, Any]:
    return await _call("POST", "/api/intent", json={"intent": {"intent": "PLAY_SID", "game": title}})


@mcp.tool(description="Run a natural-language command (same parser as the console command bar). "
                      "Power off always requires human confirmation in the UI.")
async def c64_command(text: str) -> dict[str, Any]:
    return await _call("POST", "/api/command", json={"text": text[:300], "confirm": False})


@mcp.tool(description="See the C64 screen right now. Returns a PNG image of the current picture "
                      "(pixel-perfect, 768×544). Nothing is saved.")
async def c64_screenshot() -> Image:
    async with httpx.AsyncClient(base_url=API_BASE, timeout=30, headers=HEADERS) as client:
        r = await client.get("/api/screen.png")
    if r.status_code >= 400:
        raise RuntimeError(f"{r.status_code}: {r.text[:200]}")
    return Image(data=r.content, format="png")


@mcp.tool(description="Save a screenshot to the console's Gallery (optionally named). Returns its name/URL.")
async def c64_save_screenshot(title: str | None = None) -> dict[str, Any]:
    return await _call("POST", "/api/screenshots", json={"title": title} if title else {})


@mcp.tool(description="What is playing now: current game, disk number/count, and the last launch progress.")
async def c64_now_playing() -> dict[str, Any]:
    data = await _call("GET", "/api/current-session")
    s, job = data.get("session") or {}, data.get("job") or {}
    return {"title": s.get("title"), "format": s.get("format"), "disk": s.get("currentDisk"),
            "diskCount": s.get("diskCount"), "launch": {k: job.get(k) for k in ("title", "status", "error", "method")}
            if job else None}


@mcp.tool(description="List the local library: 'favorites', 'recent' (recently played) or 'all'.")
async def c64_list_library(which: Literal["all", "favorites", "recent"] = "all", limit: int = 30) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"limit": max(1, min(limit, 100))}
    if which != "all":
        params[which] = True
    data = await _call("GET", "/api/library", params=params)
    return [{k: g.get(k) for k in ("id", "title", "publisher", "year", "format", "numDisks", "favorite", "playCount")}
            for g in data["items"]]


@mcp.tool(description="Search the Assembly64 online catalog (CSDB, Gamebase64, OneLoad64, HVSC…). "
                      "kind: games, music, demos, tools or all. Use c64_play_catalog to start a result.")
async def c64_search_catalog(query: str, kind: Literal["games", "music", "demos", "tools", "all"] = "games",
                             ) -> list[dict[str, Any]]:
    data = await _call("GET", "/api/catalog/search", params={"q": query[:80], "kind": kind})
    return [{k: r.get(k) for k in ("id", "category", "name", "group", "year", "source")} for r in data[:25]]


@mcp.tool(description="Download (if needed) and start an entry from c64_search_catalog, by its id and category.")
async def c64_play_catalog(id: str, category: int, name: str | None = None) -> dict[str, Any]:
    return await _call("POST", "/api/catalog/play", json={"id": id, "category": category, "name": name})


@mcp.tool(description="Insert the previous disk of the current multi-disk game.")
async def c64_previous_disk() -> dict[str, Any]:
    return await _call("POST", "/api/session/previous-disk")


@mcp.tool(description="Start or stop recording the C64 (video + sound) to an MP4 in the Gallery.")
async def c64_record(action: Literal["start", "stop"]) -> dict[str, Any]:
    if action == "start":
        return await _call("POST", "/api/live/record/start")
    return await _call("POST", "/api/live/stop")


# ---------------------------------------------------------------- devices, files and projects
# Reading is direct. Everything that would write to storage or hardware only *asks*: c64_request_status says what the
# person answered in the console (Files page). There is deliberately no tool that approves.
async def _ask(kind: str, **params: Any) -> dict[str, Any]:
    r = await _call("POST", "/api/agent/requests", json={"kind": kind, "params": params})
    return {**r, "next": "Waiting for a person to approve this in the console, on the Files page. Check c64_request_status."}


@mcp.tool(description="Machines, how they are connected (Ultimate, TeensyROM cartridge, simulator) and whether they are online.")
async def c64_list_devices() -> dict[str, Any]:
    d = await _call("GET", "/api/machines")
    return {"machines": d["machines"], "problems": d["problems"], "busy": d["busy"]}


@mcp.tool(description="What the C64 can do: per feature the state, whether it is usable now, and why.")
async def c64_device_capabilities() -> dict[str, Any]:
    d = await _call("GET", "/api/hardware/capabilities")
    return {k: d[k] for k in ("connected", "product", "firmware", "fpga", "changes")} | {
        "features": [{k: f[k] for k in ("name", "state", "usableNow", "provenByUse", "reason")} for f in d["features"]]}


@mcp.tool(description="Short health report: connection, drives, streams, recent copies. Contains nothing private.")
async def c64_device_health() -> dict[str, Any]:
    return await _call("GET", "/api/hardware/report")


@mcp.tool(description="Storage: this PC's console folder, USB sticks in the Ultimate, a cartridge's SD/USB. Gives volume ids.")
async def c64_storage_info() -> list[dict[str, Any]]:
    d = await _call("GET", "/api/machines")
    return [{k: v[k] for k in ("id", "label", "kind", "available", "writable", "folders", "copies")} for v in d["volumes"]]


@mcp.tool(description="List one folder on a volume from c64_storage_info. path is relative to the volume; empty = its top.")
async def c64_browse_files(volume_id: int, path: str = "") -> dict[str, Any]:
    return await _call("GET", "/api/files", params={"volumeId": int(volume_id), "path": path[:900]})


@mcp.tool(description="Where copies and save disks of a library game are, and whether each was verified.")
async def c64_list_media_locations(game_id: int) -> dict[str, Any]:
    return await _call("GET", f"/api/games/{int(game_id)}/locations")


@mcp.tool(description="Preview copying games to a volume: per file new, already there, conflict or unsupported. Copies nothing.")
async def c64_preview_install(volume_id: int, game_ids: list[int], folder: str = "C64Console") -> dict[str, Any]:
    return await _call("POST", "/api/transfers/plan", json={"volumeId": volume_id, "folder": folder, "gameIds": game_ids[:100]})


@mcp.tool(description="Preview a one-way sync of the favorites to a volume. Copies nothing.")
async def c64_sync_preview(volume_id: int, folder: str = "C64Console") -> dict[str, Any]:
    return await _call("POST", "/api/sync/plan", json={"volumeId": volume_id, "folder": folder, "selection": "favorites"})


@mcp.tool(description="The newest copy jobs and the state of every file in them.")
async def c64_list_transfers(limit: int = 10) -> dict[str, Any]:
    return await _call("GET", "/api/transfers", params={"limit": max(1, min(limit, 50))})


@mcp.tool(description="One copy job by id.")
async def c64_transfer_status(job_id: int) -> dict[str, Any]:
    return await _call("GET", f"/api/transfers/{int(job_id)}")


@mcp.tool(description="Which keys, joystick directions and buttons the console is holding down right now.")
async def c64_input_summary() -> dict[str, Any]:
    st = await _call("GET", "/api/device")
    return {"held": (st.get("input") or {}).get("held"), "mode": st.get("inputMode")}


@mcp.tool(description="Cards for a TeensyROM's NFC reader: label, the text on the card, and whether its file is still there.")
async def c64_list_nfc_cards() -> dict[str, Any]:
    return await _call("GET", "/api/nfc/cards")


@mcp.tool(description="Check Commodore BASIC V2 text (numbered lines). Returns problems per row; an empty list means it builds.")
async def c64_validate_basic(source: str) -> dict[str, Any]:
    return await _call("POST", "/api/projects/check", json={"source": source[:200000]})


@mcp.tool(description="Save a BASIC V2 program as a project in AI Studio, on the console's PC. Returns its id and problems.")
async def c64_create_basic(name: str, source: str) -> dict[str, Any]:
    d = await _call("POST", "/api/projects", json={"name": name[:60], "source": source[:200000]})
    return {k: d[k] for k in ("id", "name", "check")}


@mcp.tool(description="Replace the text of an AI Studio project; the previous text stays in its history.")
async def c64_update_project(project_id: str, source: str) -> dict[str, Any]:
    d = await _call("PUT", f"/api/projects/{project_id}", json={"source": source[:200000]})
    return {k: d[k] for k in ("id", "name", "check")}


@mcp.tool(description="Build a project and add it to the library, so it can be tried in the browser emulator (Browser Play).")
async def c64_preview_project(project_id: str) -> dict[str, Any]:
    d = await _call("POST", f"/api/projects/{project_id}/library")
    return {**d, "open": f"/emulate/{d['gameId']}"}


@mcp.tool(description="The same file twice on one storage, and titles that are in the library twice. Removes nothing.")
async def c64_find_duplicates() -> dict[str, Any]:
    return await _call("GET", "/api/duplicates")


@mcp.tool(description="For a game on several disks: its disks and save disks, the choice for drive B, and what is in the way.")
async def c64_drive_plan(game_id: int) -> dict[str, Any]:
    return await _call("GET", f"/api/games/{int(game_id)}/disk-plan")


@mcp.tool(description="ASK to copy the files of a job again that failed or were stopped. A person approves it in the console.")
async def c64_retry_transfer(job_id: int) -> dict[str, Any]:
    return await _ask("retry", jobId=job_id)


@mcp.tool(description="ASK to stop a copy job after its current file. A person approves it in the console.")
async def c64_cancel_transfer(job_id: int) -> dict[str, Any]:
    return await _ask("cancel", jobId=job_id)


@mcp.tool(description="ASK to start a copy on a TeensyROM (id from c64_list_media_locations). A person approves it.")
async def c64_teensy_launch(location_id: int) -> dict[str, Any]:
    return await _ask("cartridge_play", locationId=location_id)


@mcp.tool(description="ASK to copy games to a volume. A person approves it in the console; existing files are never replaced.")
async def c64_install_game(volume_id: int, game_ids: list[int], folder: str = "C64Console") -> dict[str, Any]:
    return await _ask("copy", volumeId=volume_id, gameIds=game_ids[:100], folder=folder)


@mcp.tool(description="ASK to copy the favorites that are missing on a volume. A person approves it in the console.")
async def c64_sync_library(volume_id: int, folder: str = "C64Console") -> dict[str, Any]:
    return await _ask("sync", volumeId=volume_id, folder=folder)


@mcp.tool(description="ASK for an empty disk image on the C64's own storage; with game_id it becomes that game's save disk. "
                      "A person approves it in the console. tracks: only for d64 (35-41) and dnp (1-255).")
async def c64_create_blank_disk(volume_id: int, name: str, format: Literal["d64", "d71", "d81", "dnp"] = "d64",
                                tracks: int | None = None, label: str | None = None,
                                game_id: int | None = None) -> dict[str, Any]:
    return await _ask("blank_disk", volumeId=volume_id, name=name, format=format, tracks=tracks, label=label, gameId=game_id)


@mcp.tool(description="ASK to insert a disk from c64_list_media_locations in drive a or b. A person approves it in the console.")
async def c64_mount_companion(location_id: int, drive: Literal["a", "b"] = "b") -> dict[str, Any]:
    return await _ask("mount", locationId=location_id, drive=drive)


@mcp.tool(description="ASK to load an AI Studio project into the C64 without starting it. A person approves it in the console.")
async def c64_load_program(project_id: str) -> dict[str, Any]:
    return await _ask("load_project", projectId=project_id)


@mcp.tool(description="What became of a request: waiting, declined, expired, failed or done (with its result).")
async def c64_request_status(request_id: str) -> dict[str, Any]:
    return await _call("GET", f"/api/agent/requests/{request_id}")


@mcp.tool(description="Take back a request that is still waiting for a person.")
async def c64_cancel_request(request_id: str) -> dict[str, Any]:
    return await _call("DELETE", f"/api/agent/requests/{request_id}")


@mcp.tool(description="Search the library with a sentence: 'two player games from 1987', 'games I never played', 'no joystick'. "
                      "Works without AI. Gives the filters it understood.")
async def c64_find_games(sentence: str) -> dict[str, Any]:
    d = await _call("GET", "/api/library/ask", params={"q": sentence[:200]})
    keep = ("id", "title", "publisher", "year", "format", "players")
    return {**{k: d.get(k) for k in ("text", "total", "filters")},
            "items": [{k: g.get(k) for k in keep} for g in d.get("items", [])]}


@mcp.tool(description="Will this game run here? Evidence, how often it worked (with how many results), and current against "
                      "recommended settings. Changes nothing.")
async def c64_compatibility(game_id: int) -> dict[str, Any]:
    d = await _call("GET", f"/api/games/{int(game_id)}/compat")
    keep = ("title", "verdict", "message", "changes", "refused", "needsChoice", "options", "disagreement")
    return {**{k: d[k] for k in keep}, "numbers": await _call("GET", f"/api/games/{int(game_id)}/numbers")}


@mcp.tool(description="Quick card of a game: start, joystick port, keys, pause, players, saving, disks. Each with its source.")
async def c64_controls(game_id: int) -> dict[str, Any]:
    return await _call("GET", f"/api/games/{int(game_id)}/card")


@mcp.tool(description="Look at everything a start needs (files, disks, drives, settings) without starting anything.")
async def c64_check_start(game_id: int) -> dict[str, Any]:
    return await _call("GET", f"/api/games/{int(game_id)}/preflight")


@mcp.tool(description="Saved versions of a game, and how the game can save.")
async def c64_list_saves(game_id: int) -> dict[str, Any]:
    return await _call("GET", f"/api/games/{int(game_id)}/vault")


@mcp.tool(description="What putting back a saved version would do. Changes nothing; a person puts it back in the console.")
async def c64_preview_save_restore(version_id: int) -> dict[str, Any]:
    return await _call("GET", f"/api/vault/versions/{int(version_id)}/preview")


@mcp.tool(description="Library games that had a problem and now have a known fix.")
async def c64_known_fixes() -> dict[str, Any]:
    return await _call("GET", "/api/home/fixes")


@mcp.tool(description="Stop the start that is running now: nothing more is sent to the C64.")
async def c64_cancel_start() -> dict[str, Any]:
    d = await _call("GET", "/api/current-session")
    job = d.get("job") or {}
    if job.get("status") != "running":
        return {"canceled": False, "message": "Nothing is being started right now."}
    return {"canceled": True, "job": await _call("POST", f"/api/launches/{job['id']}/cancel")}


def set_api_base(url: str) -> None:
    """Used when the MCP endpoint is served by the console itself (tools call its local API)."""
    global API_BASE
    API_BASE = url.rstrip("/")


def main() -> None:
    parser = argparse.ArgumentParser(description="C64 Ultimate MCP server")
    parser.add_argument("--http", action="store_true", help="serve streamable HTTP instead of stdio")
    parser.add_argument("--port", type=int, default=8065)
    parser.add_argument("--host", default="127.0.0.1", help="bind address for --http (0.0.0.0 in Docker)")
    args = parser.parse_args()
    if args.http:
        mcp.run("streamable-http", host=args.host, port=args.port)
    else:
        mcp.run("stdio")


if __name__ == "__main__":
    main()
