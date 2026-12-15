import unittest
from datetime import date

from ingest.sec_filings import parse_filing_columns, select_filings_in_window


def build():
    rows = [
        ("0000000000-20-000001", "2020-02-14", "2019-12-31", "2020-02-14T21:00:00.000Z", "10-K", "a.htm"),
        ("0000000000-20-000002", "2020-05-08", "2020-03-31", "2020-05-08T20:30:00.000Z", "10-Q", "b.htm"),
        ("0000000000-20-000003", "2020-06-01", "", "2020-06-01T12:00:00.000Z", "8-K", "c.htm"),
        ("0000000000-20-000004", "2020-08-07", "2020-06-30", "2020-08-07T20:30:00.000Z", "10-Q/A", "d.htm"),
        ("0000000000-21-000005", "2021-02-12", "2020-12-31", "2021-02-12T21:00:00.000Z", "10-K", "e.htm"),
    ]
    keys = ("accessionNumber", "filingDate", "reportDate", "acceptanceDateTime", "form", "primaryDocument")
    return parse_filing_columns("1", {key: [r[i] for r in rows] for i, key in enumerate(keys)})


class TestSelectFilingsInWindow(unittest.TestCase):
    def test_bounds_are_inclusive_and_results_oldest_first(self):
        selected = select_filings_in_window(
            build(), start=date(2020, 2, 14), end=date(2021, 2, 12)
        )
        self.assertEqual(
            [f.accession_number[-6:] for f in selected], ["000001", "000002", "000005"]
        )

    def test_window_excludes_filings_outside_it(self):
        selected = select_filings_in_window(
            build(), start=date(2020, 3, 1), end=date(2020, 12, 31)
        )
        self.assertEqual([f.accession_number[-6:] for f in selected], ["000002"])

    def test_other_forms_are_excluded_and_amendments_are_opt_in(self):
        window = dict(start=date(2020, 1, 1), end=date(2021, 12, 31))
        base = select_filings_in_window(build(), **window)
        with_amendments = select_filings_in_window(build(), include_amendments=True, **window)
        self.assertNotIn("8-K", [f.form_type for f in with_amendments])
        self.assertNotIn("10-Q/A", [f.form_type for f in base])
        self.assertIn("10-Q/A", [f.form_type for f in with_amendments])

    def test_reversed_window_is_rejected(self):
        with self.assertRaises(ValueError):
            select_filings_in_window(build(), start=date(2021, 1, 1), end=date(2020, 1, 1))


if __name__ == "__main__":
    unittest.main()
