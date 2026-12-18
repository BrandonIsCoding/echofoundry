"""Tests for ingest.sec_filings: parsing, pagination and filtering."""

import unittest
from datetime import date, datetime, timezone

from ingest.sec_filings import (
    filings_available_as_of,
    filter_filings,
    history_page_names,
    parse_all_filings,
    parse_filing_columns,
    parse_recent_filings,
)


def columns(*rows):
    """Rows: (accession, filing_date, report_date, accepted, form, document)."""
    keys = (
        "accessionNumber", "filingDate", "reportDate",
        "acceptanceDateTime", "form", "primaryDocument",
    )
    return {key: [row[i] for row in rows] for i, key in enumerate(keys)}


RECENT = columns(
    ("0000320193-24-000123", "2024-11-01", "2024-09-28", "2024-11-01T18:04:25.000Z", "10-K", "aapl-20240928.htm"),
    ("0000320193-24-000081", "2024-08-02", "2024-06-29", "2024-08-02T18:01:10.000Z", "10-Q", "aapl-20240629.htm"),
    ("0000320193-24-000100", "2024-09-10", "", "2024-09-10T12:00:00.000Z", "8-K", "x.htm"),
)
OLDER = columns(
    ("0000320193-15-000106", "2015-10-28", "2015-09-26", "2015-10-28T16:20:00.000Z", "10-K", "a10-k2015.htm"),
    ("0000320193-15-000056", "2015-07-22", "2015-06-27", "2015-07-22T16:30:00.000Z", "10-Q/A", "a10-q2015.htm"),
)
SUBMISSIONS = {
    "cik": 320193,
    "filings": {
        "recent": RECENT,
        "files": [{"name": "CIK0000320193-submissions-001.json", "filingCount": 2}],
    },
}


class TestParseColumns(unittest.TestCase):
    def test_rows_become_typed_records(self):
        filings = parse_filing_columns("320193", RECENT)
        self.assertEqual(len(filings), 3)
        first = filings[0]
        self.assertEqual(first.cik, "0000320193")
        self.assertEqual(first.form_type, "10-K")
        self.assertEqual(first.filing_date, date(2024, 11, 1))
        self.assertEqual(first.report_date, date(2024, 9, 28))
        self.assertEqual(
            first.accepted_at, datetime(2024, 11, 1, 18, 4, 25, tzinfo=timezone.utc)
        )

    def test_empty_report_date_becomes_none(self):
        self.assertIsNone(parse_filing_columns("320193", RECENT)[2].report_date)

    def test_missing_field_is_rejected(self):
        broken = {key: value for key, value in RECENT.items() if key != "form"}
        with self.assertRaises(ValueError):
            parse_filing_columns("320193", broken)

    def test_inconsistent_lengths_are_rejected(self):
        broken = {**RECENT, "form": ["10-K"]}
        with self.assertRaises(ValueError):
            parse_filing_columns("320193", broken)

    def test_acceptance_time_without_timezone_is_rejected(self):
        broken = columns(
            ("0000320193-24-000123", "2024-11-01", "2024-09-28", "2024-11-01T18:04:25", "10-K", "x.htm")
        )
        with self.assertRaises(ValueError):
            parse_filing_columns("320193", broken)

    def test_parse_recent_filings_uses_the_recent_block(self):
        self.assertEqual(len(parse_recent_filings(SUBMISSIONS)), 3)


class TestHistoryPages(unittest.TestCase):
    def test_page_names_are_returned(self):
        self.assertEqual(
            history_page_names(SUBMISSIONS), ["CIK0000320193-submissions-001.json"]
        )

    def test_no_files_key_means_no_pages(self):
        self.assertEqual(history_page_names({"cik": 1, "filings": {"recent": RECENT}}), [])

    def test_unexpected_names_are_rejected(self):
        for bad in ("../../etc/passwd", "CIK1-submissions-001.json", "x.json"):
            with self.subTest(name=bad):
                with self.assertRaises(ValueError):
                    history_page_names({"filings": {"files": [{"name": bad}]}})


class TestParseAllFilings(unittest.TestCase):
    def test_recent_and_older_pages_are_combined(self):
        requested = []

        def fetch_page(name):
            requested.append(name)
            return OLDER

        filings = parse_all_filings(SUBMISSIONS, fetch_page)
        self.assertEqual(requested, ["CIK0000320193-submissions-001.json"])
        self.assertEqual(len(filings), 5)
        self.assertEqual(
            {f.accession_number[-6:] for f in filings} & {"000106", "000056"},
            {"000106", "000056"},
        )

    def test_wrapped_page_shape_is_tolerated(self):
        filings = parse_all_filings(SUBMISSIONS, lambda name: {"filings": {"recent": OLDER}})
        self.assertEqual(len(filings), 5)

    def test_duplicate_accessions_are_kept_once(self):
        filings = parse_all_filings(SUBMISSIONS, lambda name: RECENT)
        self.assertEqual(len(filings), 3)


class TestFilterAndAsOf(unittest.TestCase):
    def setUp(self):
        self.filings = parse_all_filings(SUBMISSIONS, lambda name: OLDER)

    def test_default_is_10k_and_10q_newest_first(self):
        selected = filter_filings(self.filings)
        self.assertEqual([f.form_type for f in selected], ["10-K", "10-Q", "10-K"])
        self.assertEqual(
            [f.accepted_at for f in selected],
            sorted((f.accepted_at for f in selected), reverse=True),
        )

    def test_amendments_are_opt_in(self):
        selected = filter_filings(self.filings, include_amendments=True)
        self.assertIn("10-Q/A", [f.form_type for f in selected])

    def test_amendment_forms_cannot_be_requested_directly(self):
        with self.assertRaises(ValueError):
            filter_filings(self.filings, forms=["10-K/A"])

    def test_as_of_excludes_later_filings(self):
        cutoff = datetime(2024, 8, 3, tzinfo=timezone.utc)
        available = filings_available_as_of(self.filings, cutoff)
        self.assertTrue(all(f.accepted_at <= cutoff for f in available))
        # Of the five filings, only the 2024-08-02 10-Q and the two 2015 filings
        # were accepted by the cutoff.
        self.assertEqual(len(available), 3)

    def test_as_of_requires_a_timezone(self):
        with self.assertRaises(ValueError):
            filings_available_as_of(self.filings, datetime(2024, 8, 3))


if __name__ == "__main__":
    unittest.main()
