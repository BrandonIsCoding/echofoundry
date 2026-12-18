from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.universe_member import UniverseMember
from ingest.universe import UniverseEntry


def _join_ciks(ciks: tuple[str, ...]) -> str | None:
    return ",".join(ciks) if ciks else None


def member_ciks(member: UniverseMember) -> list[str]:
    """Every CIK to ingest for a member: the current one, then predecessors."""
    extras = [cik for cik in (member.extra_ciks or "").split(",") if cik]
    return [member.cik, *extras]


@dataclass(frozen=True, slots=True)
class UniversePersistResult:
    inserted: int
    already_existed: int


def persist_universe(
    session: Session,
    version: str,
    entries: list[UniverseEntry],
) -> UniversePersistResult:
    """Store universe members under a version name; idempotent.

    A ticker already stored under this version with a DIFFERENT CIK is an
    error, never a silent overwrite: a changed universe needs a new version.
    The caller owns the transaction; this function flushes but never commits.
    """
    version = version.strip()

    if not version:
        raise ValueError("universe version cannot be empty.")

    existing = {
        member.ticker: member
        for member in session.scalars(
            select(UniverseMember).where(UniverseMember.universe_version == version)
        )
    }

    inserted = 0
    already_existed = 0

    for entry in entries:
        current = existing.get(entry.ticker)

        if current is not None:
            if (
                current.cik != entry.cik
                or (current.extra_ciks or None) != _join_ciks(entry.extra_ciks)
            ):
                raise ValueError(
                    f"{entry.ticker} is already in universe {version} with "
                    f"different CIKs ({current.cik} / {current.extra_ciks}). "
                    "Use a new version name."
                )

            already_existed += 1
            continue

        session.add(
            UniverseMember(
                universe_version=version,
                ticker=entry.ticker,
                cik=entry.cik,
                company_name=entry.company_name[:256],
                sector=entry.sector,
                extra_ciks=_join_ciks(entry.extra_ciks),
            )
        )
        inserted += 1

    session.flush()

    return UniversePersistResult(inserted=inserted, already_existed=already_existed)


def load_universe(session: Session, version: str) -> list[UniverseMember]:
    """All members of one universe version, ordered by ticker."""
    return list(
        session.scalars(
            select(UniverseMember)
            .where(UniverseMember.universe_version == version.strip())
            .order_by(UniverseMember.ticker)
        )
    )