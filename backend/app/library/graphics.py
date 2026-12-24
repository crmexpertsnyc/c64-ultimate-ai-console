"""Sprites, characters and screens drawn in the Studio, written out as BASIC lines. Nothing is sent anywhere."""

from __future__ import annotations

from typing import Any

from .basic import show

COLOR_CODES = [
    "blk",
    "wht",
    "red",
    "cyn",
    "pur",
    "grn",
    "blu",
    "yel",
    "orng",
    "brn",
    "lred",
    "gry1",
    "gry2",
    "lgrn",
    "lblu",
    "gry3",
]
SPRITE_AT = 832  # the tape buffer, sprite block 13
CHARS_AT = 0x3000


def _numbers(values: Any, count: int, top: int, what: str) -> list[int]:
    if not isinstance(values, list) or len(values) != count or not all(type(v) is int and 0 <= v <= top for v in values):
        raise ValueError(f"{what} needs {count} values from 0 to {top}.")
    return values


def _data(values: list[int]) -> list[str]:
    rows, row = [], ""
    for v in values:
        if len(row) + len(str(v)) > 60:
            rows.append("DATA " + row)
            row = ""
        row += ("," if row else "") + str(v)
    return [*rows, "DATA " + row]


def _number(lines: list[str], first: int, step: int = 10) -> str:
    if first < 0 or first + step * (len(lines) - 1) > 63999:
        raise ValueError("The line numbers would go past 63999. Renumber the program first.")
    return "".join(f"{first + i * step} {text}\n" for i, text in enumerate(lines))


def sprite(data: dict[str, Any], first: int) -> dict[str, Any]:
    px = _numbers(data.get("bytes"), 63, 255, "A sprite")
    color, c1, c2 = _numbers(data.get("colors"), 3, 15, "The colors")
    multi = bool(data.get("multicolor"))
    lines = [
        "REM SPRITE",
        f"FOR I=0 TO 62:READ A:POKE {SPRITE_AT}+I,A:NEXT I",
        "V=53248:POKE 2040,13",
        "POKE V,160:POKE V+1,120:POKE V+16,PEEK(V+16) AND 254",
        f"POKE V+39,{color}",
    ]
    lines.append(f"POKE V+28,PEEK(V+28) OR 1:POKE V+37,{c1}:POKE V+38,{c2}" if multi else "POKE V+28,PEEK(V+28) AND 254")
    lines += ["POKE V+21,PEEK(V+21) OR 1", *_data(px)]
    return {"source": _number(lines, first), "block": {"name": "Sprite", "start": SPRITE_AT, "size": 63}}


def characters(data: dict[str, Any], first: int) -> dict[str, Any]:
    chars = data.get("chars")
    if not isinstance(chars, list) or not 1 <= len(chars) <= 64:
        raise ValueError("Draw 1 to 64 characters.")
    values, seen = [], set()
    for ch in chars:
        code = ch.get("code") if isinstance(ch, dict) else None
        if type(code) is not int or not 0 <= code <= 255 or code in seen:
            raise ValueError("Every character needs its own screen code from 0 to 255.")
        seen.add(code)
        values += [code, *_numbers(ch.get("bytes"), 8, 255, "A character")]
    lines = [
        "REM CHARACTERS",
        f"POKE 52,{CHARS_AT >> 8}:POKE 56,{CHARS_AT >> 8}:CLR",
        "POKE 56334,PEEK(56334) AND 254:POKE 1,PEEK(1) AND 251",
        f"FOR I=0 TO 2047:POKE {CHARS_AT}+I,PEEK(53248+I):NEXT I",
        "POKE 1,PEEK(1) OR 4:POKE 56334,PEEK(56334) OR 1",
        f"FOR N=1 TO {len(chars)}:READ C:FOR I=0 TO 7:READ A:POKE {CHARS_AT}+C*8+I,A:NEXT I,N",
        "POKE 53272,(PEEK(53272) AND 240) OR 12",
        *_data(values),
    ]
    return {"source": _number(lines, first), "block": {"name": "Characters", "start": CHARS_AT, "size": 2048}}


def petscii_of(code: int) -> int:
    """The PETSCII byte that prints a screen code (0-127)."""
    return code + 64 if code < 32 else code if code < 64 else code + 128 if code < 96 else code + 64


def screen(data: dict[str, Any], first: int) -> dict[str, Any]:
    codes, colors = _numbers(data.get("chars"), 1000, 255, "A screen"), _numbers(data.get("colors"), 1000, 15, "The colors")
    border, back = _numbers(data.get("frame"), 2, 15, "Border and background")
    lines = ["REM SCREEN", f"POKE 53280,{border}:POKE 53281,{back}", 'PRINT "{clr}";']
    color, reverse = -1, False
    for y in range(25):
        width = 39 if y == 24 else 40  # printing in the last corner would scroll the screen
        parts, text = [], ""

        def close(parts: list[str] = parts) -> None:
            nonlocal text
            if text:
                parts.append(f'PRINT "{text}";')
                text = ""

        for x in range(width):
            i = y * 40 + x
            if colors[i] != color:
                color = colors[i]
                text += "{" + COLOR_CODES[color] + "}"
            if (codes[i] >= 128) != reverse:
                reverse = codes[i] >= 128
                text += "{rvon}" if reverse else "{rvof}"
            b = petscii_of(codes[i] & 127)
            if b == 0x22:  # a quote would switch the C64 to quote mode
                close()
                parts.append("PRINT CHR$(34);:POKE 212,0")
            else:
                text += show(b)
            if len(text) > 48:
                close()
        close()
        lines += parts
    lines += [f"POKE 2023,{codes[999]}:POKE 56295,{colors[999]}", 'GET K$:IF K$="" THEN ' + str(first + 10 * len(lines) + 10)]
    return {"source": _number(lines, first), "block": None}


KINDS = {"sprite": sprite, "characters": characters, "screen": screen}


def export(kind: str, data: dict[str, Any], first: int) -> dict[str, Any]:
    if kind not in KINDS:
        raise ValueError("There is no such editor.")
    return KINDS[kind](data, first)
