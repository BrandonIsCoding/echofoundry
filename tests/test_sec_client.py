"""Tests for ingest.sec_client using a fake HTTP client (no network)."""

import hashlib
import unittest
from datetime import date, datetime, timezone

from ingest.sec_client import (
    build_primary_document_url,
    download_primary_document,
    get_company_submissions,
    get_submissions_page,
    normalize_cik,
)
from ingest.sec_filings import FilingMetadata


class FakeResponse:
    def __init__(self, content=b"<html>filing</html>", json_data=None, headers=None):
        self.content = content
        self._json = json_data
        self.headers = headers or {"Content-Type": "text/html"}

    def json(self):
        return self._json


class FakeClient:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def get(self, url, *, accept="*/*", timeout=None):
        self.calls.append((url, accept, timeout))
        return self.response


FILING = FilingMetadata(
    cik="0000320193",
    accession_number="0000320193-24-000123",
    filing_date=date(2024, 11, 1),
    report_date=date(2024, 9, 28),
    accepted_at=datetime(2024, 11, 1, 18, 4, tzinfo=timezone.utc),
    form_type="10-K",
    primary_document="aapl-20240928.htm",
)


class TestSecClient(unittest.TestCase):
    def test_normalize_cik(self):
        self.assertEqual(normalize_cik(320193), "0000320193")
        for bad in ("abc", "12345678901", ""):
            with self.subTest(cik=bad):
                with self.assertRaises(ValueError):
                    normalize_cik(bad)

    def test_submissions_url_and_json_accept_header(self):
        client = FakeClient(FakeResponse(json_data={"cik": 320193}))
        result = get_company_submissions(320193, client=client)
        self.assertEqual(result, {"cik": 320193})
        url, accept, _ = client.calls[0]
        self.assertEqual(url, "https://data.sec.gov/submissions/CIK0000320193.json")
        self.assertEqual(accept, "application/json")

    def test_history_page_url_and_name_validation(self):
        client = FakeClient(FakeResponse(json_data={"accessionNumber": []}))
        get_submissions_page("CIK0000320193-submissions-001.json", client=client)
        self.assertEqual(
            client.calls[0][0],
            "https://data.sec.gov/submissions/CIK0000320193-submissions-001.json",
        )
        with self.assertRaises(ValueError):
            get_submissions_page("../secret.json", client=client)

    def test_primary_document_url(self):
        self.assertEqual(
            build_primary_document_url(FILING),
            "https://www.sec.gov/Archives/edgar/data/320193/"
            "000032019324000123/aapl-20240928.htm",
        )

    def test_download_returns_content_with_matching_hash(self):
        client = FakeClient(FakeResponse(content=b"abc"))
        downloaded = download_primary_document(FILING, client=client)
        self.assertEqual(downloaded.content, b"abc")
        self.assertEqual(downloaded.content_hash, hashlib.sha256(b"abc").hexdigest())
        self.assertEqual(downloaded.source_url, build_primary_document_url(FILING))

    def test_empty_document_is_rejected(self):
        with self.assertRaises(ValueError):
            download_primary_document(FILING, client=FakeClient(FakeResponse(content=b"")))


if __name__ == "__main__":
    unittest.main()
