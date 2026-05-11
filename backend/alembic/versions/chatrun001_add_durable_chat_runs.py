"""add durable chat runs

Revision ID: chatrun001
Revises: lic3ns3001
Create Date: 2026-05-11
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "chatrun001"
down_revision = "lic3ns3001"
branch_labels = None
depends_on = None


def _create_policy_if_missing(table_name: str, policy_name: str, role_name: str) -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_policies
                WHERE schemaname = 'public'
                  AND tablename = '{table_name}'
                  AND policyname = '{policy_name}'
            ) THEN
                EXECUTE 'CREATE POLICY {policy_name} ON {table_name} FOR ALL TO {role_name} USING (true) WITH CHECK (true)';
            END IF;
        END
        $$;
        """
    )


def upgrade() -> None:
    op.create_table(
        "chat_runs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("session_key", sa.String(length=512), nullable=False),
        sa.Column("internal_session_key", sa.String(length=640), nullable=False),
        sa.Column(
            "business_profile_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("business_profiles.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("domain", sa.String(length=32), nullable=False),
        sa.Column("mode", sa.String(length=32), nullable=False, server_default="chat"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="queued"),
        sa.Column("queue_position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "parent_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("chat_runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "request_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "request_user_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("stop_requested", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_chat_runs_session_key", "chat_runs", ["session_key"])
    op.create_index("ix_chat_runs_internal_session_key", "chat_runs", ["internal_session_key"])
    op.create_index("ix_chat_runs_business_profile_id", "chat_runs", ["business_profile_id"])
    op.create_index("ix_chat_runs_user_id", "chat_runs", ["user_id"])
    op.create_index("ix_chat_runs_domain", "chat_runs", ["domain"])
    op.create_index("ix_chat_runs_status", "chat_runs", ["status"])
    op.create_index("ix_chat_runs_parent_run_id", "chat_runs", ["parent_run_id"])
    op.create_index(
        "ix_chat_runs_session_status_created",
        "chat_runs",
        ["internal_session_key", "status", "created_at"],
    )

    op.create_table(
        "chat_run_events",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("chat_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seq", sa.BigInteger(), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("run_id", "seq", name="uq_chat_run_events_run_seq"),
    )
    op.create_index("ix_chat_run_events_run_id", "chat_run_events", ["run_id"])
    op.create_index("ix_chat_run_events_event_type", "chat_run_events", ["event_type"])

    for table in ("chat_runs", "chat_run_events"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        _create_policy_if_missing(table, "service_role_bypass", "service_role")
        _create_policy_if_missing(table, "postgres_bypass", "postgres")


def downgrade() -> None:
    op.drop_index("ix_chat_run_events_event_type", table_name="chat_run_events")
    op.drop_index("ix_chat_run_events_run_id", table_name="chat_run_events")
    op.drop_table("chat_run_events")

    op.drop_index("ix_chat_runs_session_status_created", table_name="chat_runs")
    op.drop_index("ix_chat_runs_parent_run_id", table_name="chat_runs")
    op.drop_index("ix_chat_runs_status", table_name="chat_runs")
    op.drop_index("ix_chat_runs_domain", table_name="chat_runs")
    op.drop_index("ix_chat_runs_user_id", table_name="chat_runs")
    op.drop_index("ix_chat_runs_business_profile_id", table_name="chat_runs")
    op.drop_index("ix_chat_runs_internal_session_key", table_name="chat_runs")
    op.drop_index("ix_chat_runs_session_key", table_name="chat_runs")
    op.drop_table("chat_runs")
