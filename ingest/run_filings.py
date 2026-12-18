"""Ingest historical 10-K/10-Q filings for a stored universe.

    python -m ingest.run_filings --universe-version v1 --start 2015-01-01 --dry-run
    python -m ingest.run_filings --universe-version v1 --start 2015-01-01 --tickers AAPL
    python -m ingest.run_filings --universe-version v1 --start 2015-01-01

Safe to re-run: filings already stored are skipped before any download.
Failures are appended to data/logs/ingest_failures.jsonl.
"""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

from app.db import SessionLocal
from ingest.failure_log import FailureLog
from ingest.filing_batch import AbortIngest, ingest_company_filings
from ingest.sec_client import PROJECT_ROOT, get_default_client
from ingest.universe_persistence import load_universe, member_ciks

FAILURE_LOG_PATH = PROJECT_ROOT / "data" / "logs" / "ingest_failures.jsonl"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--universe-version", default="v1")
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, default=None)
    parser.add_argument("--tickers", default=None, help="comma-separated subset")
    parser.add_argument("--limit", type=int, default=None, help="first N (ticker, CIK) entries only")
    parser.add_argument("--dry-run", action="store_true", help="plan only; download nothing")
    parser.add_argument("--include-amendments", action="store_true")
    parser.add_argument(
        "--store-raw-text",
        action="store_true",
        help="also copy full filing text into Postgres (large; off by default)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    end = args.end or date.today()

    if args.start > end:
        parser.error("--start must not be after --end")

    with SessionLocal() as session:
        # One entry per (ticker, CIK): a company that reorganized has several.
        companies = [
            (member.ticker, cik)
            for member in load_universe(session, args.universe_version)
            for cik in member_ciks(member)
        ]

    if not companies:
        print(f"No members stored for universe {args.universe_version!r}; run ingest.run_universe first.")
        return 1

    if args.tickers:
        wanted = {t.strip().upper() for t in args.tickers.split(",") if t.strip()}
        missing = wanted - {ticker for ticker, _ in companies}
        if missing:
            print("Not in this universe:", ", ".join(sorted(missing)))
        companies = [(t, c) for t, c in companies if t in wanted]

    if args.limit:
        companies = companies[: args.limit]

    client = get_default_client()
    failure_log = FailureLog(FAILURE_LOG_PATH)
    totals = {"planned": 0, "skipped": 0, "ingested": 0, "failed": 0, "failed_companies": 0}

    for ticker, cik in companies:
        with SessionLocal() as session:
            try:
                summary = ingest_company_filings(
                    session,
                    ticker=ticker,
                    cik=cik,
                    start=args.start,
                    end=end,
                    client=client,
                    failure_log=failure_log,
                    include_amendments=args.include_amendments,
                    store_raw_text=args.store_raw_text,
                    dry_run=args.dry_run,
                    on_progress=lambda message: print("   ", message),
                )
            except AbortIngest as error:
                print(f"ABORTED: {error}")
                return 2
            except Exception as error:  # e.g. the company's metadata request failed
                session.rollback()
                failure_log.record(stage="submissions", ticker=ticker, error=error)
                print(f"{ticker} ({cik}): FAILED ({type(error).__name__}: {error})")
                totals["failed_companies"] += 1
                continue

        print(
            f"{ticker} ({cik}): planned={summary.planned} skipped={summary.skipped_existing} "
            f"ingested={summary.ingested} failed={summary.failed} "
            f"sections={summary.sections_stored}"
        )
        totals["planned"] += summary.planned
        totals["skipped"] += summary.skipped_existing
        totals["ingested"] += summary.ingested
        totals["failed"] += summary.failed

    print("TOTAL:", totals)
    return 1 if totals["failed"] or totals["failed_companies"] else 0


if __name__ == "__main__":
    raise SystemExit(main())