"""drop_choreo_event_outbox_table

Revision ID: e6f7g8h9i0j1
Revises: c9a1b2c3d4e5
Create Date: 2026-02-05

Drops choreo_event_outbox table as outbox pattern has been removed.
Events now go directly to Choreo via choreo.send() calls.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "e6f7g8h9i0j1"
down_revision = "c9a1b2c3d4e5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Drop indexes first
    op.drop_index("ix_choreo_event_outbox_next_attempt_at", table_name="choreo_event_outbox")
    op.drop_index("ix_choreo_event_outbox_status", table_name="choreo_event_outbox")

    # Drop unique constraint
    op.drop_constraint("uq_choreo_event_outbox_idempotency_key", "choreo_event_outbox", type_="unique")

    # Drop table
    op.drop_table("choreo_event_outbox")


def downgrade() -> None:
    # Recreate table with original schema
    op.create_table(
        "choreo_event_outbox",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("event_name", sa.String(), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("idempotency_key", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False, server_default=sa.text("'pending'")),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("last_error", sa.String(), nullable=True),
        sa.Column("last_attempt_at", sa.DateTime(), nullable=True),
        sa.Column("next_attempt_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("NOW()")),
    )

    # Recreate unique constraint
    op.create_unique_constraint(
        "uq_choreo_event_outbox_idempotency_key",
        "choreo_event_outbox",
        ["idempotency_key"],
    )

    # Recreate indexes
    op.create_index(
        "ix_choreo_event_outbox_status",
        "choreo_event_outbox",
        ["status"],
    )
    op.create_index(
        "ix_choreo_event_outbox_next_attempt_at",
        "choreo_event_outbox",
        ["next_attempt_at"],
    )
