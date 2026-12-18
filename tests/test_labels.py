"""Tests for app.labels: timing, horizon counting, missing data, leakage guard."""

import unittest
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

from app.labels import (
    LabelUnavailable,
    check_label_timing,
    compute_label,
    index_bars,
)
from app.price_adjust import AdjustedBar
from tests.test_market_time import CAL, ny

UTC = timezone.utc


def make_series(first, last, base, skip=()):
    """Bars whose prices encode the session index: open = base + i,
    close = base + i + 0.5, adjustment factor 1."""
    bars = []
    day = CAL.first_session_on_or_after(first)
    i = 0

    while day <= last:
        open_ = base + i
        if day not in skip:
            bars.append(
                AdjustedBar(day, open_, open_ + 2, open_ - 1, open_ + 0.5, 1000, 1.0)
            )
        day = CAL.next_session(day)
        i += 1

    return index_bars(bars)


FIRST, LAST = date(2024, 1, 2), date(2024, 2, 29)
STOCK = make_series(FIRST, LAST, 100)
BENCH = make_series(FIRST, LAST, 400)


def label(available_at, horizon=1, stock=STOCK, bench=BENCH, **kwargs):
    return compute_label(
        available_at=available_at,
        stock=stock,
        benchmark=bench,
        calendar=CAL,
        horizon=horizon,
        **kwargs,
    )


class TestComputeLabel(unittest.TestCase):
    def test_after_close_filing_enters_next_session_open_and_exits_same_close(self):
        # Thu 2024-02-01 17:00 -> Fri 2024-02-02 is session index 23:
        # open 123, close 123.5.
        result = label(ny(2024, 2, 1, 17, 0), horizon=1)
        self.assertEqual(result.entry_date, date(2024, 2, 2))
        self.assertEqual(result.exit_date, date(2024, 2, 2))
        self.assertAlmostEqual(result.stock_return, 0.5 / 123)
        self.assertAlmostEqual(result.benchmark_return, 0.5 / 423)
        self.assertAlmostEqual(result.abnormal_return, 0.5 / 123 - 0.5 / 423)

    def test_multi_session_horizon_exits_at_the_horizon_th_close(self):
        # Entry Fri Feb 2 (index 23); h=3 -> Feb 2, Feb 5, Feb 6 (index 25).
        result = label(ny(2024, 2, 1, 17, 0), horizon=3)
        self.assertEqual(result.exit_date, date(2024, 2, 6))
        self.assertAlmostEqual(result.stock_return, 125.5 / 123 - 1)

    def test_pre_market_filing_enters_same_day(self):
        result = label(ny(2024, 2, 1, 8, 0), horizon=1)
        self.assertEqual(result.entry_date, date(2024, 2, 1))

    def test_delay_pushes_a_pre_open_filing_to_the_next_session(self):
        with_delay = label(ny(2024, 2, 1, 9, 20))
        no_delay = label(ny(2024, 2, 1, 9, 20), delay=timedelta(0))
        self.assertEqual(with_delay.entry_date, date(2024, 2, 2))
        self.assertEqual(no_delay.entry_date, date(2024, 2, 1))

    def test_horizon_counts_sessions_across_a_holiday(self):
        # Thu Feb 15 after close -> entry Fri Feb 16; Feb 19 is a holiday.
        result = label(ny(2024, 2, 15, 17, 0), horizon=3)
        self.assertEqual(result.entry_date, date(2024, 2, 16))
        self.assertEqual(result.exit_date, date(2024, 2, 21))

    def test_missing_middle_bar_does_not_stretch_the_window(self):
        gappy = make_series(FIRST, LAST, 100, skip={date(2024, 2, 20)})
        result = label(ny(2024, 2, 15, 17, 0), horizon=3, stock=gappy)
        self.assertEqual(result.exit_date, date(2024, 2, 21))

    def test_missing_required_bars_make_the_label_unavailable(self):
        cases = {
            "no stock entry bar": dict(stock=make_series(FIRST, LAST, 100, skip={date(2024, 2, 16)})),
            "no stock exit bar": dict(stock=make_series(FIRST, LAST, 100, skip={date(2024, 2, 21)})),
            "no benchmark entry bar": dict(bench=make_series(FIRST, LAST, 400, skip={date(2024, 2, 16)})),
            "no benchmark exit bar": dict(bench=make_series(FIRST, LAST, 400, skip={date(2024, 2, 21)})),
        }
        for reason, overrides in cases.items():
            with self.subTest(reason=reason):
                with self.assertRaises(LabelUnavailable) as context:
                    label(ny(2024, 2, 15, 17, 0), horizon=3, **overrides)
                self.assertEqual(context.exception.reason, reason)

    def test_exit_beyond_the_data_is_unavailable_not_shortened(self):
        # Entry Thu Feb 29 (last bar); h=3 would exit Mar 4: no data.
        with self.assertRaises(LabelUnavailable) as context:
            label(ny(2024, 2, 28, 17, 0), horizon=3)
        self.assertEqual(context.exception.reason, "no stock exit bar")

    def test_invalid_horizon_is_rejected(self):
        for horizon in (0, -1):
            with self.subTest(horizon=horizon):
                with self.assertRaises(ValueError):
                    label(ny(2024, 2, 1, 17, 0), horizon=horizon)


class TestLeakageGuard(unittest.TestCase):
    def test_no_label_violates_timing_across_many_timestamps(self):
        checked = 0
        current = datetime(2024, 1, 8, tzinfo=UTC)
        end = datetime(2024, 2, 20, tzinfo=UTC)

        while current < end:
            for horizon in (1, 5):
                try:
                    result = label(current, horizon=horizon)
                except LabelUnavailable:
                    continue
                self.assertEqual(check_label_timing(result), [], msg=str(current))
                checked += 1
            current += timedelta(minutes=53)

        self.assertGreater(checked, 100)

    def test_guard_catches_entering_at_the_filing_days_open(self):
        # The classic mistake: filing accepted after the close, but the
        # entry price is taken from that same day's open.
        good = label(ny(2024, 2, 1, 17, 0))
        self.assertEqual(check_label_timing(good), [])

        wrong = replace(good, entry_open_at=ny(2024, 2, 1, 9, 30).astimezone(UTC))
        violations = check_label_timing(wrong)
        self.assertIn("entry price printed before tradeable_at", violations)
        self.assertIn(
            "entry price printed before the information was usable", violations
        )

    def test_guard_catches_exit_before_entry(self):
        good = label(ny(2024, 2, 1, 17, 0))
        wrong = replace(good, exit_date=good.entry_date - timedelta(days=1))
        self.assertIn("exit is before entry", check_label_timing(wrong))


if __name__ == "__main__":
    unittest.main()
