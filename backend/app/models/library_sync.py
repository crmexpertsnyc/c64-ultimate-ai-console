"""Other copies of RetroPilot this one shares its library with, and what both had after the last sync."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, utcnow


class SyncPeer(Base):
    """``url`` and ``token``: this copy connected to the other one and does the syncing. ``token_hash``: the other way round."""

    __tablename__ = "sync_peers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    url: Mapped[str | None] = mapped_column(String(300), nullable=True)
    token: Mapped[str | None] = mapped_column(String(100), nullable=True)
    token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    auto: Mapped[bool] = mapped_column(Boolean, default=False)
    seen: Mapped[list[str]] = mapped_column(JSON, default=list)              # files both had: gone later = removed by a person
    favorites: Mapped[dict[str, bool]] = mapped_column(JSON, default=dict)
    ratings: Mapped[dict[str, int]] = mapped_column(JSON, default=dict)
    last_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SyncFile(Base):
    """The fingerprint of a game file, kept while its size and date stay the same."""

    __tablename__ = "sync_files"

    path: Mapped[str] = mapped_column(String(2048), primary_key=True)
    size: Mapped[int] = mapped_column(Integer)
    mtime: Mapped[float] = mapped_column(Float)
    sha: Mapped[str] = mapped_column(String(64))
