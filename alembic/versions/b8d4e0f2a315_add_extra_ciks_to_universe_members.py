"""add extra_ciks to universe_members

Revision ID: b8d4e0f2a315
Revises: a7c3d9e1f204
Create Date: 2026-12-18 12:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "b8d4e0f2a315"
down_revision: Union[str, Sequence[str], None] = "a7c3d9e1f204"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "universe_members",
        sa.Column("extra_ciks", sa.String(length=128), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("universe_members", "extra_ciks")
