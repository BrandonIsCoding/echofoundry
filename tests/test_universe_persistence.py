"""Database tests for the universe tables, run against in-memory SQLite.

Skipped automatically if SQLAlchemy is not installed.
"""

import importlib.util
import unittest

from ingest.universe import UniverseEntry

HAS_SQLALCHEMY = importlib.util.find_spec("sqlalchemy") is not None


def entry(ticker, cik="0000000001", sector="Tech", extra_ciks=()):
    return UniverseEntry(
        ticker=ticker,
        cik=cik,
        company_name=f"{ticker} Inc",
        sector=sector,
        extra_ciks=extra_ciks,
    )


@unittest.skipUnless(HAS_SQLALCHEMY, "sqlalchemy is not installed")
class TestUniversePersistence(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session

        from app.models.base import Base
        from app.models.universe_member import UniverseMember
        from ingest.universe_persistence import (
            load_universe,
            member_ciks,
            persist_universe,
        )

        self.member_ciks = member_ciks
        self.persist = persist_universe
        self.load = load_universe
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine, tables=[UniverseMember.__table__])
        self.session = Session(engine)
        self.addCleanup(self.session.close)

    def test_inserts_then_is_idempotent(self):
        first = self.persist(self.session, "v1", [entry("AAPL"), entry("MSFT", "0000000002")])
        self.assertEqual((first.inserted, first.already_existed), (2, 0))
        second = self.persist(self.session, "v1", [entry("AAPL"), entry("MSFT", "0000000002")])
        self.assertEqual((second.inserted, second.already_existed), (0, 2))
        self.assertEqual(len(self.load(self.session, "v1")), 2)

    def test_changed_cik_under_the_same_version_is_an_error(self):
        self.persist(self.session, "v1", [entry("AAPL", "0000000001")])
        with self.assertRaises(ValueError):
            self.persist(self.session, "v1", [entry("AAPL", "0000000099")])

    def test_versions_are_independent_and_members_are_ordered(self):
        self.persist(self.session, "v1", [entry("MSFT", "0000000002"), entry("AAPL")])
        self.persist(self.session, "v2", [entry("AAPL", "0000000099")])
        self.assertEqual([m.ticker for m in self.load(self.session, "v1")], ["AAPL", "MSFT"])
        self.assertEqual([m.cik for m in self.load(self.session, "v2")], ["0000000099"])

    def test_predecessor_ciks_are_stored_and_listed_primary_first(self):
        self.persist(
            self.session,
            "v2",
            [entry("XOM", "0000000010", extra_ciks=("0000000020", "0000000030")), entry("AAPL")],
        )
        by_ticker = {m.ticker: m for m in self.load(self.session, "v2")}
        self.assertEqual(
            self.member_ciks(by_ticker["XOM"]), ["0000000010", "0000000020", "0000000030"]
        )
        self.assertEqual(self.member_ciks(by_ticker["AAPL"]), ["0000000001"])

    def test_changed_predecessor_ciks_under_the_same_version_are_an_error(self):
        self.persist(self.session, "v2", [entry("XOM", "0000000010")])
        with self.assertRaises(ValueError):
            self.persist(self.session, "v2", [entry("XOM", "0000000010", extra_ciks=("0000000020",))])
        # unchanged re-run is still fine
        again = self.persist(self.session, "v2", [entry("XOM", "0000000010")])
        self.assertEqual(again.already_existed, 1)

    def test_blank_version_is_rejected(self):
        with self.assertRaises(ValueError):
            self.persist(self.session, "  ", [entry("AAPL")])


if __name__ == "__main__":
    unittest.main()