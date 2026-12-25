"""Builds the program that shows your games on the C64 itself (source: app/data/c64client.asm).

The same list always gives the same bytes. ``python -m app.library.c64client FILE`` builds an example that can't start games.
"""

from __future__ import annotations

import hashlib
import sys
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any

from .asm6502 import assemble

SOURCE = Path(__file__).resolve().parents[1] / "data" / "c64client.asm"
MOST, RECENT, RECORD, HEAD = 250, 20, 96, 44
BOX, BOX_SIZE, MAGIC = 0x033C, 18, b"RPLT\x01"
END = 0x9FFF  # below the BASIC ROM: 38 KB from $0801


class ClientError(ValueError):
    pass


@lru_cache(maxsize=1)
def code() -> tuple[bytes, dict[str, int]]:
    out = assemble(SOURCE.read_text(encoding="ascii"))
    if out["problems"]:
        raise ClientError(f"row {out['problems'][0]['row']}: {out['problems'][0]['message']}")
    return out["prg"], out["symbols"]


def plain(text: Any, width: int) -> bytes:
    """Capital letters the C64 has, padded with spaces, ending in 0."""
    s = unicodedata.normalize("NFKD", str(text or "")).upper()
    s = "".join(ch if " " <= ch <= "Z" else "" if unicodedata.combining(ch) else " " for ch in s)
    return " ".join(s.split())[: width - 1].ljust(width - 1).encode("ascii") + b"\0"


def build(games: list[dict[str, Any]], recent: list[int], made: str, key: bytes | None = None) -> bytes:
    """``games``: {title, line1, line2, favorite}; ``recent``: their positions, last played first."""
    if len(games) > MOST:
        raise ClientError(f"At most {MOST} games fit in this program.")
    prg, names = code()
    if key is not None and len(key) != 8:
        raise ClientError("the key has 8 bytes")
    recent = [n for n in recent if 0 <= n < len(games)][:RECENT]
    first = 0 if any(g.get("favorite") for g in games) else 1 if recent else 2
    head = (key or bytes(8)) + bytes([key is not None, first, len(games), len(recent)]) + bytes(recent).ljust(RECENT, b"\0")
    head += plain(made, 12)
    if len(head) != HEAD or len(prg) - 2 + 0x0801 != names["data"]:
        raise ClientError("the program and its data do not fit together")
    rows = b"".join(
        bytes([bool(g.get("favorite"))]) + plain(g["title"], 31) + plain(g.get("line1"), 32) + plain(g.get("line2"), 32)
        for g in games
    )
    out = prg + head + rows
    if len(out) - 2 + 0x0801 > END:
        raise ClientError("the program does not fit in the memory of the C64")
    return out


def budget(prg: bytes) -> dict[str, int]:
    return {
        "code": len(code()[0]) - 2,
        "list": len(prg) - len(code()[0]),
        "end": 0x0801 + len(prg) - 2,
        "free": END - (0x0801 + len(prg) - 2),
    }


def read_box(data: bytes) -> dict[str, Any] | None:
    """The note the program leaves in the tape buffer, or None when it is not there or damaged."""
    if len(data) < BOX_SIZE or not data.startswith(MAGIC):
        return None
    asks = data[13] == 1
    if asks and data[14] ^ data[15] ^ data[16] ^ 0xA5 != data[17]:
        return None
    return {"key": data[5:13], "asks": asks, "number": data[14] << 8 | data[15], "game": data[16]}


if __name__ == "__main__":
    example = [
        {"title": f"Example game {n}", "line1": "Made up, 1987", "line2": "1 player, port 2", "favorite": n % 3 == 0}
        for n in range(40)
    ]
    made_prg = build(example, [3, 1], "EXAMPLE")
    Path(sys.argv[1]).write_bytes(made_prg)
    print(f"{len(made_prg)} bytes, ends at ${budget(made_prg)['end']:04X}, sha256 {hashlib.sha256(made_prg).hexdigest()}")
