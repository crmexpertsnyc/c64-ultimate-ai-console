"""File types by what can use them."""

# What the in-browser VICE emulator (EmulatorJS vice_x64sc) can start.
EMULATOR_FORMATS = {"d64", "d71", "d81", "g64", "x64", "t64", "tap", "prg", "p00", "crt"}
# Disk images (several of them form one multi-disk bundle for the emulator).
DISK_FORMATS = {"d64", "d71", "d81", "g64", "x64"}


def browser_playable(fmt: str | None, category: str | None = None) -> bool:
    return bool(fmt) and fmt.lower() in EMULATOR_FORMATS and category != "music"


# File types each device starts, as this app sends them. One table: the start, the card list and the library filter use it.
FITS: dict[str, set[str]] = {
    "c64u": {"prg", "crt", "sid", "mod", "t64", "p00", "d64", "d71", "d81", "g64", "g71"},
    "teensyrom": {"prg", "crt", "sid", "p00"},          # what a TeensyROM starts by itself
    "browser": EMULATOR_FORMATS,
}
NAMES = {"prg": "program", "crt": "cartridge", "sid": "music", "mod": "music (Amiga)", "t64": "tape archive",
         "p00": "program (PC64)",
         "tap": "tape recording", "d64": "disk (1541)", "d71": "disk (1571)", "d81": "disk (1581)", "g64": "disk (1541, raw)",
         "g71": "disk (1571, raw)", "x64": "disk (old emulators)"}


def fits_table() -> list[dict]:
    """Every type the library accepts and where it starts."""
    return [{"format": f, "name": n, **{d: f in some for d, some in FITS.items()}} for f, n in NAMES.items()]
