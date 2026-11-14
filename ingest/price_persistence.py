from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.price_bar import PriceBar
from app.models.price_reject import PriceReject
from app.models.price_snapshot import PriceSnapshot
from ingest.prices import FetchedBar, PriceFetch, bars_equivalent


@dataclass(frozen=True, slots=True)
class PriceSnapshotResult:
    """Identity and size of the snapshot written (or found) by one fetch."""

    snapshot_id: int
    already_existed: bool
    bar_count: int
    reject_count: int


def _stored_bars(session: Session, snapshot_id: int) -> list[FetchedBar]:
    rows = session.scalars(
        select(PriceBar)
        .where(PriceBar.snapshot_id == snapshot_id)
        .order_by(PriceBar.price_date)
    )

    return [
        FetchedBar(
            price_date=row.price_date,
            open_price=row.open_price,
            high_price=row.high_price,
            low_price=row.low_price,
            close_price=row.close_price,
            adjusted_close=row.adjusted_close,
            volume=row.volume,
            dividend=row.dividend,
            split_factor=row.split_factor,
        )
        for row in rows
    ]


def _existing_result(snapshot: PriceSnapshot) -> PriceSnapshotResult:
    return PriceSnapshotResult(
        snapshot_id=snapshot.id,
        already_existed=True,
        bar_count=snapshot.bar_count,
        reject_count=snapshot.reject_count,
    )


def persist_price_fetch(
    session: Session,
    fetch: PriceFetch,
) -> PriceSnapshotResult:
    """Store one fetch as an immutable snapshot with its bars and rejects.

    Idempotent in two steps. An exact hash match returns the existing
    snapshot immediately. Otherwise, snapshots for the same ticker, source
    and requested range are compared with ``bars_equivalent``, which treats
    adjusted_close differences within the source's per-request noise as
    "the same data". Anything beyond that (a new dividend, a corrected
    print) is a real restatement and is written as a NEW snapshot; old
    snapshots are never edited, so earlier results stay reproducible.

    The caller owns the transaction; this function flushes but never commits.
    """
    if not fetch.bars:
        raise ValueError(
            f"Refusing to store an empty snapshot for {fetch.ticker} "
            f"({fetch.requested_start} to {fetch.requested_end}); "
            f"{len(fetch.rejects)} rows were rejected."
        )

    same_range = (
        PriceSnapshot.ticker == fetch.ticker,
        PriceSnapshot.source == fetch.source,
        PriceSnapshot.requested_start == fetch.requested_start,
        PriceSnapshot.requested_end == fetch.requested_end,
    )

    exact = session.scalar(
        select(PriceSnapshot).where(
            *same_range,
            PriceSnapshot.content_hash == fetch.content_hash,
        )
    )

    if exact is not None:
        return _existing_result(exact)

    candidates = session.scalars(
        select(PriceSnapshot)
        .where(*same_range, PriceSnapshot.bar_count == len(fetch.bars))
        .order_by(PriceSnapshot.retrieved_at.desc(), PriceSnapshot.id.desc())
    ).all()

    for candidate in candidates:
        if bars_equivalent(_stored_bars(session, candidate.id), fetch.bars):
            return _existing_result(candidate)

    snapshot = PriceSnapshot(
        ticker=fetch.ticker,
        source=fetch.source,
        requested_start=fetch.requested_start,
        requested_end=fetch.requested_end,
        retrieved_at=fetch.retrieved_at,
        currency=fetch.currency,
        library_version=fetch.library_version,
        bar_count=len(fetch.bars),
        reject_count=len(fetch.rejects),
        content_hash=fetch.content_hash,
    )
    session.add(snapshot)
    session.flush()

    session.add_all(
        PriceBar(
            snapshot_id=snapshot.id,
            price_date=bar.price_date,
            open_price=bar.open_price,
            high_price=bar.high_price,
            low_price=bar.low_price,
            close_price=bar.close_price,
            adjusted_close=bar.adjusted_close,
            volume=bar.volume,
            dividend=bar.dividend,
            split_factor=bar.split_factor,
        )
        for bar in fetch.bars
    )

    session.add_all(
        PriceReject(
            snapshot_id=snapshot.id,
            price_date=reject.price_date,
            reason=reject.reason[:256],
            raw_json=reject.raw,
        )
        for reject in fetch.rejects
    )

    session.flush()

    return PriceSnapshotResult(
        snapshot_id=snapshot.id,
        already_existed=False,
        bar_count=len(fetch.bars),
        reject_count=len(fetch.rejects),
    )