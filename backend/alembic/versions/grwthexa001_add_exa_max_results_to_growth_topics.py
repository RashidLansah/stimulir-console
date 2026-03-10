"""add exa_max_results to growth_topics

Revision ID: grwthexa001
Revises: f1n4nc30auth002
Create Date: 2026-03-10
"""

from alembic import op
import sqlalchemy as sa


revision = "grwthexa001"
down_revision = "f1n4nc30auth002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "growth_topics",
        sa.Column("exa_max_results", sa.Integer(), nullable=False, server_default="10"),
    )


def downgrade() -> None:
    op.drop_column("growth_topics", "exa_max_results")
