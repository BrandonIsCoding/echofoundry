"""Load a universe file into the database, resolving tickers to CIKs.

    python -m ingest.run_universe --version v1 --csv config/universe_v1.csv
"""

from __future__ import annotations

import argparse
from pathlib import Path

from app.db import SessionLocal
from ingest.sec_client import PROJECT_ROOT, get_default_client
from ingest.universe import fetch_company_tickers, read_universe_csv, resolve_universe
from ingest.universe_persistence import persist_universe


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True, help="universe version name, e.g. v1")
    parser.add_argument(
        "--csv",
        type=Path,
        default=PROJECT_ROOT / "config" / "universe_v1.csv",
        help="universe file with ticker,sector columns",
    )
    args = parser.parse_args(argv)

    rows = read_universe_csv(args.csv)
    mapping = fetch_company_tickers(get_default_client())
    resolved, unresolved = resolve_universe(rows, mapping)

    with SessionLocal() as session:
        result = persist_universe(session, args.version, resolved)
        session.commit()

    print(
        f"universe {args.version}: {len(rows)} in file, {len(resolved)} resolved, "
        f"{result.inserted} inserted, {result.already_existed} already stored"
    )

    if unresolved:
        print("NOT FOUND in the SEC ticker list:", ", ".join(unresolved))
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
