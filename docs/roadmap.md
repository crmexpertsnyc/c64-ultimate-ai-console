# Roadmap

Product direction: a **lightweight, browser-based way to play, capture and stream Commodore software**
from any screen (PC, tablet, phone, TV). Copying games to the C64, blank disks and a small BASIC studio are in scope since
[unified-platform](unified-platform/PROGRESS.md). Memory editing, changing hardware settings and debug tracing are not.

## Shipped

| Area | Feature |
|---|---|
| Play | Natural-language + voice commands, local library, Assembly64 online catalog with auto-fetch, multi-disk sessions, boot-program detection, ZIP releases |
| Watch | 50 fps display with measured latency, sound, **TV mode** (fullscreen, auto-hiding controls) |
| Capture | Pixel-perfect **screenshots** + gallery (share/download/use as cover), automatic cover art, CSDB box art |
| Stream | **Go live** to Twitch/YouTube (RTMP), **Record** to MP4, OBS **stream view** page |
| Control | Telnet **remote Ultimate menu** (works on current C64U firmware), **gamepad** navigation; **ESP32 joystick bridge** (joystick from PC keyboard, gamepad, phone and AI agents on any firmware; hardware not yet built/verified); **Open on phone** QR code |
| Setup | The setup wizard **finds the Ultimate** on the home network by itself |
| Smart | Optional private LLM (e.g. gpt-oss on a DGX Spark) to understand descriptions; MCP server for agents |
| Files | Copy to USB/SD or a TeensyROM with preview and read-back check, blank and save disks, sync (simulator only so far) |
| On my C64 | The games on the C64's own stick: see them, play them from there, add them to the app. The list follows what the app copies (playing from the stick works on a real C64 Ultimate; with a TeensyROM in the port its menu comes first, and the app says which key to press) |
| Release years | Finds when each game first came out (the earliest release in CSDb), in the app and on the stick. Suggestions only; the year of a later version stays visible |
| Newest games first | The library opens with the games you added last on top, with the date; Title and Year are one click away |
| Get it on itch.io | Opens the game's page; the download you make there is unpacked, added to the library and copied to the C64's stick by itself (only in a browser on the PC the app runs on; works with a real itch.io download) |
| Devices | Machines, drives, capability report, read-only hardware settings, input inspector |
| Create | AI Studio: write, check and load Commodore BASIC |

## Business track (suggested order)

1. **Open-source the home app.** Add a license, clean out secrets and personal data (hosts, keys, saved
   settings, the database, save states, logs, screenshots), and write install docs.
2. **Launch the website as the public C64 hub.** News, new releases, videos, the hardware shop and guides. It reuses
   the app's news monitor (`app/services/news.py`) and shop catalog (`app/services/shop.py`, whose catalog JSON the
   website publishes through `SHOP_CATALOG_URL`). Checkout, seller accounts and affiliate tracking live on the
   website, never in the home app.
3. **"Connect my console".** An outbound link from the home app to the website, plus accounts and sync. Remote access
   becomes a paid tier and replaces the Tailscale setup for regular users.

## Next

### 1. Multi-device: one console, many Commodores
Grow from "C64 Ultimate console" into a hardware-agnostic front end:

```
                 ┌── Commodore 64 Ultimate        (REST API, UDP streams, Telnet menu)   ✅ today
                 ├── Ultimate 64 / Elite / II     (same REST API; firmware 3.15 adds input) ✅ mostly today
Console (web) ───┼── Original C64/C128 + TeensyROM (TeensyROM-Web / serial protocol)       🧪 built, not tried on hardware
                 └── MiSTer FPGA (C64 core)        (to be investigated)                     🔎 research
```

The backend already isolates hardware behind a transport + typed client + **capability matrix**, and
the rest of the app only asks "can this device do X?". A new device type means a new client adapter
that reports its capabilities; library, catalog, commands, AI, gallery and streaming stay as they are.

### 2. TeensyROM integration (original C64 / C128)
[TeensyROM](https://github.com/SensoriumEmbedded/TeensyROM) is a cartridge that adds USB/Ethernet/MIDI
to real C64/C128 hardware. [TeensyROM-Web](https://github.com/MetalHexx/TeensyROM-Web) (MIT, .NET 9 +
Angular) already controls it from a browser: it discovers devices over TCP port 2112 or USB serial,
launches games/demos/SIDs/images from the cartridge's SD/USB storage, and exposes a REST API (with
SignalR for live updates, docs at `/scalar/v1`).

Plan:
1. **Adapter via TeensyROM-Web's REST API** (fastest path): list storage, launch file, SID playback
   controls, device list. Map to our capability matrix (launch PRG/CRT/disk/SID ✅; memory, streams,
   Ultimate menu ❌).
2. **Upload-and-launch** for catalog/library titles not on the cartridge's storage, if the API
   allows transfers.
3. Later, optionally speak TeensyROM's serial/TCP protocol directly to avoid running a second server.

Caveats to resolve: no video/audio stream from a real C64 (capture would need a USB video grabber),
and keyboard/joystick injection availability (not stated in TeensyROM-Web's docs).

### 3. MiSTer FPGA (research)
Investigate remote-launch options for the MiSTer C64 core (e.g. MiSTer Remote / MiSTer's command
interfaces) and whether video/audio can be captured for streaming.

### 4. Play polish
- SID jukebox basics: next/previous tune, subsongs, simple queue.
- Box art from Gamebase screenshots where licensing allows.
- Private voice recognition via a Whisper model on the Spark (LiteLLM), replacing browser speech.

### To verify on a real C64 Ultimate
- Network keyboard/joystick/menu (Commodore firmware 1.2.0) and mouse (1.2.1). All are built, switch on
  automatically when the firmware has them, and have only run against the simulator.
