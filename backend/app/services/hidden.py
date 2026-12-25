"""One place for "don't show me this": news, sources, suggested games, reviewed copies. Per person, always reversible."""

from __future__ import annotations

from typing import Any

from sqlalchemy import delete, select

from app.models.hidden import HiddenItem
from app.profiles import profile_id

KINDS = ("news", "source", "game", "copies")


class Hidden:
    def __init__(self, container):  # noqa: ANN001
        self.sf = container.sf
        container.news.hidden = self

    def keys(self, kind: str) -> set[str]:
        with self.sf() as s:
            return set(s.scalars(select(HiddenItem.key).where(HiddenItem.profile_id == profile_id(), HiddenItem.kind == kind)))

    def add(self, kind: str, key: str, label: str = "") -> None:
        if kind not in KINDS or not key.strip():
            raise ValueError("This can't be hidden.")
        with self.sf() as s:
            where = (HiddenItem.profile_id == profile_id(), HiddenItem.kind == kind, HiddenItem.key == key[:400])
            if s.scalar(select(HiddenItem.id).where(*where)) is None:
                s.add(HiddenItem(profile_id=profile_id(), kind=kind, key=key[:400], label=label[:300]))
                s.commit()

    def remove(self, kind: str | None = None, key: str | None = None) -> int:
        q = delete(HiddenItem).where(HiddenItem.profile_id == profile_id())
        if kind:
            q = q.where(HiddenItem.kind == kind)
        if key:
            q = q.where(HiddenItem.key == key)
        with self.sf() as s:
            n = s.execute(q).rowcount
            s.commit()
            return n

    def list(self) -> list[dict[str, Any]]:
        with self.sf() as s:
            rows = s.scalars(select(HiddenItem).where(HiddenItem.profile_id == profile_id()).order_by(HiddenItem.id.desc()))
            return [{"kind": r.kind, "key": r.key, "label": r.label or r.key} for r in rows]


def attach(container) -> Hidden:  # noqa: ANN001
    return Hidden(container)
