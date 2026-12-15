"""Build labels for every stored filing event of one ticker (read-only)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.labels import (
    DEFAULT_HORIZONS,
    Label,
    LabelUnavailable,
    compute_label,
    index_bars,
)
from app.market_time import DEFAULT_DELAY, TradingCalendar
from app.models.event import Event
from app.price_series import latest_snapshot, load_adjusted_series


@dataclass(frozen=True, slots=True)
class EventLabel:
    event_id: int
    label: Label


@dataclass(frozen=True, slots=True)
class LabelBuildResult:
    """Labels plus the provenance needed to reproduce them."""

    ticker: str
    benchmark_ticker: str
    stock_snapshot_id: int
    benchmark_snapshot_id: int
    labels: list[EventLabel]
    unavailable: list[tuple[int, int, str]]  # (event_id, horizon, reason)


def build_labels_for_ticker(
    session: Session,
    ticker: str,
    calendar: TradingCalendar,
    *,
    horizons: tuple[int, ...] = DEFAULT_HORIZONS,
    delay: timedelta = DEFAULT_DELAY,
    benchmark_ticker: str = "SPY",
    event_type: str = "sec_filing",
) -> LabelBuildResult:
    """Compute labels for each event of ``ticker`` from one snapshot per series.

    Uses the most recent price snapshot of the stock and of the benchmark.
    Their ids are returned so any label set can be reproduced exactly.
    """
    ticker = ticker.strip().upper()
    benchmark_ticker = benchmark_ticker.strip().upper()

    stock_snapshot = latest_snapshot(session, ticker)
    if stock_snapshot is None:
        raise ValueError(f"No price snapshot for {ticker}; ingest its prices first.")

    benchmark_snapshot = latest_snapshot(session, benchmark_ticker)
    if benchmark_snapshot is None:
        raise ValueError(
            f"No price snapshot for benchmark {benchmark_ticker}; ingest it first."
        )

    stock = index_bars(load_adjusted_series(session, stock_snapshot.id))
    benchmark = index_bars(load_adjusted_series(session, benchmark_snapshot.id))

    events = session.scalars(
        select(Event)
        .where(Event.ticker == ticker, Event.event_type == event_type)
        .order_by(Event.available_at, Event.id)
    ).all()

    labels: list[EventLabel] = []
    unavailable: list[tuple[int, int, str]] = []

    for event in events:
        for horizon in horizons:
            try:
                label = compute_label(
                    available_at=event.available_at,
                    stock=stock,
                    benchmark=benchmark,
                    calendar=calendar,
                    horizon=horizon,
                    delay=delay,
                )
            except LabelUnavailable as error:
                unavailable.append((event.id, horizon, error.reason))
                continue

            labels.append(EventLabel(event_id=event.id, label=label))

    return LabelBuildResult(
        ticker=ticker,
        benchmark_ticker=benchmark_ticker,
        stock_snapshot_id=stock_snapshot.id,
        benchmark_snapshot_id=benchmark_snapshot.id,
        labels=labels,
        unavailable=unavailable,
    )
