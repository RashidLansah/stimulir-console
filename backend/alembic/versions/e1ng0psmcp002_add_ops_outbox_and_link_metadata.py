"""add_ops_outbox_and_link_metadata

Revision ID: e1ng0psmcp002
Revises: e1ng0psmcp001
Create Date: 2026-02-14

Adds:
- ops_outbox_events (durable outbox for ops sync-back)
- engineering_ops_links.external_type + engineering_ops_links.metadata
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "e1ng0psmcp002"
down_revision = "e1ng0psmcp001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("engineering_ops_links", sa.Column("external_type", sa.String(length=32), nullable=True))
    op.add_column(
        "engineering_ops_links",
        sa.Column("metadata", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
    )

    op.create_table(
        "ops_outbox_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("payload", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("dedupe_key", sa.String(length=256), nullable=False),
        sa.Column("status", sa.String(length=32), server_default=sa.text("'pending'"), nullable=False),
        sa.Column("attempt_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("last_attempt_at", sa.DateTime(), nullable=True),
        sa.Column("next_attempt_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("dedupe_key", name="uq_ops_outbox_events_dedupe_key"),
    )
    op.create_index(
        "ix_ops_outbox_events_business_profile_id",
        "ops_outbox_events",
        ["business_profile_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_ops_outbox_events_business_profile_id", table_name="ops_outbox_events")
    op.drop_table("ops_outbox_events")
    op.drop_column("engineering_ops_links", "metadata")
    op.drop_column("engineering_ops_links", "external_type")

