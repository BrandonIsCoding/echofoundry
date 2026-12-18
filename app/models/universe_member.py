from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class UniverseMember(Base):
    """One company in a named, versioned research universe."""

    __tablename__ = "universe_members"

    id: Mapped[int] = mapped_column(primary_key=True)

    universe_version: Mapped[str] = mapped_column(String(32), nullable=False)
    ticker: Mapped[str] = mapped_column(String(16), nullable=False)
    cik: Mapped[str] = mapped_column(String(10), nullable=False)
    company_name: Mapped[str] = mapped_column(String(256), nullable=False)
    sector: Mapped[str] = mapped_column(String(64), nullable=False)

    # Comma-separated predecessor CIKs (corporate reorganizations), or NULL.
    extra_ciks: Mapped[str | None] = mapped_column(String(128))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    __table_args__ = (
        CheckConstraint("length(cik) = 10", name="valid_universe_cik"),
        UniqueConstraint(
            "universe_version",
            "ticker",
            name="uq_universe_members_version_ticker",
        ),
        Index("ix_universe_members_cik", "cik"),
    )