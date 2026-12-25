"""Manuals and notes that belong to the person: the file is in DATA/manuals, the words in DATA/manuals.db."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, utcnow


class Manual(Base):
    __tablename__ = "manuals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    game_id: Mapped[int | None] = mapped_column(Integer, index=True, default=None)  # None: about the C64 itself
    title: Mapped[str] = mapped_column(String(160))
    platform: Mapped[str] = mapped_column(String(60), default="Commodore 64")
    edition: Mapped[str] = mapped_column(String(100), default="")
    filename: Mapped[str] = mapped_column(String(200))
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    format: Mapped[str] = mapped_column(String(4))
    size: Mapped[int] = mapped_column(Integer)
    pages: Mapped[int] = mapped_column(Integer, default=0)
    readable: Mapped[int] = mapped_column(Integer, default=0)  # pages with text
    share_ai: Mapped[bool] = mapped_column(Boolean, default=False)  # may passages be sent to the AI service
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
