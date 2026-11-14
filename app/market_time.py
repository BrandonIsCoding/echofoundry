"""Map "when information became public" to "when it could first be traded".

This is EchoFoundry's central look-ahead guard. Every label, backtest entry
and signal cutoff must start at or after the time returned here. Getting it
wrong (for example, entering at the open of the day a filing was accepted
after the close) leaks the future into the past.

The rule is deliberately simple and conservative:

    ready_at    = available_at + delay
    tradeable_at = the first regular-session open strictly after ready_at

* Accepted before the open (pre-market): tradeable at that day's open,
  provided the delay still leaves ready_at before the open.
* Accepted during the session or after the close: tradeable at the next
  session's open. With daily bars we cannot model intraday fills, so we do
  not pretend we could trade at a price printed before the news was usable.
* Accepted on a weekend or market holiday: next session's open.

``delay`` stands for processing plus order-submission latency. It is a
modelling assumption, so report results at several values (for example 0,
15 and 60 minutes) instead of treating any single value as truth.

The strict "open > ready_at" comparison is intentional: an order that becomes
possible exactly at the open cannot receive the opening print.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Protocol
from zoneinfo import ZoneInfo

NEW_YORK = ZoneInfo("America/New_York")

DEFAULT_DELAY = timedelta(minutes=15)

# Sessions are at most a long weekend apart; this only stops a broken
# calendar implementation from looping forever.
_MAX_SESSION_SEARCH = 10


class TradingCalendar(Protocol):
    """The three calendar operations the timing rule needs.

    Dates are exchange-local calendar dates. ``session_open`` must return a
    timezone-aware datetime.
    """

    def first_session_on_or_after(self, day: date) -> date: ...

    def next_session(self, day: date) -> date:
        """The first session strictly after ``day``."""
        ...

    def session_open(self, day: date) -> datetime: ...


@dataclass(frozen=True, slots=True)
class TradeableTime:
    """Auditable result of the timing rule for one piece of information."""

    available_at: datetime
    tradeable_at: datetime  # timezone-aware, UTC
    session_date: date  # exchange-local date of the session that opens
    delay: timedelta


def first_tradeable_time(
    available_at: datetime,
    calendar: TradingCalendar,
    delay: timedelta = DEFAULT_DELAY,
) -> TradeableTime:
    """Return the first session open at which ``available_at`` is tradeable."""
    if available_at.tzinfo is None or available_at.utcoffset() is None:
        raise ValueError("available_at must include timezone information.")

    if delay < timedelta(0):
        raise ValueError("delay cannot be negative.")

    ready_at = available_at + delay
    local_day = ready_at.astimezone(NEW_YORK).date()
    session = calendar.first_session_on_or_after(local_day)

    for _ in range(_MAX_SESSION_SEARCH):
        opens_at = calendar.session_open(session)

        if opens_at.tzinfo is None or opens_at.utcoffset() is None:
            raise ValueError(
                "Calendar returned a session open without timezone "
                f"information for {session}."
            )

        if opens_at > ready_at:
            return TradeableTime(
                available_at=available_at,
                tradeable_at=opens_at.astimezone(timezone.utc),
                session_date=session,
                delay=delay,
            )

        session = calendar.next_session(session)

    raise RuntimeError(
        f"No tradeable session found within {_MAX_SESSION_SEARCH} sessions "
        f"of {available_at.isoformat()}."
    )


class ExchangeCalendarsAdapter:
    """Adapt the ``exchange_calendars`` package to ``TradingCalendar``.

    Install with ``pip install exchange-calendars``. The default calendar is
    NYSE ("XNYS"). Pass ``start`` early enough to cover your oldest filing:
    the library only knows a limited window and raises when asked about dates
    outside it.
    """

    def __init__(
        self,
        calendar_name: str = "XNYS",
        start: str | date | None = None,
        end: str | date | None = None,
    ) -> None:
        import exchange_calendars as xcals

        kwargs = {}
        if start is not None:
            kwargs["start"] = start
        if end is not None:
            kwargs["end"] = end

        self._calendar = xcals.get_calendar(calendar_name, **kwargs)

    def first_session_on_or_after(self, day: date) -> date:
        import pandas as pd

        return self._calendar.date_to_session(
            pd.Timestamp(day), direction="next"
        ).date()

    def next_session(self, day: date) -> date:
        import pandas as pd

        return self._calendar.next_session(pd.Timestamp(day)).date()

    def session_open(self, day: date) -> datetime:
        import pandas as pd

        return self._calendar.session_open(pd.Timestamp(day)).to_pydatetime()