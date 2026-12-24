"""Commodore BASIC V2: text to a PRG, exactly the same bytes every time.

Works like the C64's own editor: keywords become one-byte tokens wherever they appear outside quotes, REM and DATA. That
is also why a name such as SCORE can't be used (it contains OR); ``check`` says so before the C64 does.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

START = 0x0801
MAX_LINE = 63999
# ROM order matters: PRINT# before PRINT, GOTO before GO.
_ROM = ("END FOR NEXT DATA INPUT# INPUT DIM READ LET GOTO RUN IF RESTORE GOSUB RETURN REM STOP ON WAIT LOAD SAVE VERIFY DEF "
         "POKE PRINT# PRINT CONT LIST CLR CMD SYS OPEN CLOSE GET NEW TAB( TO FN SPC( THEN NOT STEP + - * / ^ AND OR > = < SGN "
        "INT ABS USR FRE POS SQR RND LOG EXP COS SIN TAN ATN PEEK LEN STR$ VAL ASC CHR$ LEFT$ RIGHT$ MID$ GO")
WORDS = _ROM.split()
TOKENS = [(w.encode(), 0x80 + i) for i, w in enumerate(WORDS)]
NAMES = {0x80 + i: w for i, w in enumerate(WORDS)}
CONTROLS = {"clr": 147, "home": 19, "up": 145, "down": 17, "left": 157, "right": 29, "rvon": 18, "rvof": 146, "inst": 148,
            "del": 20, "blk": 144, "wht": 5, "red": 28, "cyn": 159, "pur": 156, "grn": 30, "blu": 31, "yel": 158, "orng": 129,
            "brn": 149, "lred": 150, "gry1": 151, "gry2": 152, "lgrn": 153, "lblu": 154, "gry3": 155, "f1": 133, "f3": 134,
            "f5": 135, "f7": 136, "space": 32, "return": 13}
DATA_TOKEN, REM_TOKEN, GOTO, GOSUB, THEN, RUN = 0x83, 0x8F, 0x89, 0x8D, 0xA7, 0x8A


@dataclass
class Problem:
    row: int                            # line in the editor, from 1
    message: str
    warning: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"row": self.row, "message": self.message, "warning": self.warning}


def _char(ch: str) -> int:
    """One typed character as PETSCII. Small and capital letters are both the C64's normal (upper-case) letters."""
    if "a" <= ch <= "z":
        return ord(ch) - 32
    special = {"π": 0xFF, "£": 0x5C, "↑": 0x5E, "←": 0x5F}
    if ch in special:
        return special[ch]
    if 32 <= ord(ch) <= 95 and ch != "\\":
        return ord(ch)
    raise ValueError(f"The C64 has no character “{ch}”.")


def _encode(text: str) -> bytes:
    """PETSCII with {clr}, {red}, {$93} style control codes."""
    out, i = bytearray(), 0
    while i < len(text):
        if text[i] == "{":
            end = text.find("}", i)
            name = text[i + 1:end].lower() if end > 0 else ""
            m = re.fullmatch(r"\$([0-9a-f]{2})", name)
            if m and m[1] != "00":
                out.append(int(m[1], 16))
            elif name in CONTROLS:
                out.append(CONTROLS[name])
            else:
                raise ValueError(f"“{{{name}}}” is not a known control code.")
            i = end + 1
        else:
            out.append(_char(text[i]))
            i += 1
    return bytes(out)


def tokenize(text: str) -> bytes:
    raw, out, i = _encode(text), bytearray(), 0
    quoted = data = False
    while i < len(raw):
        b = raw[i]
        if b == 0x22:
            quoted = not quoted
        elif not quoted:
            if b == 0x3A:
                data = False
            elif not data:
                if b == 0x3F:                       # ? is PRINT
                    out.append(0x99)
                    i += 1
                    continue
                hit = next(((w, t) for w, t in TOKENS if raw.startswith(w, i)), None)
                if hit:
                    out.append(hit[1])
                    i += len(hit[0])
                    if hit[1] == REM_TOKEN:
                        return bytes(out) + raw[i:]
                    data = hit[1] == DATA_TOKEN
                    continue
        out.append(b)
        i += 1
    return bytes(out)


def _lines(source: str) -> tuple[list[tuple[int, int, bytes]], list[Problem]]:
    lines, problems, seen, last = [], [], {}, -1
    for row, text in enumerate(source.splitlines(), 1):
        if not text.strip():
            continue
        m = re.match(r"\s*(\d+)\s*(.*?)\s*$", text)
        if not m:
            problems.append(Problem(row, "Every line needs a number, for example 10 PRINT \"HELLO\"."))
            continue
        number = int(m[1])
        if number > MAX_LINE:
            problems.append(Problem(row, f"Line numbers go up to {MAX_LINE}."))
            continue
        if not m[2]:
            problems.append(Problem(row, f"Line {number} is empty."))
            continue
        if number in seen:
            problems.append(Problem(row, f"Line {number} is already used in row {seen[number]}."))
            continue
        if number < last:
            problems.append(Problem(row, f"Line {number} comes after {last}; it is put in order.", True))
        seen[number], last = row, max(last, number)
        if len(m[2]) + len(m[1]) > 80:
            problems.append(Problem(row, f"Line {number} is longer than 80 characters: it runs, but a C64 can't edit it.", True))
        try:
            code = tokenize(m[2])
        except ValueError as exc:
            problems.append(Problem(row, str(exc)))
            continue
        if len(code) > 250:
            problems.append(Problem(row, f"Line {number} is too long."))
            continue
        lines.append((number, row, code))
    return sorted(lines), problems


def _unquoted(code: bytes) -> list[int]:
    """Token stream without strings, DATA and REM text."""
    out: list[int] = []
    quoted = data = False
    for b in code:
        if b == 0x22:
            quoted = not quoted
        elif not quoted:
            data = data and b != 0x3A
            if not data:
                out.append(b)
            if b == REM_TOKEN:
                break
            data = data or b == DATA_TOKEN
    return out


def check(source: str) -> list[Problem]:
    lines, problems = _lines(source)
    if not lines and not problems:
        return [Problem(1, "The program is empty.")]
    numbers = {n for n, _, _ in lines}
    for number, row, code in lines:
        toks = _unquoted(code)
        text = "".join(NAMES.get(b, chr(b)) if b >= 0x80 else chr(b) for b in toks)
        for m in re.finditer(r"(?:GOTO|GO TO|GOSUB|THEN|RUN)\s*(\d+(?:\s*,\s*\d+)*)", text):
            for target in re.findall(r"\d+", m[1]):
                if int(target) not in numbers:
                    problems.append(Problem(row, f"Line {number} jumps to line {target}, which is not there."))
        if sum(1 for b in toks if b == 0x28 or NAMES.get(b, "").endswith("(")) != toks.count(0x29):
            problems.append(Problem(row, f"Line {number}: the brackets don't match."))
        for i, b in enumerate(toks):                # a keyword glued to a name on its left: SCORE, TOTAL, BUTTON
            word = NAMES.get(b, "")
            if word.isalpha() and i and 65 <= toks[i - 1] <= 90 and word in ("OR", "ON", "TO", "IF", "FN", "GO", "AND", "NOT"):
                before = "".join(chr(x) for x in toks[max(0, i - 6):i] if 65 <= x <= 90)
                after = chr(toks[i + 1]) if i + 1 < len(toks) and 65 <= toks[i + 1] <= 90 else ""
                if after or word in ("ON", "IF", "FN", "GO"):
                    problems.append(Problem(row, f"Line {number}: “{before}{word}{after}…” contains the command {word}, "
                                                 "so it can't be a name.", True))
    return sorted(problems, key=lambda p: p.row)


def build(source: str) -> bytes:
    """The PRG, or ValueError when ``check`` has something that is not just a warning."""
    bad = [p for p in check(source) if not p.warning]
    if bad:
        raise ValueError(f"Row {bad[0].row}: {bad[0].message}")
    out, at = bytearray(START.to_bytes(2, "little")), START
    for number, _, code in _lines(source)[0]:
        at += len(code) + 5
        out += at.to_bytes(2, "little") + number.to_bytes(2, "little") + code + b"\0"
    if at > 0xA000 - 2:
        raise ValueError("The program is too large for BASIC memory (38911 bytes).")
    return bytes(out + b"\0\0")
