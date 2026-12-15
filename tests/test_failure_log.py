import tempfile
import unittest
from pathlib import Path

from ingest.failure_log import MAX_MESSAGE_CHARS, FailureLog


class TestFailureLog(unittest.TestCase):
    def make_log(self):
        return FailureLog(Path(tempfile.mkdtemp()) / "nested" / "failures.jsonl")

    def test_missing_file_reads_as_empty(self):
        self.assertEqual(self.make_log().read_all(), [])

    def test_records_are_appended_and_readable(self):
        log = self.make_log()
        log.record(stage="filing", ticker="AAPL", accession="0000320193-24-000123", error=ValueError("bad"))
        log.record(stage="prices", ticker="SPY", error=RuntimeError("boom"))
        entries = log.read_all()
        self.assertEqual([e["stage"] for e in entries], ["filing", "prices"])
        self.assertEqual(entries[0]["accession"], "0000320193-24-000123")
        self.assertEqual(entries[0]["error_type"], "ValueError")
        self.assertIsNone(entries[1]["accession"])
        self.assertTrue(entries[0]["at"].endswith("+00:00"))

    def test_long_messages_are_truncated(self):
        log = self.make_log()
        log.record(stage="filing", ticker="AAPL", error=ValueError("x" * 5000))
        self.assertEqual(len(log.read_all()[0]["message"]), MAX_MESSAGE_CHARS)


if __name__ == "__main__":
    unittest.main()
