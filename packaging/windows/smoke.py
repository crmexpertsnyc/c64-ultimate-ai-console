"""Check a built RetroPilot AI.exe end to end with a simulated C64: start, use, single copy, quit.

    python smoke.py "<folder>\\RetroPilot AI.exe" <empty scratch folder>
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

exe, home = Path(sys.argv[1]), Path(sys.argv[2])
home.mkdir(parents=True, exist_ok=True)
if not (home / "data" / "settings.json").exists():
    (home / "data").mkdir(exist_ok=True)
    (home / "data" / "settings.json").write_text(json.dumps(
        {"SIMULATE_C64": True, "SETUP_COMPLETE": True, "NEWS_MONITOR": False, "AI_PROVIDER": "none"}))
# what must be ignored: another program's settings
env = {**os.environ, "DATABASE_URL": "sqlite:///Z:/nowhere/x.db", "DATA_DIR": "Z:/nowhere", "SIMULATE_C64": "false"}
args = [str(exe), "--headless", "--home", str(home)]
failures: list[str] = []


def check(what: str, ok: bool, detail: object = "") -> None:
    print("PASS" if ok else "FAIL", what, "" if ok else detail)
    if not ok:
        failures.append(what)


def call(path: str, body: dict | None = None, method: str | None = None) -> tuple[int, bytes, str]:
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method or ("POST" if body is not None else "GET"),
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read(), r.headers.get("content-type", "")
    except urllib.error.HTTPError as e:
        return e.code, e.read(), ""


blocker = socket.create_server(("127.0.0.1", 8074)) if "--block-port" in sys.argv else None
t0 = time.time()
proc = subprocess.Popen(args, env=env)
port = None
while time.time() - t0 < 60 and proc.poll() is None:
    try:
        port = json.loads((home / "launcher.json").read_text()).get("port")
    except (OSError, ValueError):
        pass
    if port:
        break
    time.sleep(0.2)
check(f"started ({time.time() - t0:.1f} s, port {port})", bool(port), proc.poll())
if not port:
    print((home / "data" / "logs" / "app.log").read_text(errors="replace")[-3000:])
    sys.exit(1)
try:
    if blocker:
        check("left a used port alone", port != 8074, port)
    for _ in range(50):
        h = json.loads(call("/api/health")[1])
        if h["connected"]:
            break
        time.sleep(0.2)
    check("simulated C64 connected", h["connected"] and h["simulated"], h)
    code, page, _ = call("/")
    check("page has the product name", b"<title>RetroPilot AI</title>" in page, page[:200])
    # automatic downloads, from a folder and then to the stick: started first, since a new file has to be a minute old
    incoming = home / "incoming"
    incoming.mkdir(exist_ok=True)
    call("/api/settings", {"HARDWARE_WRITES": True}, "PUT")
    code, out, _ = call("/api/collect", {"enabled": True, "folder": str(incoming), "sources": {"folder": True}}, "PATCH")
    check("automatic downloads can be switched on", code == 200, out[:200])
    place = next((p for p in json.loads(call("/api/collect/c64")[1])["places"]), {"volumeId": 0, "folder": "none"})
    target = {"enabled": True, "volumeId": place["volumeId"], "folder": place["folder"] + "/New"}
    code, out, _ = call("/api/collect/c64", target, "PUT")
    check("copies to the C64 can be switched on", code == 200, out[:200])
    arrived = time.time()
    line = int(arrived % 60000).to_bytes(2, "little")         # another line number each time, so it is a new file
    (incoming / f"COPY TEST {int(arrived)}.prg").write_bytes(b"\x01\x08\x0b\x08" + line + b"\x80\x00\x00\x00")
    for path in ("/api/collect", "/api/collect/activity", "/api/tidy", "/api/finder", "/api/stick", "/api/stick/titles",
                 "/api/machines", "/api/transfers", "/api/locations", "/downloads", "/tidy"):
        code, out, _ = call(path)
        check(f"GET {path} -> {code}", code == 200, out[:200])
    for path in ("/library", "/api/library", "/api/device", "/api/capabilities", "/api/games/1/emulator", "/api/system/update",
                 "/api/mcp/info", "/api/shop/catalog", "/api/store", "/api/directory", "/api/bbs", "/api/profiles", "/api/access",
                 "/api/files/volumes", "/api/projects", "/api/course", "/api/course/30", "/api/c64-program", "/api/vault", "/api/archive",
                 "/api/challenges", "/api/doctor/symptoms", "/api/community/share", "/docs", "/openapi.json", "/licenses-not-here"):
        code, _, _ = call(path)
        check(f"GET {path} -> {code}", code < 500)
    up = json.loads(call("/api/system/update/check", {})[1])
    check("updates never come from the open-source releases", up["packaged"] and not up["newer"] and not up["canApply"], up)
    tools = json.loads(call("/api/mcp/info")[1])
    check(f"agent tools available ({len(tools['tools'])})", len(tools["tools"]) > 40 and tools["stdio"] is None, tools["enabled"])
    code, out, _ = call("/api/command", {"text": "type HELLO"})
    check("a typed command works", code == 200, out[:300])
    one = urllib.request.Request(f"http://127.0.0.1:{port}/api/library/import?filename=smoke.prg", method="POST",
                                 data=b"\x01\x08\x0b\x08\x0a\x00\x80\x00\x00\x00")        # 10 END
    urllib.request.urlopen(one, timeout=20).close()
    code, out, _ = call("/api/c64-program/file", {"name": "Smoke"})
    check("the program for the C64 is built", code == 200 and out[:2] == b"\x01\x08", (code, out[:200]))
    code, out, _ = call("/api/projects/try", {"source": '10 PRINT "HI"', "language": "basic-v2"})
    check("a BASIC program runs in the test", code == 200 and b"HI" in out, (code, out[:200]))
    code, _, _ = call("/emulator/data/loader.js")
    check("no emulator inside", code == 404, code)
    lan = [s for s in subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True).stdout.splitlines()
           if f":{port} " in s and "LISTENING" in s]
    check("listens on this computer only", len(lan) == 1 and "127.0.0.1" in lan[0], lan)
    check("used its own database", (home / "data" / "c64console.db").is_file())
    time.sleep(max(0, arrived + 62 - time.time()))
    call("/api/collect/run", {})
    for _ in range(100):
        time.sleep(0.2)
        s = json.loads(call("/api/collect")[1])
        if not s["running"] and not s["c64"]["copying"]:
            break
    first = json.loads(call("/api/collect/activity")[1])["items"][:1]
    check("a new file reached the library and the C64's stick", bool(first) and first[0]["state"] == "done"
          and (first[0]["c64"] or {}).get("state") == "copied", (first, s["c64"], s["last"]))
    game = home / "Double Click (1987).prg"              # what Windows does with a double-click on a C64 file
    game.write_bytes(b"\x01\x08\x0b\x08" + line + b"\x99\x00\x00\x00")
    subprocess.run([*args, str(game)], env=env, timeout=90)
    titles = [g["title"] for g in json.loads(call("/api/library?limit=200")[1])["items"]]
    check("a file opened from Windows is in the library", any("Double Click" in t for t in titles), titles)
    again = subprocess.run(args, env=env, timeout=40)
    check("a second start does nothing", again.returncode == 0 and proc.poll() is None, again.returncode)
finally:
    t1 = time.time()
    q = subprocess.run([str(exe), "--quit", "--home", str(home)], timeout=60)
    try:
        proc.wait(5)
    except subprocess.TimeoutExpired:
        proc.kill()                          # only the copy started above
check(f"quit cleanly ({time.time() - t1:.1f} s)", q.returncode == 0 and proc.returncode == 0, (q.returncode, proc.returncode))
log = (home / "data" / "logs" / "app.log").read_text(errors="replace")
bad = [ln for ln in log.splitlines() if "Traceback" in ln or " ERROR " in ln or " failed: " in ln]
check("no errors in the log", not bad, bad[:5])
sys.exit(1 if failures else 0)
