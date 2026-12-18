"""Fetch and store price snapshots for a stored universe plus a benchmark.

    python -m ingest.run_prices --universe-version v1 --start 2015-01-01
    python -m ingest.run_prices --universe-version v1 --start 2015-01-01 --tickers AAPL

Each ticker is one snapshot. Re-running is a no-op when the source data is
unchanged (within the adjusted-close noise tolerance).
"""

from __future__ import annotations

import argparse
import time
from datetime import date

from app.db import SessionLocal
from ingest.failure_log import FailureLog
from ingest.price_persistence import persist_price_fetch
from ingest.prices import fetch_price_history
from ingest.sec_client import PROJECT_ROOT
from ingest.universe_persistence import load_universe

FAILURE_LOG_PATH = PROJECT_ROOT / "data" / "logs" / "ingest_failures.jsonl"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--universe-version", default="v1")
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, default=None)
    parser.add_argument("--tickers", default=None, help="comma-separated subset")
    parser.add_argument("--benchmark", default="SPY", help="always fetched; '' to skip")
    parser.add_argument("--pause", type=float, default=0.5, help="seconds between tickers")
    args = parser.parse_args(argv)
    end = args.end or date.today()

    with SessionLocal() as session:
        tickers = [m.ticker for m in load_universe(session, args.universe_version)]

    if args.tickers:
        wanted = {t.strip().upper() for t in args.tickers.split(",") if t.strip()}
        tickers = [t for t in tickers if t in wanted]

    benchmark = args.benchmark.strip().upper()
    if benchmark and benchmark not in tickers:
        tickers.append(benchmark)

    if not tickers:
        print("Nothing to fetch.")
        return 1

    failure_log = FailureLog(FAILURE_LOG_PATH)
    failures = 0

    for ticker in tickers:
        try:
            fetch = fetch_price_history(ticker, args.start, end)
            with SessionLocal() as session:
                result = persist_price_fetch(session, fetch)
                session.commit()
        except Exception as error:
            failures += 1
            failure_log.record(stage="prices", ticker=ticker, error=error)
            print(f"{ticker}: FAILED ({type(error).__name__}: {error})")
            continue

        print(
            f"{ticker}: snapshot={result.snapshot_id} bars={result.bar_count} "
            f"rejects={result.reject_count} already_existed={result.already_existed}"
        )
        time.sleep(args.pause)

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
