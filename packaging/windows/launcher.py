"""RetroPilot AI: starts the console from an installed Windows app (no Python, no terminal).

    "RetroPilot AI.exe"            start it (or, if it is already running, just open it in the browser)
    "RetroPilot AI.exe" game.prg   add the file to the library (starting first if needed) and show it; what a double-click on
                                   a C64 file does. It never starts the game on the C64.
    "RetroPilot AI.exe" --quit     ask the running copy to stop, and wait until it has (used by the installer)

Differences from running the open-source version:
* Data lives in %LOCALAPPDATA%\\RetroPilot AI\\data and backups in Documents\\RetroPilot AI Backups. Both are its own:
  the backup service deletes its oldest zips, so it must never share a folder with another console.
* It listens on this computer only until "phones and TVs" is ticked, and never takes a port something else uses.
* Settings come from its own settings page, not from whatever environment variables the PC happens to have.
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import hashlib
import json
import os
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

NAME = "RetroPilot AI"
PORT = 8074                  # not 8064: that is the open-source console's, which may run on the same PC
PORT_TRIES = 20
LOG_LIMIT = 5_000_000
C64_FILES = (".prg", ".d64", ".d71", ".d81", ".g64", ".t64", ".tap", ".crt", ".p00")   # also in installer.nsi
LARGEST = 20_000_000


# ------------------------------------------------------------------ folders, settings, port
def default_home() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / NAME


def prepare_environment(home: Path, port: int, web: Path | None, backups: Path) -> None:
    """Set what the console reads at start. Must run before anything from ``app`` that reads settings is used."""
    from app.config import Settings

    known = {k.upper() for k in Settings.model_fields}
    for key in [k for k in os.environ if k.upper() in known]:
        del os.environ[key]              # e.g. a developer's DATABASE_URL must not become this app's database
    data = home / "data"
    data.mkdir(parents=True, exist_ok=True)
    os.environ.update({"DATA_DIR": str(data), "WEB_PORT": str(port), "BACKUP_DIR": str(backups), "UPDATE_REPO": ""})
    if web is not None:
        os.environ["FRONTEND_DIST"] = str(web)
    os.chdir(data)                       # relative paths and any .env are looked up here, not in a random folder


def bind(port: int, lan: bool, tries: int = PORT_TRIES) -> socket.socket:
    """A listening socket on the first free port from ``port`` up. Never shares one with another program."""
    last: OSError | None = None
    for p in range(port, port + tries):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            with contextlib.closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as probe:
                probe.settimeout(0.3)
                if probe.connect_ex(("127.0.0.1", p)) == 0:      # Windows lets 127.0.0.1 and 0.0.0.0 coexist
                    raise OSError(f"port {p} is in use")
            s.bind(("0.0.0.0" if lan else "127.0.0.1", p))
            s.listen(128)
            s.setblocking(False)
            return s
        except OSError as exc:
            last = exc
            s.close()
    raise OSError(f"no free port between {port} and {port + tries - 1}: {last}")


class State:
    """launcher.json: the network choice, and the port while running."""

    def __init__(self, home: Path):
        self.file = home / "launcher.json"

    def read(self) -> dict:
        try:
            d = json.loads(self.file.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def write(self, **changes) -> None:  # noqa: ANN003
        d = {**self.read(), **changes}
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(d), encoding="utf-8")
        os.replace(tmp, self.file)


# ------------------------------------------------------------------ one copy at a time (per data folder)
class Instance:
    ALREADY_EXISTS = 183

    def __init__(self, home: Path):
        key = hashlib.sha256(str(home.resolve()).lower().encode()).hexdigest()[:16]
        self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        for fn in ("CreateMutexW", "CreateEventW", "OpenMutexW", "OpenEventW"):
            getattr(self.k, fn).restype = ctypes.c_void_p
        for fn in ("SetEvent", "CloseHandle"):
            getattr(self.k, fn).argtypes = [ctypes.c_void_p]
        self.k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        self.mutex_name, self.quit_name = f"Local\\RetroPilotAI-{key}", f"Local\\RetroPilotAI-quit-{key}"
        self.mutex = self.quit = None

    def acquire(self) -> bool:
        self.mutex = self.k.CreateMutexW(None, False, self.mutex_name)
        if ctypes.get_last_error() == self.ALREADY_EXISTS:
            self.k.CloseHandle(self.mutex)
            self.mutex = None
            return False
        self.quit = self.k.CreateEventW(None, True, False, self.quit_name)
        return True

    def quit_requested(self) -> bool:
        return self.k.WaitForSingleObject(self.quit, 0) == 0

    def running(self) -> bool:
        h = self.k.OpenMutexW(0x00100000, False, self.mutex_name)            # SYNCHRONIZE
        if h:
            self.k.CloseHandle(h)
        return bool(h)

    def ask_to_quit(self, timeout: float = 30) -> bool:
        """True once no copy is running."""
        deadline = time.monotonic() + timeout
        while self.running():
            h = self.k.OpenEventW(0x0002, False, self.quit_name)             # EVENT_MODIFY_STATE
            if h:
                self.k.SetEvent(h)
                self.k.CloseHandle(h)
            if time.monotonic() > deadline:
                return False
            time.sleep(0.2)
        return True


# ------------------------------------------------------------------ files opened from Windows
def add_file(port: int, file: Path) -> tuple[str, str | None]:
    """Add a C64 file through the running copy. Returns (the page to show, what went wrong)."""
    base = f"http://localhost:{port}/"
    try:
        if file.suffix.lower() not in C64_FILES:
            return base, f"{file.name} is not a C64 file {NAME} can open."
        if file.stat().st_size > LARGEST:
            return base, f"{file.name} is too large for a C64 file."
        url = f"http://127.0.0.1:{port}/api/library/import?" + urllib.parse.urlencode({"filename": file.name[-200:]})
        req = urllib.request.Request(url, data=file.read_bytes(), method="POST",
                                     headers={"Content-Type": "application/octet-stream"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return f"{base}games/{int(json.loads(r.read())['gameId'])}", None
    except urllib.error.HTTPError as exc:
        why = ""
        with contextlib.suppress(Exception):
            why = str(json.loads(exc.read())["detail"])
        return base, f"{file.name} could not be added. {why}".strip()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return base, f"{file.name} could not be added. {exc}"


def tell(text: str) -> None:
    ctypes.windll.user32.MessageBoxW(None, text, NAME, 0x40 | 0x10000)       # information, in front


def open_in_running(state: State, file: Path | None, headless: bool, wait: float = 60) -> None:
    """Another copy is running, or just starting: show it, with the file added."""
    deadline = time.monotonic() + (wait if file else 0)
    while not (port := state.read().get("port")) and time.monotonic() < deadline:
        time.sleep(0.2)
    if not port:
        if file and not headless:
            tell(f"{NAME} is still starting. Open {file.name} again in a moment.")
        return
    page, problem = add_file(int(port), file) if file else (f"http://localhost:{int(port)}/", None)
    if not headless:
        webbrowser.open(page)
        if problem:
            tell(problem)


# ------------------------------------------------------------------ the web server
class Server:
    """The console in a background thread; can be restarted when the network choice changes."""

    def __init__(self, port: int):
        self.port, self.first_port = port, port
        self.server = self.thread = None
        self.error: str | None = None

    @property
    def url(self) -> str:
        return f"http://localhost:{self.port}/"

    def start(self, lan: bool) -> None:
        import uvicorn

        from app.main import create_app

        sock = bind(self.first_port, lan)
        self.port = sock.getsockname()[1]
        os.environ["WEB_PORT"] = str(self.port)
        self.error = None
        # log_config=None: uvicorn's own needs a terminal; the console's logging already goes to our log file
        cfg = uvicorn.Config(create_app(), log_config=None, access_log=False, timeout_graceful_shutdown=5)
        self.server = uvicorn.Server(cfg)

        def run(server=self.server) -> None:  # noqa: ANN001
            try:
                server.run(sockets=[sock])
                if not server.started:
                    self.error = "it stopped while starting"
            except BaseException as exc:  # noqa: BLE001 - shown in the window, details in the log
                import traceback
                traceback.print_exc()
                self.error = str(exc) or type(exc).__name__
            finally:
                sock.close()

        self.thread = threading.Thread(target=run, name="server", daemon=True)
        self.thread.start()

    @property
    def ready(self) -> bool:
        return bool(self.server and self.server.started and self.thread and self.thread.is_alive())

    @property
    def failed(self) -> str | None:
        if self.error:
            return self.error
        return "it stopped unexpectedly" if self.thread and not self.thread.is_alive() else None

    def stop(self) -> None:
        if self.server:
            self.server.should_exit = True
        if self.thread:
            self.thread.join(20)


def start_logging(home: Path) -> Path:
    """A windowed app has no stdout; everything the console prints goes to one log file."""
    logs = home / "data" / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    log = logs / "app.log"
    with contextlib.suppress(OSError):
        if log.stat().st_size > LOG_LIMIT:
            os.replace(log, logs / "app.old.log")
    sys.stdout = sys.stderr = open(log, "a", encoding="utf-8", buffering=1, errors="replace")  # noqa: SIM115
    return log


# ------------------------------------------------------------------ the small window
def run_window(server: Server, state: State, one: Instance, home: Path, open_browser: bool, file: Path | None = None) -> None:
    import tkinter as tk
    from tkinter import messagebox

    with contextlib.suppress(Exception):
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    root = tk.Tk()
    root.title(NAME)
    root.resizable(False, False)
    ico = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "app.ico"
    if ico.is_file():
        root.iconbitmap(default=str(ico))
    box = tk.Frame(root, padx=20, pady=16)
    box.pack()
    tk.Label(box, text=NAME, font=("Segoe UI", 16, "bold")).pack(anchor="w")
    status = tk.Label(box, text="Starting…", font=("Segoe UI", 10), justify="left", wraplength=360)
    status.pack(anchor="w", pady=(4, 12))
    row = tk.Frame(box)
    row.pack(anchor="w")
    opener = tk.Button(row, text="Open", width=12, state="disabled", command=lambda: webbrowser.open(server.url))
    opener.pack(side="left")
    tk.Button(row, text="Data folder", width=12, command=lambda: os.startfile(home / "data")).pack(side="left", padx=8)
    lan = tk.BooleanVar(value=bool(state.read().get("lan")))
    shown = {"opened": not open_browser}

    def stop(ask: bool = True) -> None:
        if ask and not messagebox.askokcancel(NAME, f"Stop {NAME}?\n\nIts pages stop working until you start it again."):
            return
        status.config(text="Stopping…")
        root.update()
        server.stop()
        root.destroy()

    def change_lan() -> None:
        if lan.get() and not messagebox.askokcancel(NAME, (
                "Let phones, tablets and TVs on your network open it?\n\nAnyone on this network can then control your "
                "C64 unless you set a password (Settings → Password). Windows may ask you to allow it through the "
                "firewall.")):
            lan.set(False)
            return
        state.write(lan=lan.get())
        status.config(text="Restarting…")
        opener.config(state="disabled")
        root.update()
        server.stop()
        launch()

    def launch() -> None:
        try:
            server.start(lan.get())
        except Exception as exc:  # noqa: BLE001 - keep the window so the person sees why
            import traceback
            traceback.print_exc()
            server.error = str(exc)

    def tick() -> None:
        if one.quit_requested():
            return stop(ask=False)
        if server.failed:
            opener.config(state="disabled")
            status.config(text=f"Couldn't run: {server.failed}\nDetails: data folder → logs → app.log")
        elif server.ready and opener["state"] == "disabled":
            opener.config(state="normal")
            status.config(text=f"Running at {server.url}\nKeep this window open (you can minimise it) while you play.")
            state.write(port=server.port)
            if not shown["opened"]:
                shown["opened"] = True
                if file:                                 # not in this thread: the window must stay alive
                    threading.Thread(target=open_in_running, args=(state, file, False), daemon=True).start()
                else:
                    webbrowser.open(server.url)
        root.after(250, tick)

    tk.Button(row, text="Quit", width=12, command=stop).pack(side="left")
    tk.Checkbutton(box, text="Let phones and TVs on my network connect", variable=lan, command=change_lan,
                   font=("Segoe UI", 9)).pack(anchor="w", pady=(12, 0))
    root.protocol("WM_DELETE_WINDOW", stop)
    root.after(50, launch)
    root.after(250, tick)
    root.mainloop()


def run_headless(server: Server, state: State, one: Instance, file: Path | None = None) -> int:
    server.start(bool(state.read().get("lan")))
    told = False
    while not one.quit_requested():
        if server.failed:
            return 1
        if server.ready and not told:
            told = True
            state.write(port=server.port)
            if file:
                open_in_running(state, file, headless=True)
        time.sleep(0.2)
    server.stop()
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog=NAME)
    p.add_argument("--quit", action="store_true", help="stop the running copy and wait for it")
    p.add_argument("--headless", action="store_true", help="no window and no browser (for automated tests)")
    p.add_argument("--home", type=Path, help="another folder for data (for automated tests)")
    p.add_argument("--port", type=int, default=PORT)
    p.add_argument("file", type=Path, nargs="?", help="a C64 file to add to the library")
    a = p.parse_args(argv)
    file = a.file.absolute() if a.file else None         # before the working folder changes
    home = (a.home or default_home()).resolve()
    one = Instance(home)
    if a.quit:
        return 0 if one.ask_to_quit() else 1
    state = State(home)
    if not one.acquire():
        open_in_running(state, file, a.headless)
        return 0

    frozen = getattr(sys, "_MEIPASS", None)
    root = Path(__file__).resolve().parents[2]
    if not frozen:
        sys.path.insert(0, str(root / "backend"))
    start_logging(home)
    os.environ["C64_APP_NAME"], os.environ["C64_PACKAGED"] = NAME, "1"
    backups = home / "backups" if a.home else Path.home() / "Documents" / f"{NAME} Backups"
    prepare_environment(home, a.port, Path(frozen) / "web" if frozen else root / "frontend" / "dist", backups)
    state.write(port=None)
    server = Server(a.port)
    try:
        if a.headless:
            return run_headless(server, state, one, file)
        run_window(server, state, one, home, open_browser=True, file=file)
        return 0
    finally:
        state.write(port=None)


if __name__ == "__main__":
    sys.exit(main())
