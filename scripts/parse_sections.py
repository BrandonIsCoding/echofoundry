"""Re-parse archived SEC filings from ``raw_storage_path`` with Parser v2.

Examples:
    python -m scripts.parse_sections --workers 4
    python -m scripts.parse_sections --form 10-K --tickers BAC,IBM,WFC --dry-run
    python -m scripts.parse_sections --limit 50 --workers 4

Idempotent per ``(filing_id, section_type, parser_version)``: filings that
already have all expected v2 section rows are skipped before reading HTML.
"""

from __future__ import annotations

import argparse
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from collections import Counter

from sqlalchemy import select

from app.db import SessionLocal
from app.models import Event, Filing, FilingSection
from ingest.filing_persistence import persist_filing_sections
from ingest.filing_sections import PARSER_VERSION, ExtractedSection, extract_section_results
from ingest.raw_storage import load_raw_filing_html


EXPECTED_SECTIONS: dict[str, frozenset[str]] = {
    "10-K": frozenset({"risk_factors", "mda"}),
    "10-Q": frozenset({"mda", "risk_factors"}),
}


def _parse_one_job(job: tuple[int, str, str, str]) -> tuple[int, str, list[ExtractedSection], str | None]:
    """Worker function: load raw HTML from disk and run Parser v2."""
    filing_id, accession, raw_storage_path, form_type = job
    try:
        raw_html = load_raw_filing_html(raw_storage_path)
        sections = extract_section_results(raw_html, form_type)
        return filing_id, accession, sections, None
    except Exception as exc:
        return filing_id, accession, [], f"{type(exc).__name__}: {exc}"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--form", choices=["10-K", "10-Q"], default=None)
    parser.add_argument("--tickers", default=None, help="comma-separated ticker subset")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument(
        "--workers",
        type=int,
        default=max(1, min(6, os.cpu_count() or 1)),
        help="number of parallel parser worker processes",
    )
    parser.add_argument("--dry-run", action="store_true", help="parse only; do not write DB")
    parser.add_argument("--force", action="store_true", help="re-parse even if v2 rows already exist")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    t0 = time.perf_counter()

    with SessionLocal() as session:
        stmt = (
            select(Filing.id, Filing.accession_number, Filing.raw_storage_path, Filing.form_type, Event.ticker)
            .join(Event, Filing.event_id == Event.id)
            .order_by(Filing.id)
        )
        if args.form:
            stmt = stmt.where(Filing.form_type == args.form)
        if args.tickers:
            wanted = {t.strip().upper() for t in args.tickers.split(",") if t.strip()}
            stmt = stmt.where(Event.ticker.in_(wanted))

        rows = session.execute(stmt).all()

        existing_by_filing: dict[int, set[str]] = {}
        if not args.force:
            for fid, stype in session.execute(
                select(FilingSection.filing_id, FilingSection.section_type).where(
                    FilingSection.parser_version == PARSER_VERSION
                )
            ):
                existing_by_filing.setdefault(fid, set()).add(stype)

    jobs: list[tuple[int, str, str, str]] = []
    skipped = 0
    for fid, acc, path, form_type, _ticker in rows:
        expected = EXPECTED_SECTIONS.get(form_type.upper())
        if not expected:
            continue
        if not args.force and expected.issubset(existing_by_filing.get(fid, set())):
            skipped += 1
            continue
        jobs.append((fid, acc, path, form_type))

    if args.limit is not None:
        jobs = jobs[: args.limit]

    print(
        f"Parser {PARSER_VERSION}: queued={len(jobs)} skipped_existing={skipped} "
        f"workers={args.workers} dry_run={args.dry_run}",
        flush=True,
    )
    if not jobs:
        return 0

    status_counts: Counter[tuple[str, str]] = Counter()
    errors: list[tuple[str, str]] = []
    done = 0

    def handle_result(
        filing_id: int,
        accession: str,
        form_type: str,
        sections: list[ExtractedSection],
        error: str | None,
    ) -> None:
        nonlocal done
        done += 1
        if error is not None:
            errors.append((accession, error))
            print(f"  ERROR {accession}: {error}", flush=True)
            return

        for s in sections:
            status_counts[(form_type, s.status)] += 1

        if not args.dry_run and sections:
            with SessionLocal() as write_session:
                persist_filing_sections(
                    write_session,
                    filing_id=filing_id,
                    sections=sections,
                )
                write_session.commit()

        if done % 100 == 0 or done == len(jobs):
            elapsed = time.perf_counter() - t0
            print(f"  progress: {done}/{len(jobs)} ({elapsed:.1f}s)", flush=True)

    form_by_id = {fid: form_type for fid, _acc, _path, form_type in jobs}

    if args.workers <= 1:
        for job in jobs:
            fid, acc, sections, err = _parse_one_job(job)
            handle_result(fid, acc, form_by_id[fid], sections, err)
    else:
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            futures = [pool.submit(_parse_one_job, job) for job in jobs]
            for fut in as_completed(futures):
                fid, acc, sections, err = fut.result()
                handle_result(fid, acc, form_by_id[fid], sections, err)

    elapsed = time.perf_counter() - t0
    print(f"\nFinished in {elapsed:.1f}s | parsed={done - len(errors)} errors={len(errors)}", flush=True)
    for (form, status), count in sorted(status_counts.items()):
        print(f"  {form} {status}: {count}", flush=True)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
