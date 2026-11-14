"""Database tests for snapshot persistence, run against in-memory SQLite.

Skipped automatically if SQLAlchemy is not installed.
"""

import importlib.util
import unittest
from datetime import date, datetime, timezone

from ingest.prices import FetchedBar, PriceFetch, RejectedBar, hash_bars

HAS_SQLALCHEMY = importlib.util.find_spec("sqlalchemy") is not None


def make_fetch(*, adjusted=100.5, retrieved_day=6, with_reject=True, empty=False):
    bars = (
        ()
        if empty
        else (
            FetchedBar(date(2024, 1, 2), 100.0, 102.0, 99.0, 101.0, adjusted, 1000, 0.0, 1.0),
            FetchedBar(date(2024, 1, 3), 101.0, 103.0, 100.0, 102.0, 102.0, 1200, 0.0, 1.0),
        )
    )
    rejects = (
        (RejectedBar(date(2024, 1, 4), "high < low", {"Open": 1.0}),)
        if with_reject
        else ()
    )
    return PriceFetch(
        ticker="AAPL",
        source="yfinance",
        requested_start=date(2024, 1, 1),
        requested_end=date(2024, 1, 5),
        retrieved_at=datetime(2024, 1, retrieved_day, tzinfo=timezone.utc),
        library_version="test",
        currency="USD",
        bars=bars,
        rejects=rejects,
        content_hash=hash_bars(bars),
    )


@unittest.skipUnless(HAS_SQLALCHEMY, "sqlalchemy is not installed")
class TestPricePersistence(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session

        from app.models.base import Base
        from app.models.price_bar import PriceBar
        from app.models.price_reject import PriceReject
        from app.models.price_snapshot import PriceSnapshot
        from app.price_series import latest_snapshot, load_adjusted_series
        from ingest.price_persistence import persist_price_fetch

        self.PriceBar = PriceBar
        self.PriceReject = PriceReject
        self.PriceSnapshot = PriceSnapshot
        self.latest_snapshot = latest_snapshot
        self.load_adjusted_series = load_adjusted_series
        self.persist = persist_price_fetch

        engine = create_engine("sqlite://")
        Base.metadata.create_all(
            engine,
            tables=[
                PriceSnapshot.__table__,
                PriceBar.__table__,
                PriceReject.__table__,
            ],
        )
        self.session = Session(engine)
        self.addCleanup(self.session.close)

    def count(self, model):
        from sqlalchemy import func, select

        return self.session.scalar(select(func.count()).select_from(model))

    def test_persists_snapshot_bars_and_rejects(self):
        result = self.persist(self.session, make_fetch())
        self.assertFalse(result.already_existed)
        self.assertEqual((result.bar_count, result.reject_count), (2, 1))
        self.assertEqual(self.count(self.PriceSnapshot), 1)
        self.assertEqual(self.count(self.PriceBar), 2)
        self.assertEqual(self.count(self.PriceReject), 1)

    def test_same_fetch_is_idempotent(self):
        first = self.persist(self.session, make_fetch())
        second = self.persist(self.session, make_fetch())
        self.assertTrue(second.already_existed)
        self.assertEqual(first.snapshot_id, second.snapshot_id)
        self.assertEqual(self.count(self.PriceSnapshot), 1)
        self.assertEqual(self.count(self.PriceBar), 2)

    def test_restated_data_creates_a_new_snapshot_and_keeps_the_old(self):
        old = self.persist(self.session, make_fetch(adjusted=100.5))
        new = self.persist(
            self.session, make_fetch(adjusted=99.0, retrieved_day=7)
        )
        self.assertNotEqual(old.snapshot_id, new.snapshot_id)
        self.assertEqual(self.count(self.PriceSnapshot), 2)
        self.assertEqual(self.count(self.PriceBar), 4)

        # Each snapshot still tells its own story; nothing was overwritten.
        old_series = self.load_adjusted_series(self.session, old.snapshot_id)
        new_series = self.load_adjusted_series(self.session, new.snapshot_id)
        self.assertAlmostEqual(old_series[0].adj_close, 100.5)
        self.assertAlmostEqual(new_series[0].adj_close, 99.0)

    def test_latest_snapshot_prefers_most_recent_that_covers_the_range(self):
        self.persist(self.session, make_fetch(adjusted=100.5))
        new = self.persist(
            self.session, make_fetch(adjusted=99.0, retrieved_day=7)
        )
        found = self.latest_snapshot(self.session, "aapl")
        self.assertEqual(found.id, new.snapshot_id)

        not_covered = self.latest_snapshot(
            self.session, "AAPL", covering_start=date(2023, 1, 1)
        )
        self.assertIsNone(not_covered)

    def test_adjusted_close_noise_reuses_the_existing_snapshot(self):
        first = self.persist(self.session, make_fetch(adjusted=100.5))
        noisy = self.persist(
            self.session,
            make_fetch(adjusted=100.5 * (1 + 5e-7), retrieved_day=7),
        )
        self.assertTrue(noisy.already_existed)
        self.assertEqual(first.snapshot_id, noisy.snapshot_id)
        self.assertEqual(self.count(self.PriceSnapshot), 1)

    def test_empty_fetch_is_refused(self):
        with self.assertRaises(ValueError):
            self.persist(self.session, make_fetch(empty=True))
        self.assertEqual(self.count(self.PriceSnapshot), 0)


if __name__ == "__main__":
    unittest.main()