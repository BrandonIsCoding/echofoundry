"""Read price series from exactly one snapshot, never a mixture."""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.price_bar import PriceBar
from app.models.price_snapshot import PriceSnapshot
from app.price_adjust import AdjustedBar, adjust_bars


def latest_snapshot(
    session: Session,
    ticker: str,
    *,
    source: str = "yfinance",
    covering_start: date | None = None,
    covering_end: date | None = None,
) -> PriceSnapshot | None:
    """Most recently retrieved snapshot whose range covers the request."""
    statement = select(PriceSnapshot).where(
        PriceSnapshot.ticker == ticker.strip().upper(),
        PriceSnapshot.source == source,
    )

    if covering_start is not None:
        statement = statement.where(
            PriceSnapshot.requested_start <= covering_start
        )

    if covering_end is not None:
        statement = statement.where(
            PriceSnapshot.requested_end >= covering_end
        )

    statement = statement.order_by(
        PriceSnapshot.retrieved_at.desc(),
        PriceSnapshot.id.desc(),
    ).limit(1)

    return session.scalar(statement)


def load_adjusted_series(
    session: Session,
    snapshot_id: int,
) -> list[AdjustedBar]:
    """All bars of one snapshot, adjusted and sorted by date."""
    rows = session.scalars(
        select(PriceBar)
        .where(PriceBar.snapshot_id == snapshot_id)
        .order_by(PriceBar.price_date)
    ).all()

    return adjust_bars(rows)
