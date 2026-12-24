"""Turn a firmware OpenAPI file into the small contract table the console bundles.

    python scripts/build_firmware_contract.py path/to/rest_api_openapi_u64.yaml --revision <git sha> --retrieved YYYY-MM-DD

Only facts are kept (method, path, parameters, limits, response codes, caution hints). The file is read as data: remote
references are never fetched and nothing in it is executed. Needs PyYAML (a development tool, not an app dependency).
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import yaml

OUT = Path(__file__).resolve().parents[1] / "backend" / "app" / "data" / "ultimate_api.json"
KEEP = ("type", "enum", "minimum", "maximum", "default")


def local_ref(doc: dict, node: dict) -> dict:
    ref = node.get("$ref")
    if ref is None:
        return node
    if not ref.startswith("#/"):
        raise SystemExit(f"refusing a non-local reference: {ref}")
    for part in ref[2:].split("/"):
        doc = doc[part]
    return doc


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("spec", type=Path)
    ap.add_argument("--revision", required=True)
    ap.add_argument("--retrieved", required=True)
    args = ap.parse_args()
    raw = args.spec.read_bytes()
    doc = yaml.safe_load(raw)
    ops = []
    for path, methods in doc["paths"].items():
        for method, op in methods.items():
            if method not in ("get", "put", "post", "delete", "patch"):
                continue
            params = []
            for p in (local_ref(doc, q) for q in op.get("parameters", [])):
                if p["in"] == "header":
                    continue
                params.append({"name": p["name"], "in": p["in"], "required": bool(p.get("required")),
                               **{k: v for k, v in local_ref(doc, p["schema"]).items() if k in KEEP}})
            body = op.get("requestBody")
            ops.append({"method": method.upper(), "path": path, "hints": (op.get("x-ultimate-caution") or {}).get("hints", []),
                        "params": params, "body": list(body["content"]) if body else [], "responses": list(op["responses"]),
                        "binary": "application/octet-stream" in (op["responses"].get("200", {}).get("content") or {})})
    ops.sort(key=lambda o: (o["path"], o["method"]))
    OUT.write_text(json.dumps({
        "source": {"project": "GideonZ/1541ultimate", "file": f"doc/api/{args.spec.name}", "revision": args.revision,
                   "sha256": hashlib.sha256(raw).hexdigest(), "retrieved": args.retrieved,
                   "product": "Ultimate 64 / Elite / Elite II", "documentVersion": str(doc["info"]["version"]),
                   "openapi": str(doc["openapi"]),
                   "note": "Written for the Ultimate 64 family. It is evidence, not proof, for the Commodore 64 Ultimate."},
        "operations": ops}, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(ops)} operations -> {OUT}")


if __name__ == "__main__":
    main()
