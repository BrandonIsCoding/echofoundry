import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Callable, Collection


# Names of older-history pages listed in submissions["filings"]["files"].
# Validated before use so a malformed response can never steer a request.
HISTORY_PAGE_NAME_RE = re.compile(r"CIK\d{10}-submissions-\d{3}\.json")

REQUIRED_FIELDS = (
    "accessionNumber",
    "filingDate",
    "reportDate",
    "acceptanceDateTime",
    "form",
    "primaryDocument",
)


@dataclass(frozen=True, slots=True)
class FilingMetadata:
    """Validated metadata for one SEC filing."""

    cik: str
    accession_number: str
    filing_date: date
    report_date: date | None
    accepted_at: datetime
    form_type: str
    primary_document: str


def parse_filing_columns(
    cik: str,
    columns: dict[str, Any],
) -> list[FilingMetadata]:
    """Convert one columnar block of SEC filing data into typed records.

    The same layout is used by the ``recent`` block and by every older
    history page, so both go through this function.
    """
    cik = str(cik).zfill(10)

    missing_fields = [
        field
        for field in REQUIRED_FIELDS
        if field not in columns
    ]

    if missing_fields:
        raise ValueError(
            f"SEC response is missing required fields: {missing_fields}"
        )

    field_lengths = {
        field: len(columns[field])
        for field in REQUIRED_FIELDS
    }

    if len(set(field_lengths.values())) != 1:
        raise ValueError(
            f"SEC filing fields have inconsistent lengths: {field_lengths}"
        )

    filings: list[FilingMetadata] = []

    for index in range(field_lengths["accessionNumber"]):
        report_date_text = columns["reportDate"][index]
        accepted_at_text = columns["acceptanceDateTime"][index]

        accepted_at = datetime.fromisoformat(
            accepted_at_text.replace("Z", "+00:00")
        )

        if accepted_at.tzinfo is None or accepted_at.utcoffset() is None:
            raise ValueError(
                f"Filing at index {index} has no acceptance timezone."
            )

        filings.append(
            FilingMetadata(
                cik=cik,
                accession_number=columns["accessionNumber"][index],
                filing_date=date.fromisoformat(columns["filingDate"][index]),
                report_date=(
                    date.fromisoformat(report_date_text)
                    if report_date_text
                    else None
                ),
                accepted_at=accepted_at,
                form_type=columns["form"][index],
                primary_document=columns["primaryDocument"][index],
            )
        )

    return filings


def parse_recent_filings(
    submissions: dict[str, Any],
) -> list[FilingMetadata]:
    """Convert SEC recent-filings JSON into typed filing records."""
    return parse_filing_columns(
        str(submissions["cik"]),
        submissions["filings"]["recent"],
    )


def history_page_names(submissions: dict[str, Any]) -> list[str]:
    """Names of the older-history pages that hold filings beyond ``recent``."""
    entries = submissions.get("filings", {}).get("files", [])
    names = [entry["name"] for entry in entries]

    for name in names:
        if not HISTORY_PAGE_NAME_RE.fullmatch(name):
            raise ValueError(f"Unexpected history page name: {name!r}")

    return names


def parse_all_filings(
    submissions: dict[str, Any],
    fetch_page: Callable[[str], dict[str, Any]],
) -> list[FilingMetadata]:
    """Parse the ``recent`` block plus every older history page.

    ``fetch_page`` takes a page name and returns that page's parsed JSON.
    A filing appearing on more than one page is kept once.
    """
    cik = str(submissions["cik"])
    filings = parse_recent_filings(submissions)

    for name in history_page_names(submissions):
        page = fetch_page(name)
        # Older pages are columnar at the top level; tolerate a wrapped form.
        columns = page["filings"]["recent"] if "filings" in page else page
        filings.extend(parse_filing_columns(cik, columns))

    unique: dict[str, FilingMetadata] = {}

    for filing in filings:
        unique.setdefault(filing.accession_number, filing)

    return list(unique.values())


def filter_filings(
    filings: list[FilingMetadata],
    forms: Collection[str] | None = None,
    include_amendments: bool = False,
) -> list[FilingMetadata]:
    """Select filing forms without changing availability timestamps."""
    base_forms = (
        {"10-K", "10-Q"}
        if forms is None
        else {form.strip().upper() for form in forms}
    )

    if not base_forms:
        raise ValueError("At least one filing form must be requested.")

    if any(form.endswith("/A") for form in base_forms):
        raise ValueError(
            "Pass base forms such as '10-K' or '10-Q'. "
            "Use include_amendments=True to include amendments."
        )

    accepted_forms = set(base_forms)

    if include_amendments:
        accepted_forms.update(
            f"{form}/A"
            for form in base_forms
        )

    selected = [
        filing
        for filing in filings
        if filing.form_type.upper() in accepted_forms
    ]

    return sorted(
        selected,
        key=lambda filing: filing.accepted_at,
        reverse=True,
    )


def select_filings_in_window(
    filings: list[FilingMetadata],
    *,
    start: date,
    end: date,
    forms: Collection[str] | None = None,
    include_amendments: bool = False,
) -> list[FilingMetadata]:
    """Filings of the wanted forms filed between ``start`` and ``end`` inclusive.

    Returned OLDEST FIRST so a resumed batch run proceeds chronologically.
    """
    if start > end:
        raise ValueError("start must not be after end.")

    selected = filter_filings(
        filings,
        forms=forms,
        include_amendments=include_amendments,
    )

    return sorted(
        (f for f in selected if start <= f.filing_date <= end),
        key=lambda filing: filing.accepted_at,
    )


def filings_available_as_of(
    filings: list[FilingMetadata],
    cutoff_at: datetime,
) -> list[FilingMetadata]:
    """Return only filings accepted by the SEC on or before a cutoff."""
    if cutoff_at.tzinfo is None or cutoff_at.utcoffset() is None:
        raise ValueError("cutoff_at must include timezone information.")

    available = [
        filing
        for filing in filings
        if filing.accepted_at <= cutoff_at
    ]

    return sorted(
        available,
        key=lambda filing: filing.accepted_at,
        reverse=True,
    )
