"""Table for 💰 AI costs: what each day's Claude calls and web searches came to (estimates from list prices)."""

from __future__ import annotations

from sqlalchemy import Float, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.db import Base


class AiUsage(Base):
    __tablename__ = "ai_usage"

    day: Mapped[str] = mapped_column(String(10), primary_key=True)          # local date, YYYY-MM-DD
    service: Mapped[str] = mapped_column(String(20), primary_key=True)      # claude | brave
    model: Mapped[str] = mapped_column(String(80), primary_key=True, default="")
    calls: Mapped[int] = mapped_column(Integer, default=0)
    searches: Mapped[int] = mapped_column(Integer, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    usd: Mapped[float] = mapped_column(Float, default=0.0)
    unpriced: Mapped[int] = mapped_column(Integer, default=0)               # calls to a model without a known price
