"""NFC cards for a TeensyROM: which text belongs on a card, and what each card is for.

The TeensyROM reads a card with one text record, "SD:folder/file" or "USB:folder/file" (at most 246 characters, 171 on an
NTAG213), from its own reader. Source: docs/NFC_Loader.md in github.com/SensoriumEmbedded/TeensyROM, read December 2026.
The console has no reader of its own: write a card in the TeensyROM menu or with a phone, using the text shown here.
"""

from __future__ import annotations

import json
from typing import Any

from .storage import StorageError, clean_path

MAX_TEXT, MAX_NTAG213 = 246, 171


def card_text(root: str, path: str) -> str:
    if root not in ("SD", "USB"):
        raise StorageError("Cards work with files on the TeensyROM's SD card or USB stick.")
    text = f"{root}:{path.strip('/')}"
    if len(text) > MAX_TEXT:
        raise StorageError(f"That path is too long for a card ({len(text)} of {MAX_TEXT} characters).")
    return text


class NfcCards:
    """Kept in one small file: a card is only a note about a file on the cartridge."""

    def __init__(self, container):  # noqa: ANN001
        self.c = container

    @property
    def _file(self):  # noqa: ANN202
        return self.c.settings.data_path / "nfc-cards.json"

    def _load(self) -> list[dict[str, Any]]:
        try:
            return json.loads(self._file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []

    def _save(self, cards: list[dict[str, Any]]) -> None:
        part = self._file.with_suffix(".part")
        part.write_text(json.dumps(cards, ensure_ascii=False, indent=1), encoding="utf-8")
        part.replace(self._file)

    def list(self) -> list[dict[str, Any]]:
        """With what became of the file: a card is never pointed at another file by itself."""
        there = {x["id"]: x for x in self.c.platform.locations(only_kind="teensyrom")}
        return [{**card, "fileThere": card["locationId"] in there and there[card["locationId"]]["available"],
                 "fitsNtag213": len(card["text"]) <= MAX_NTAG213} for card in self._load()]

    def add(self, location_id: int, label: str) -> dict[str, Any]:
        loc = next((x for x in self.c.platform.locations(only_kind="teensyrom") if x["id"] == location_id), None)
        if loc is None:
            raise StorageError("Copy the game to the TeensyROM first; a card points to a file there.")
        root = self.c.platform.volume_root(loc["volumeId"])
        cards = self._load()
        text = card_text(root, loc["path"])
        if any(x["text"] == text for x in cards):
            raise StorageError("There is already a card for that file.")
        card = {"id": max((x["id"] for x in cards), default=0) + 1, "label": label.strip()[:60] or loc["path"], "text": text,
                "gameId": loc["gameId"], "locationId": location_id}
        self._save([*cards, card])
        return card

    def remove(self, card_id: int) -> None:
        self._save([x for x in self._load() if x["id"] != card_id])

    def import_cards(self, items: Any) -> int:
        if not isinstance(items, list) or len(items) > 2000:
            raise StorageError("That file is not a card list from this console.")
        cards = self._load()
        have, new = {x["text"] for x in cards}, 0
        for x in items:
            root, _, path = str(x.get("text") if isinstance(x, dict) else "").partition(":")
            try:
                text = card_text(root, clean_path(path, device=True))
            except StorageError:
                continue
            if text in have or not path:
                continue
            have.add(text)
            new += 1
            cards.append({"id": max((c["id"] for c in cards), default=0) + 1, "label": str(x.get("label") or path)[:60],
                          "text": text, "gameId": None, "locationId": None})
        self._save(cards)
        return new
