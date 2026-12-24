"""Build step: turn the built web UI into the RetroPilot AI edition and write icons, version info and licenses.

    python prepare.py <work folder> <version>

Run with the Python that has the app's dependencies: the license list is made from what is really installed there.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from importlib.metadata import distributions
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

NAME = "RetroPilot AI"
ROOT = Path(__file__).resolve().parents[2]
# Tools used to build, or left out of the app on purpose (see retropilot.spec)
NOT_SHIPPED = {"pyinstaller-hooks-contrib", "altgraph", "pefile", "pip", "setuptools", "imageio-ffmpeg", "watchfiles",
               "pywin32-ctypes", "c64-ai-console", "packaging"}
LICENSE_FILE = re.compile(r"(licen[sc]e|copying|notice|authors)", re.I)
NPM = ["react", "react-dom", "scheduler", "react-router", "react-router-dom", "cookie", "set-cookie-parser", "@xterm/xterm"]


def icon(size: int) -> Image.Image:
    """Placeholder artwork, drawn here so nothing borrowed ships."""
    big = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    d.rounded_rectangle((16, 16, 496, 496), 96, fill=(24, 34, 56))
    d.ellipse((106, 86, 406, 386), outline=(64, 210, 190), width=26)
    d.polygon([(256, 128), (316, 300), (256, 262), (196, 300)], fill=(255, 176, 64))
    d.text((256, 440), "RP", font=ImageFont.load_default(72), fill=(235, 240, 250), anchor="mm")
    return big.resize((size, size), Image.LANCZOS)


def web(work: Path) -> None:
    dist = work / "web"
    shutil.rmtree(dist / "emulator" / "data", ignore_errors=True)       # GPL player, VICE core and the C64 ROMs
    (dist / "emulator" / "play.html").unlink(missing_ok=True)
    left = [p for p in dist.rglob("*") if p.is_file() and re.search(r"vice|emulatorjs|\.(wasm|rom)$", p.name, re.I)]
    if left:
        raise SystemExit(f"emulator files are still in the web UI: {left[:3]}")
    page = dist / "index.html"
    html = page.read_text(encoding="utf-8")
    html, n = re.subn(r"<title>.*?</title>", f"<title>{NAME}</title>", html)
    html, m = re.subn(r'(apple-mobile-web-app-title" content=")[^"]*', rf"\g<1>{NAME}", html)
    if (n, m) != (1, 1):
        raise SystemExit("index.html changed: the product name was not set")
    page.write_text(html, encoding="utf-8")
    man = dist / "manifest.json"
    doc = json.loads(man.read_text(encoding="utf-8"))
    doc.update(name=NAME, short_name=NAME, description="Play and control your Commodore 64 Ultimate from any screen.",
               shortcuts=[s for s in doc.get("shortcuts", []) if s.get("url") != "/emulate"])
    man.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    for name, size in (("icon-192", 192), ("icon-512", 512), ("icon-maskable-512", 512), ("apple-touch-icon", 180)):
        icon(size).save(dist / "icons" / f"{name}.png")
    (dist / "favicon.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512"><rect x="16" y="16" width="480" height="480" rx="96" '
        'fill="#182238"/><circle cx="256" cy="236" r="137" fill="none" stroke="#40d2be" stroke-width="26"/>'
        '<path d="M256 128l60 172-60-38-60 38z" fill="#ffb040"/></svg>', encoding="utf-8")


def licenses(work: Path) -> None:
    out = work / "licenses"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    index = [f"{NAME} includes the following open-source software. Each license text is in this folder.", ""]
    missing = []

    def add(name: str, version: str, label: str, files: list[Path]) -> None:
        index.append(f"- {name} {version}: {label or 'see its license file'}")
        if not files:
            missing.append(name)
        for i, f in enumerate(files):
            safe = re.sub(r"[^\w.-]+", "_", name)
            shutil.copyfile(f, out / f"{safe}{'' if i == 0 else f'-{i + 1}'}.txt")

    shutil.copyfile(ROOT / "LICENSE", out / "c64-ultimate-ai-console.txt")
    index.append("- C64 Ultimate AI Console: MIT")
    base = Path(sys.base_prefix)
    add("Python", sys.version.split()[0], "PSF License", [p for p in [base / "LICENSE.txt"] if p.is_file()])
    add("Tcl-Tk", "8.6", "TCL/TK License", sorted(base.glob("tcl/tk8*/license.terms"))[:1])
    for d in sorted(distributions(), key=lambda d: d.metadata["Name"].lower()):
        name = d.metadata["Name"]
        if name.lower() in NOT_SHIPPED:
            continue
        files = [Path(d.locate_file(f)) for f in d.files or []
                 if LICENSE_FILE.search(f.name) and ".dist-info" in str(f) and f.suffix not in (".py", ".pyc")]
        label = d.metadata.get("License-Expression") or (d.metadata.get("License") or "").strip().split("\n")[0][:60]
        if not label:
            label = "; ".join(c.split("::")[-1].strip() for c in d.metadata.get_all("Classifier") or [] if "License" in c)
        if name.lower() == "pyinstaller":
            label += " (its bootloader exception allows any license for the packaged app)"
        add(name, d.version, label, [f for f in files if f.is_file()])
    for name in NPM:
        pkg = ROOT / "frontend" / "node_modules" / name
        if not (pkg / "package.json").is_file():
            continue
        meta = json.loads((pkg / "package.json").read_text(encoding="utf-8"))
        add(name, meta["version"], str(meta.get("license", "")), [p for p in pkg.iterdir() if LICENSE_FILE.match(p.name)][:1])
    index += ["- Unscii font (viznut): public domain", "",
              "Commodore and C64 Ultimate are trademarks of their owners. This product is not affiliated with them."]
    (out / "README.txt").write_text("\n".join(index) + "\n", encoding="utf-8")
    print(f"licenses: {len(index) - 5} components;", f"no text for {', '.join(missing)}" if missing else "all with text")


def version_info(work: Path, version: str) -> None:
    nums = ", ".join((version.split(".") + ["0"] * 4)[:4])
    strings = {"FileDescription": NAME, "ProductName": NAME, "FileVersion": version, "ProductVersion": version,
               "OriginalFilename": f"{NAME}.exe"}
    items = ", ".join(f"StringStruct({k!r}, {v!r})" for k, v in strings.items())
    (work / "version.txt").write_text(
        f"VSVersionInfo(ffi=FixedFileInfo(filevers=({nums}), prodvers=({nums})), kids=[StringFileInfo([StringTable("
        f"'040904B0', [{items}])]), VarFileInfo([VarStruct('Translation', [1033, 1200])])])\n", encoding="utf-8")


if __name__ == "__main__":
    work_dir = Path(sys.argv[1])
    web(work_dir)
    icon(256).save(work_dir / "app.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    version_info(work_dir, sys.argv[2])
    licenses(work_dir)
