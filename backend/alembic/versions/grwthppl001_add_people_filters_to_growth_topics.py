"""add people_filters to growth_topics

Revision ID: grwthppl001
Revises: gwlkbck001
Create Date: 2026-02-23
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "grwthppl001"
down_revision = "gwlkbck001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "growth_topics",
        sa.Column(
            "people_filters",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("growth_topics", "people_filters")
