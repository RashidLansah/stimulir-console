"""add durable sessions (forks + events)

Revision ID: aa12bc34de56
Revises: e3bcdd097704
Create Date: 2026-01-14 00:00:00.000000

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = "aa12bc34de56"
down_revision = "e3bcdd097704"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "durable_session_forks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("parent_fork_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", sa.String(), nullable=True),
        sa.Column("reason", sa.String(), nullable=True),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("last_seq", sa.BigInteger(), nullable=False, server_default="0"),
        sa.ForeignKeyConstraint(["session_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["parent_fork_id"], ["durable_session_forks.id"], ondelete="SET NULL"),
    )
    op.create_index("ix_durable_session_forks_session_id", "durable_session_forks", ["session_id"])
    op.create_index("ix_durable_session_forks_created_at", "durable_session_forks", ["created_at"])

    op.create_table(
        "durable_session_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("fork_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("seq", sa.BigInteger(), nullable=False),
        sa.Column("event_type", sa.String(), nullable=False),
        sa.Column("actor_type", sa.String(), nullable=True),
        sa.Column("actor_id", sa.String(), nullable=True),
        sa.Column("idempotency_key", sa.String(), nullable=True),
        sa.Column("txid", sa.String(), nullable=True),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["session_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["fork_id"], ["durable_session_forks.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("fork_id", "seq", name="uq_durable_session_events_fork_seq"),
    )
    op.create_index("ix_durable_session_events_session_id", "durable_session_events", ["session_id"])
    op.create_index("ix_durable_session_events_fork_id", "durable_session_events", ["fork_id"])
    op.create_index("ix_durable_session_events_event_type", "durable_session_events", ["event_type"])
    op.create_index("ix_durable_session_events_created_at", "durable_session_events", ["created_at"])

    # Idempotency: prevent duplicate event writes when an idempotency_key is provided.
    op.create_index(
        "uq_durable_session_events_idempotency",
        "durable_session_events",
        ["session_id", "fork_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_durable_session_events_idempotency", table_name="durable_session_events")
    op.drop_index("ix_durable_session_events_created_at", table_name="durable_session_events")
    op.drop_index("ix_durable_session_events_event_type", table_name="durable_session_events")
    op.drop_index("ix_durable_session_events_fork_id", table_name="durable_session_events")
    op.drop_index("ix_durable_session_events_session_id", table_name="durable_session_events")
    op.drop_table("durable_session_events")

    op.drop_index("ix_durable_session_forks_created_at", table_name="durable_session_forks")
    op.drop_index("ix_durable_session_forks_session_id", table_name="durable_session_forks")
    op.drop_table("durable_session_forks")

