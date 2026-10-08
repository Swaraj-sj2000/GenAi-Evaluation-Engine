"""add run failure reason

Revision ID: d4f0c2a9b8e1
Revises: 9f2b4c1a7d8e
Create Date: 2026-10-07 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d4f0c2a9b8e1"
down_revision: Union[str, Sequence[str], None] = "9f2b4c1a7d8e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("runs", sa.Column("failure_reason", sa.String(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("runs", "failure_reason")
