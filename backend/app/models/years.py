"""When games first came out, as looked up online, and what the person decided about it."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class FirstYear(Base):
    __tablename__ = "first_years"

    key: Mapped[str] = mapped_column(String(255), primary_key=True)         # the title, however it is written (exact_key)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)        # None: looked for, not found
    releases: Mapped[int] = mapped_column(Integer, default=0)               # how many releases with a year have this title
    near: Mapped[int] = mapped_column(Integer, default=0)                   # how many of them are from that year or the next
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    answer: Mapped[str] = mapped_column(String(10), default="")             # "" | "yes" | "no"
