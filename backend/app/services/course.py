"""Thirty days of programming: lessons with original examples, exercises that are really tested, and kept progress.

The tests run on this PC with the quick BASIC and 6502 testers. Progress and answers are kept per person in DATA_DIR/course.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.library import asm6502, basic, basic_run
from app.profiles import profile_id

from .storage import StorageError


@lru_cache(maxsize=1)
def lessons() -> list[dict[str, Any]]:
    return json.loads((Path(__file__).parents[1] / "data" / "course.json").read_text(encoding="utf-8"))


def _run(source: str, language: str, case: dict[str, Any]) -> dict[str, Any]:
    memory = {int(k): v for k, v in case.get("memory", {}).items()}
    if language == "basic-v2":
        return basic_run.run(source, case.get("inputs"), memory)
    got = asm6502.assemble(source)
    start = got["start"]
    mem = bytearray(65536)
    for a, v in memory.items():
        mem[a] = v
    mem[start : start + got["size"]] = got["prg"][2:]
    done = asm6502.run(mem, 2061 if start == basic.START and got["prg"][6:7] == b"\x9e" else start)
    return {
        "output": "".join("\n" if b == 13 else chr(b) for b in done["output"]),
        "memory": mem,
        "pokes": [],
        "vars": {},
        "stopped": "end" if done["stopped"] in ("rts", "brk") else done["stopped"],
    }


def _case(case: dict[str, Any], got: dict[str, Any]) -> str | None:
    """What is wrong, in plain words, or None."""
    given = f" (with {', '.join(case['inputs'])} typed in)" if case.get("inputs") else ""
    out, mem = got["output"], got["memory"]
    if got["stopped"].startswith("?"):
        return f"The program stops with {got['stopped']}{given}."
    if got["stopped"] not in case.get("stops", ["end"]):
        return (
            {
                "still running": "The program does not end by itself",
                "waiting for input": "The program asks for more input than expected",
            }.get(got["stopped"], f"The program stopped: {got['stopped']}")
            + given
            + "."
        )
    at = 0
    for text in case.get("has", []):
        at = out.find(text, at)
        if at < 0:
            return f"“{text.strip()}” is missing on the screen, or comes too early{given}."
        at += len(text)
    for text in case.get("never", []):
        if text in out:
            return f"“{text}” should not be on the screen{given}."
    for text, n in case.get("count", {}).items():
        if out.count(text) != n:
            return f"“{text}” should be on the screen {n} times, not {out.count(text)}{given}."
    if len([x for x in out.split("\n") if x.strip()]) < case.get("lines", 0):
        return f"There should be at least {case['lines']} lines of text on the screen."
    if "numbers" in case:
        n, low, high = case["numbers"]
        nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", out)]
        if len(nums) != n:
            return f"There should be {n} numbers on the screen, not {len(nums)}."
        if any(not low <= x <= high or x != int(x) for x in nums) or max(nums) <= case.get("above", -1e9):
            return f"The numbers should be whole numbers from {low} to {high}, and use that whole range."
    for name, v in case.get("vars", {}).items():
        if got["vars"].get(name) != v:
            return f"{name} should be {v} at the end{given}, not {got['vars'].get(name, 0):g}."
    if (name := case.get("needs_var")) and name not in got["vars"]:
        return f"The variable {name} is not used."
    for a, v in case.get("memory_after", {}).items():
        if mem[int(a)] != v:
            return f"Address {a} should hold {v} at the end, not {mem[int(a)]}."
    for a, v in case.get("memory_not", {}).items():
        if mem[int(a)] == v:
            return f"Address {a} should not hold {v}."
    want = [tuple(x) for x in case.get("poked", [])]
    it = iter(got["pokes"])
    if want and not all(x in it for x in want):
        return "Not all the POKEs of the exercise are done, or their order is different."
    if "poke_range" in case:
        lo, hi, n = case["poke_range"]
        if sum(lo <= a <= hi for a, _ in got["pokes"]) < n:
            return "Nothing moves on the screen yet: draw with POKE."
    return None


def check(day: int, source: str) -> dict[str, Any]:
    x = lesson(day)
    problems = asm6502.assemble(source)["problems"] if x["language"] == "asm6502" else [p.to_dict() for p in basic.check(source)]
    if bad := next((p for p in problems if not p["warning"]), None):
        return {"passed": False, "message": f"Row {bad['row']}: {bad['message']}", "output": ""}
    code = source.upper() if x["language"] == "asm6502" else basic.listing(basic.build(source))["source"]
    for word in x["uses"]:
        if word not in code:
            return {"passed": False, "message": f"Use {word} in this exercise.", "output": ""}
    first = ""
    for i, case in enumerate(x["runs"]):
        got = _run(source, x["language"], case)
        first = first or got["output"][:4000]
        if wrong := _case(case, got):
            return {"passed": False, "message": wrong, "output": got["output"][:4000]}
        if i == 0:
            first = got["output"][:4000]
    return {"passed": True, "message": "That works. Well done.", "output": first}


def lesson(day: int) -> dict[str, Any]:
    if not 1 <= day <= len(lessons()):
        raise StorageError("There is no such lesson.")
    return lessons()[day - 1]


class Course:
    def __init__(self, container):  # noqa: ANN001
        self.c = container

    @property
    def _file(self) -> Path:
        return self.c.settings.data_path / "course" / f"{profile_id()}.json"

    def _load(self) -> dict[str, Any]:
        try:
            d = json.loads(self._file.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) and isinstance(d.get("days"), dict) else {"days": {}}
        except FileNotFoundError:
            return {"days": {}}
        except (OSError, ValueError):
            broken = self._file.with_suffix(".damaged")
            if self._file.exists() and not broken.exists():
                self._file.replace(broken)  # kept, so nothing is lost by the next save
            return {"days": {}}

    def _store(self, d: dict[str, Any]) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        part = self._file.with_suffix(".part")
        part.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        part.replace(self._file)

    def overview(self) -> dict[str, Any]:
        days = self._load()["days"]
        done = [int(k) for k, v in days.items() if v.get("doneAt")]
        today = date.today().isoformat()
        return {
            "days": [
                {
                    "day": x["day"],
                    "title": x["title"],
                    "topic": x["topic"],
                    "goal": x["goal"],
                    "done": x["day"] in done,
                    "started": str(x["day"]) in days,
                }
                for x in lessons()
            ],
            "done": len(done),
            "next": next((x["day"] for x in lessons() if x["day"] not in done), None),
            "doneToday": any(str(v.get("doneAt") or "").startswith(today) for v in days.values()),
        }

    def get(self, day: int) -> dict[str, Any]:
        x, mine = lesson(day), self._load()["days"].get(str(day), {})
        tries = int(mine.get("tries", 0))
        return {
            **{k: x[k] for k in ("day", "title", "topic", "goal", "text", "example", "exercise", "starter", "language")},
            "hints": x["hints"],
            "source": mine.get("source"),
            "done": bool(mine.get("doneAt")),
            "tries": tries,
            "solution": x["solution"] if mine.get("doneAt") or tries >= 3 else None,
        }

    def save(self, day: int, source: str) -> None:
        lesson(day)
        d = self._load()
        d["days"].setdefault(str(day), {})["source"] = source[:20_000]
        self._store(d)

    def submit(self, day: int, source: str) -> dict[str, Any]:
        got = check(day, source)
        d = self._load()
        mine = d["days"].setdefault(str(day), {})
        mine.update(source=source[:20_000], tries=int(mine.get("tries", 0)) + 1)
        if got["passed"] and not mine.get("doneAt"):
            mine["doneAt"] = datetime.now(UTC).astimezone().isoformat(timespec="seconds")
        self._store(d)
        return {**got, "lesson": self.get(day)}

    def reset(self) -> None:
        self._file.unlink(missing_ok=True)


def attach(container) -> Course:  # noqa: ANN001
    return Course(container)
