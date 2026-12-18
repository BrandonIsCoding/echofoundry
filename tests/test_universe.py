"""Tests for ingest.universe (pure: no database, no network)."""

import tempfile
import unittest
from pathlib import Path

from ingest.universe import (
    COMPANY_TICKERS_URL,
    UniverseRow,
    fetch_company_tickers,
    parse_company_tickers,
    read_universe_csv,
    resolve_universe,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]

PAYLOAD = {
    "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
    "1": {"cik_str": 789019, "ticker": "msft", "title": "MICROSOFT CORP"},
    "2": {"cik_str": 111, "ticker": "AAPL", "title": "Duplicate Ticker Co"},
    "3": {"cik_str": "not-a-number", "ticker": "BAD", "title": "Broken"},
}


def write_csv(text):
    directory = tempfile.mkdtemp()
    path = Path(directory) / "universe.csv"
    path.write_text(text, encoding="utf-8")
    return path


class TestReadUniverseCsv(unittest.TestCase):
    def test_rows_are_normalized(self):
        rows = read_universe_csv(write_csv("ticker,sector\n aapl ,Information Technology\nMSFT, Information Technology \n"))
        self.assertEqual(
            rows,
            [UniverseRow("AAPL", "Information Technology"), UniverseRow("MSFT", "Information Technology")],
        )

    def test_missing_columns_are_rejected(self):
        with self.assertRaises(ValueError):
            read_universe_csv(write_csv("symbol,sector\nAAPL,Tech\n"))

    def test_blank_fields_are_rejected(self):
        with self.assertRaises(ValueError):
            read_universe_csv(write_csv("ticker,sector\nAAPL,\n"))

    def test_duplicate_tickers_are_rejected(self):
        with self.assertRaises(ValueError):
            read_universe_csv(write_csv("ticker,sector\nAAPL,Tech\naapl,Tech\n"))

    def test_empty_file_is_rejected(self):
        with self.assertRaises(ValueError):
            read_universe_csv(write_csv("ticker,sector\n"))

    def test_extra_ciks_are_parsed_padded_and_deduplicated(self):
        rows = read_universe_csv(
            write_csv("ticker,sector,extra_ciks\nXOM,Energy,34088; 0000034088 ;999\nCVX,Energy,\n")
        )
        self.assertEqual(rows[0].extra_ciks, ("0000034088", "0000000999"))
        self.assertEqual(rows[1].extra_ciks, ())

    def test_a_file_without_the_extra_ciks_column_still_works(self):
        rows = read_universe_csv(write_csv("ticker,sector\nAAPL,Tech\n"))
        self.assertEqual(rows[0].extra_ciks, ())

    def test_invalid_extra_cik_is_rejected(self):
        with self.assertRaises(ValueError):
            read_universe_csv(write_csv("ticker,sector,extra_ciks\nXOM,Energy,abc\n"))

    def test_the_shipped_v2_universe_adds_only_the_exxon_predecessor(self):
        rows = read_universe_csv(PROJECT_ROOT / "config" / "universe_v2.csv")
        v1 = read_universe_csv(PROJECT_ROOT / "config" / "universe_v1.csv")
        self.assertEqual([r.ticker for r in rows], [r.ticker for r in v1])
        self.assertEqual([r.sector for r in rows], [r.sector for r in v1])
        extras = {r.ticker: r.extra_ciks for r in rows if r.extra_ciks}
        self.assertEqual(extras, {"XOM": ("0000034088",)})

    def test_the_shipped_v1_universe_is_well_formed(self):
        rows = read_universe_csv(PROJECT_ROOT / "config" / "universe_v1.csv")
        self.assertEqual(len(rows), 50)
        self.assertEqual(len({row.ticker for row in rows}), 50)
        self.assertEqual(len({row.sector for row in rows}), 11)


class TestCompanyTickers(unittest.TestCase):
    def test_mapping_is_normalized_and_first_entry_wins(self):
        mapping = parse_company_tickers(PAYLOAD)
        self.assertEqual(mapping["AAPL"], ("0000320193", "Apple Inc."))
        self.assertEqual(mapping["MSFT"], ("0000789019", "MICROSOFT CORP"))

    def test_malformed_entries_are_skipped(self):
        self.assertNotIn("BAD", parse_company_tickers(PAYLOAD))

    def test_fetch_uses_the_sec_url_and_json_accept(self):
        class Response:
            def json(self):
                return PAYLOAD

        class Client:
            def __init__(self):
                self.calls = []

            def get(self, url, *, accept="*/*", timeout=None):
                self.calls.append((url, accept))
                return Response()

        client = Client()
        mapping = fetch_company_tickers(client)
        self.assertEqual(client.calls, [(COMPANY_TICKERS_URL, "application/json")])
        self.assertIn("AAPL", mapping)


class TestResolveUniverse(unittest.TestCase):
    def test_resolved_and_unresolved_are_separated(self):
        rows = [UniverseRow("AAPL", "IT"), UniverseRow("ZZZZ", "IT")]
        resolved, unresolved = resolve_universe(rows, parse_company_tickers(PAYLOAD))
        self.assertEqual([entry.ticker for entry in resolved], ["AAPL"])
        self.assertEqual(resolved[0].cik, "0000320193")
        self.assertEqual(resolved[0].sector, "IT")
        self.assertEqual(unresolved, ["ZZZZ"])

    def test_extra_ciks_pass_through_resolution(self):
        rows = [UniverseRow("AAPL", "IT", extra_ciks=("0000000123",))]
        resolved, _ = resolve_universe(rows, parse_company_tickers(PAYLOAD))
        self.assertEqual(resolved[0].extra_ciks, ("0000000123",))

    def test_an_extra_cik_equal_to_the_primary_is_an_error(self):
        rows = [UniverseRow("AAPL", "IT", extra_ciks=("0000320193",))]
        with self.assertRaises(ValueError):
            resolve_universe(rows, parse_company_tickers(PAYLOAD))


if __name__ == "__main__":
    unittest.main()