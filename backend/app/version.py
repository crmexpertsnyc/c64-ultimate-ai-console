"""The console's version (keep in step with pyproject.toml; the update check compares against it)."""

import os

VERSION = "0.7.1"

# Set by the Windows installer edition (packaging/windows/launcher.py); a normal install leaves both unset.
APP_NAME = os.environ.get("C64_APP_NAME") or "C64 Ultimate AI Console"
PACKAGED = os.environ.get("C64_PACKAGED") == "1"
