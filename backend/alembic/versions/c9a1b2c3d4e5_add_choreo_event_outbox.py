"""add_choreo_event_outbox

Revision ID: c9a1b2c3d4e5
Revises: m3rg3h34ds01
Create Date: 2026-02-02

Adds choreo_event_outbox table for reliable event delivery.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "c9a1b2c3d4e5"
down_revision = "m3rg3h34ds01"
branch_labels = None
depends_on = None


def upgrade() -> None:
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

    op.create_unique_constraint(
        "uq_choreo_event_outbox_idempotency_key",
        "choreo_event_outbox",
        ["idempotency_key"],
    )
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


def downgrade() -> None:
    op.drop_index("ix_choreo_event_outbox_next_attempt_at", table_name="choreo_event_outbox")
    op.drop_index("ix_choreo_event_outbox_status", table_name="choreo_event_outbox")
    op.drop_constraint("uq_choreo_event_outbox_idempotency_key", "choreo_event_outbox", type_="unique")
    op.drop_table("choreo_event_outbox")
