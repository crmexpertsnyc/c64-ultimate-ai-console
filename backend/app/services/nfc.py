"""NFC cards for a TeensyROM: which text belongs on a card, and what each card is for.

The TeensyROM reads a card with one text record, "SD:folder/file" or "USB:folder/file" (at most 246 characters, 171 on an
NTAG213), from its own reader. Source: docs/NFC_Loader.md in github.com/SensoriumEmbedded/TeensyROM, read December 2026.
The console has no reader of its own: write a card in the TeensyROM menu or with a phone, using the text shown here.
"""

from __future__ import annotations

import io
import json
import time
from datetime import UTC, datetime
from typing import Any

from PIL import Image

from .storage import StorageError, clean_path

MAX_TEXT, MAX_NTAG213 = 246, 171
AGAIN = 5.0        # a card that stays on the reader is read many times a second


class CardsDamaged(StorageError):
    pass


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
        self._last = ("", 0.0)

    @property
    def _file(self):  # noqa: ANN202
        return self.c.settings.data_path / "nfc-cards.json"

    @property
    def _art(self):  # noqa: ANN202
        return self.c.settings.data_path / "nfc-art"

    def _load(self) -> list[dict[str, Any]]:
        """A file that can't be read is an error, never an empty list: the next save would wipe the cards."""
        try:
            cards = json.loads(self._file.read_text(encoding="utf-8"))
            if not isinstance(cards, list) or not all(isinstance(x, dict) and isinstance(x.get("text"), str) and
                                                      isinstance(x.get("id"), int) for x in cards):
                raise ValueError("not a list of cards")
            return cards
        except FileNotFoundError:
            return []
        except (OSError, ValueError) as exc:
            raise CardsDamaged("The list of cards can't be read. Nothing was changed. Put nfc-cards.json back from a backup, "
                               "or start a new list; the old file is kept.") from exc

    def start_new(self) -> str:
        """Sets a damaged list aside under another name."""
        try:
            self._load()
        except CardsDamaged:
            n = 1
            while (aside := self._file.with_name(f"nfc-cards.damaged-{n}.json")).exists():
                n += 1
            self._file.rename(aside)
            return aside.name
        raise StorageError("The list of cards is fine. Nothing was changed.")

    def _save(self, cards: list[dict[str, Any]]) -> None:
        part = self._file.with_suffix(".part")
        part.write_text(json.dumps(cards, ensure_ascii=False, indent=1), encoding="utf-8")
        part.replace(self._file)

    def _files(self) -> dict[str, dict[str, Any]]:
        """Files on a TeensyROM by the text of their card. FAT does not tell capitals apart, so neither does this."""
        roots: dict[int, str] = {}
        out = {}
        for x in self.c.platform.locations(only_kind="teensyrom"):
            root = roots.setdefault(x["volumeId"], self.c.platform.volume_root(x["volumeId"]))
            text = f"{root}:{x['path']}"
            if (key := text.casefold()) not in out or x["available"]:
                out[key] = {**x, "text": text}
        return out

    def _find(self, cards: list[dict[str, Any]], card_id: int) -> dict[str, Any]:
        card = next((x for x in cards if x["id"] == card_id), None)
        if card is None:
            raise StorageError("There is no such card.")
        return card

    @staticmethod
    def _view(card: dict[str, Any], files: dict[str, dict[str, Any]]) -> dict[str, Any]:
        at = files.get(card["text"].casefold())
        there = bool(at and at["available"])
        name = card["text"].rpartition("/")[2].rpartition(":")[2].casefold()
        other = [] if there else [
            {"locationId": x["id"], "text": x["text"]} for x in files.values() if x["available"] and (
                (card.get("gameId") and x["gameId"] == card["gameId"]) or x["path"].rpartition("/")[2].casefold() == name)][:5]
        return {**card, "gameId": card.get("gameId") or (at or {}).get("gameId"), "fileThere": there, "instead": other,
                "fitsNtag213": len(card["text"]) <= MAX_NTAG213, "picture": bool(card.get("picture"))}

    def list(self) -> list[dict[str, Any]]:
        """With what became of the file: a card is never pointed at another file by itself."""
        files = self._files()
        return [self._view(card, files) for card in self._load()]

    def _target(self, location_id: int) -> tuple[dict[str, Any], str]:
        loc = next((x for x in self.c.platform.locations(only_kind="teensyrom") if x["id"] == location_id), None)
        if loc is None:
            raise StorageError("Copy the game to the TeensyROM first; a card points to a file there.")
        return loc, card_text(self.c.platform.volume_root(loc["volumeId"]), loc["path"])

    def add(self, location_id: int, label: str) -> dict[str, Any]:
        loc, text = self._target(location_id)
        cards = self._load()
        if any(x["text"].casefold() == text.casefold() for x in cards):
            raise StorageError("There is already a card for that file.")
        card = {"id": max((x["id"] for x in cards), default=0) + 1, "label": label.strip()[:60] or loc["path"], "text": text,
                "gameId": loc["gameId"], "locationId": location_id}
        self._save([*cards, card])
        return card

    def change(self, card_id: int, *, label: str | None = None, location_id: int | None = None,
               collection_id: int | None = None) -> dict[str, Any]:
        """Another name, another file, or the thing in the collection it belongs to (0: none)."""
        cards = self._load()
        card = self._find(cards, card_id)
        if location_id is not None:
            loc, text = self._target(location_id)
            if any(x is not card and x["text"].casefold() == text.casefold() for x in cards):
                raise StorageError("There is already a card for that file.")
            if text != card["text"]:
                card.pop("checkedAt", None)                 # what is on the real card is the old text now
            card.update(text=text, locationId=location_id, gameId=loc["gameId"])
        if label is not None:
            card["label"] = label.strip()[:60] or card["label"]
        if collection_id is not None:
            if collection_id and not self._collected(collection_id):
                raise StorageError("That is not in your collection.")
            card["collectionId"] = collection_id or None
        self._save(cards)
        return self._view(card, self._files())

    def _collected(self, item_id: int) -> bool:
        from app.models.collection import CollectionItem
        with self.c.sf() as s:
            return s.get(CollectionItem, item_id) is not None

    def remove(self, card_id: int) -> None:
        self._save([x for x in self._load() if x["id"] != card_id])
        (self._art / f"{card_id}.jpg").unlink(missing_ok=True)

    # ------------------------------------------------------------ pictures
    def set_picture(self, card_id: int, data: bytes) -> dict[str, Any]:
        """The person's own picture for the printed card, made small; an empty one removes it."""
        cards = self._load()
        card, path = self._find(cards, card_id), self._art / f"{card_id}.jpg"
        if data:
            try:
                with Image.open(io.BytesIO(data)) as img:
                    if img.format not in ("JPEG", "PNG", "WEBP", "GIF") or img.width * img.height > 50_000_000:
                        raise ValueError("format")
                    small = img.convert("RGB")
                    small.thumbnail((900, 900))
            except (OSError, ValueError, Image.DecompressionBombError) as exc:
                raise StorageError("That is not a picture this app can use (JPEG, PNG, WebP or GIF).") from exc
            self._art.mkdir(parents=True, exist_ok=True)
            small.save(path, "JPEG", quality=88)
        else:
            path.unlink(missing_ok=True)
        card["picture"] = bool(data)
        self._save(cards)
        return self._view(card, self._files())

    def picture(self, card_id: int):  # noqa: ANN201
        path = self._art / f"{int(card_id)}.jpg"
        if not path.is_file():
            raise StorageError("This card has no picture.")
        return path

    # ------------------------------------------------------------ reading
    def check(self, card_id: int, read: str) -> dict[str, Any]:
        """Compares what a phone or the TeensyROM read from the card with what belongs on it."""
        cards = self._load()
        card = self._find(cards, card_id)
        want, at = card["text"], next((i for i, (a, b) in enumerate(zip(card["text"], read, strict=False)) if a != b), None)
        if at is None and len(read) != len(want):
            at = min(len(read), len(want))
        if at is None:
            card["checkedAt"] = datetime.now(UTC).isoformat()
            self._save(cards)
            return {"same": True, "message": "The card holds the right text."}
        why = " Only capitals differ, so it may still work." if read.casefold() == want.casefold() else ""
        return {"same": False, "message": f"Not the same from character {at + 1} on.{why} Write the card again.",
                "want": want, "read": read[:MAX_TEXT], "at": at}

    def scan(self, read: str) -> dict[str, Any]:
        """What a card means here. A card is only looked up: its text is never opened, run or sent anywhere."""
        text = read.strip()
        root, sep, path = text.partition(":")
        try:
            text = card_text(root.upper(), clean_path(path, device=True)) if sep and path else ""
        except StorageError:
            text = ""
        if not text:
            return {"known": False, "ways": [], "message": "This is not a card for a TeensyROM. Nothing was started."}
        files, card = self._files(), next((x for x in self._load() if x["text"].casefold() == text.casefold()), None)
        if card is None:
            here = files.get(text.casefold())
            return {"known": False, "ways": [], "locationId": here["id"] if here else None,
                    "message": "That file is on your TeensyROM, but there is no card for it here yet." if here
                    else "No card here has this text. Nothing was started."}
        view, at = self._view(card, files), files.get(card["text"].casefold())
        ways = []
        if at and at["available"]:
            ways.append({"how": "teensyrom", "locationId": at["id"], "label": "Start from the TeensyROM"})
        if view["gameId"] and self._in_library(view["gameId"]) and self.c.device.connected:
            ways.append({"how": "c64u", "gameId": view["gameId"], "label": "Start on the C64 Ultimate"})
        message = f"{card['label']}." if ways else (
            f"{card['label']}: its file is not there now. Choose another file for the card." if view["instead"] or not at
            else f"{card['label']}: the TeensyROM is not connected.")
        return {"known": True, "card": view, "ways": ways, "message": message}

    def _in_library(self, game_id: int) -> bool:
        from app.models.db import Game
        with self.c.sf() as s:
            return s.get(Game, game_id) is not None

    async def tap(self, read: str, how: str | None, source: str) -> dict[str, Any]:
        """Starts the game of a known card, the way a button press would. An unknown card starts nothing."""
        got = self.scan(read)
        way = next((w for w in got["ways"] if how in (None, w["how"])), None)
        if way is None:
            return {**got, "started": False}
        last, at = self._last
        if last == read and time.monotonic() - at < AGAIN:
            return {**got, "started": False, "message": f"{got['card']['label']} was started just now."}
        self._last = (read, time.monotonic())
        if way["how"] == "teensyrom":
            await self.c.platform.launch_cartridge(way["locationId"], source)
        else:
            await self.c.launcher.launch(way["gameId"], source=source, user_command=f"card: {got['card']['label']}")
        return {**got, "started": True, "message": f"Starting {got['card']['label']}."}

    def import_cards(self, items: Any) -> int:
        if not isinstance(items, list) or len(items) > 2000:
            raise StorageError("That file is not a card list from this console.")
        cards, files = self._load(), self._files()
        have, new = {x["text"].casefold() for x in cards}, 0
        for x in items:
            root, _, path = str(x.get("text") if isinstance(x, dict) else "").partition(":")
            try:
                text = card_text(root, clean_path(path, device=True))
            except StorageError:
                continue
            if text.casefold() in have or not path:
                continue
            have.add(text.casefold())
            new += 1
            # Numbers from another console mean other games here: the text says which file it is.
            at = files.get(text.casefold())
            cards.append({"id": max((c["id"] for c in cards), default=0) + 1, "label": str(x.get("label") or path)[:60],
                          "text": text, "gameId": at["gameId"] if at else None, "locationId": at["id"] if at else None})
        self._save(cards)
        return new
