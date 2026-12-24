"""docs/unified-platform/API_COVERAGE.md has one true row per firmware operation."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "api_coverage.py"


def _load():
    spec = importlib.util.spec_from_file_location("api_coverage", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_coverage_is_complete_and_current():
    pytest.importorskip("mcp")
    mod = _load()
    text, problems = mod.report()
    assert problems == []
    assert text.count("\n| GET | ") + text.count("\n| PUT | ") + text.count("\n| POST | ") == 59
    assert mod.OUT.read_text(encoding="utf-8") == text, "run python scripts/api_coverage.py"


def test_a_missing_row_is_noticed(monkeypatch):
    pytest.importorskip("mcp")
    mod = _load()
    row = mod.PLAN.pop("GET /v1/version")
    mod.PLAN["GET /v1/versions"] = row
    problems = mod.report()[1]
    assert "no row for GET /v1/version" in problems and "row for unknown operation GET /v1/versions" in problems
