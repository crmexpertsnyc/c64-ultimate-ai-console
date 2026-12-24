"""What is on the C64's own storage, as it was when a person last had it read. Lists only: the files stay where they are."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class Stick(Base):
    """What tells one stick from another, for a storage volume that people can pull out and swap."""
    __tablename__ = "sticks"

    volume_id: Mapped[int] = mapped_column(ForeignKey("storage_volumes.id"), primary_key=True)
    port: Mapped[str] = mapped_column(String(60))                   # where it was at the last look: "USB1"
    top: Mapped[list[Any]] = mapped_column(JSON, default=list)      # its top folder then: name, size, date
    name: Mapped[str] = mapped_column(String(40), default="")       # given by a person


class StickCatalog(Base):
    __tablename__ = "stick_catalogs"

    volume_id: Mapped[int] = mapped_column(ForeignKey("storage_volumes.id"), primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    counts: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)      # files, music, other, unread
    unread: Mapped[list[str]] = mapped_column(JSON, default=list)           # folders that could not be listed
    matched_with: Mapped[str] = mapped_column(String(80), default="")       # the library it was compared with


class StickTitle(Base):
    """One game or program there: a file, or the disks of one release in one folder."""
    __tablename__ = "stick_titles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    volume_id: Mapped[int] = mapped_column(ForeignKey("storage_volumes.id"), index=True)
    title: Mapped[str] = mapped_column(String(255))
    key: Mapped[str] = mapped_column(String(255), index=True)
    named: Mapped[bool] = mapped_column(default=True)               # the title is from a readable file name
    format: Mapped[str] = mapped_column(String(10))
    folder: Mapped[str] = mapped_column(String(1024), default="")
    size: Mapped[int] = mapped_column(Integer, default=0)
    missing: Mapped[str | None] = mapped_column(String(120), nullable=True)
    game_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    # same: compared, identical | likely: same name or title, and size | version: same title only | new | save
    match: Mapped[str] = mapped_column(String(10), default="new", index=True)


class StickFile(Base):
    __tablename__ = "stick_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    volume_id: Mapped[int] = mapped_column(ForeignKey("storage_volumes.id"), index=True)
    title_id: Mapped[int] = mapped_column(Integer, index=True)
    path: Mapped[str] = mapped_column(String(1024))
    path_key: Mapped[str] = mapped_column(String(1024))
    number: Mapped[int] = mapped_column(Integer, default=1)
    size: Mapped[int] = mapped_column(Integer, default=0)
    modified: Mapped[str] = mapped_column(String(30), default="")
    media_id: Mapped[int | None] = mapped_column(Integer, nullable=True)    # the library file it looks like
    differs: Mapped[list[int]] = mapped_column(JSON, default=list)          # library files it was compared with: not equal
