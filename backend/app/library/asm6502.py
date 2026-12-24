"""A small 6502 assembler, and a processor to try the result on. Both run here: no other program is ever started.

.basic              a BASIC line that starts the code with RUN
* = $C000           where the code goes
label:  LDA #$01    labels, $hex, %binary, 'c', + - * /, < (low byte), > (high byte)
.byte .word .text .fill
"""

from __future__ import annotations

import re
from typing import Any

MAX_ROWS, MAX_BYTES, MAX_STEPS = 5000, 0x8000, 200_000

# mnemonic: {mode: opcode}
_T = """ADC im69 zp65 zx75 ab6D ax7D ay79 ix61 iy71|AND im29 zp25 zx35 ab2D ax3D ay39 ix21 iy31|ASL ac0A zp06 zx16 ab0E ax1E
BCC re90|BCS reB0|BEQ reF0|BIT zp24 ab2C|BMI re30|BNE reD0|BPL re10|BRK no00|BVC re50|BVS re70|CLC no18|CLD noD8
CLI no58|CLV noB8|CMP imC9 zpC5 zxD5 abCD axDD ayD9 ixC1 iyD1|CPX imE0 zpE4 abEC|CPY imC0 zpC4 abCC
DEC zpC6 zxD6 abCE axDE|DEX noCA|DEY no88|EOR im49 zp45 zx55 ab4D ax5D ay59 ix41 iy51|INC zpE6 zxF6 abEE axFE
INX noE8|INY noC8|JMP ab4C in6C|JSR ab20|LDA imA9 zpA5 zxB5 abAD axBD ayB9 ixA1 iyB1|LDX imA2 zpA6 zyB6 abAE ayBE
LDY imA0 zpA4 zxB4 abAC axBC|LSR ac4A zp46 zx56 ab4E ax5E|NOP noEA|ORA im09 zp05 zx15 ab0D ax1D ay19 ix01 iy11
PHA no48|PHP no08|PLA no68|PLP no28|ROL ac2A zp26 zx36 ab2E ax3E|ROR ac6A zp66 zx76 ab6E ax7E|RTI no40|RTS no60
SBC imE9 zpE5 zxF5 abED axFD ayF9 ixE1 iyF1|SEC no38|SED noF8|SEI no78|STA zp85 zx95 ab8D ax9D ay99 ix81 iy91
STX zp86 zy96 ab8E|STY zp84 zx94 ab8C|TAX noAA|TAY noA8|TSX noBA|TXA no8A|TXS no9A|TYA no98"""
OPS = {part.split()[0]: {m[:2]: int(m[2:], 16) for m in part.split()[1:]} for part in re.split(r"[|\n]", _T)}
SIZE = {"no": 1, "ac": 1, "im": 2, "zp": 2, "zx": 2, "zy": 2, "ix": 2, "iy": 2, "re": 2, "ab": 3, "ax": 3, "ay": 3, "in": 3}
WIDE = {"zp": "ab", "zx": "ax", "zy": "ay"}
BY_CODE = {code: (name, mode) for name, modes in OPS.items() for mode, code in modes.items()}


class AsmError(ValueError):
    pass


def _value(text: str, names: dict[str, int], here: int) -> int | None:
    """An expression, or None when it uses a name that is not known yet."""
    toks = re.findall(r"\$[0-9a-fA-F]+|%[01]+|\d+|'.'?|[A-Za-z_][\w.]*|[-+*/()<>]|\S", text)
    pos, unknown = 0, False

    def atom() -> int:
        nonlocal pos, unknown
        if pos >= len(toks):
            raise AsmError("A value is missing.")
        t = toks[pos]
        pos += 1
        if t == "(":
            v = add()
            if pos >= len(toks) or toks[pos] != ")":
                raise AsmError("A closing bracket is missing.")
            pos += 1
            return v
        if t == "-":
            return -atom()
        if t == "<":
            return atom() & 0xFF
        if t == ">":
            return atom() >> 8 & 0xFF
        if t == "*":
            return here
        if t[0] == "$" and len(t) > 1:
            return int(t[1:], 16)
        if t[0] == "%" and len(t) > 1:
            return int(t[1:], 2)
        if t.isdigit():
            return int(t)
        if t[0] == "'" and len(t) > 1:
            return ord(t[1].upper())
        if re.match(r"[A-Za-z_]", t):
            if t.lower() not in names:
                unknown = True
                return 0
            return names[t.lower()]
        raise AsmError(f"“{t}” can't be used in a value.")

    def mul() -> int:
        nonlocal pos
        v = atom()
        while pos < len(toks) and toks[pos] in "*/":
            op = toks[pos]
            pos += 1
            w = atom()
            if op == "/" and not w and not unknown:
                raise AsmError("Division by zero.")
            v = v * w if op == "*" else v // (w or 1)
        return v

    def add() -> int:
        nonlocal pos
        v = mul()
        while pos < len(toks) and toks[pos] in "+-":
            op = toks[pos]
            pos += 1
            v = v + mul() if op == "+" else v - mul()
        return v

    out = add()
    if pos < len(toks):
        raise AsmError(f"“{toks[pos]}” was not expected here.")
    return None if unknown else out


def _operand(arg: str) -> tuple[str, str]:
    """(mode family, expression)"""
    a = arg.strip()
    if not a:
        return "no", ""
    if a.lower() == "a":
        return "ac", ""
    if a[0] == "#":
        return "im", a[1:]
    if m := re.fullmatch(r"\((.+?)\s*,\s*[xX]\s*\)", a):
        return "ix", m[1]
    if m := re.fullmatch(r"\((.+)\)\s*,\s*[yY]", a):
        return "iy", m[1]
    if m := re.fullmatch(r"(.+?)\s*,\s*([xXyY])", a):
        return "z" + m[2].lower(), m[1]
    if re.fullmatch(r"\([^()]+\)", a):
        return "in", a[1:-1]
    return "zp", a


def _split(text: str) -> list[str]:
    """Parts between commas that are not inside quotes."""
    return [p.strip() for p in re.findall(r'(?:"[^"]*"|[^,"])+', text)]


def _comment(line: str) -> str:
    return re.match(r"""(?:"[^"]*"|'.'?|[^;"'])*""", line)[0]


def assemble(source: str) -> dict[str, Any]:
    """{prg, start, size, symbols, problems}. ``prg`` is None as soon as there is one problem."""
    rows = source.splitlines()
    if len(rows) > MAX_ROWS:
        return {
            "prg": None,
            "start": 0,
            "size": 0,
            "symbols": {},
            "problems": [{"row": MAX_ROWS, "message": f"At most {MAX_ROWS} rows.", "warning": False}],
        }
    names: dict[str, int] = {}
    chosen: dict[int, str] = {}
    problems: dict[int, str] = {}
    memory: dict[int, int] = {}

    def one_pass(last: bool) -> None:
        at, origin = 0xC000, None
        memory.clear()

        def put(values: list[int]) -> None:
            nonlocal at
            for v in values:
                if at > 0xFFFF:
                    raise AsmError("The code goes past the end of memory.")
                if last and at in memory:
                    raise AsmError(f"${at:04X} is filled twice.")
                memory[at] = v & 0xFF
                at += 1
            if len(memory) > MAX_BYTES:
                raise AsmError("The program is too large.")

        def value(text: str, low: int = -128, high: int = 0xFFFF) -> int | None:
            v = _value(text, names, at)
            if v is None and last:
                name = next(t for t in re.findall(r"(?<![$%\w])[A-Za-z_][\w.]*", text) if t.lower() not in names)
                raise AsmError(f"“{name}” is not defined.")
            if v is not None and not low <= v <= high:
                raise AsmError(f"{v} does not fit here.")
            return v

        for row, line in enumerate(rows, 1):
            text = _comment(line).strip()
            try:
                if m := re.match(r"([A-Za-z_]\w*)\s*=\s*(.+)", text):
                    v = value(m[2])
                    if v is not None:
                        if not last and m[1].lower() in names:
                            raise AsmError(f"“{m[1]}” is defined twice.")
                        names[m[1].lower()] = v
                    continue
                if m := re.match(r"([A-Za-z_]\w*):\s*", text):
                    if not last and m[1].lower() in names:
                        raise AsmError(f"“{m[1]}” is defined twice.")
                    names[m[1].lower()] = at
                    text = text[m.end() :]
                if not text:
                    continue
                if m := re.match(r"(?:\*\s*=|\.org\b)\s*(.+)", text, re.I):
                    v = value(m[1], 0)
                    if v is None:
                        raise AsmError("The start address must be known here.")
                    at = v
                    origin = at if origin is None else origin
                    continue
                word, _, arg = text.partition(" ")
                word, arg = word.lower(), arg.strip()
                if word == ".basic":
                    if memory:
                        raise AsmError(".basic must come first.")
                    at = 0x0801
                    put([0x0B, 0x08, 10, 0, 0x9E, *b"2061", 0, 0, 0])
                elif word == ".byte":
                    put([0 if (v := value(p, -128, 255)) is None else v for p in _split(arg)])
                elif word == ".word":
                    for p in _split(arg):
                        v = value(p) or 0
                        put([v, v >> 8])
                elif word == ".text":
                    for p in _split(arg):
                        if len(p) < 2 or p[0] != '"' or p[-1] != '"':
                            raise AsmError('.text needs text in quotes, for example .text "HELLO"')
                        from .basic import _encode

                        put(list(_encode(p[1:-1])))
                elif word == ".fill":
                    parts = _split(arg)
                    n = value(parts[0], 0, MAX_BYTES) if parts else None
                    if n is None:
                        raise AsmError("The number of bytes must be known here.")
                    put([(value(parts[1], -128, 255) or 0) if len(parts) > 1 else 0] * n)
                elif word.upper() in OPS:
                    modes = OPS[word.upper()]
                    mode, expr = _operand(arg)
                    if mode == "no" and "ac" in modes:
                        mode = "ac"
                    if "re" in modes and mode == "zp":
                        mode = "re"
                    v = 0
                    if expr:
                        limit = (-128, 255) if mode in ("im", "ix", "iy") else (0, 0xFFFF)
                        v = value(expr, *limit)
                    if mode in WIDE:
                        if not last:
                            small = v is not None and v < 256 and mode in modes
                            chosen[row] = mode if small else WIDE[mode]
                        mode = chosen.get(row, WIDE[mode])
                    if mode not in modes:
                        raise AsmError(f"{word.upper()} can't be used this way.")
                    v = v or 0
                    if mode == "re":
                        v = v - at - 2 if last else 0
                        if not -128 <= v <= 127:
                            raise AsmError("This branch is too far. Use JMP for long distances.")
                    size = SIZE[mode]
                    put([modes[mode], *([v] if size == 2 else [v, v >> 8] if size == 3 else [])])
                else:
                    raise AsmError(f"“{word}” is not a 6502 instruction.")
            except (AsmError, ValueError) as exc:
                problems.setdefault(row, str(exc))

    one_pass(False)
    if not problems:
        one_pass(True)
    out = [{"row": r, "message": m, "warning": False} for r, m in sorted(problems.items())]
    if not memory and not out:
        out = [{"row": 1, "message": "The program is empty.", "warning": False}]
    if out:
        return {"prg": None, "start": 0, "size": 0, "symbols": names, "problems": out}
    lo, hi = min(memory), max(memory)
    if hi - lo >= MAX_BYTES:
        return {
            "prg": None,
            "start": lo,
            "size": 0,
            "symbols": names,
            "problems": [{"row": 1, "message": "The parts are too far apart for one file.", "warning": False}],
        }
    body = bytes(memory.get(a, 0) for a in range(lo, hi + 1))
    return {"prg": lo.to_bytes(2, "little") + body, "start": lo, "size": len(body), "symbols": names, "problems": []}


# ------------------------------------------------------------------ trying it
def run(memory: bytearray, start: int, steps: int = MAX_STEPS, rom: dict[int, Any] | None = None) -> dict[str, Any]:
    """Runs until the last RTS or BRK. CHROUT ($FFD2) is the only ROM routine; anything else in ROM stops it.

    ``rom`` stands in for more ROM routines: address -> function(a), which returns the new A or None to stop."""
    a = x = y = 0
    sp, c, z, n, v, d, irq = 0xFF, 0, 0, 0, 0, 0, 0
    pc, out, depth = start, bytearray(), 0

    def stop(why: str) -> dict[str, Any]:
        return {"a": a, "x": x, "y": y, "carry": c, "output": bytes(out), "stopped": why, "pc": pc}

    def push(value: int) -> None:
        nonlocal sp
        memory[0x100 + sp] = value & 0xFF
        sp = (sp - 1) & 0xFF

    def pull() -> int:
        nonlocal sp
        sp = (sp + 1) & 0xFF
        return memory[0x100 + sp]

    def flags() -> int:
        return n << 7 | v << 6 | 0x30 | d << 3 | irq << 2 | z << 1 | c

    for _ in range(steps):
        op = BY_CODE.get(memory[pc])
        if op is None:
            return stop(f"unknown instruction at ${pc:04X}")
        name, mode = op
        size = SIZE[mode]
        arg = memory[(pc + 1) & 0xFFFF] | (memory[(pc + 2) & 0xFFFF] << 8 if size == 3 else 0)
        nxt = (pc + size) & 0xFFFF
        addr = {
            "zp": arg,
            "ab": arg,
            "zx": (arg + x) & 0xFF,
            "zy": (arg + y) & 0xFF,
            "ax": (arg + x) & 0xFFFF,
            "ay": (arg + y) & 0xFFFF,
        }.get(mode, 0)
        if mode == "ix":
            p = (arg + x) & 0xFF
            addr = memory[p] | memory[(p + 1) & 0xFF] << 8
        elif mode == "iy":
            addr = (memory[arg] | memory[(arg + 1) & 0xFF] << 8) + y & 0xFFFF
        elif mode == "in":
            addr = memory[arg] | memory[(arg & 0xFF00) | (arg + 1 & 0xFF)] << 8
        elif mode == "re":
            addr = (nxt + (arg - 256 if arg > 127 else arg)) & 0xFFFF
        val = arg if mode == "im" else a if mode == "ac" else memory[addr]
        res = None
        if name in ("LDA", "LDX", "LDY"):
            res = val
            a, x, y = (res, x, y) if name == "LDA" else (a, res, y) if name == "LDX" else (a, x, res)
        elif name in ("STA", "STX", "STY"):
            memory[addr] = {"STA": a, "STX": x, "STY": y}[name]
        elif name in ("AND", "ORA", "EOR"):
            res = a = a & val if name == "AND" else a | val if name == "ORA" else a ^ val
        elif name in ("ADC", "SBC"):
            if d:
                return stop("decimal mode is not supported here")
            w = val if name == "ADC" else val ^ 0xFF
            total = a + w + c
            v = int(bool(~(a ^ w) & (a ^ total) & 0x80))
            c, res = int(total > 0xFF), total & 0xFF
            a = res
        elif name in ("CMP", "CPX", "CPY"):
            r = {"CMP": a, "CPX": x, "CPY": y}[name]
            c, res = int(r >= val), (r - val) & 0xFF
        elif name in ("INC", "DEC"):
            res = memory[addr] = (val + (1 if name == "INC" else -1)) & 0xFF
        elif name in ("INX", "DEX"):
            res = x = (x + (1 if name == "INX" else -1)) & 0xFF
        elif name in ("INY", "DEY"):
            res = y = (y + (1 if name == "INY" else -1)) & 0xFF
        elif name in ("ASL", "LSR", "ROL", "ROR"):
            old = c
            if name in ("ASL", "ROL"):
                c, res = val >> 7, (val << 1 | (old if name == "ROL" else 0)) & 0xFF
            else:
                c, res = val & 1, val >> 1 | (old << 7 if name == "ROR" else 0)
            if mode == "ac":
                a = res
            else:
                memory[addr] = res
        elif name in ("TAX", "TAY", "TXA", "TYA", "TSX", "TXS"):
            got = {"TA": a, "TX": x, "TY": y, "TS": sp}[name[:2]]
            if name == "TXS":
                sp = x
            else:
                res = got
                if name[2] == "A":
                    a = got
                elif name[2] == "X":
                    x = got
                else:
                    y = got
        elif name == "BIT":
            z, n, v = int(not a & val), val >> 7, val >> 6 & 1
        elif mode == "re":
            if {"BCC": not c, "BCS": c, "BEQ": z, "BNE": not z, "BMI": n, "BPL": not n, "BVC": not v, "BVS": v}[name]:
                nxt = addr
        elif name == "JMP":
            nxt = addr
        elif name == "JSR":
            if rom and addr in rom:
                got = rom[addr](a)
                if got is None:
                    return stop("ended")
                res = a = got
            elif addr == 0xFFD2:
                out.append(a)
            elif addr >= 0xE000 or 0xA000 <= addr < 0xC000:
                return stop(f"the ROM routine ${addr:04X} is not there")
            else:
                push((pc + 2) >> 8)
                push(pc + 2)
                nxt, depth = addr, depth + 1
        elif name == "RTS":
            if depth == 0:
                return stop("rts")
            lo = pull()
            nxt, depth = ((lo | pull() << 8) + 1) & 0xFFFF, depth - 1
        elif name == "BRK":
            return stop("brk")
        elif name == "PHA":
            push(a)
        elif name == "PLA":
            res = a = pull()
        elif name == "PHP":
            push(flags())
        elif name in ("PLP", "RTI"):
            f = pull()
            n, v, d, irq, z, c = f >> 7, f >> 6 & 1, f >> 3 & 1, f >> 2 & 1, f >> 1 & 1, f & 1
            if name == "RTI":
                nxt = pull() | pull() << 8
        elif name in ("CLC", "SEC"):
            c = int(name == "SEC")
        elif name in ("CLD", "SED"):
            d = int(name == "SED")
        elif name in ("CLI", "SEI"):
            irq = int(name == "SEI")
        elif name == "CLV":
            v = 0
        if res is not None:
            z, n = int(res == 0), res >> 7
        pc = nxt
    return stop("too long")
