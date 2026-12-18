"""Ingest every wanted filing for one company: resumable and failure-tolerant.

Per filing: download -> archive (hashed) -> persist -> extract sections ->
persist sections -> COMMIT. Committing per filing means a crash or Ctrl-C
loses at most one filing, and re-running skips everything already stored
BEFORE downloading, so a resumed run costs almost no SEC requests.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.filing import Filing
from ingest.failure_log import FailureLog
from ingest.filing_persistence import persist_filing, persist_filing_sections
from ingest.filing_sections import extract_sections
from ingest.raw_storage import RAW_SEC_ROOT, archive_filing
from ingest.sec_client import (
    download_primary_document,
    get_company_submissions,
    get_submissions_page,
)
from ingest.sec_filings import parse_all_filings, select_filings_in_window


class AbortIngest(RuntimeError):
    """Too many consecutive failures; stop instead of hammering the SEC."""


@dataclass(slots=True)
class CompanySummary:
    ticker: str
    planned: int = 0
    skipped_existing: int = 0
    ingested: int = 0
    failed: int = 0
    sections_stored: int = 0


def ingest_company_filings(
    session: Session,
    *,
    ticker: str,
    cik: str,
    start: date,
    end: date,
    client,
    failure_log: FailureLog,
    forms=None,
    include_amendments: bool = False,
    store_raw_text: bool = False,
    archive_root: Path = RAW_SEC_ROOT,
    dry_run: bool = False,
    max_consecutive_failures: int = 10,
    on_progress: Callable[[str], None] | None = None,
) -> CompanySummary:
    """Ingest one company's filings in [start, end]; return what happened."""
    summary = CompanySummary(ticker=ticker)

    submissions = get_company_submissions(cik, client=client)
    filings = parse_all_filings(
        submissions,
        lambda name: get_submissions_page(name, client=client),
    )
    plan = select_filings_in_window(
        filings,
        start=start,
        end=end,
        forms=forms,
        include_amendments=include_amendments,
    )
    summary.planned = len(plan)

    if dry_run:
        return summary

    consecutive_failures = 0

    for filing in plan:
        already_stored = session.scalar(
            select(Filing.id).where(
                Filing.accession_number == filing.accession_number
            )
        )

        if already_stored is not None:
            summary.skipped_existing += 1
            continue

        try:
            downloaded = download_primary_document(filing, client=client)
            archived = archive_filing(filing, downloaded, root=archive_root)
            persisted = persist_filing(
                session,
                ticker=ticker,
                filing=filing,
                downloaded=downloaded,
                archived=archived,
                store_raw_text=store_raw_text,
            )
            sections = extract_sections(
                downloaded.content.decode("utf-8"),
                filing.form_type,
                include_all_statuses=True,
            )
            stored_sections = persist_filing_sections(
                session,
                filing_id=persisted.filing_id,
                sections=sections,
            )
            session.commit()
        except Exception as error:  # one bad filing must not stop the batch
            session.rollback()
            failure_log.record(
                stage="filing",
                ticker=ticker,
                accession=filing.accession_number,
                error=error,
            )
            summary.failed += 1
            consecutive_failures += 1

            if on_progress:
                on_progress(
                    f"{filing.accession_number} {filing.form_type} "
                    f"FAILED ({type(error).__name__})"
                )

            if consecutive_failures >= max_consecutive_failures:
                raise AbortIngest(
                    f"{consecutive_failures} consecutive failures for {ticker}; "
                    "stopping. See the failure log."
                ) from error

            continue

        consecutive_failures = 0
        summary.ingested += 1
        summary.sections_stored += len(stored_sections)

        if on_progress:
            on_progress(
                f"{filing.accession_number} {filing.form_type} ok "
                f"({len(stored_sections)} sections)"
            )

    return summary
