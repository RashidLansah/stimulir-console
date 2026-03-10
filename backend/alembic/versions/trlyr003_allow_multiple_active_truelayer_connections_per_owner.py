"""allow multiple active truelayer connections per owner

Revision ID: trlyr003
Revises: f1n4nc30auth001
Create Date: 2026-03-09 15:40:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "trlyr003"
down_revision = "f1n4nc30auth001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("DROP INDEX IF EXISTS uq_nango_connection_active_owner_provider"))
    op.execute(
        sa.text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_nango_connection_active_owner_provider
            ON nango_connections (business_profile_id, provider, connected_by)
            WHERE status <> 'disconnected' AND provider <> 'truelayer'
            """
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DROP INDEX IF EXISTS uq_nango_connection_active_owner_provider"))
    op.execute(
        sa.text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_nango_connection_active_owner_provider
            ON nango_connections (business_profile_id, provider, connected_by)
            WHERE status <> 'disconnected'
            """
        )
    )
