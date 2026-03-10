"""add finance oauth redirect uri

Revision ID: f1n4nc30auth002
Revises: trlyr003
Create Date: 2026-03-10 22:45:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "f1n4nc30auth002"
down_revision = "trlyr003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "finance_oauth_states",
        sa.Column("redirect_uri", sa.String(length=1024), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("finance_oauth_states", "redirect_uri")
