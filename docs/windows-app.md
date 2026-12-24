# RetroPilot AI for Windows (private test build)

A normal Windows app and installer: no Python, no terminal, no administrator rights. Built from this repository by
`packaging/windows/`. **Test build: unsigned, not published.**

## Build

```powershell
py -m venv C:\path\buildvenv
C:\path\buildvenv\Scripts\python -m pip install ".\backend[mcp]" pyinstaller
pwsh packaging\windows\build.ps1 -Python C:\path\buildvenv\Scripts\python.exe -MakeNsis C:\path\nsis-3.13\makensis.exe
python packaging\windows\smoke.py "build\windows\dist\RetroPilot AI\RetroPilot AI.exe" C:\path\empty-folder
```

`frontend/node_modules` must be installed (`npm ci`). NSIS is a zip to unpack; it needs no installing.

| File | What it does |
|---|---|
| `launcher.py` | the small window, one copy at a time, port choice, clean stop |
| `prepare.py` | product name, icons, version info, license folder; removes the emulator |
| `retropilot.spec` | PyInstaller recipe |
| `installer.nsi` | per-user install, upgrade in place, uninstall |
| `smoke.py` | starts the built app with a simulated C64 and checks it |

## How it differs from the open-source version

- **Data:** `%LOCALAPPDATA%\RetroPilot AI\data`; backups in `Documents\RetroPilot AI Backups`. Never shared with another
  console: the backup service deletes the oldest zips in its folder.
- **Port 8074**, or the next free one. 8064 belongs to the open-source console, which may run on the same PC.
- **This computer only** until "Let phones and TVs on my network connect" is ticked.
- **Environment variables with the app's setting names are ignored**, so another program's `DATABASE_URL` can't leak in.
- **Left out:** Browser Play (GPL player and core, C64 system ROMs) and ffmpeg. Recording and Go live work only if ffmpeg
  is already on the PC.
- **Updates** come as a new installer. It never looks at the open-source releases.
- **Uninstall** keeps games, saves and settings unless you say otherwise; a silent uninstall always keeps them.

The two switches are `C64_PACKAGED` / `C64_APP_NAME` (backend, set by the launcher) and `VITE_BROWSER_PLAY` / `VITE_APP_NAME`
(web UI, set by `build.ps1`). A normal install sets none of them and is unchanged.

## Not done

- Code signing (Windows SmartScreen warns about unsigned installers), automatic updates, license keys.
- Used on a real C64. Run only one console at a time against the same C64: both would claim its picture and controls.
- A PC without developer tools. A clean Windows machine is the next check.
- Final artwork: the icon is a placeholder drawn by `prepare.py`.
- Assembly64 permission and client id. None is built in, so the online catalog is off until one is set.
