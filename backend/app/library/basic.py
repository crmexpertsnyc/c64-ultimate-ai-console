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
NAMES_OF = {w: t for t, w in NAMES.items()}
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


def _operator(toks: list[int], i: int, word: str) -> bool:
    """FORI=ATOB and IFA=BORC=D: written tightly, but TO and OR are meant as commands."""
    begin = max((n for n in range(i) if toks[n] == 0x3A), default=-1) + 1
    compare = {NAMES_OF[c] for c in "<=>"}
    left, right = i - 1, i + 1
    while left >= begin and (65 <= toks[left] <= 90 or toks[left] in b"0123456789$%"):
        left -= 1
    while right < len(toks) and (65 <= toks[right] <= 90 or toks[right] in b"0123456789$%"):
        right += 1
    if word == "TO":
        return NAMES_OF["FOR"] in toks[begin:i] and NAMES_OF["="] in toks[begin:i]
    return left >= begin and toks[left] in compare and right < len(toks) and toks[right] in compare


def check(source: str) -> list[Problem]:
    lines, problems = _lines(source)
    if not lines and not problems:
        return [Problem(1, "The program is empty.")]
    numbers = {n for n, _, _ in lines}
    for number, row, code in lines:
        toks = _unquoted(code)
        text = "".join(NAMES.get(b, chr(b)) if b >= 0x80 else chr(b) for b in toks)
        for m in re.finditer(r"(?:GOTO|GO *TO|GOSUB|THEN|RUN) *(\d[\d ]*(?:, *\d[\d ]*)*)", text):
            for target in m[1].replace(" ", "").split(","):         # the C64 skips spaces inside a number too
                if int(target) not in numbers:
                    problems.append(Problem(row, f"Line {number} jumps to line {target}, which is not there."))
        if re.search(r"(?:GOTO|GO *TO|GOSUB) *(?::|$)", text):
            problems.append(Problem(row, f"Line {number}: GOTO and GOSUB need a line number."))
        if sum(1 for b in toks if b == 0x28 or NAMES.get(b, "").endswith("(")) != toks.count(0x29):
            problems.append(Problem(row, f"Line {number}: the brackets don't match."))
        for i, b in enumerate(toks):                # GOLD is GO and LD, TOTAL is TO and TAL
            first = i == 0 or toks[i - 1] in (0x3A, THEN)
            stray = b == NAMES_OF["GO"] and bytes(toks[i + 1:]).lstrip(b" ")[:1] != bytes([NAMES_OF["TO"]])
            named = i + 1 < len(toks) and 65 <= toks[i + 1] <= 90
            if named and (stray or (first and NAMES.get(b) in ("TO", "OR", "AND", "FN"))):
                rest = "".join(chr(x) for x in toks[i + 1:i + 6] if 65 <= x <= 90)
                problems.append(Problem(row, f"Line {number}: “{NAMES[b]}{rest}…” starts with the command {NAMES[b]}, "
                                             "so it can't be a name.", True))
        for i, b in enumerate(toks):                # a keyword glued to a name on its left: SCORE, TOTAL, BUTTON
            word = NAMES.get(b, "")
            if word.isalpha() and i and 65 <= toks[i - 1] <= 90 and word in ("OR", "ON", "TO", "IF", "FN", "GO", "AND", "NOT"):
                before = "".join(chr(x) for x in toks[max(0, i - 6):i] if 65 <= x <= 90)
                after = chr(toks[i + 1]) if i + 1 < len(toks) and 65 <= toks[i + 1] <= 90 else ""
                if (after or word in ("ON", "IF", "FN", "GO")) and not _operator(toks, i, word):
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


# ------------------------------------------------------------------ a PRG back to text
_CONTROL_NAMES = {v: k for k, v in CONTROLS.items() if v not in (13, 32)}


def show(b: int) -> str:
    """One PETSCII byte the way it is typed in the editor. ``_encode`` turns it into the same byte."""
    if b == 0x5C:
        return "£"
    if b == 0xFF:
        return "π"
    if 0x20 <= b <= 0x5F:
        return chr(b)
    return "{" + (_CONTROL_NAMES.get(b) or f"${b:02x}") + "}"


def _list_line(code: bytes) -> str:
    out, quoted, plain = [], False, False
    for b in code:
        if b == 0x22:
            quoted = not quoted
        if quoted or plain or b == 0x22:
            out.append(show(b))
            if plain and b == 0x3A and plain != "rem" and not quoted:
                plain = False
        elif b in NAMES:
            out.append(NAMES[b])
            plain = "rem" if b == REM_TOKEN else b == DATA_TOKEN
        else:
            out.append(show(b))
    return "".join(out)


def listing(prg: bytes) -> dict[str, Any]:
    """The text of a tokenized program. ``exact`` says if building the text gives the same bytes again."""
    if len(prg) < 5:
        raise ValueError("This file is too short to be a program.")
    base, at, rows, last = int.from_bytes(prg[:2], "little"), 2, [], -1
    if base & 0xFF != 1:
        raise ValueError(f"This is not a BASIC program: it loads at ${base:04X}.")
    while at + 1 < len(prg):
        if prg[at] == prg[at + 1] == 0:
            at += 2
            break
        end = prg.find(b"\0", at + 4)
        number = int.from_bytes(prg[at + 2:at + 4], "little")
        if end < 0 or number > MAX_LINE or number <= last or end - at > 260:
            if rows:
                raise ValueError(f"The program is damaged after line {last}.")
            raise ValueError("This is not a BASIC program.")
        rows.append(f"{number} {_list_line(prg[at + 4:end])}")
        at, last = end + 1, number
    if not rows:
        raise ValueError("There is no BASIC in this file.")
    source = "\n".join(rows) + "\n"
    extra = len(prg) - at
    try:
        exact = extra <= 0 and build(source)[2:] == prg[2:] and base == START
    except ValueError:
        exact = False
    return {"source": source, "exact": exact, "lines": len(rows), "machineCode": max(0, extra)}


# ------------------------------------------------------------------ renumbering
def _targets(text: str, change) -> str:  # noqa: ANN001
    """``text`` without its line number; every line number that a command refers to goes through ``change``."""
    out, i, quoted, data = [], 0, False, False
    low = text.upper()
    while i < len(text):
        ch = text[i]
        if ch == "{" and text.find("}", i) > 0:
            end = text.find("}", i) + 1
            out.append(text[i:end])
            i = end
            continue
        if ch == '"':
            quoted = not quoted
        elif not quoted:
            data = data and ch != ":"
            word = None if data else next((w for w in WORDS if low.startswith(w, i)), None)
            if word == "REM":
                out.append(text[i:])
                break
            if word:
                out.append(text[i:i + len(word)])
                i += len(word)
                data = word == "DATA"
                if word == "GO" and (m := re.match(r" *TO", low[i:])):
                    out.append(text[i:i + m.end()])
                    i, word = i + m.end(), "GOTO"
                if word in ("GOTO", "GOSUB", "THEN", "RUN", "LIST"):
                    after = {"LIST": r"[ \d,-]*", "GOTO": r"[ \d,]*", "GOSUB": r"[ \d,]*"}.get(word, r" *\d?[ \d]*")
                    m = re.match(after, text[i:])
                    out.append(re.sub(r"\d(?:[ \d]*\d)?", lambda n: change(int(n[0].replace(" ", ""))), m[0]))
                    i += m.end()
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def renumber(source: str, start: int = 10, step: int = 10) -> dict[str, Any]:
    """New line numbers, also behind GOTO, GOSUB, THEN, RUN, LIST and ON. References to lines that don't exist stay."""
    if not 0 <= start <= MAX_LINE or not 1 <= step <= 1000:
        raise ValueError("Start at a line from 0 to 63999, in steps of 1 to 1000.")
    lines, problems = _lines(source)
    bad = [p for p in problems if not p.warning]
    if bad:
        raise ValueError(f"Row {bad[0].row}: {bad[0].message}")
    new = {n: start + i * step for i, (n, _, _) in enumerate(lines)}
    if new and max(new.values()) > MAX_LINE:
        raise ValueError("Too many lines for these numbers. Use a smaller step.")
    rows, missing = source.splitlines(), []

    def change(n: int) -> str:
        if n not in new:
            missing.append(n)
        return str(new.get(n, n))
    out = []
    for n, row, _ in lines:
        m = re.match(r"\s*\d+(\s*)(.*?)\s*$", rows[row - 1])
        out.append(f"{new[n]}{m[1]}{_targets(m[2], change)}")
    return {"source": "\n".join(out) + "\n", "missing": sorted(set(missing))}


# ------------------------------------------------------------------ memory
FIXED = (("Zero page and system", 0x0000, 0x0400), ("Screen", 0x0400, 0x03E8), ("Sprite pointers", 0x07F8, 8),
         ("BASIC ROM", 0xA000, 0x2000), ("Video, sound and ports", 0xD000, 0x1000), ("KERNAL ROM", 0xE000, 0x2000))
FREE_IN_SYSTEM = (0x0334, 0x0400)                      # the tape buffer: free unless a tape is used


def memory_map(program: tuple[int, int] | None, blocks: list[dict[str, Any]]) -> dict[str, Any]:
    """Who uses which addresses, and every overlap by name. ``program`` is (start, bytes)."""
    areas = [{"name": n, "start": a, "end": a + size - 1, "fixed": True} for n, a, size in FIXED]
    if program and program[1] > 0:
        areas.append({"name": "Your program", "start": program[0], "end": program[0] + program[1] - 1, "fixed": False})
    areas += [{"name": str(b["name"]), "start": int(b["start"]), "end": int(b["start"]) + int(b["size"]) - 1, "fixed": False}
              for b in blocks]
    warnings = []
    for i, a in enumerate(areas):
        for b in areas[i + 1:]:
            if (a["fixed"] and b["fixed"]) or a["end"] < b["start"] or b["end"] < a["start"]:
                continue
            lo, hi = max(a["start"], b["start"]), min(a["end"], b["end"])
            if a["start"] == 0 and lo >= FREE_IN_SYSTEM[0] and hi < FREE_IN_SYSTEM[1]:
                continue
            if "ROM" in a["name"]:
                warnings.append(f"{b['name']} is under the {a['name']} (${lo:04X}-${hi:04X}): the C64 reads the ROM there.")
            else:
                warnings.append(f"{a['name']} and {b['name']} both use ${lo:04X}-${hi:04X}.")
        if a["end"] > 0xFFFF:
            warnings.append(f"{a['name']} goes past the end of memory.")
    top = next((a["end"] for a in areas if a["name"] == "Your program"), None)
    for a in areas:
        if top and program[0] == START and not a["fixed"] and a["name"] != "Your program" and top < a["start"] < 0xA000:
            warnings.append(f"{a['name']} is where BASIC keeps its variables. "
                            f"Put POKE 56,{a['start'] >> 8}:CLR in the first line.")
    return {"areas": sorted(areas, key=lambda a: a["start"]), "warnings": warnings}
