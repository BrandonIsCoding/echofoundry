from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    Float,
    ForeignKey,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

if TYPE_CHECKING:
    from app.models.price_snapshot import PriceSnapshot


class PriceBar(Base):
    """One daily OHLCV bar belonging to exactly one PriceSnapshot."""

    __tablename__ = "price_bars"

    id: Mapped[int] = mapped_column(primary_key=True)

    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("price_snapshots.id", ondelete="CASCADE"),
        nullable=False,
    )

    price_date: Mapped[date] = mapped_column(Date, nullable=False)

    open_price: Mapped[float] = mapped_column(Float, nullable=False)
    high_price: Mapped[float] = mapped_column(Float, nullable=False)
    low_price: Mapped[float] = mapped_column(Float, nullable=False)
    close_price: Mapped[float] = mapped_column(Float, nullable=False)
    adjusted_close: Mapped[float] = mapped_column(Float, nullable=False)

    volume: Mapped[int] = mapped_column(BigInteger, nullable=False)

    dividend: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        server_default="0",
    )

    split_factor: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        server_default="1",
    )

    snapshot: Mapped[PriceSnapshot] = relationship(back_populates="bars")

    __table_args__ = (
        CheckConstraint(
            "open_price > 0 AND high_price > 0 "
            "AND low_price > 0 AND close_price > 0",
            name="positive_ohlc_prices",
        ),
        CheckConstraint(
            "adjusted_close > 0",
            name="positive_adjusted_close",
        ),
        CheckConstraint(
            "high_price >= low_price",
            name="valid_high_low_range",
        ),
        CheckConstraint(
            "open_price BETWEEN low_price AND high_price",
            name="open_within_daily_range",
        ),
        CheckConstraint(
            "close_price BETWEEN low_price AND high_price",
            name="close_within_daily_range",
        ),
        CheckConstraint("volume >= 0", name="nonnegative_volume"),
        CheckConstraint("dividend >= 0", name="nonnegative_dividend"),
        CheckConstraint("split_factor > 0", name="positive_split_factor"),
        UniqueConstraint(
            "snapshot_id",
            "price_date",
            name="uq_price_bars_snapshot_date",
        ),
    )
