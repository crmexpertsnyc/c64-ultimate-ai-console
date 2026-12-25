"""Versions of a person's saves. The contents are files in DATA/vault/files, named by their SHA-256."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, utcnow


class SaveVersion(Base):
    __tablename__ = "save_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    profile_id: Mapped[int] = mapped_column(Integer, index=True)
    game_id: Mapped[int | None] = mapped_column(Integer, index=True, default=None)
    title: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(8))  # state: browser player | disk: a writable disk
    slot: Mapped[str] = mapped_column(String(400), default="")  # which disk it is a version of
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size: Mapped[int] = mapped_column(Integer)
    thumb: Mapped[str | None] = mapped_column(String(64), default=None)
    format: Mapped[str] = mapped_column(String(8), default="state")
    release: Mapped[str | None] = mapped_column(String(64), index=True, default=None)  # the game's files it was made with
    core: Mapped[str] = mapped_column(String(60), default="")
    device: Mapped[str] = mapped_column(String(60), default="")
    made: Mapped[str] = mapped_column(String(10), default="manual")  # manual | auto
    label: Mapped[str | None] = mapped_column(String(100), default=None)
    parent: Mapped[str | None] = mapped_column(String(64), default=None)  # sha256 of the version it was made after
    current: Mapped[bool] = mapped_column(Boolean, default=False)
    conflict: Mapped[bool] = mapped_column(Boolean, default=False)  # made elsewhere, from an older save than ours
    synced: Mapped[bool] = mapped_column(Boolean, default=False)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class FormerProfile(Base):
    """A person who was removed. Their number is never given to somebody else, so their saves can't be either."""

    __tablename__ = "former_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(40), default="")
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
