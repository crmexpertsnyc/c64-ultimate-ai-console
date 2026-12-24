"""What other programs rely on: REST routes, MCP tools, UI addresses, setting defaults and database tables.

``python tests/contract_snapshot.py`` rewrites tests/baseline/contract.json. Do that only to accept a deliberate change;
test_compatibility.py fails when something in it is removed or altered (additions are fine).
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILE = HERE / "baseline" / "contract.json"
sys.path.insert(0, str(HERE.parent))


def _shape(schema: dict, defs: dict, depth: int = 0) -> object:
    """Names, types and required fields; not descriptions or titles, which may change freely."""
    if "$ref" in schema:
        return _shape(defs[schema["$ref"].split("/")[-1]], defs, depth + 1) if depth < 6 else "…"
    if "properties" in schema:
        need = set(schema.get("required", []))
        return {k + ("*" if k in need else ""): _shape(v, defs, depth + 1) for k, v in sorted(schema["properties"].items())}
    for key in ("anyOf", "allOf", "oneOf"):
        if key in schema:
            return [_shape(s, defs, depth + 1) for s in schema[key]]
    if "enum" in schema:
        return sorted(map(str, schema["enum"]))
    if "const" in schema:
        return [str(schema["const"])]
    if schema.get("type") == "array":
        return [_shape(schema.get("items", {}), defs, depth + 1)]
    return schema.get("type", "any")


def snapshot() -> dict:
    from app.config import ConfigStore, Settings
    from app.main import create_app
    from app.mcp.server import mcp
    from app.models import db
    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(_env_file=None, DATA_DIR=tmp, SIMULATE_C64=True, NEWS_MONITOR=False)
        api = create_app(ConfigStore(settings, Path(tmp) / "settings.json"), start_device=False).openapi()
    defs = api.get("components", {}).get("schemas", {})
    rest = {}
    for path, methods in api["paths"].items():
        for method, op in methods.items():
            body = (op.get("requestBody") or {}).get("content", {})
            rest[f"{method.upper()} {path}"] = {
                "params": {f"{p['in']}:{p['name']}" + ("*" if p.get("required") else ""): _shape(p["schema"], defs)
                           for p in op.get("parameters", [])},
                "body": {t: _shape(c.get("schema", {}), defs) for t, c in body.items()}}
    tools = {}
    for t in asyncio.run(mcp.list_tools()):
        schema = getattr(t, "input_schema", None) or getattr(t, "inputSchema", None) or {}
        tools[t.name] = _shape(schema, schema.get("$defs", {}))
    ui = re.findall(r'path="([^"]+)"', (HERE.parents[1] / "frontend" / "src" / "main.tsx").read_text(encoding="utf-8"))
    defaults = {k: v for k, v in Settings(_env_file=None).model_dump(mode="json").items() if k != "DATA_DIR"}
    db.init_db("sqlite://")
    tables = {t.name: sorted(c.name for c in t.columns) for t in db.Base.metadata.sorted_tables}
    return {"rest": rest, "mcp": tools, "ui": sorted(ui), "settings": defaults, "tables": tables}


if __name__ == "__main__":
    FILE.parent.mkdir(exist_ok=True)
    FILE.write_text(json.dumps(snapshot(), indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8",
                    newline="\n")
    print(FILE)
