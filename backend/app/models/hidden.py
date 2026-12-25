"""What a person does not want to see again: a news item, a source, a suggested game, a pair of copies."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, utcnow


class HiddenItem(Base):
    __tablename__ = "hidden_items"
    __table_args__ = (UniqueConstraint("profile_id", "kind", "key", name="uq_hidden_item"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    profile_id: Mapped[int] = mapped_column(Integer, index=True)
    kind: Mapped[str] = mapped_column(String(10))  # news | source | game | copies
    key: Mapped[str] = mapped_column(String(400))
    label: Mapped[str] = mapped_column(String(300), default="")
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
