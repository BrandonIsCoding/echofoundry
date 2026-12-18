"""Forward-return labels with explicit, auditable timing guarantees.

A label answers: "if we had acted on this event as soon as it was realistically
tradeable, what would the stock have done, relative to the market?"

Definition (version v1):

* Entry: the adjusted OPEN of the session returned by
  ``first_tradeable_time`` (so never a price printed before the information
  could be used).
* Exit: the adjusted CLOSE of the ``horizon``-th session, counting the entry
  session as session 1. ``horizon=1`` is open-to-close on the tradeable day.
  Sessions are counted with the exchange calendar, NOT by position in the
  price table, so a missing or rejected bar can never silently stretch the
  window.
* Return: total return via ``open_to_close_return`` (entry and exit share one
  adjustment regime).
* Abnormal return: stock return minus benchmark return over the same window.
* If any required bar is missing the label does not exist
  (``LabelUnavailable``). We never forward-fill or shorten the window.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from app.market_time import DEFAULT_DELAY, TradingCalendar, first_tradeable_time
from app.price_adjust import AdjustedBar, open_to_close_return

LABEL_VERSION = "v1"
DEFAULT_HORIZONS = (1, 5, 21)


class LabelUnavailable(Exception):
    """A label cannot be computed; ``reason`` is a stable, countable string."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class Label:
    """One forward-return label plus everything needed to audit its timing."""

    horizon: int
    available_at: datetime  # when the information became public
    delay: timedelta  # assumed processing + order latency
    tradeable_at: datetime  # first moment the rule allows trading
    entry_open_at: datetime  # when the entry price was actually printed
    entry_date: date
    exit_date: date
    stock_return: float
    benchmark_return: float
    abnormal_return: float
    version: str = LABEL_VERSION


def index_bars(bars: Iterable[AdjustedBar]) -> dict[date, AdjustedBar]:
    """Index adjusted bars by session date for O(1) lookup."""
    return {bar.price_date: bar for bar in bars}


def session_after(calendar: TradingCalendar, day: date, sessions: int) -> date:
    """The session ``sessions`` sessions after ``day`` (0 returns ``day``)."""
    for _ in range(sessions):
        day = calendar.next_session(day)

    return day


def _require(
    bars: Mapping[date, AdjustedBar],
    day: date,
    what: str,
) -> AdjustedBar:
    bar = bars.get(day)

    if bar is None:
        raise LabelUnavailable(f"no {what} bar")

    return bar


def compute_label(
    *,
    available_at: datetime,
    stock: Mapping[date, AdjustedBar],
    benchmark: Mapping[date, AdjustedBar],
    calendar: TradingCalendar,
    horizon: int,
    delay: timedelta = DEFAULT_DELAY,
) -> Label:
    """Compute one label, or raise ``LabelUnavailable`` with a reason."""
    if horizon < 1:
        raise ValueError("horizon must be at least 1 session.")

    timing = first_tradeable_time(available_at, calendar, delay)
    entry_date = timing.session_date
    exit_date = session_after(calendar, entry_date, horizon - 1)

    stock_entry = _require(stock, entry_date, "stock entry")
    stock_exit = _require(stock, exit_date, "stock exit")
    benchmark_entry = _require(benchmark, entry_date, "benchmark entry")
    benchmark_exit = _require(benchmark, exit_date, "benchmark exit")

    stock_return = open_to_close_return(stock_entry, stock_exit)
    benchmark_return = open_to_close_return(benchmark_entry, benchmark_exit)

    return Label(
        horizon=horizon,
        available_at=available_at,
        delay=delay,
        tradeable_at=timing.tradeable_at,
        entry_open_at=calendar.session_open(entry_date).astimezone(timezone.utc),
        entry_date=entry_date,
        exit_date=exit_date,
        stock_return=stock_return,
        benchmark_return=benchmark_return,
        abnormal_return=stock_return - benchmark_return,
    )


def check_label_timing(label: Label) -> list[str]:
    """Return every timing rule a label breaks (empty list means clean).

    This is the leakage guard: it is run in tests and can be run over every
    stored label as an audit.
    """
    violations: list[str] = []

    if label.tradeable_at <= label.available_at:
        violations.append("tradeable_at is not after available_at")

    if label.entry_open_at < label.tradeable_at:
        violations.append("entry price printed before tradeable_at")

    if label.entry_open_at <= label.available_at + label.delay:
        violations.append("entry price printed before the information was usable")

    if label.exit_date < label.entry_date:
        violations.append("exit is before entry")

    return violations
