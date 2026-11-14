"""Turn one snapshot's bars into a consistent, total-return-adjusted series.

Pure functions only (no database), so they are easy to test.

Key point: Adj Close is scaled by a per-day factor f = adjusted_close / close,
but Open, High and Low are NOT. If you enter at the (unadjusted) open and exit
at the adjusted close, the two prices sit in different adjustment regimes and
the return is wrong. Every price on a given day shares that day's factor, so
adjusted open/high/low are price * f.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Protocol


class BarLike(Protocol):
    """Anything with daily bar fields: ORM rows or ingest dataclasses."""

    @property
    def price_date(self) -> date: ...
    @property
    def open_price(self) -> float: ...
    @property
    def high_price(self) -> float: ...
    @property
    def low_price(self) -> float: ...
    @property
    def close_price(self) -> float: ...
    @property
    def adjusted_close(self) -> float | None: ...
    @property
    def volume(self) -> int: ...


@dataclass(frozen=True, slots=True)
class AdjustedBar:
    price_date: date
    adj_open: float
    adj_high: float
    adj_low: float
    adj_close: float
    volume: int
    factor: float  # adjusted_close / close for that day


def adjust_bars(bars: Iterable[BarLike]) -> list[AdjustedBar]:
    """Apply each day's adjustment factor to all four prices."""
    adjusted: list[AdjustedBar] = []

    for bar in sorted(bars, key=lambda item: item.price_date):
        if bar.adjusted_close is None:
            raise ValueError(f"{bar.price_date}: adjusted_close is missing")

        if bar.close_price <= 0:
            raise ValueError(f"{bar.price_date}: non-positive close")

        factor = bar.adjusted_close / bar.close_price

        if not math.isfinite(factor) or factor <= 0:
            raise ValueError(f"{bar.price_date}: invalid adjustment factor")

        adjusted.append(
            AdjustedBar(
                price_date=bar.price_date,
                adj_open=bar.open_price * factor,
                adj_high=bar.high_price * factor,
                adj_low=bar.low_price * factor,
                adj_close=bar.adjusted_close,
                volume=bar.volume,
                factor=factor,
            )
        )

    return adjusted


def open_to_close_return(entry: AdjustedBar, exit_: AdjustedBar) -> float:
    """Total return from the entry day's open to the exit day's close."""
    if exit_.price_date < entry.price_date:
        raise ValueError("exit must not be before entry")

    return exit_.adj_close / entry.adj_open - 1.0


def adjustment_inconsistencies(
    bars: Iterable[BarLike],
    tolerance: float = 1e-4,
) -> list[date]:
    """Dates where the adjustment factor drops versus the previous day.

    Within one consistent snapshot the factor can only rise toward 1 over
    time (each later dividend scales fewer earlier days). A drop is the
    fingerprint of stitching bars fetched at different times.
    """
    factors = [(item.price_date, item.factor) for item in adjust_bars(bars)]

    return [
        current_date
        for (_, previous), (current_date, current) in zip(factors, factors[1:])
        if current < previous * (1.0 - tolerance)
    ]
