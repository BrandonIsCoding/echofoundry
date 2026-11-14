"""Tests for app.price_adjust (pure functions, no database)."""

import unittest
from dataclasses import dataclass
from datetime import date

from app.price_adjust import (
    adjust_bars,
    adjustment_inconsistencies,
    open_to_close_return,
)


@dataclass(frozen=True)
class Bar:
    price_date: date
    open_price: float
    high_price: float
    low_price: float
    close_price: float
    adjusted_close: float | None
    volume: int = 1000


def simple(day, close, adjusted):
    return Bar(date(2024, 1, day), close, close + 1, close - 1, close, adjusted)


class TestAdjustBars(unittest.TestCase):
    def test_factor_applies_to_all_prices(self):
        bars = adjust_bars(
            [Bar(date(2024, 1, 2), 99.0, 101.0, 98.0, 100.0, 98.0)]
        )
        item = bars[0]
        self.assertAlmostEqual(item.factor, 0.98)
        self.assertAlmostEqual(item.adj_open, 99.0 * 0.98)
        self.assertAlmostEqual(item.adj_high, 101.0 * 0.98)
        self.assertAlmostEqual(item.adj_low, 98.0 * 0.98)
        self.assertAlmostEqual(item.adj_close, 98.0)

    def test_missing_adjusted_close_is_an_error(self):
        with self.assertRaises(ValueError):
            adjust_bars([simple(2, 100.0, None)])

    def test_output_sorted_by_date(self):
        bars = adjust_bars([simple(3, 100.0, 100.0), simple(2, 100.0, 100.0)])
        self.assertEqual([b.price_date.day for b in bars], [2, 3])


class TestOpenToCloseReturn(unittest.TestCase):
    def test_entry_and_exit_share_one_adjustment_regime(self):
        # A 2% dividend goes ex between day 1 and day 2, so day 1 is
        # scaled by 0.98 and day 2 is not.
        day1 = Bar(date(2024, 1, 2), 99.0, 101.0, 98.0, 100.0, 98.0)
        day2 = Bar(date(2024, 1, 3), 101.0, 103.0, 100.0, 102.0, 102.0)
        entry, exit_ = adjust_bars([day1, day2])

        correct = open_to_close_return(entry, exit_)
        naive = 102.0 / 99.0 - 1.0  # unadjusted open vs unadjusted close

        self.assertAlmostEqual(correct, 102.0 / (99.0 * 0.98) - 1.0)
        # Mixing an unadjusted open with an adjusted close would be wrong.
        mixed = exit_.adj_close / day1.open_price - 1.0
        self.assertGreater(abs(correct - mixed), 0.01)
        self.assertGreater(abs(correct - naive), 0.01)

    def test_exit_before_entry_is_an_error(self):
        first, second = adjust_bars(
            [simple(2, 100.0, 100.0), simple(3, 100.0, 100.0)]
        )
        with self.assertRaises(ValueError):
            open_to_close_return(second, first)


class TestAdjustmentInconsistencies(unittest.TestCase):
    def test_one_snapshot_is_consistent(self):
        # Factor rises toward 1 as later dividends scale fewer earlier days.
        bars = [
            simple(2, 100.0, 99.0),
            simple(3, 100.0, 99.0),
            simple(4, 100.0, 99.0),
            simple(5, 100.0, 100.0),
            simple(6, 100.0, 100.0),
        ]
        self.assertEqual(adjustment_inconsistencies(bars), [])

    def test_stitching_two_fetches_is_detected(self):
        # Days 2-4 fetched BEFORE a dividend (factor 1.0); days 5-8 fetched
        # AFTER it (factor 0.99 before the ex-date on day 8).
        stitched = [
            simple(2, 100.0, 100.0),
            simple(3, 100.0, 100.0),
            simple(4, 100.0, 100.0),
            simple(5, 100.0, 99.0),
            simple(8, 100.0, 100.0),
        ]
        self.assertEqual(adjustment_inconsistencies(stitched), [date(2024, 1, 5)])

    def test_tiny_rounding_noise_is_ignored(self):
        bars = [simple(2, 100.0, 100.0), simple(3, 100.0, 99.999)]
        self.assertEqual(adjustment_inconsistencies(bars), [])


if __name__ == "__main__":
    unittest.main()
