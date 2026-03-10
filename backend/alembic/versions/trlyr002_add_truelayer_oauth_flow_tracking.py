"""add TrueLayer oauth flow tracking

Revision ID: trlyr002
Revises: trlyr001
Create Date: 2026-03-09 19:05:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "trlyr002"
down_revision = "trlyr001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "open_banking_oauth_states",
        sa.Column("flow_type", sa.String(length=32), nullable=False, server_default="connect"),
    )
    op.add_column(
        "open_banking_oauth_states",
        sa.Column("integration_connection_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_open_banking_oauth_states_integration_connection_id",
        "open_banking_oauth_states",
        "nango_connections",
        ["integration_connection_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_open_banking_oauth_states_integration_connection_id",
        "open_banking_oauth_states",
        ["integration_connection_id"],
        unique=False,
    )
    op.alter_column("open_banking_oauth_states", "flow_type", server_default=None)


def downgrade() -> None:
    op.drop_index(
        "ix_open_banking_oauth_states_integration_connection_id",
        table_name="open_banking_oauth_states",
    )
    op.drop_constraint(
        "fk_open_banking_oauth_states_integration_connection_id",
        "open_banking_oauth_states",
        type_="foreignkey",
    )
    op.drop_column("open_banking_oauth_states", "integration_connection_id")
    op.drop_column("open_banking_oauth_states", "flow_type")
