"""Runs simple BASIC V2 programs on this PC to check an exercise. Text, sums, memory and joystick values; no graphics chip.

This is not the C64: it is a quick test with a step limit. The browser emulator is there for the real thing.
"""

from __future__ import annotations

import math
import re
from typing import Any

from . import asm6502
from .basic import _encode, build, check

MAX_STEPS = 60_000
_WORDS = (
    "RESTORE",
    "RETURN",
    "GOSUB",
    "INPUT",
    "PRINT",
    "LEFT$",
    "RIGHT$",
    "NEXT",
    "DATA",
    "READ",
    "GOTO",
    "STOP",
    "THEN",
    "STEP",
    "POKE",
    "PEEK",
    "CHR$",
    "STR$",
    "MID$",
    "WAIT",
    "TAB(",
    "SPC(",
    "DIM",
    "LET",
    "RUN",
    "REM",
    "END",
    "FOR",
    "CLR",
    "GET",
    "SYS",
    "SGN",
    "INT",
    "ABS",
    "SQR",
    "RND",
    "LOG",
    "EXP",
    "COS",
    "SIN",
    "TAN",
    "ATN",
    "LEN",
    "VAL",
    "ASC",
    "POS",
    "FRE",
    "USR",
    "AND",
    "NOT",
    "DEF",
    "TO",
    "FN",
    "OR",
    "ON",
    "IF",
    "GO",
)


class BasicError(Exception):
    pass


class _Stop(Exception):
    pass


def _tokens(code: str) -> list[str]:
    """A line as words, split the way the C64 does: commands first, wherever they stand."""
    out, i = [], 0
    while i < len(code):
        ch = code[i]
        if ch == " ":
            i += 1
        elif ch == '"':
            end = code.find('"', i + 1)
            end = len(code) if end < 0 else end
            out.append(code[i:end] + '"')
            i = end + 1
        elif m := re.match(r"\d[\d ]*(?:\.[\d ]*)?(?:E[+-]?\d+)?|\.\d+", code[i:]):
            out.append(m[0].replace(" ", ""))
            i += m.end()
        elif word := next((w for w in _WORDS if code.startswith(w, i)), None):
            i += len(word)
            if word in ("REM", "DATA"):
                end = len(code) if word == "REM" else _data_end(code, i)
                out += [word, code[i:end]]
                i = end
            elif word == "GO" and (m := re.match(r" *TO", code[i:])):
                out.append("GOTO")
                i += m.end()
            else:
                out.append(word)
        elif ch.isalpha():
            j = i + 1
            while j < len(code) and code[j].isalnum() and not any(code.startswith(w, j) for w in _WORDS):
                j += 1
            name = code[i:j][:2]
            if j < len(code) and code[j] in "$%":
                name += code[j]
                j += 1
            out.append(name)
            i = j
        elif code[i : i + 2] in ("<=", ">=", "<>", "=<", "=>", "><"):
            out.append({"=<": "<=", "=>": ">=", "><": "<>"}.get(code[i : i + 2], code[i : i + 2]))
            i += 2
        else:
            out.append("PRINT" if ch == "?" else ch)
            i += 1
    return out


def _data_end(code: str, i: int) -> int:
    quoted = False
    for j in range(i, len(code)):
        if code[j] == '"':
            quoted = not quoted
        elif code[j] == ":" and not quoted:
            return j
    return len(code)


def _num(v: float) -> str:
    if v == int(v) and abs(v) < 1e9:
        text = str(int(v))
    else:
        text = f"{v:.9g}".upper().replace("0.", ".", 1) if 0.01 <= abs(v) < 1e9 else f"{v:.9G}"
    return text if v < 0 else " " + text


class Machine:
    def __init__(self, source: str, inputs: list[str] | None = None, memory: dict[int, int] | None = None):
        bad = [p for p in check(source) if not p.warning]
        if bad:
            raise BasicError(f"Row {bad[0].row}: {bad[0].message}")
        self.lines: list[tuple[int, list[str]]] = []
        for row in source.splitlines():
            if m := re.match(r"\s*(\d+)\s*(.*?)\s*$", row):
                raw = _encode(m[2]).decode("latin-1")
                self.lines.append((int(m[1]), _tokens(raw)))
        self.lines.sort(key=lambda x: x[0])
        self.index = {n: i for i, (n, _) in enumerate(self.lines)}
        self.mem = bytearray(65536)
        for a, v in {53280: 14, 53281: 6, 646: 14, 56320: 127, 56321: 255, 1: 55, 56334: 1, 53272: 21, **(memory or {})}.items():
            self.mem[a] = v
        program = build(source)
        self.mem[0x801 : 0x801 + len(program) - 2] = program[2:]
        self.inputs, self.out = list(inputs or []), bytearray()
        self.vars: dict[str, Any] = {}
        self.arrays: dict[str, tuple[list[int], dict[tuple[int, ...], Any]]] = {}
        self.fns: dict[str, tuple[str, list[str]]] = {}
        self.data = [
            self._item(x) for _, t in self.lines for i, x in enumerate(t[1:], 1) if t[i - 1] == "DATA" for x in _split_data(x)
        ]
        self.data_at = 0
        self.stack: list[tuple[Any, ...]] = []
        self.pokes: list[tuple[int, int]] = []
        self.steps, self.seed, self.col, self.stopped = 0, 0.5, 0, "end"

    @staticmethod
    def _item(x: str) -> str:
        return x[1:].rstrip('"') if x.startswith('"') else x

    # ------------------------------------------------------------- running
    def run(self) -> dict[str, Any]:
        self.li, self.ti = 0, 0
        try:
            while self.li < len(self.lines):
                self.t = self.lines[self.li][1]
                if self.ti >= len(self.t):
                    self.li, self.ti = self.li + 1, 0
                    continue
                if self.t[self.ti] == ":":
                    self.ti += 1
                    continue
                self.steps += 1
                if self.steps > MAX_STEPS:
                    self.stopped = "still running"
                    break
                self.statement()
        except _Stop:
            pass
        except (BasicError, ZeroDivisionError, OverflowError, ValueError, IndexError, TypeError) as exc:
            text = (
                str(exc)
                if isinstance(exc, BasicError)
                else {"ZeroDivisionError": "DIVISION BY ZERO", "OverflowError": "OVERFLOW", "TypeError": "TYPE MISMATCH"}.get(
                    type(exc).__name__, "ILLEGAL QUANTITY" if isinstance(exc, ValueError) else "SYNTAX"
                )
            )
            line = self.lines[min(self.li, len(self.lines) - 1)][0]
            self.stopped = f"?{text} ERROR IN {line}"
        return {"output": self.text(), "stopped": self.stopped, "memory": self.mem, "pokes": self.pokes, "vars": self.vars}

    def text(self) -> str:
        return "".join("\n" if b == 13 else chr(b) if 32 <= b < 96 else "" for b in self.out)

    def peek(self) -> str:
        return self.t[self.ti] if self.ti < len(self.t) else ""

    def next(self) -> str:
        w = self.peek()
        self.ti += 1
        return w

    def want(self, w: str) -> None:
        if self.next() != w:
            raise BasicError("SYNTAX")

    def jump(self, n: int) -> None:
        if n not in self.index:
            raise BasicError("UNDEF'D STATEMENT")
        self.li, self.ti = self.index[n], 0

    def ended(self) -> bool:
        return self.peek() in ("", ":")

    def skip_line(self) -> None:
        self.li, self.ti = self.li + 1, 0

    def statement(self) -> None:
        w = self.next()
        fn = getattr(self, "do_" + w.lower(), None) if w.isalpha() and len(w) > 1 else None
        if fn:
            fn()
        elif w and w[0].isalpha():
            self.ti -= 1
            self.do_let()
        else:
            raise BasicError("SYNTAX")

    # ------------------------------------------------------------- statements
    def do_rem(self) -> None:
        self.skip_line()

    def do_data(self) -> None:
        self.ti += 1

    def do_let(self) -> None:
        put = self.target()
        self.want("=")
        put(self.expr())

    def target(self):  # noqa: ANN202
        name = self.next()
        if not name or not name[0].isalpha() or name in _WORDS:
            raise BasicError("SYNTAX")
        key = self.subscript(name) if self.peek() == "(" else None

        def put(v: Any) -> None:
            if isinstance(v, str) != name.endswith("$"):
                raise BasicError("TYPE MISMATCH")
            if name.endswith("%"):
                v = math.floor(v)
            if key is None:
                self.vars[name] = v
            else:
                self.arrays[name][1][key] = v

        return put

    def subscript(self, name: str) -> tuple[int, ...]:
        self.want("(")
        idx = [int(self.number())]
        while self.peek() == ",":
            self.ti += 1
            idx.append(int(self.number()))
        self.want(")")
        dims = self.arrays.setdefault(name, ([10] * len(idx), {}))[0]
        if len(dims) != len(idx) or any(not 0 <= i <= d for i, d in zip(idx, dims, strict=False)):
            raise BasicError("BAD SUBSCRIPT")
        return tuple(idx)

    def do_dim(self) -> None:
        while True:
            name = self.next()
            if name in self.arrays:
                raise BasicError("REDIM'D ARRAY")
            self.want("(")
            dims = [int(self.number())]
            while self.peek() == ",":
                self.ti += 1
                dims.append(int(self.number()))
            self.want(")")
            self.arrays[name] = (dims, {})
            if self.peek() != ",":
                return
            self.ti += 1

    def put_text(self, raw: str) -> None:
        for b in raw.encode("latin-1", "replace"):
            self.out.append(b)
            self.col = 0 if b in (13, 147, 19) else self.col + (32 <= b < 128 or b >= 160)
        if len(self.out) > 50_000:
            self.stopped = "still running"
            raise _Stop

    def do_print(self) -> None:
        newline = True
        while not self.ended():
            w = self.peek()
            newline = False
            if w == ";":
                self.ti += 1
            elif w == ",":
                self.ti += 1
                self.put_text(" " * (10 - self.col % 10))
            elif w in ("TAB(", "SPC("):
                self.ti += 1
                n = int(self.number())
                self.want(")")
                self.put_text(" " * (max(0, n - self.col) if w == "TAB(" else n))
            else:
                v = self.expr()
                self.put_text(v if isinstance(v, str) else _num(v) + " ")
                newline = True
        if newline:
            self.put_text("\r")

    def do_if(self) -> None:
        v = self.expr()
        w = self.peek()
        if w not in ("THEN", "GOTO"):
            raise BasicError("SYNTAX")
        if not v:
            self.skip_line()
            return
        self.ti += 1
        if self.peek().isdigit():
            self.jump(int(self.next()))

    def do_goto(self) -> None:
        self.jump(int(self.next() or 0))

    def do_gosub(self) -> None:
        n = int(self.next() or 0)
        self.stack.append(("sub", self.li, self.ti))
        if len(self.stack) > 24:
            raise BasicError("OUT OF MEMORY")
        self.jump(n)

    def do_return(self) -> None:
        while self.stack:
            top = self.stack.pop()
            if top[0] == "sub":
                self.li, self.ti = top[1], top[2]
                return
        raise BasicError("RETURN WITHOUT GOSUB")

    def do_on(self) -> None:
        n, kind = int(self.number()), self.next()
        targets = [int(self.next() or 0)]
        while self.peek() == ",":
            self.ti += 1
            targets.append(int(self.next() or 0))
        if 1 <= n <= len(targets):
            if kind == "GOSUB":
                self.stack.append(("sub", self.li, self.ti))
            self.jump(targets[n - 1])

    def do_for(self) -> None:
        name = self.next()
        self.want("=")
        self.vars[name] = self.number()
        self.want("TO")
        limit, step = self.number(), 1.0
        if self.peek() == "STEP":
            self.ti += 1
            step = self.number()
        self.stack = [s for s in self.stack if not (s[0] == "for" and s[1] == name)]
        self.stack.append(("for", name, limit, step, self.li, self.ti))

    def do_next(self) -> None:
        names = []
        while not self.ended():
            names.append(self.next())
            if self.peek() == ",":
                self.ti += 1
        for name in names or [None]:
            while self.stack and self.stack[-1][0] == "for" and name not in (None, self.stack[-1][1]):
                self.stack.pop()
            if not self.stack or self.stack[-1][0] != "for":
                raise BasicError("NEXT WITHOUT FOR")
            _, var, limit, step, li, ti = self.stack[-1]
            self.vars[var] += step
            if (self.vars[var] <= limit) if step >= 0 else (self.vars[var] >= limit):
                self.li, self.ti = li, ti
                return
            self.stack.pop()

    def do_read(self) -> None:
        while True:
            name = self.peek()
            put = self.target()
            if self.data_at >= len(self.data):
                raise BasicError("OUT OF DATA")
            raw = self.data[self.data_at]
            self.data_at += 1
            put(raw if name.endswith("$") else float(raw.strip() or 0))
            if self.peek() != ",":
                return
            self.ti += 1

    def do_restore(self) -> None:
        self.data_at = 0

    def do_input(self) -> None:
        if self.peek().startswith('"'):
            self.put_text(self.next()[1:-1])
            self.want(";")
        self.put_text("? ")
        given: list[str] = []
        while True:
            name = self.peek()
            put = self.target()
            if not given:
                if not self.inputs:
                    self.stopped = "waiting for input"
                    raise _Stop
                given = self.inputs.pop(0).upper().split(",")
            put(given.pop(0) if name.endswith("$") else float(given.pop(0)))
            if self.peek() != ",":
                break
            self.ti += 1
        self.put_text("\r")

    def do_get(self) -> None:
        name = self.peek()
        put = self.target()
        key = self.inputs.pop(0).upper()[:1] if self.inputs else ""
        put(key if name.endswith("$") else float(key or 0))

    def do_poke(self) -> None:
        a = self.number()
        self.want(",")
        v = self.number()
        if not 0 <= a <= 65535 or not 0 <= v <= 255:
            raise BasicError("ILLEGAL QUANTITY")
        self.mem[int(a)] = int(v)
        self.pokes.append((int(a), int(v)))

    def do_sys(self) -> None:
        got = asm6502.run(self.mem, int(self.number()))
        self.put_text(got["output"].decode("latin-1"))
        if got["stopped"] not in ("rts",):
            raise BasicError("MACHINE CODE STOPPED: " + got["stopped"].upper())

    def do_wait(self) -> None:
        self.number()
        while self.peek() == ",":
            self.ti += 1
            self.number()

    def do_def(self) -> None:
        self.want("FN")
        name = self.next()
        self.want("(")
        arg = self.next()
        self.want(")")
        self.want("=")
        start = self.ti
        while not self.ended():
            self.ti += 1
        self.fns[name] = (arg, self.t[start : self.ti])

    def do_clr(self) -> None:
        self.vars, self.arrays, self.stack = {}, {}, []

    def do_end(self) -> None:
        raise _Stop

    def do_stop(self) -> None:
        self.stopped = "stopped"
        raise _Stop

    # ------------------------------------------------------------- values
    def number(self) -> float:
        v = self.expr()
        if isinstance(v, str):
            raise BasicError("TYPE MISMATCH")
        return v

    def expr(self, level: int = 0) -> Any:
        if level == 0:  # OR
            v = self.expr(1)
            while self.peek() == "OR":
                self.ti += 1
                v = float(int(v) | int(self.expr(1)))
            return v
        if level == 1:  # AND
            v = self.expr(2)
            while self.peek() == "AND":
                self.ti += 1
                v = float(int(v) & int(self.expr(2)))
            return v
        if level == 2:  # NOT
            if self.peek() == "NOT":
                self.ti += 1
                return float(~int(self.expr(2)))
            return self.expr(3)
        if level == 3:
            v = self.expr(4)
            while self.peek() in ("=", "<", ">", "<=", ">=", "<>"):
                op, w = self.next(), self.expr(4)
                if isinstance(v, str) != isinstance(w, str):
                    raise BasicError("TYPE MISMATCH")
                hit = {"=": v == w, "<": v < w, ">": v > w, "<=": v <= w, ">=": v >= w, "<>": v != w}[op]
                v = -1.0 if hit else 0.0
            return v
        if level == 4:
            v = self.expr(5)
            while self.peek() in ("+", "-"):
                op, w = self.next(), self.expr(5)
                v = v + w if op == "+" else v - w
            return v
        if level == 5:
            v = self.expr(6)
            while self.peek() in ("*", "/"):
                op, w = self.next(), self.expr(6)
                v = v * w if op == "*" else v / w
            return v
        if level == 6:
            if self.peek() in ("-", "+"):
                return -self.expr(6) if self.next() == "-" else self.expr(6)
            v = self.atom()
            while self.peek() == "^":
                self.ti += 1
                v = v ** (-self.atom() if self.peek() == "-" and self.next() else self.atom())
            return v
        raise BasicError("SYNTAX")

    def args(self, n: int, least: int | None = None) -> list[Any]:
        self.want("(")
        out = [self.expr()]
        while self.peek() == ",":
            self.ti += 1
            out.append(self.expr())
        self.want(")")
        if not (n if least is None else least) <= len(out) <= n:
            raise BasicError("SYNTAX")
        return out

    def atom(self) -> Any:
        w = self.next()
        if not w:
            raise BasicError("SYNTAX")
        if w[0] == '"':
            return w[1:-1]
        if w[0].isdigit() or w[0] == ".":
            return float(w)
        if w == "(":
            v = self.expr()
            self.want(")")
            return v
        if w == "\xff":
            return math.pi
        if w in ("LEFT$", "RIGHT$", "MID$"):
            a = self.args(3 if w == "MID$" else 2, 2)
            n = int(a[1])
            if w == "LEFT$":
                return a[0][:n]
            if w == "RIGHT$":
                return a[0][-n:] if n else ""
            return a[0][n - 1 :] if len(a) == 2 else a[0][n - 1 : n - 1 + int(a[2])]
        if w == "FN":
            name = self.next()
            if name not in self.fns:
                raise BasicError("UNDEF'D FUNCTION")
            arg, body = self.fns[name]
            value = self.args(1)[0]
            keep, t, ti = self.vars.get(arg), self.t, self.ti
            self.vars[arg], self.t, self.ti = value, body, 0
            v = self.expr()
            self.t, self.ti = t, ti
            self.vars[arg] = 0.0 if keep is None else keep
            return v
        if w in _WORDS:
            a = self.args(1)[0]
            if (w in ("LEN", "VAL", "ASC")) != isinstance(a, str) and w not in ("FRE", "POS"):
                raise BasicError("TYPE MISMATCH")
            return self.function(w, a)
        if w[0].isalpha():
            empty: Any = "" if w.endswith("$") else 0.0
            if self.peek() == "(":
                key = self.subscript(w)
                return self.arrays[w][1].get(key, empty)
            return self.vars.get(w, empty)
        raise BasicError("SYNTAX")

    def function(self, w: str, a: Any) -> Any:
        if w == "PEEK":
            return float(self.mem[int(a)])
        if w == "RND":
            self.seed = (self.seed * 16807 + 0.1234567) % 1 if a > 0 else abs(math.sin(a)) if a < 0 else self.seed
            return self.seed
        if w == "VAL":
            m = re.match(r" *[+-]? *\d*\.?\d*(?:E[+-]?\d+)?", a)
            try:
                return float(m[0].replace(" ", "")) if m else 0.0
            except ValueError:
                return 0.0
        if w == "ASC":
            if not a:
                raise BasicError("ILLEGAL QUANTITY")
            return float(ord(a[0]))
        simple = {
            "CHR$": lambda: chr(int(a)) if 0 <= a < 256 else [][0],
            "STR$": lambda: _num(a),
            "LEN": lambda: float(len(a)),
            "INT": lambda: float(math.floor(a)),
            "ABS": lambda: abs(a),
            "SGN": lambda: float((a > 0) - (a < 0)),
            "SQR": lambda: math.sqrt(a),
            "LOG": lambda: math.log(a),
            "EXP": lambda: math.exp(a),
            "COS": lambda: math.cos(a),
            "SIN": lambda: math.sin(a),
            "TAN": lambda: math.tan(a),
            "ATN": lambda: math.atan(a),
            "POS": lambda: float(self.col),
            "FRE": lambda: 30000.0,
        }
        if w not in simple:
            raise BasicError("SYNTAX")
        return simple[w]()


def _split_data(text: str) -> list[str]:
    return [p.strip(" ") for p in re.findall(r'(?:"[^"]*"?|[^,"])+|(?<=,)(?=,|$)|^(?=,)', text)] or [""]


def run(source: str, inputs: list[str] | None = None, memory: dict[int, int] | None = None) -> dict[str, Any]:
    """{output, stopped, memory, pokes, vars}. ``stopped`` is end, stopped, still running, waiting for input, or the error."""
    try:
        return Machine(source, inputs, memory).run()
    except BasicError as exc:
        return {"output": "", "stopped": str(exc), "memory": bytearray(65536), "pokes": [], "vars": {}}
