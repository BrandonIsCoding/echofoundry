from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

if TYPE_CHECKING:
    from app.models.price_bar import PriceBar
    from app.models.price_reject import PriceReject


class PriceSnapshot(Base):
    """One immutable fetch of a ticker's daily price history.

    Sources restate history on every query (dividends rescale earlier
    adjusted closes, splits rescale earlier prices), so bars from different
    fetches are never mixed. A series is always read from exactly one
    snapshot; refresh by re-fetching the full range.
    """

    __tablename__ = "price_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)

    ticker: Mapped[str] = mapped_column(String(16), nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)

    requested_start: Mapped[date] = mapped_column(Date, nullable=False)
    requested_end: Mapped[date] = mapped_column(Date, nullable=False)

    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    library_version: Mapped[str | None] = mapped_column(String(32))

    bar_count: Mapped[int] = mapped_column(Integer, nullable=False)
    reject_count: Mapped[int] = mapped_column(Integer, nullable=False)

    # SHA-256 over the bar values; identical data -> identical hash.
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    bars: Mapped[list[PriceBar]] = relationship(
        back_populates="snapshot",
        cascade="all, delete-orphan",
        order_by="PriceBar.price_date",
    )

    rejects: Mapped[list[PriceReject]] = relationship(
        back_populates="snapshot",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        CheckConstraint(
            "requested_start <= requested_end",
            name="valid_snapshot_range",
        ),
        CheckConstraint(
            "bar_count >= 0 AND reject_count >= 0",
            name="nonnegative_snapshot_counts",
        ),
        CheckConstraint(
            "length(content_hash) = 64",
            name="valid_snapshot_content_hash",
        ),
        UniqueConstraint(
            "ticker",
            "source",
            "requested_start",
            "requested_end",
            "content_hash",
            name="uq_price_snapshots_identity",
        ),
        Index(
            "ix_price_snapshots_ticker_retrieved_at",
            "ticker",
            "retrieved_at",
        ),
    )
