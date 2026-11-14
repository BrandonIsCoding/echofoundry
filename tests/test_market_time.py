"""Tests for app.market_time.

Written with the standard library's unittest so they run under either
``python -m unittest`` or ``pytest``. The core rule is tested against a small
fake calendar (no network, no third-party packages). Tests against the real
NYSE calendar run only if ``exchange_calendars`` is installed.
"""

import importlib.util
import unittest
from datetime import date, datetime, time, timedelta, timezone

from app.market_time import (
    DEFAULT_DELAY,
    NEW_YORK,
    ExchangeCalendarsAdapter,
    first_tradeable_time,
)

UTC = timezone.utc


def ny(year, month, day, hour=0, minute=0, second=0):
    return datetime(year, month, day, hour, minute, second, tzinfo=NEW_YORK)


class FakeCalendar:
    """Weekdays are sessions except listed holidays; the open is 09:30 NY."""

    def __init__(self, holidays=()):
        self.holidays = set(holidays)

    def _is_session(self, day):
        return day.weekday() < 5 and day not in self.holidays

    def first_session_on_or_after(self, day):
        while not self._is_session(day):
            day += timedelta(days=1)
        return day

    def next_session(self, day):
        return self.first_session_on_or_after(day + timedelta(days=1))

    def session_open(self, day):
        return datetime.combine(day, time(9, 30), tzinfo=NEW_YORK)


CAL = FakeCalendar(holidays={date(2024, 2, 19), date(2024, 5, 27)})


class TestRule(unittest.TestCase):
    def test_pre_market_acceptance_trades_at_same_day_open(self):
        result = first_tradeable_time(ny(2024, 2, 6, 8, 0), CAL)
        self.assertEqual(result.tradeable_at, ny(2024, 2, 6, 9, 30))
        self.assertEqual(result.session_date, date(2024, 2, 6))

    def test_delay_can_push_a_pre_open_filing_to_next_session(self):
        # 09:20 + 15 minutes = 09:35, after the 09:30 open.
        result = first_tradeable_time(ny(2024, 2, 6, 9, 20), CAL)
        self.assertEqual(result.tradeable_at, ny(2024, 2, 7, 9, 30))

    def test_ready_exactly_at_open_is_not_tradeable_at_that_open(self):
        # 09:15 + 15 minutes lands exactly on the open: strict comparison.
        result = first_tradeable_time(ny(2024, 2, 6, 9, 15), CAL)
        self.assertEqual(result.tradeable_at, ny(2024, 2, 7, 9, 30))

        just_before = first_tradeable_time(ny(2024, 2, 6, 9, 14, 59), CAL)
        self.assertEqual(just_before.tradeable_at, ny(2024, 2, 6, 9, 30))

    def test_zero_delay_boundary(self):
        zero = timedelta(0)
        at_open = first_tradeable_time(ny(2024, 2, 6, 9, 30), CAL, zero)
        self.assertEqual(at_open.tradeable_at, ny(2024, 2, 7, 9, 30))

        before = first_tradeable_time(ny(2024, 2, 6, 9, 29, 59), CAL, zero)
        self.assertEqual(before.tradeable_at, ny(2024, 2, 6, 9, 30))

    def test_intraday_acceptance_waits_for_next_open(self):
        result = first_tradeable_time(ny(2024, 2, 6, 11, 0), CAL)
        self.assertEqual(result.tradeable_at, ny(2024, 2, 7, 9, 30))

    def test_after_close_friday_goes_to_monday(self):
        result = first_tradeable_time(ny(2024, 2, 9, 16, 30), CAL)
        self.assertEqual(result.tradeable_at, ny(2024, 2, 12, 9, 30))

    def test_weekend_acceptance_goes_to_monday(self):
        for day in (10, 11):
            with self.subTest(day=day):
                result = first_tradeable_time(ny(2024, 2, day, 12, 0), CAL)
                self.assertEqual(result.tradeable_at, ny(2024, 2, 12, 9, 30))

    def test_holiday_is_skipped(self):
        # Friday after close, Monday 2024-05-27 is a holiday in CAL.
        result = first_tradeable_time(ny(2024, 5, 24, 17, 0), CAL)
        self.assertEqual(result.tradeable_at, ny(2024, 5, 28, 9, 30))

    def test_utc_input_is_converted_correctly(self):
        # 13:00 UTC on 2024-02-06 is 08:00 in New York (EST).
        result = first_tradeable_time(datetime(2024, 2, 6, 13, 0, tzinfo=UTC), CAL)
        self.assertEqual(result.tradeable_at, datetime(2024, 2, 6, 14, 30, tzinfo=UTC))

    def test_result_is_utc_and_tracks_daylight_saving(self):
        # Friday before the 2024-03-10 clock change, after close (EST).
        # Monday's open is 09:30 EDT = 13:30 UTC, not 14:30 UTC.
        result = first_tradeable_time(ny(2024, 3, 8, 17, 0), CAL)
        self.assertEqual(result.tradeable_at, datetime(2024, 3, 11, 13, 30, tzinfo=UTC))
        self.assertEqual(result.tradeable_at.utcoffset(), timedelta(0))

    def test_result_records_inputs_for_auditing(self):
        available = ny(2024, 2, 6, 11, 0)
        result = first_tradeable_time(available, CAL, timedelta(minutes=5))
        self.assertEqual(result.available_at, available)
        self.assertEqual(result.delay, timedelta(minutes=5))

    def test_naive_datetime_rejected(self):
        with self.assertRaises(ValueError):
            first_tradeable_time(datetime(2024, 2, 6, 8, 0), CAL)

    def test_negative_delay_rejected(self):
        with self.assertRaises(ValueError):
            first_tradeable_time(ny(2024, 2, 6, 8, 0), CAL, timedelta(minutes=-1))


class TestInvariants(unittest.TestCase):
    """Properties that must hold for every timestamp, not just hand-picked ones."""

    def test_sweep_across_holiday_weekends_and_dst_change(self):
        start = datetime(2024, 2, 1, tzinfo=UTC)
        end = datetime(2024, 3, 20, tzinfo=UTC)
        step = timedelta(minutes=17)

        for delay in (timedelta(0), DEFAULT_DELAY, timedelta(hours=1)):
            previous = None
            current = start

            while current < end:
                result = first_tradeable_time(current, CAL, delay)
                local = result.tradeable_at.astimezone(NEW_YORK)

                # Never trades before the information was usable.
                self.assertGreater(result.tradeable_at, current + delay)
                # Always lands on a real session open.
                self.assertEqual((local.hour, local.minute), (9, 30))
                self.assertLess(local.weekday(), 5)
                self.assertNotIn(local.date(), CAL.holidays)
                # Later information is never tradeable earlier.
                if previous is not None:
                    self.assertGreaterEqual(result.tradeable_at, previous)

                previous = result.tradeable_at
                current += step


@unittest.skipUnless(
    importlib.util.find_spec("exchange_calendars") is not None,
    "exchange_calendars is not installed",
)
class TestRealNyseCalendar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.calendar = ExchangeCalendarsAdapter("XNYS", start="2015-01-01")

    def test_good_friday_is_skipped(self):
        # Thursday 2024-03-28 after close; Friday 03-29 was Good Friday.
        result = first_tradeable_time(ny(2024, 3, 28, 17, 0), self.calendar)
        self.assertEqual(result.session_date, date(2024, 4, 1))
        self.assertEqual(result.tradeable_at, ny(2024, 4, 1, 9, 30))

    def test_juneteenth_is_skipped(self):
        # Wednesday 2024-06-19 was a market holiday.
        result = first_tradeable_time(ny(2024, 6, 18, 17, 0), self.calendar)
        self.assertEqual(result.session_date, date(2024, 6, 20))

    def test_matches_fake_calendar_on_an_ordinary_week(self):
        available = ny(2024, 2, 6, 11, 0)
        real = first_tradeable_time(available, self.calendar)
        fake = first_tradeable_time(available, CAL)
        self.assertEqual(real.tradeable_at, fake.tradeable_at)


if __name__ == "__main__":
    unittest.main()
