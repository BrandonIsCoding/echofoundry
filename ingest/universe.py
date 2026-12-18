"""Define the research universe and resolve tickers to SEC CIKs.

Pure logic only (no database): reading the universe file, parsing the SEC's
ticker list, and matching the two. The SEC list maps CURRENT tickers to CIKs,
so a universe made of today's tickers is survivorship-biased by construction;
that limitation must be stated wherever results are reported.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Any

COMPANY_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"


@dataclass(frozen=True, slots=True)
class UniverseRow:
    ticker: str
    sector: str
    extra_ciks: tuple[str, ...] = ()  # predecessor CIKs, ten digits each


@dataclass(frozen=True, slots=True)
class UniverseEntry:
    ticker: str
    cik: str  # ten digits, zero-padded
    company_name: str
    sector: str
    extra_ciks: tuple[str, ...] = ()  # predecessor CIKs, ten digits each


def _parse_extra_ciks(text: str | None, line: int) -> tuple[str, ...]:
    """Parse a semicolon-separated list of predecessor CIKs."""
    ciks: list[str] = []

    for part in (text or "").split(";"):
        part = part.strip()

        if not part:
            continue

        if not part.isdigit() or len(part) > 10:
            raise ValueError(f"Line {line}: invalid CIK {part!r}.")

        cik = part.zfill(10)

        if cik not in ciks:
            ciks.append(cik)

    return tuple(ciks)


def read_universe_csv(path: Path) -> list[UniverseRow]:
    """Read ``ticker,sector`` rows (optional ``extra_ciks``), validating them.

    ``extra_ciks`` lists predecessor CIKs separated by semicolons. It exists
    for corporate reorganizations: the SEC's ticker list points at the
    CURRENT filer, while earlier history lives under an older CIK.
    """
    rows: list[UniverseRow] = []
    seen: set[str] = set()

    with Path(path).open(newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)

        if reader.fieldnames is None or {"ticker", "sector"} - set(reader.fieldnames):
            raise ValueError("Universe file needs 'ticker' and 'sector' columns.")

        for number, record in enumerate(reader, start=2):
            ticker = (record["ticker"] or "").strip().upper()
            sector = (record["sector"] or "").strip()

            if not ticker or not sector:
                raise ValueError(f"Line {number}: ticker and sector are required.")

            if ticker in seen:
                raise ValueError(f"Line {number}: duplicate ticker {ticker}.")

            seen.add(ticker)
            rows.append(
                UniverseRow(
                    ticker=ticker,
                    sector=sector,
                    extra_ciks=_parse_extra_ciks(record.get("extra_ciks"), number),
                )
            )

    if not rows:
        raise ValueError("Universe file contains no rows.")

    return rows


def parse_company_tickers(payload: dict[str, Any]) -> dict[str, tuple[str, str]]:
    """Map ticker -> (10-digit CIK, company name) from the SEC ticker list.

    The first entry wins if a ticker appears more than once.
    """
    mapping: dict[str, tuple[str, str]] = {}

    for entry in payload.values():
        ticker = str(entry["ticker"]).strip().upper()
        cik = str(entry["cik_str"]).strip()

        if not ticker or not cik.isdigit() or len(cik) > 10:
            continue

        mapping.setdefault(ticker, (cik.zfill(10), str(entry["title"]).strip()))

    return mapping


def fetch_company_tickers(client: Any) -> dict[str, tuple[str, str]]:
    """Download and parse the SEC ticker list using a throttled client."""
    response = client.get(COMPANY_TICKERS_URL, accept="application/json")
    return parse_company_tickers(response.json())


def resolve_universe(
    rows: list[UniverseRow],
    mapping: dict[str, tuple[str, str]],
) -> tuple[list[UniverseEntry], list[str]]:
    """Attach CIKs and names; also return tickers the SEC list did not know."""
    resolved: list[UniverseEntry] = []
    unresolved: list[str] = []

    for row in rows:
        found = mapping.get(row.ticker)

        if found is None:
            unresolved.append(row.ticker)
            continue

        cik, name = found

        if cik in row.extra_ciks:
            raise ValueError(
                f"{row.ticker}: extra CIK {cik} duplicates the primary CIK."
            )

        resolved.append(
            UniverseEntry(
                ticker=row.ticker,
                cik=cik,
                company_name=name,
                sector=row.sector,
                extra_ciks=row.extra_ciks,
            )
        )

    return resolved, unresolved