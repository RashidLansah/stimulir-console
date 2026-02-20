"""add lookback_window to growth_topics

Revision ID: gwlkbck001
Revises: bf1b0447df18
Create Date: 2026-02-20
"""

from alembic import op
import sqlalchemy as sa


revision = "gwlkbck001"
down_revision = "bf1b0447df18"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "growth_topics",
        sa.Column("lookback_window", sa.String(), nullable=False, server_default="30d"),
    )


def downgrade() -> None:
    op.drop_column("growth_topics", "lookback_window")
