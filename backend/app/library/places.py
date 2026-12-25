"""Where a game is: in the app (a file on this PC), on the C64 Ultimate's storage, on a TeensyROM.

One place per kind of storage, worked out from the library's files and the copies the console knows (``MediaLocation``).
What was already on a stick
or cartridge counts once it has been listed (``services/stick.py``); ``match`` says how sure that is. Reads the database only.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Literal

from sqlalchemy import and_, exists, func, not_, or_, select
from sqlalchemy.orm import Session

from app.models.db import Game, Media
from app.models.platform import MachineInterface, MediaLocation, StorageVolume
from app.models.stick import StickTitle

PlaceFilter = Literal["app", "c64", "teensyrom", "only-app", "only-c64", "only-teensyrom", "nowhere"]
KINDS = {"c64": ("ultimate", "simulator"), "teensyrom": ("teensyrom",)}
PLACE_OF = {kind: place for place, kinds in KINDS.items() for kind in kinds}


LISTED = ("likely", "version")                # from the list of the stick; "same" ones are known copies too


def _in_app():  # noqa: ANN202
    return exists().where(Media.game_id == Game.id, Media.missing.is_(False), Media.storage == "local")


def _copy_on(kinds: tuple[str, ...] | None):  # noqa: ANN202
    """A copy on that kind of storage; ``None``: on any storage, also this PC's own storage folder."""
    q = select(MediaLocation.id).join(StorageVolume, StorageVolume.id == MediaLocation.volume_id)
    if kinds:
        q = q.join(MachineInterface, MachineInterface.id == StorageVolume.interface_id).where(MachineInterface.kind.in_(kinds))
    known = q.where(MediaLocation.game_id == Game.id, MediaLocation.role == "copy").correlate(Game).exists()
    q = select(StickTitle.id)
    if kinds:
        q = q.join(StorageVolume, StorageVolume.id == StickTitle.volume_id).join(
            MachineInterface, MachineInterface.id == StorageVolume.interface_id).where(MachineInterface.kind.in_(kinds))
    return or_(known, q.where(StickTitle.game_id == Game.id, StickTitle.match.in_(LISTED)).correlate(Game).exists())


def condition(place: PlaceFilter):  # noqa: ANN201
    here = {"app": _in_app(), **{p: _copy_on(k) for p, k in KINDS.items()}}
    if place == "nowhere":
        return not_(or_(_in_app(), _copy_on(None)))
    name = place.removeprefix("only-")
    if name == place:
        return here[place]
    return and_(here[name], *(not_(c) for p, c in here.items() if p != name))


def counts(s: Session) -> dict[str, int]:
    names = PlaceFilter.__args__
    row = s.execute(select(*(select(func.count(Game.id)).where(condition(n)).scalar_subquery() for n in names))).one()
    return dict(zip(names, row, strict=True))


def places(s: Session, games: list[Game], online: bool) -> dict[int, list[dict[str, Any]]]:
    """``online``: the C64 answers now. A copy on storage that is away stays in the list with ``connected: false``."""
    copies: dict[tuple[int, str], list[tuple[int | None, bool]]] = defaultdict(list)
    ids = [g.id for g in games]
    for game_id, media_id, available, kind in s.execute(
            select(MediaLocation.game_id, MediaLocation.media_id, StorageVolume.available, MachineInterface.kind)
            .join(StorageVolume, StorageVolume.id == MediaLocation.volume_id)
            .join(MachineInterface, MachineInterface.id == StorageVolume.interface_id)
            .where(MediaLocation.game_id.in_(ids), MediaLocation.role == "copy")):
        if place := PLACE_OF.get(kind):
            copies[game_id, place].append((media_id, available and (online or place != "c64")))
    listed: dict[tuple[int, str], list[tuple[str, bool]]] = defaultdict(list)
    for game_id, match, available, kind in s.execute(
            select(StickTitle.game_id, StickTitle.match, StorageVolume.available, MachineInterface.kind)
            .join(StorageVolume, StorageVolume.id == StickTitle.volume_id)
            .join(MachineInterface, MachineInterface.id == StorageVolume.interface_id)
            .where(StickTitle.game_id.in_(ids), StickTitle.match.in_(LISTED))):
        if place := PLACE_OF.get(kind):
            listed[game_id, place].append((match, available and (online or place != "c64")))
    out: dict[int, list[dict[str, Any]]] = {}
    for g in games:
        total = len(g.media)
        here = sum(1 for m in g.media if m.storage == "local" and not m.missing)
        mine = [{"place": "app", "connected": True, "files": here, "of": total}] if here else []
        for place in KINDS:
            if not (found := copies.get((g.id, place))):
                if seen := listed.get((g.id, place)):
                    mine.append({"place": place, "connected": any(ok for _, ok in seen), "files": None, "of": total,
                                 "match": "likely" if any(m == "likely" for m, _ in seen) else "version"})
                continue
            # a copy that was added from the stick isn't tied to one file of the game: then the number is unknown
            known = {m for m, _ in found} & {m.id for m in g.media} if all(m for m, _ in found) else None
            mine.append({"place": place, "connected": any(ok for _, ok in found),
                         "files": len(known) if known else None, "of": total})
        out[g.id] = mine
    return out
