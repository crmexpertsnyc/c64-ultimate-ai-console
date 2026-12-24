"""What this C64 can do and how it is set up, for reading only.

* ``capabilities()``: per feature: is the route there, may we use it, is it usable now, was it proven on this product.
* ``settings_*``: the Ultimate's own settings. Private values are replaced before they leave this module; a snapshot on
  disk never contains them. Nothing here writes to the C64: which settings apply without touching flash is not proven
  for the Commodore firmware, so there is no restore button.
"""

from __future__ import annotations

import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.models.platform import CapabilitySnapshot
from app.ultimate.capabilities import CAPABILITY_NAMES, LEARNED_NO, LEARNED_YES
from app.ultimate.client import UltimateNotFound
from app.ultimate.drives import drive_to_dict

from .storage import StorageError

HIDDEN = "(hidden)"
PRIVATE_CATEGORY = re.compile(r"(?i)network|wi-?fi|wlan|ethernet|modem|internet|time server|user(?! interface)|account|cloud")
PRIVATE_ITEM = re.compile(r"(?i)pass|secret|token|key\b|ssid|host|\buser\b|user ?name|\bip\b|address|mac\b|gateway|dns|netmask"
                          r"|domain|url|server|remote|identi|serial (no|num)|dial|phone|listen|e-?mail")
SID_ADDRESS = re.compile(r"(?i)^((ulti)?sid\b.*|auto) address\b")         # where a sound chip sits, like $D400
IPV4 = re.compile(r"\b\d{1,3}(\.\d{1,3}){3}\b")
SNAPSHOT_NAME = re.compile(r"\d{8}-\d{6}(-\d+)?")
MAX_ITEMS = 3000


def is_private(category: str, item: str, value: Any) -> bool:
    return bool(PRIVATE_CATEGORY.search(category) or (PRIVATE_ITEM.search(item) and not SID_ADDRESS.search(item))
                or (isinstance(value, str) and (IPV4.search(value) or "@" in value)))


def clean_item(category: str, item: str, raw: Any) -> dict[str, Any]:
    """One setting without anything private. Unknown fields are dropped, not passed on."""
    d = raw if isinstance(raw, dict) else {"current": raw}
    out: dict[str, Any] = {"name": item, "private": False, "current": d.get("current")}
    if any(is_private(category, item, d.get(k)) for k in ("current", "default")):
        return {"name": item, "private": True, "current": HIDDEN if d.get("current") not in (None, "") else ""}
    for k in ("default", "min", "max", "format"):
        if isinstance(d.get(k), str | int | float):
            out[k] = d[k]
    if isinstance(d.get("values"), list):
        out["values"] = [v for v in d["values"] if isinstance(v, str | int | float)][:200]
    return out


def reason(state: str, label: str, connected: bool, learned: bool) -> str:
    if not connected:
        return "The C64 is not connected, so this is what was seen last."
    return {"supported": "Used successfully on this C64." if learned else "The C64 has this function.",
            "unsupported": "This firmware does not have it.",
            "unverified": "Probably there. It can't be tested without doing it, so the first real use will tell.",
            }.get(state, "The C64 gave no clear answer.")


class HardwareReport:
    def __init__(self, container):  # noqa: ANN001
        self.c = container

    # ---------------------------------------------------------- capabilities
    def capabilities(self) -> dict[str, Any]:
        dev = self.c.device
        caps, info = dev.caps, dev.info
        rows = []
        for name, label in CAPABILITY_NAMES.items():
            cap = caps.details.get(name)
            state = cap.state if cap else "unknown"
            learned = bool(cap and cap.evidence in (LEARNED_YES, LEARNED_NO))
            rows.append({"name": name, "label": label, "state": state,
                         "routePresent": {"supported": True, "unsupported": False}.get(state),
                         "authorized": caps.auth_ok if caps.reachable else None, "usableNow": dev.connected and caps.usable(name),
                         "provenByUse": learned and state == "supported", "reason": reason(state, label, dev.connected, learned),
                         "evidence": cap.evidence if cap else "", "checkedAt": cap.checked_at if cap else None})
        return {"connected": dev.connected, "simulated": self.c.settings.SIMULATE_C64, "apiVersion": dev.api_version,
                "product": info.product if info else "", "firmware": info.firmware_version if info else "",
                "fpga": info.fpga_version if info else "", "features": rows, "changes": self.changes(),
                "note": "GET /v1/help is reserved by the firmware and has never returned an API description."}

    def changes(self) -> dict[str, Any] | None:
        """Differences between this firmware and the one before it on the same C64."""
        with self.c.sf() as s:
            row = self.c.platform.ultimate_interface(s)
            if row is None:
                return None
            s.commit()
            snaps = list(s.scalars(select(CapabilitySnapshot).where(CapabilitySnapshot.interface_id == row.id)
                                   .order_by(CapabilitySnapshot.at.desc(), CapabilitySnapshot.id.desc())))
            now = next((x for x in snaps if (x.firmware, x.fpga) == (row.firmware, row.fpga)), None)
            old = next((x for x in snaps if x is not now), None)
            if now is None or old is None:
                return None
            diff = [{"name": k, "label": CAPABILITY_NAMES.get(k, k), "before": old.states.get(k, "unknown"), "now": v}
                    for k, v in now.states.items() if old.states.get(k, "unknown") != v]
            return {"from": f"{old.firmware} (FPGA {old.fpga})", "to": f"{now.firmware} (FPGA {now.fpga})", "features": diff}

    def status_report(self) -> dict[str, Any]:
        """For a problem report: no address, name, serial number, file path or title."""
        dev, st = self.c.device, self.capabilities()
        jobs = self.c.platform.jobs(10)
        return {"made": datetime.now(UTC).isoformat(timespec="seconds"),
                **{k: st[k] for k in ("connected", "simulated", "apiVersion", "product", "firmware", "fpga", "changes")},
                "features": [{k: f[k] for k in ("name", "state", "usableNow", "provenByUse")} for f in st["features"]],
                "drives": [{k: d[k] for k in ("id", "enabled", "busId", "type", "mounted", "lastError")}
                           for d in map(drive_to_dict, dev.drive_list)],
                "streams": {k: k in dev.streams.active for k in ("video", "audio")},
                "copies": [{"state": j["state"], "files": len(j["items"]), "bytes": j["bytes"]} for j in jobs],
                "lastErrorKind": (dev.last_error or "").split(":")[0][:80] or None}

    # -------------------------------------------------------------- settings
    def _client(self):  # noqa: ANN202
        if not self.c.device.connected:
            raise StorageError("The C64 is not connected.")
        return self.c.device.client

    async def categories(self) -> list[dict[str, Any]]:
        return [{"name": n, "private": bool(PRIVATE_CATEGORY.search(n))} for n in await self._client().config_categories()]

    async def category(self, name: str) -> dict[str, Any]:
        client = self._client()
        if name not in await client.config_categories():        # names are patterns to the firmware: only exact ones
            raise StorageError("This C64 has no such group of settings.")
        try:
            data = await client.config_item(name, "*")          # with choices and ranges
        except UltimateNotFound:
            data = await client.config_category(name)
        items = data.get(name)
        if not isinstance(items, dict):
            raise StorageError("The C64 answered with settings the console can't read.")
        return {"name": name, "items": [clean_item(name, str(k), v) for k, v in items.items()]}

    @property
    def folder(self) -> Path:
        return self.c.settings.data_path / "hardware-settings"

    async def snapshot(self) -> dict[str, Any]:
        groups: dict[str, dict[str, Any]] = {}
        for cat in await self.categories():
            if cat["private"]:
                continue
            items = (await self.category(cat["name"]))["items"]
            groups[cat["name"]] = {i["name"]: i["current"] for i in items if not i["private"]}
        info = self.c.device.info
        doc = {"kind": "c64-hardware-settings", "version": 1, "product": info.product if info else "",
               "firmware": info.firmware_version if info else "", "settings": groups}
        return {"id": self._save(doc), "items": sum(map(len, groups.values()))}

    def _save(self, doc: dict[str, Any]) -> str:
        self.folder.mkdir(parents=True, exist_ok=True)
        base = name = time.strftime("%Y%m%d-%H%M%S")
        n = 1
        while (self.folder / f"{name}.json").exists():
            n += 1
            name = f"{base}-{n}"
        (self.folder / f"{name}.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")
        return name

    def snapshots(self) -> list[dict[str, Any]]:
        out = []
        for p in sorted(self.folder.glob("*.json"), reverse=True) if self.folder.is_dir() else []:
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                out.append({"id": p.stem, "product": d["product"], "firmware": d["firmware"],
                            "items": sum(map(len, d["settings"].values()))})
            except (OSError, ValueError, KeyError, AttributeError, TypeError):
                continue
        return out

    def load(self, snapshot_id: str) -> dict[str, Any]:
        p = self.folder / f"{snapshot_id}.json"
        if not SNAPSHOT_NAME.fullmatch(snapshot_id) or not p.is_file():
            raise StorageError("There is no such snapshot.")
        return json.loads(p.read_text(encoding="utf-8"))

    def import_snapshot(self, doc: Any) -> str:
        try:
            if doc["kind"] != "c64-hardware-settings" or doc["version"] != 1:
                raise KeyError
            groups = {str(c)[:80]: {str(i)[:80]: v for i, v in items.items() if isinstance(v, str | int | float)
                                    and len(str(v)) <= 200 and not is_private(str(c), str(i), v)}
                      for c, items in doc["settings"].items()}
            clean = {"kind": doc["kind"], "version": 1, "product": str(doc["product"])[:80],
                     "firmware": str(doc["firmware"])[:40], "settings": groups}
        except (KeyError, TypeError, AttributeError):
            raise StorageError("That file is not a settings snapshot from this console.") from None
        if sum(map(len, groups.values())) > MAX_ITEMS:
            raise StorageError("That file is too large.")
        return self._save(clean)

    async def compare(self, snapshot_id: str) -> dict[str, Any]:
        old = self.load(snapshot_id)
        info = self.c.device.info
        diff = []
        present = {c["name"] for c in await self.categories()}
        for cat, items in old["settings"].items():
            now = {i["name"]: i for i in (await self.category(cat))["items"]} if cat in present else {}
            for name, value in items.items():
                cur = now.get(name)
                if cur is None or cur["private"]:
                    diff.append({"category": cat, "name": name, "saved": value, "current": None, "gone": True})
                elif str(cur["current"]) != str(value):
                    diff.append({"category": cat, "name": name, "saved": value, "current": cur["current"], "gone": False})
        same = info is not None and (old["product"], old["firmware"]) == (info.product, info.firmware_version)
        return {"id": snapshot_id, "sameFirmware": same, "product": old["product"], "firmware": old["firmware"],
                "differences": diff}
