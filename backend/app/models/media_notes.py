"""What a person wrote about one exact file, and how a copy of an old disk was read. Belongs to the content (sha256), so it
stays when files are moved, renamed or scanned again."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, utcnow


class MediaNote(Base):
    __tablename__ = "media_notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(255))
    format: Mapped[str] = mapped_column(String(8))
    size: Mapped[int] = mapped_column(Integer, default=0)
    label: Mapped[str | None] = mapped_column(String(200), default=None)
    dated: Mapped[str | None] = mapped_column(String(40), default=None)  # as written on the disk: 1987, or summer 1988
    note: Mapped[str | None] = mapped_column(Text, default=None)
    photo: Mapped[str | None] = mapped_column(String(80), default=None)  # file name in DATA_DIR/archive/photos
    folder: Mapped[str | None] = mapped_column(String(80), default=None)  # DATA_DIR/archive/<folder>: the files as they came
    file: Mapped[str | None] = mapped_column(String(255), default=None)
    status: Mapped[str | None] = mapped_column(String(12), default=None)  # complete | partial | raw; None: only notes
    tool: Mapped[str | None] = mapped_column(String(120), default=None)
    reads: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    bad: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
