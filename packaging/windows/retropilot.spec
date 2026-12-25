# PyInstaller build of the Windows app. Run through build.ps1, which sets the environment variables below.
import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules, copy_metadata

HERE = Path(SPECPATH)
ROOT = HERE.parents[1]
WORK = Path(os.environ["RP_WORK"])          # icons, web UI and licenses made by build.ps1
BACKEND = ROOT / "backend"

datas = [(str(WORK / "web"), "web"), (str(WORK / "app.ico"), "."), (str(BACKEND / "app" / "data"), "app/data")]
datas += copy_metadata("mcp")

a = Analysis(
    [str(HERE / "launcher.py")],
    pathex=[str(BACKEND)],
    datas=datas,
    # features.py and uvicorn load modules by name, so they are listed rather than discovered
    hiddenimports=collect_submodules("app") + collect_submodules("uvicorn") + collect_submodules("mcp.server"),
    # imageio_ffmpeg bundles a GPL ffmpeg; the emulator is left out of the web UI by build.ps1
    excludes=["imageio_ffmpeg", "pytest", "ruff", "pip", "setuptools", "psycopg", "PIL.ImageTk", "watchfiles"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="RetroPilot AI", console=False, icon=str(WORK / "app.ico"),
          version=str(WORK / "version.txt"), upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="RetroPilot AI", upx=False)
