"""End-to-end tests of the filing batch against in-memory SQLite.

Uses a fake HTTP client and a temporary archive folder: no network, no files
outside a temp directory. Skipped automatically if SQLAlchemy is missing.
Requires Filing.raw_text to be nullable (the store_raw_text=False path).
"""

import importlib.util
import tempfile
import unittest
from datetime import date
from pathlib import Path

import requests

from ingest.failure_log import FailureLog

HAS_SQLALCHEMY = importlib.util.find_spec("sqlalchemy") is not None

SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK0000320193.json"
DOC_BASE = "https://www.sec.gov/Archives/edgar/data/320193/"
DOC_2023 = DOC_BASE + "000032019323000106/aapl-20230930.htm"
DOC_2022 = DOC_BASE + "000032019322000108/aapl-20220924.htm"


def filing_html():
    risk = " ".join(["Our business faces significant competition and regulatory risk."] * 20)
    mda = " ".join(["Management discusses results of operations and liquidity."] * 20)
    return (
        "<html><body>"
        "<p>Item 1. Business</p><p>We make products.</p>"
        f"<p>Item 1A. Risk Factors</p><p>{risk}</p>"
        "<p>Item 1B. Unresolved Staff Comments</p><p>None.</p>"
        f"<p>Item 7. Management's Discussion and Analysis</p><p>{mda}</p>"
        "<p>Item 7A. Quantitative and Qualitative Disclosures</p><p>None.</p>"
        "</body></html>"
    ).encode("utf-8")


SUBMISSIONS = {
    "cik": 320193,
    "filings": {
        "recent": {
            "accessionNumber": ["0000320193-23-000106", "0000320193-22-000108"],
            "filingDate": ["2023-11-03", "2022-10-28"],
            "reportDate": ["2023-09-30", "2022-09-24"],
            "acceptanceDateTime": ["2023-11-03T18:08:27.000Z", "2022-10-28T18:01:00.000Z"],
            "form": ["10-K", "10-K"],
            "primaryDocument": ["aapl-20230930.htm", "aapl-20220924.htm"],
        },
        "files": [],
    },
}


class FakeResponse:
    def __init__(self, content=b"", json_data=None):
        self.content = content
        self._json = json_data
        self.headers = {"Content-Type": "text/html"}

    def json(self):
        return self._json


class FakeClient:
    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def get(self, url, *, accept="*/*", timeout=None):
        self.calls.append(url)
        outcome = self.routes[url]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def document_calls(self):
        return [url for url in self.calls if url.startswith(DOC_BASE)]


def make_routes(**overrides):
    routes = {
        SUBMISSIONS_URL: FakeResponse(json_data=SUBMISSIONS),
        DOC_2023: FakeResponse(content=filing_html()),
        DOC_2022: FakeResponse(content=filing_html()),
    }
    routes.update(overrides)
    return routes


@unittest.skipUnless(HAS_SQLALCHEMY, "sqlalchemy is not installed")
class TestFilingBatch(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine, func, select
        from sqlalchemy.orm import Session

        from app.models import Event, Filing, FilingSection
        from app.models.base import Base
        from ingest.filing_batch import AbortIngest, ingest_company_filings

        self.Filing = Filing
        self.FilingSection = FilingSection
        self.AbortIngest = AbortIngest
        self.run = ingest_company_filings
        self._func, self._select = func, select

        engine = create_engine("sqlite://")
        Base.metadata.create_all(
            engine,
            tables=[Event.__table__, Filing.__table__, FilingSection.__table__],
        )
        self.session = Session(engine)
        self.addCleanup(self.session.close)

        workdir = Path(tempfile.mkdtemp())
        self.archive_root = workdir / "raw"
        self.log = FailureLog(workdir / "failures.jsonl")

    def count(self, model):
        return self.session.scalar(self._select(self._func.count()).select_from(model))

    def ingest(self, client, **overrides):
        options = dict(
            ticker="AAPL",
            cik="0000320193",
            start=date(2015, 1, 1),
            end=date(2024, 12, 31),
            client=client,
            failure_log=self.log,
            archive_root=self.archive_root,
        )
        options.update(overrides)
        return self.run(self.session, **options)

    def test_ingests_filings_and_sections_without_copying_raw_text(self):
        summary = self.ingest(FakeClient(make_routes()))
        self.assertEqual(
            (summary.planned, summary.ingested, summary.failed, summary.sections_stored),
            (2, 2, 0, 4),
        )
        self.assertEqual(self.count(self.Filing), 2)
        self.assertEqual(self.count(self.FilingSection), 4)
        filings = self.session.scalars(self._select(self.Filing)).all()
        self.assertTrue(all(f.raw_text is None for f in filings))
        self.assertTrue(all(f.raw_storage_path for f in filings))

    def test_rerun_skips_stored_filings_without_downloading_again(self):
        client = FakeClient(make_routes())
        self.ingest(client)
        again = self.ingest(client)
        self.assertEqual((again.skipped_existing, again.ingested), (2, 0))
        self.assertEqual(len(client.document_calls()), 2)  # first run only

    def test_a_failed_filing_is_logged_and_the_batch_continues(self):
        client = FakeClient(make_routes(**{DOC_2022: requests.HTTPError("HTTP 404")}))
        summary = self.ingest(client)
        self.assertEqual((summary.ingested, summary.failed), (1, 1))
        self.assertEqual(self.count(self.Filing), 1)
        entries = self.log.read_all()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["stage"], "filing")
        self.assertEqual(entries[0]["accession"], "0000320193-22-000108")

    def test_aborts_after_too_many_consecutive_failures(self):
        error = requests.HTTPError("HTTP 500")
        client = FakeClient(make_routes(**{DOC_2023: error, DOC_2022: error}))
        with self.assertRaises(self.AbortIngest):
            self.ingest(client, max_consecutive_failures=2)
        self.assertEqual(len(self.log.read_all()), 2)

    def test_dry_run_plans_but_downloads_nothing(self):
        client = FakeClient(make_routes())
        summary = self.ingest(client, dry_run=True)
        self.assertEqual(summary.planned, 2)
        self.assertEqual(client.document_calls(), [])
        self.assertEqual(self.count(self.Filing), 0)

    def test_date_window_limits_what_is_planned(self):
        summary = self.ingest(FakeClient(make_routes()), start=date(2023, 1, 1))
        self.assertEqual((summary.planned, summary.ingested), (1, 1))


if __name__ == "__main__":
    unittest.main()
