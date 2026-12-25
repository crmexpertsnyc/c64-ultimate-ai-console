"""Tables of automatic downloads: what to look for, and everything that was found, fetched, refused or asked.
Times are seconds since 1970."""

from __future__ import annotations

import time
from typing import Any

from sqlalchemy import JSON, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.db import Base


class CollectSettings(Base):
    __tablename__ = "collect_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)          # one row
    data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class CollectWish(Base):
    __tablename__ = "collect_wishes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(80))
    key: Mapped[str] = mapped_column(String(80), unique=True)
    state: Mapped[str] = mapped_column(String(12), default="looking")   # looking | ask | queued | have
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    options: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)   # ask: possible matches
    refused: Mapped[list[str]] = mapped_column(JSON, default=list)      # matches the person (or a check) turned down
    game_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    next_at: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class CollectRule(Base):
    __tablename__ = "collect_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    category: Mapped[str] = mapped_column(String(16))                   # game | demo | music
    words: Mapped[str] = mapped_column(String(80), default="")          # in the title or the maker's name; "" = everything
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class CollectItem(Base):
    __tablename__ = "collect_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(120), unique=True)          # csdb:<id> | a64:<category>-<id> | folder:<hash>
    source: Mapped[str] = mapped_column(String(16), index=True)         # csdb | catalog | folder
    title: Mapped[str] = mapped_column(String(300))
    why: Mapped[str] = mapped_column(String(300))
    url: Mapped[str | None] = mapped_column(String(600), nullable=True)
    meta: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    state: Mapped[str] = mapped_column(String(12), index=True, default="waiting")  # waiting|done|owned|refused|failed|skipped
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    size: Mapped[int] = mapped_column(Integer, default=0)               # bytes received
    tries: Mapped[int] = mapped_column(Integer, default=0)
    next_at: Mapped[float] = mapped_column(Float, default=0.0)
    wish_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rule_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    game_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    done_at: Mapped[float | None] = mapped_column(Float, nullable=True, index=True)
