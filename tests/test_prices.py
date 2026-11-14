"""Tests for ingest.prices (offline: uses hand-built DataFrames, no network)."""

import json
import unittest
from datetime import date

import pandas as pd

from ingest.prices import (
    FetchedBar,
    bars_equivalent,
    bars_from_history,
    hash_bars,
    split_incomplete_sessions,
)

NY = "America/New_York"

GOOD = {
    "Open": 100.0,
    "High": 102.0,
    "Low": 99.0,
    "Close": 101.0,
    "Adj Close": 100.5,
    "Volume": 1000,
    "Dividends": 0.0,
    "Stock Splits": 0.0,
}


def row(**overrides):
    return {**GOOD, **overrides}


def history(*dated_rows):
    """Build a yfinance-style frame from (YYYY-MM-DD, row) pairs."""
    index = pd.DatetimeIndex(
        [pd.Timestamp(day, tz=NY) for day, _ in dated_rows]
    )
    return pd.DataFrame([data for _, data in dated_rows], index=index)


def bar(day=date(2024, 1, 2), **overrides):
    values = dict(
        price_date=day,
        open_price=100.0,
        high_price=102.0,
        low_price=99.0,
        close_price=101.0,
        adjusted_close=100.5,
        volume=1000,
        dividend=0.0,
        split_factor=1.0,
    )
    values.update(overrides)
    return FetchedBar(**values)


class TestBarsFromHistory(unittest.TestCase):
    def test_valid_rows_become_bars(self):
        bars, rejects = bars_from_history(
            history(("2024-01-02", row()), ("2024-01-03", row()))
        )
        self.assertEqual(len(bars), 2)
        self.assertEqual(rejects, [])
        self.assertEqual(bars[0].price_date, date(2024, 1, 2))

    def test_zero_split_means_factor_one_and_real_split_is_kept(self):
        bars, _ = bars_from_history(
            history(
                ("2024-01-02", row()),
                ("2024-01-03", row(**{"Stock Splits": 2.0})),
            )
        )
        self.assertEqual([item.split_factor for item in bars], [1.0, 2.0])

    def test_nan_dividend_is_treated_as_zero(self):
        bars, rejects = bars_from_history(
            history(("2024-01-02", row(Dividends=float("nan"))))
        )
        self.assertEqual(rejects, [])
        self.assertEqual(bars[0].dividend, 0.0)

    def test_bad_rows_are_quarantined_with_reasons(self):
        cases = {
            "missing Close": row(Close=float("nan")),
            "missing Adj Close": row(**{"Adj Close": float("nan")}),
            "high < low": row(High=98.0),
            "open outside [low, high]": row(Open=105.0),
            "non-positive price": row(Open=0.0),
            "negative volume": row(Volume=-5),
        }
        for expected_reason, bad_row in cases.items():
            with self.subTest(reason=expected_reason):
                bars, rejects = bars_from_history(
                    history(("2024-01-02", bad_row))
                )
                self.assertEqual(bars, [])
                self.assertEqual(len(rejects), 1)
                self.assertEqual(rejects[0].reason, expected_reason)
                self.assertEqual(rejects[0].price_date, date(2024, 1, 2))

    def test_one_bad_bar_does_not_abort_the_rest(self):
        bars, rejects = bars_from_history(
            history(
                ("2024-01-02", row()),
                ("2024-01-03", row(Close=float("nan"))),
                ("2024-01-04", row()),
            )
        )
        self.assertEqual(
            [item.price_date for item in bars],
            [date(2024, 1, 2), date(2024, 1, 4)],
        )
        self.assertEqual([item.price_date for item in rejects], [date(2024, 1, 3)])

    def test_rejected_payload_is_json_safe(self):
        _, rejects = bars_from_history(
            history(("2024-01-02", row(Close=float("nan"))))
        )
        payload = json.loads(json.dumps(rejects[0].raw))
        self.assertIsNone(payload["Close"])
        self.assertEqual(payload["Open"], 100.0)

    def test_duplicate_date_is_rejected_and_first_row_wins(self):
        bars, rejects = bars_from_history(
            history(
                ("2024-01-02", row(Close=101.0)),
                ("2024-01-02", row(Close=100.0)),
            )
        )
        self.assertEqual(len(bars), 1)
        self.assertEqual(bars[0].close_price, 101.0)
        self.assertEqual(rejects[0].reason, "duplicate date")

    def test_output_is_sorted_by_date(self):
        bars, _ = bars_from_history(
            history(("2024-01-04", row()), ("2024-01-02", row()))
        )
        self.assertEqual(
            [item.price_date for item in bars],
            [date(2024, 1, 2), date(2024, 1, 4)],
        )


class TestHashBars(unittest.TestCase):
    def test_identical_data_hashes_identically(self):
        self.assertEqual(hash_bars([bar()]), hash_bars([bar()]))
        self.assertEqual(len(hash_bars([bar()])), 64)

    def test_restated_value_changes_the_hash(self):
        # e.g. a new dividend rescaling an old adjusted close.
        self.assertNotEqual(
            hash_bars([bar()]), hash_bars([bar(adjusted_close=99.0)])
        )

    def test_order_does_not_matter(self):
        first, second = bar(date(2024, 1, 2)), bar(date(2024, 1, 3))
        self.assertEqual(
            hash_bars([first, second]), hash_bars([second, first])
        )

    def test_extra_day_changes_the_hash(self):
        self.assertNotEqual(
            hash_bars([bar(date(2024, 1, 2))]),
            hash_bars([bar(date(2024, 1, 2)), bar(date(2024, 1, 3))]),
        )


class TestSplitIncompleteSessions(unittest.TestCase):
    def test_today_and_later_are_set_aside(self):
        bars = [
            bar(date(2024, 1, 2)),
            bar(date(2024, 1, 3)),
            bar(date(2024, 1, 4)),
        ]
        complete, incomplete = split_incomplete_sessions(
            bars, today=date(2024, 1, 3)
        )
        self.assertEqual([b.price_date for b in complete], [date(2024, 1, 2)])
        self.assertEqual(
            [r.price_date for r in incomplete],
            [date(2024, 1, 3), date(2024, 1, 4)],
        )
        self.assertTrue(all(r.reason == "incomplete session" for r in incomplete))

    def test_fetches_minutes_apart_hash_identically_once_today_is_excluded(self):
        morning = [bar(date(2024, 1, 2)), bar(date(2024, 1, 3), close_price=101.0)]
        afternoon = [bar(date(2024, 1, 2)), bar(date(2024, 1, 3), close_price=100.2)]

        # Without the filter, a still-forming bar makes the hashes differ...
        self.assertNotEqual(hash_bars(morning), hash_bars(afternoon))

        # ...with it, both fetches describe the same completed history.
        today = date(2024, 1, 3)
        kept_morning, _ = split_incomplete_sessions(morning, today)
        kept_afternoon, _ = split_incomplete_sessions(afternoon, today)
        self.assertEqual(hash_bars(kept_morning), hash_bars(kept_afternoon))



class TestBarsEquivalent(unittest.TestCase):
    def test_identical_sequences_match(self):
        self.assertTrue(bars_equivalent([bar()], [bar()]))

    def test_adjusted_close_noise_within_tolerance_matches(self):
        # ~8e-7 relative: the largest noise observed on real AAPL fetches.
        noisy = bar(adjusted_close=100.5 * (1 + 8e-7))
        self.assertTrue(bars_equivalent([bar()], [noisy]))

    def test_real_restatement_does_not_match(self):
        # A 0.1% shift is what a small dividend after the range end causes.
        restated = bar(adjusted_close=100.5 * (1 - 1e-3))
        self.assertFalse(bars_equivalent([bar()], [restated]))

    def test_other_fields_must_match_exactly(self):
        for field, value in (
            ("close_price", 101.0000001),
            ("open_price", 100.0000001),
            ("volume", 1001),
            ("dividend", 0.01),
            ("split_factor", 2.0),
        ):
            with self.subTest(field=field):
                self.assertFalse(bars_equivalent([bar()], [bar(**{field: value})]))

    def test_different_dates_or_lengths_do_not_match(self):
        self.assertFalse(bars_equivalent([bar(date(2024, 1, 2))], [bar(date(2024, 1, 3))]))
        self.assertFalse(bars_equivalent([bar()], [bar(), bar(date(2024, 1, 3))]))

    def test_input_order_does_not_matter(self):
        first, second = bar(date(2024, 1, 2)), bar(date(2024, 1, 3))
        self.assertTrue(bars_equivalent([first, second], [second, first]))


if __name__ == "__main__":
    unittest.main()