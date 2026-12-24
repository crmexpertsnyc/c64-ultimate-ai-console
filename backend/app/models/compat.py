"""What is known about how a release runs, and settings that were changed for one session."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, utcnow


class CompatEntry(Base):
    """One observation about one exact file (sha256), or about a title when the file is unknown."""

    __tablename__ = "compat_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sha256: Mapped[str | None] = mapped_column(String(64), index=True, default=None)
    title: Mapped[str] = mapped_column(String(255))
    title_key: Mapped[str] = mapped_column(String(255), index=True)
    kind: Mapped[str] = mapped_column(String(12))  # hardware | simulator | community | guess
    worked: Mapped[bool | None] = mapped_column(Boolean, default=None)
    product: Mapped[str | None] = mapped_column(String(80), default=None)
    firmware: Mapped[str | None] = mapped_column(String(40), default=None)
    method: Mapped[str | None] = mapped_column(String(24), default=None)
    format: Mapped[str | None] = mapped_column(String(8), default=None)
    settings: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # what it needs: {category: {item: value}}
    setup: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # how the machine was set when it was tried
    note: Mapped[str | None] = mapped_column(Text, default=None)
    source: Mapped[str] = mapped_column(String(160), default="you")
    withdrawn: Mapped[bool] = mapped_column(Boolean, default=False)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SettingsSession(Base):
    """Settings changed for one game. Written before the first change is sent, so an interruption leaves a trace."""

    __tablename__ = "settings_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    game_id: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(255))
    machine: Mapped[str] = mapped_column(String(160), default="")
    state: Mapped[str] = mapped_column(String(12), default="applying")  # applying | applied | interrupted | restored
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
