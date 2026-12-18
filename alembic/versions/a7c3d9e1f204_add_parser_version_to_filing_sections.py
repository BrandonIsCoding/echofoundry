"""add parser version and status metadata to filing sections

Revision ID: a7c3d9e1f204
Revises: 499558998a7a
Create Date: 2026-12-18 12:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a7c3d9e1f204"
down_revision: Union[str, Sequence[str], None] = "499558998a7a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "filing_sections",
        sa.Column(
            "parser_version",
            sa.String(length=32),
            server_default="v1",
            nullable=False,
        ),
    )
    op.add_column(
        "filing_sections",
        sa.Column(
            "status",
            sa.String(length=32),
            server_default="extracted",
            nullable=False,
        ),
    )
    op.add_column(
        "filing_sections",
        sa.Column("match_tier", sa.String(length=16), nullable=True),
    )
    op.add_column(
        "filing_sections",
        sa.Column(
            "char_count",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
    )
    op.add_column(
        "filing_sections",
        sa.Column(
            "is_oversize",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )

    # Backfill char_count for any pre-existing v1 rows.
    op.execute(
        "UPDATE filing_sections SET char_count = char_length(text) "
        "WHERE char_count = 0 AND text <> ''"
    )

    op.create_check_constraint(
        op.f("ck_filing_sections_nonnegative_char_count"),
        "filing_sections",
        "char_count >= 0",
    )
    op.create_check_constraint(
        op.f("ck_filing_sections_valid_filing_section_status"),
        "filing_sections",
        "status IN ('extracted', 'incorporated_by_reference', "
        "'no_material_changes', 'missing_heading', 'below_min_chars')",
    )
    op.create_check_constraint(
        op.f("ck_filing_sections_valid_filing_section_match_tier"),
        "filing_sections",
        "match_tier IS NULL OR match_tier IN ('anchored', 'standalone')",
    )
    op.create_unique_constraint(
        "uq_filing_sections_filing_type_version",
        "filing_sections",
        ["filing_id", "section_type", "parser_version"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        "uq_filing_sections_filing_type_version",
        "filing_sections",
        type_="unique",
    )
    op.drop_constraint(
        op.f("ck_filing_sections_valid_filing_section_match_tier"),
        "filing_sections",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_filing_sections_valid_filing_section_status"),
        "filing_sections",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_filing_sections_nonnegative_char_count"),
        "filing_sections",
        type_="check",
    )
    op.drop_column("filing_sections", "is_oversize")
    op.drop_column("filing_sections", "char_count")
    op.drop_column("filing_sections", "match_tier")
    op.drop_column("filing_sections", "status")
    op.drop_column("filing_sections", "parser_version")
