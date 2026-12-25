"""The text of a PDF, page by page, without another program or library.

Reads ordinary PDFs whose text is stored as text. A scan has only pictures: then there is no text, and the caller says
so. The file is untrusted: sizes, counts and depth have limits, and nothing in it is ever run or opened.
"""

from __future__ import annotations

import re
import zlib

MAX_STREAM = 8 * 1024 * 1024
MAX_TOTAL = 60 * 1024 * 1024
MAX_PAGES = 600
_OBJ = re.compile(rb"(?<!\d)(\d{1,7})\s+\d{1,5}\s+obj\b")
_REF = re.compile(rb"(\d{1,7})\s+\d{1,5}\s+R\b")
_TOKEN = re.compile(
    rb"\((?:\\.|[^\\()]|\((?:\\.|[^\\()])*\))*\)|<[0-9A-Fa-f\s]*>|\[|\]|/[^\s/<>\[\]()]+|[-+]?\d*\.?\d+|[A-Za-z'\"*]+", re.S
)
_ESC = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"", b"f": b""}


class PdfError(ValueError):
    pass


class _Pdf:
    def __init__(self, data: bytes):
        self.left = MAX_TOTAL
        self.objs: dict[int, bytes] = {}
        starts = [(int(m[1]), m.end()) for m in _OBJ.finditer(data)][:200_000]
        ends = [m.start() for m in _OBJ.finditer(data)][1:200_000] + [len(data)]
        for (n, a), b in zip(starts, ends, strict=False):
            self.objs[n] = data[a:b]
        for n in list(self.objs):
            if b"/ObjStm" in self.objs[n][:600]:
                self._unpack(self.objs[n])

    def _unpack(self, body: bytes) -> None:
        count, first = self.number(body, b"N"), self.number(body, b"First")
        data = self.stream(body)
        head = [int(x) for x in re.findall(rb"\d+", data[:first])][: 2 * min(count, 50_000)]
        pairs = list(zip(head[::2], head[1::2], strict=False))
        for i, (n, at) in enumerate(pairs):
            end = pairs[i + 1][1] if i + 1 < len(pairs) else len(data) - first
            self.objs.setdefault(n, data[first + at : first + end])

    @staticmethod
    def number(body: bytes, key: bytes) -> int:
        m = re.search(rb"/" + key + rb"\s+(\d{1,9})", body)
        return int(m[1]) if m else 0

    def stream(self, body: bytes) -> bytes:
        m = re.search(rb"stream\r?\n", body)
        if not m:
            return b""
        raw = body[m.end() : body.rfind(b"endstream")]
        head = body[: m.start()]
        if b"/FlateDecode" in head:
            d = zlib.decompressobj()
            try:
                raw = d.decompress(raw, min(MAX_STREAM, max(self.left, 1)))
            except zlib.error:
                return b""
        elif b"/Filter" in head and not re.search(rb"/Filter\s*\[\s*\]", head):
            return b""  # pictures and rare packings
        raw = raw[:MAX_STREAM]
        self.left -= len(raw)
        if self.left <= 0:
            raise PdfError("This PDF is too large when unpacked.")
        return raw

    def refs(self, body: bytes, key: bytes) -> list[int]:
        m = re.search(rb"/" + key + rb"\s*(\[[^\]]*\]|\d+\s+\d+\s+R)", body)
        return [int(x) for x in _REF.findall(m[1])] if m else []

    def pages(self) -> list[bytes]:
        root = next((o for o in self.objs.values() if re.search(rb"/Type\s*/Catalog\b", o)), b"")
        out: list[bytes] = []
        seen: set[int] = set()

        def walk(n: int, depth: int) -> None:
            if n in seen or depth > 40 or len(out) >= MAX_PAGES:
                return
            seen.add(n)
            body = self.objs.get(n, b"")
            if re.search(rb"/Type\s*/Page\b(?!s)", body):
                out.append(body)
            for kid in self.refs(body, b"Kids"):
                walk(kid, depth + 1)

        for n in self.refs(root, b"Pages"):
            walk(n, 0)
        return out or [o for o in self.objs.values() if re.search(rb"/Type\s*/Page\b(?!s)", o)][:MAX_PAGES]

    def cmap(self, font: int) -> tuple[int, dict[int, str]] | None:
        refs = self.refs(self.objs.get(font, b""), b"ToUnicode")
        if not refs:
            return None
        t = self.stream(self.objs.get(refs[0], b""))
        out: dict[int, str] = {}
        width = 1

        def text(h: bytes) -> str:
            return bytes.fromhex(re.sub(rb"\s", b"", h).decode().ljust(4, "0")).decode("utf-16-be", "ignore")

        for block in re.findall(rb"beginbfchar(.*?)endbfchar", t, re.S):
            for a, b in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f\s]+)>", block):
                width = max(width, len(a) // 2)
                out[int(a, 16)] = text(b)
        for block in re.findall(rb"beginbfrange(.*?)endbfrange", t, re.S):
            for a, b, c in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
                width = max(width, len(a) // 2)
                base = text(c)
                for i in range(min(int(b, 16) - int(a, 16), 5000) + 1):
                    if base:
                        out[int(a, 16) + i] = base[:-1] + chr(min(ord(base[-1]) + i, 0xFFFF))
        return width, out

    def page_text(self, page: bytes) -> str:
        res = page
        for n in self.refs(page, b"Resources")[:1]:
            res = self.objs.get(n, b"") + page
        fonts: dict[bytes, int] = {}
        m = re.search(rb"/Font\s*(<<.*?>>|\d+\s+\d+\s+R)", res, re.S)
        if m:
            body = m[1] if m[1].startswith(b"<<") else self.objs.get(int(m[1].split()[0]), b"")
            fonts = {k: int(v) for k, v in re.findall(rb"(/[^\s/<>\[\]()]+)\s+(\d{1,7})\s+\d+\s+R", body)}
        maps = {k: self.cmap(v) for k, v in list(fonts.items())[:60]}
        data = b"\n".join(self.stream(self.objs.get(n, b"")) for n in self.refs(page, b"Contents")[:50])
        out: list[str] = []
        stack: list[bytes] = []
        now: tuple[int, dict[int, str]] | None = None

        def show(raw: bytes) -> str:
            if raw.startswith(b"<"):
                h = re.sub(rb"\s", b"", raw[1:-1])
                b = bytes.fromhex((h + b"0" * (len(h) % 2)).decode())
            else:
                b = re.sub(
                    rb"\\([0-7]{1,3}|.)",
                    lambda x: bytes([int(x[1], 8) & 255]) if x[1][:1].isdigit() and x[1][:1] < b"8" else _ESC.get(x[1], x[1]),
                    raw[1:-1],
                    flags=re.S,
                )
            if now is None:
                return b.decode("cp1252", "ignore")
            w, table = now
            return "".join(table.get(int.from_bytes(b[i : i + w], "big"), "") for i in range(0, len(b), w))

        for tok in _TOKEN.findall(data):
            c = tok[:1]
            if c in b"(<[]/" or c.isdigit() or c in b"+-.":
                stack.append(tok)
                if len(stack) > 5000:
                    stack = stack[-100:]
                continue
            if tok == b"Tf":
                name = next((x for x in reversed(stack) if x.startswith(b"/")), None)
                now = maps.get(name) if name else None
            elif tok in (b"Tj", b"'", b'"', b"TJ"):
                if tok in (b"'", b'"'):
                    out.append("\n")
                for x in stack:
                    if x[:1] in b"(<":
                        out.append(show(x))
                    elif x[:1] == b"-" and tok == b"TJ" and float(x) < -180:
                        out.append(" ")
            elif tok in (b"Td", b"TD"):
                nums = [float(x) for x in stack if re.fullmatch(rb"[-+]?\d*\.?\d+", x)]
                out.append("\n" if len(nums) >= 2 and nums[-1] else " ")
            elif tok in (b"T*", b"Tm", b"ET"):
                out.append("\n")
            stack = []
        text = "".join(ch for ch in "".join(out) if ch in "\n\t" or ch.isprintable())
        return re.sub(r"[ \t]*\n\s*", "\n", re.sub(r"[ \t]+", " ", text)).strip()


def pdf_pages(data: bytes) -> list[str]:
    if not data.lstrip()[:5] == b"%PDF-":
        raise PdfError("This is no PDF.")
    if re.search(rb"/Encrypt\s+\d+\s+\d+\s+R", data):
        raise PdfError("This PDF is locked with a password.")
    pdf = _Pdf(data)
    return [pdf.page_text(p) for p in pdf.pages()]
