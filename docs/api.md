# Developer API

Interactive docs: `/docs` (Swagger UI), `/redoc`, raw schema `/openapi.json` — generated automatically.

Conventions

* JSON in/out. Errors: `{"detail": "...", "kind": "unsupported|unsafe_state|launch|device_auth|device_unreachable|device_error|invalid"}`
  with 409 for “not possible on this device/state”, 502/503 for device problems, 400 for bad input.
* `X-C64-Source: ui | api | mcp` labels the audit entry (default `api`).
* No authentication is built in — run it on a trusted LAN or behind a reverse proxy with auth.

## Device

| Method | Path | Body / notes |
|---|---|---|
| GET | `/api/device` | status, info, drives, input mode, capabilities, session |
| GET | `/api/capabilities` | probed matrix (`capabilities` strict booleans, `usable`, `details` with evidence) |
| POST | `/api/device/connect` | reconnect + re‑probe |
| POST | `/api/device/reset` · `/reboot` · `/pause` · `/resume` | releases inputs first (reset/reboot) |
| POST | `/api/device/power-off` | `{"confirm": true}` required |
| GET | `/api/device/menu` | `{open, screen}` parsed menu |
| POST | `/api/device/menu` | `{"action": "open|close|toggle|up|down|left|right|return|back|exit|home|page_up|page_down"}` |
| POST | `/api/device/input` | `{"key": "return", "transition": "tap|press|release"}`; combos `left_shift+a` |
| POST | `/api/device/type` | `{"text": "LIST", "press_return": true}` |
| POST | `/api/device/joystick` | `{"inputs": ["up","fire"], "port": 2, "transition": "press"}` |
| POST | `/api/device/joystick/port` | `{"port": 1}` default port |
| POST | `/api/device/mouse` | `{"dx": 40, "dy": -8, "button": "left", "transition": "tap", "wheel": 0}`: relative move, then button, then wheel (firmware 1.2.1+); live: `WS /ws/mouse` `{"ops": [["move", 3, -1], ["press", "left"]]}` |
| GET | `/api/ai/costs` | estimated cost of a question for each web search and model, and this month's spending |
| GET | `/api/softpatch` | can the unofficial prkl SoftPatch be tried here, or is it running? |
| POST | `/api/softpatch/copy` | `{"confirm": true}`: download, verify, copy to `/Temp`; never started from here |
| WS | `/ws/keyboard` | `{"key": "commodore+c"}`: what is held from now on, `""` for nothing; released when the socket closes (firmware 1.2.0+) |
| POST | `/api/device/release-all` | emergency release |
| GET | `/api/device/drives` | drive list |
| POST | `/api/device/drives/{a}/mount` | `{"path": "/Usb0/x.d64", "storage": "device"}` or a local path with `"storage": "local"` (uploaded read‑only) |
| POST | `/api/device/drives/{a}/mode` | `{"mode": "1541|1571|1581"}` |
| POST | `/api/device/drives/{a}/{remove|reset|on|off}` | |
| POST | `/api/device/run` | `{"kind": "run_prg|load_prg|run_crt|sid|mod", "path": "/Usb0/…"}` (file on the Ultimate) |
| GET | `/api/device/screen` | C64 text screen via DMA read (if supported) |

## Library & session

| Method | Path | Notes |
|---|---|---|
| GET | `/api/library` | `q, favorites, recent, format, publisher, year, genre, category, multiplayer, joystick_port, limit, offset` |
| GET | `/api/library/facets` · `/api/library/stats` | |
| POST | `/api/library/scan` | `{"paths": ["/games"]}` (background; progress on `/ws` as `scan`) |
| GET | `/api/games/{id}` · PATCH `/api/games/{id}` | editable: title, alternateNames, publisher, year, genre, category, joystickPort, players, preferredLaunch, loadCommand, runAfterLoad, resetBeforeLoad, startupDelay, loadTimeout, needsFire, notes, tags, coverUrl, favorite |
| POST | `/api/games/{id}/play` | `{"disk": 1, "method": null, "wait": false}` → launch job |
| POST | `/api/games/{id}/mount` | `{"disk": 2}` mount without launching |
| POST | `/api/games/{id}/favorite` | toggle |
| GET | `/api/current-session` | current game, disks, current disk, last job |
| POST | `/api/session/disk/{n}` · `/api/session/next-disk` · `/api/session/previous-disk` | |
| GET | `/api/jobs` · `/api/jobs/{id}` | launch jobs with steps |

Launch methods: `auto, run_prg, load_prg, run_crt, mount_and_load, mount_only, dma_first_prg, t64_extract, p00_extract, sid, mod`.

## Library sync

Two copies of RetroPilot on one computer or in one home network. One connects to the other with a code that works once, and then does
the syncing. Only this computer or a signed-in device may use these; there is no MCP tool for it. Nothing is deleted on either side.

| | | |
|---|---|---|
| GET | `/api/sync` · `/api/sync/nearby` | connected copies and the last sync · other copies on this same computer |
| POST | `/api/sync/code` · `/api/sync/connect` | a code (10 minutes, once) · `{"url": "192.168.1.20:8064", "code": "ABCD-EFGH"}`; home addresses only |
| GET | `/api/sync/peers/{id}/preview` | what would be copied, both ways |
| POST | `/api/sync/peers/{id}/run` | sync now |
| PATCH, DELETE | `/api/sync/peers/{id}` | `{"auto": true}` once an hour, `{"bringBack": true}` · disconnect |

`/api/sync/v1/…` is for the other copy and needs the key it got when the two were connected.

## Commands

| Method | Path | Notes |
|---|---|---|
| POST | `/api/command` | `{"text": "Play Bruce Lee", "context": {"selectedGameId": 3, "menuOpen": false}, "confirm": false}` |
| POST | `/api/command/interpret` | dry run: returns the intent only |
| POST | `/api/intent` | execute a structured intent: `{"intent": {"intent": "JOYSTICK_INPUT", "joystick": ["fire"], "port": 2}}` |
| GET | `/api/command/examples` | |

## Other

`GET /api/audit`, `GET /api/troubleshooting`, `GET|PUT /api/settings`, `POST /api/setup/test-connection`,
`POST /api/setup/find` (looks for Ultimates on this computer's own private /24 networks, read-only),
`GET /api/ai`, `POST /api/ai/test`, `GET /api/streams`, `POST /api/streams/{video|audio}/{start|stop}`,
`GET /api/streams/video.mjpeg`, `GET /api/streams/video/frame.jpg`, `WS /ws/audio`,
`/api/assembly64/*`, `/api/vision*`, `GET /api/fs/dirs`.

## Files, devices and projects

`/api/machines*`, `/api/files*`, `/api/transfers*`, `/api/games/{id}/locations`, `/api/locations/{id}/{mount|play}`,
`/api/disks*`, `/api/sync*`, `/api/hardware/*`, `/api/projects*`, `/api/nfc/cards*`, `/api/agent/requests*`. Bodies are in
`/docs`. Calls labelled `X-C64-Source: mcp` can't change storage or hardware here; they file a request.

Complete workflows: `/api/games/{id}/compat*`, `/api/games/{id}/preflight`, `/api/compat/session*`, `/api/doctor*`,
`/api/session/disk*`, `/api/games/{id}/vault*`, `/api/vault/*`, `/api/games/{id}/card`, `/api/course*`, `/api/archive*`,
`/api/media/{id}/look|listing`, `/api/c64-program*`, `/api/community/*`, `/api/challenges*`, `/api/games/{id}/reviews`. Results of
others: [shared-results.md](shared-results.md).

## WebSocket `/ws`

Messages: `{"type": "status"|"audit"|"audit_backlog"|"launch"|"session"|"scan"|"vision", "data": …}`.
Clients may send `{"type": "release_all"}`. When a client disconnects while inputs are held, they are released.
