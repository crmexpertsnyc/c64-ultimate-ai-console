"""Nothing that existed before the unified platform may disappear or change meaning. See contract_snapshot.py."""

import json

import pytest

pytest.importorskip("mcp")

from contract_snapshot import FILE, snapshot  # noqa: E402

BEFORE = json.loads(FILE.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def now():
    return snapshot()


def _problems(old, new, where):
    """Removed, retyped, or newly required. New optional fields and new choices are allowed."""
    if isinstance(old, dict) and isinstance(new, dict):
        out = []
        for k, v in old.items():
            twin = k if k in new else k.rstrip("*") if k.rstrip("*") in new else None
            out += [f"{where}.{k} is gone"] if twin is None else _problems(v, new[twin], f"{where}.{k}")
        return out + [f"{where}.{k} is now required" for k in new if k.endswith("*") and k not in old]
    if isinstance(old, list) and isinstance(new, list):
        def kept(x):        # a list of choices may have grown
            return x in new or (isinstance(x, list) and any(isinstance(n, list) and all(c in n for c in x) for n in new))
        return [f"{where}: {x} is gone" for x in old if not kept(x)]
    return [] if old == new else [f"{where}: {old} became {new}"]


@pytest.mark.parametrize("part", ["rest", "mcp"])
def test_interfaces_only_grow(now, part):
    assert _problems(BEFORE[part], now[part], part) == []


def test_a_removed_choice_is_still_noticed():
    assert _problems([["a", "b"]], [["a", "b", "c"]], "x") == []
    assert _problems([["a", "b"]], [["a", "c"]], "x") == ["x: ['a', 'b'] is gone"]


def test_pages_and_tables_only_grow(now):
    assert set(BEFORE["ui"]) <= set(now["ui"])
    for table, columns in BEFORE["tables"].items():
        assert set(columns) <= set(now["tables"].get(table, [])), table


def test_defaults_are_unchanged(now):
    assert {k: now["settings"].get(k) for k in BEFORE["settings"]} == BEFORE["settings"]
