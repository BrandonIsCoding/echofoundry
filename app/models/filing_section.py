from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

if TYPE_CHECKING:
    from app.models.filing import Filing


class FilingSection(Base):
    """One ordered, parsed section (or extraction outcome) from an SEC filing."""

    __tablename__ = "filing_sections"

    id: Mapped[int] = mapped_column(primary_key=True)

    filing_id: Mapped[int] = mapped_column(
        ForeignKey("filings.id", ondelete="CASCADE"),
        nullable=False,
    )

    sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    section_type: Mapped[str] = mapped_column(String(32), nullable=False)
    parser_version: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        server_default="v1",
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        server_default="extracted",
    )
    match_tier: Mapped[str | None] = mapped_column(String(16))
    char_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default="0",
    )
    is_oversize: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=false(),
    )

    item_code: Mapped[str | None] = mapped_column(String(32))
    heading: Mapped[str | None] = mapped_column(String(256))
    text: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    filing: Mapped[Filing] = relationship(back_populates="sections")

    __table_args__ = (
        CheckConstraint(
            "sequence_number >= 0",
            name="nonnegative_sequence_number",
        ),
        CheckConstraint(
            "char_count >= 0",
            name="nonnegative_char_count",
        ),
        CheckConstraint(
            "section_type IN ('risk_factors', 'mda', 'other')",
            name="valid_filing_section_type",
        ),
        CheckConstraint(
            "status IN ('extracted', 'incorporated_by_reference', "
            "'no_material_changes', 'missing_heading', 'below_min_chars')",
            name="valid_filing_section_status",
        ),
        CheckConstraint(
            "match_tier IS NULL OR match_tier IN ('anchored', 'standalone')",
            name="valid_filing_section_match_tier",
        ),
        UniqueConstraint(
            "filing_id",
            "sequence_number",
            name="uq_filing_sections_filing_sequence",
        ),
        UniqueConstraint(
            "filing_id",
            "section_type",
            "parser_version",
            name="uq_filing_sections_filing_type_version",
        ),
        Index(
            "ix_filing_sections_filing_section_type",
            "filing_id",
            "section_type",
        ),
    )
