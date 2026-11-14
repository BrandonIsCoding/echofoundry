"""Fetch daily price history as one immutable, auditable snapshot.

Why snapshots: free sources such as yfinance restate history every time they
are queried. A new dividend rescales every earlier adjusted close, and a new
split rescales every earlier price (``Close`` is already split-adjusted as of
the moment you fetch it). Rows fetched on different days therefore live in
different adjustment regimes, and stitching them together silently corrupts
returns. So one fetch is one snapshot, and a series is only ever read from a
single snapshot. To refresh, re-fetch the full range; never append.

Bad bars (NaN, high < low, duplicate dates, ...) are quarantined into
``rejects`` with a reason instead of aborting the whole ticker.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

PRICE_SOURCE = "yfinance"
DEFAULT_CURRENCY = "USD"
NEW_YORK = ZoneInfo("America/New_York")

# Yahoo's Adj Close arrives with float32-like precision and varies between
# otherwise identical requests: measured at up to ~8e-7 relative on AAPL
# (2015-2026) across fetches minutes apart. Every other field was identical.
# A real restatement (a dividend after the range end) moves adjusted closes by
# roughly 1e-3, so 1e-5 sits ~12x above the noise and ~100x below real changes.
ADJUSTED_CLOSE_REL_TOLERANCE = 1e-5


@dataclass(frozen=True, slots=True)
class FetchedBar:
    """One validated daily OHLCV observation inside a snapshot."""

    price_date: date
    open_price: float
    high_price: float
    low_price: float
    close_price: float
    adjusted_close: float
    volume: int
    dividend: float
    split_factor: float


@dataclass(frozen=True, slots=True)
class RejectedBar:
    """A source row that failed validation, kept for audit."""

    price_date: date | None
    reason: str
    raw: dict[str, Any]  # JSON-safe copy of the source row


@dataclass(frozen=True, slots=True)
class PriceFetch:
    """Everything one fetch produced, ready to persist as a snapshot."""

    ticker: str
    source: str
    requested_start: date
    requested_end: date
    retrieved_at: datetime
    library_version: str | None
    currency: str
    bars: tuple[FetchedBar, ...]
    rejects: tuple[RejectedBar, ...]
    content_hash: str


def validate_bar(bar: FetchedBar) -> None:
    """Raise ValueError (with a readable reason) if a bar is unusable."""
    if min(
        bar.open_price, bar.high_price, bar.low_price, bar.close_price
    ) <= 0:
        raise ValueError("non-positive price")
    if bar.adjusted_close <= 0:
        raise ValueError("non-positive adjusted close")
    if bar.high_price < bar.low_price:
        raise ValueError("high < low")
    if not (bar.low_price <= bar.open_price <= bar.high_price):
        raise ValueError("open outside [low, high]")
    if not (bar.low_price <= bar.close_price <= bar.high_price):
        raise ValueError("close outside [low, high]")
    if bar.volume < 0:
        raise ValueError("negative volume")
    if bar.dividend < 0:
        raise ValueError("negative dividend")
    if bar.split_factor <= 0:
        raise ValueError("non-positive split_factor")


def _number(row: Any, key: str, default: float | None = None) -> float:
    """Read a finite float from a row; use ``default`` if absent or NaN."""
    value = row.get(key)

    if value is not None:
        number = float(value)
        if math.isfinite(number):
            return number

    if default is not None:
        return default

    raise ValueError(f"missing {key}")


def _json_safe(value: Any) -> Any:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)

    return number if math.isfinite(number) else None


def _build_bar(price_date: date, row: Any) -> FetchedBar:
    split_raw = _number(row, "Stock Splits", default=0.0)

    return FetchedBar(
        price_date=price_date,
        open_price=_number(row, "Open"),
        high_price=_number(row, "High"),
        low_price=_number(row, "Low"),
        close_price=_number(row, "Close"),
        adjusted_close=_number(row, "Adj Close"),
        volume=int(_number(row, "Volume")),
        dividend=_number(row, "Dividends", default=0.0),
        split_factor=split_raw if split_raw > 0 else 1.0,
    )


def bars_from_history(
    history: Any,
) -> tuple[list[FetchedBar], list[RejectedBar]]:
    """Turn a yfinance-style DataFrame into validated bars plus rejects.

    The first row seen for a date decides it; any later row for the same
    date is rejected as a duplicate, so the outcome is deterministic.
    """
    bars: list[FetchedBar] = []
    rejects: list[RejectedBar] = []
    seen: set[date] = set()

    for index, row in history.iterrows():
        price_date = index.date() if hasattr(index, "date") else index
        raw = {str(key): _json_safe(value) for key, value in row.items()}

        if price_date in seen:
            rejects.append(RejectedBar(price_date, "duplicate date", raw))
            continue

        seen.add(price_date)

        try:
            bar = _build_bar(price_date, row)
            validate_bar(bar)
        except (ValueError, TypeError, KeyError) as error:
            reason = str(error) or type(error).__name__
            rejects.append(RejectedBar(price_date, reason, raw))
            continue

        bars.append(bar)

    bars.sort(key=lambda bar: bar.price_date)
    return bars, rejects


def split_incomplete_sessions(
    bars: Iterable[FetchedBar],
    today: date,
) -> tuple[list[FetchedBar], list[RejectedBar]]:
    """Set aside bars for sessions that may still be forming.

    A bar dated today (exchange time) changes with every fetch while the
    market is open and can still be revised just after the close. Storing it
    would make two fetches minutes apart hash differently and would feed a
    half-finished price into research. Only sessions strictly before
    ``today`` count as complete; the rest are quarantined with a reason.
    """
    complete: list[FetchedBar] = []
    incomplete: list[RejectedBar] = []

    for bar in bars:
        if bar.price_date < today:
            complete.append(bar)
            continue

        incomplete.append(
            RejectedBar(
                price_date=bar.price_date,
                reason="incomplete session",
                raw={
                    "Open": bar.open_price,
                    "High": bar.high_price,
                    "Low": bar.low_price,
                    "Close": bar.close_price,
                    "Adj Close": bar.adjusted_close,
                    "Volume": bar.volume,
                    "Dividends": bar.dividend,
                    "Stock Splits": bar.split_factor,
                },
            )
        )

    return complete, incomplete


def bars_equivalent(
    left: Sequence[FetchedBar],
    right: Sequence[FetchedBar],
    rel_tol: float = ADJUSTED_CLOSE_REL_TOLERANCE,
) -> bool:
    """True if two bar sequences describe the same price history.

    Every field must match exactly except ``adjusted_close``, which may differ
    by up to ``rel_tol`` (relative) to absorb the source's per-request noise.
    Hashing cannot do this: any rounding scheme flips a share of rows that sit
    near a rounding boundary, so a tolerance comparison is the robust test.
    """
    if len(left) != len(right):
        return False

    for a, b in zip(
        sorted(left, key=lambda bar: bar.price_date),
        sorted(right, key=lambda bar: bar.price_date),
    ):
        exact_a = (
            a.price_date, a.open_price, a.high_price, a.low_price,
            a.close_price, a.volume, a.dividend, a.split_factor,
        )
        exact_b = (
            b.price_date, b.open_price, b.high_price, b.low_price,
            b.close_price, b.volume, b.dividend, b.split_factor,
        )

        if exact_a != exact_b:
            return False

        if abs(a.adjusted_close - b.adjusted_close) > rel_tol * abs(b.adjusted_close):
            return False

    return True


def hash_bars(bars: Iterable[FetchedBar]) -> str:
    """Deterministic SHA-256 over the bar values (not retrieval metadata).

    Identical data hashes identically (the fast path for "nothing changed").
    The hash is exact, so it also changes with the source's tiny per-request
    noise in adjusted_close; persistence therefore falls back to
    ``bars_equivalent`` before treating a different hash as a new snapshot.
    """
    digest = hashlib.sha256()

    for bar in sorted(bars, key=lambda item: item.price_date):
        line = "|".join(
            (
                bar.price_date.isoformat(),
                repr(bar.open_price),
                repr(bar.high_price),
                repr(bar.low_price),
                repr(bar.close_price),
                repr(bar.adjusted_close),
                repr(bar.volume),
                repr(bar.dividend),
                repr(bar.split_factor),
            )
        )
        digest.update(line.encode("utf-8"))
        digest.update(b"\n")

    return digest.hexdigest()


def fetch_price_history(
    ticker: str,
    start: date,
    end: date,
) -> PriceFetch:
    """Fetch one ticker's daily bars, inclusive of ``end``, as a snapshot."""
    import yfinance as yf  # imported lazily so the rest of the module tests offline

    ticker = ticker.strip().upper()

    if not ticker:
        raise ValueError("ticker cannot be empty.")

    if start > end:
        raise ValueError("start must not be after end.")

    # yfinance's `end` is exclusive; +1 day makes the caller's range inclusive.
    history = yf.Ticker(ticker).history(
        start=start.isoformat(),
        end=(end + timedelta(days=1)).isoformat(),
        auto_adjust=False,
        actions=True,
    )

    retrieved_at = datetime.now(timezone.utc)

    if history.empty:
        bars: list[FetchedBar] = []
        rejects: list[RejectedBar] = []
    else:
        bars, rejects = bars_from_history(history)
        today = datetime.now(NEW_YORK).date()
        bars, incomplete = split_incomplete_sessions(bars, today)
        rejects.extend(incomplete)

    return PriceFetch(
        ticker=ticker,
        source=PRICE_SOURCE,
        requested_start=start,
        requested_end=end,
        retrieved_at=retrieved_at,
        library_version=getattr(yf, "__version__", None),
        currency=DEFAULT_CURRENCY,
        bars=tuple(bars),
        rejects=tuple(rejects),
        content_hash=hash_bars(bars),
    )