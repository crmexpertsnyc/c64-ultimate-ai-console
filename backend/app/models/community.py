"""Challenges between the people of this console, written reviews, and results that others shared as a file."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, utcnow


class Challenge(Base):
    __tablename__ = "challenges"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    game_id: Mapped[int] = mapped_column(Integer, index=True)
    profile_id: Mapped[int] = mapped_column(Integer)  # who set it
    title: Mapped[str] = mapped_column(String(80))
    metric: Mapped[str] = mapped_column(String(8), default="score")  # score | level
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ChallengeScore(Base):
    """Best value a person reached during the challenge, read from the game's screen (never typed in)."""

    __tablename__ = "challenge_scores"
    __table_args__ = (UniqueConstraint("challenge_id", "profile_id", name="uq_challenge_person"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    challenge_id: Mapped[int] = mapped_column(Integer, index=True)
    profile_id: Mapped[int] = mapped_column(Integer)
    value: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(10))  # browser | c64
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Review(Base):
    """What one person wrote about a game. The thumb up or down stays in ``ratings``."""

    __tablename__ = "reviews"
    __table_args__ = (UniqueConstraint("profile_id", "title_key", name="uq_review_person"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    profile_id: Mapped[int] = mapped_column(Integer, index=True)
    title_key: Mapped[str] = mapped_column(String(255), index=True)
    title: Mapped[str] = mapped_column(String(255))
    text: Mapped[str] = mapped_column(Text)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SharedBatch(Base):
    """One file of results from someone else. Nothing in it counts before a person here says yes."""

    __tablename__ = "shared_batches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    digest: Mapped[str] = mapped_column(String(64), unique=True)
    receipt: Mapped[str] = mapped_column(String(64), default="")  # SHA-256 of what the sender needs to take it back
    name: Mapped[str] = mapped_column(String(80), default="")
    via: Mapped[str] = mapped_column(String(8), default="file")  # file | point (sent to the exchange point)
    state: Mapped[str] = mapped_column(String(10), default="waiting")  # waiting | used | refused | undone
    results: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    left_out: Mapped[dict[str, int]] = mapped_column(JSON, default=dict)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
