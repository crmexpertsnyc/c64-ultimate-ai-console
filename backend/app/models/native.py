"""Copies of the C64 program that may ask this console to start a game."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.db import Base, utcnow


class PairedDevice(Base):
    """One copy. Only a hash of its key is kept, and it can only ask for the games in its own list."""

    __tablename__ = "paired_devices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    profile_id: Mapped[int] = mapped_column(Integer, default=1)
    name: Mapped[str] = mapped_column(String(60))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    games: Mapped[list[int]] = mapped_column(JSON, default=list)  # position in its list -> id of the game
    made_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_result: Mapped[str | None] = mapped_column(String(200), nullable=True)
    uses: Mapped[int] = mapped_column(Integer, default=0)
