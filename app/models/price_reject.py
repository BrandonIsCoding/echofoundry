from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, Date, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

if TYPE_CHECKING:
    from app.models.price_snapshot import PriceSnapshot


class PriceReject(Base):
    """A source row quarantined during a fetch, with the reason it failed."""

    __tablename__ = "price_rejects"

    id: Mapped[int] = mapped_column(primary_key=True)

    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("price_snapshots.id", ondelete="CASCADE"),
        nullable=False,
    )

    price_date: Mapped[date | None] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(String(256), nullable=False)
    raw_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)

    snapshot: Mapped[PriceSnapshot] = relationship(back_populates="rejects")

    __table_args__ = (
        Index("ix_price_rejects_snapshot_id", "snapshot_id"),
    )
