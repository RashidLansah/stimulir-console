"""add communication channel state and route links

Revision ID: c0mmch001
Revises: f1n4ncm3m001
Create Date: 2026-03-22
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "c0mmch001"
down_revision = "f1n4ncm3m001"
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
        "communication_channel_states",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("account_key", sa.String(length=255), nullable=False),
        sa.Column("state_encrypted", sa.Text(), nullable=True),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="disconnected"),
        sa.Column("connected_identity", sa.String(length=255), nullable=True),
        sa.Column("linked_at", sa.DateTime(), nullable=True),
        sa.Column("disconnected_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_communication_channel_states_provider_account",
        "communication_channel_states",
        ["provider", "account_key"],
        unique=True,
    )
    op.create_index(
        "ix_communication_channel_states_provider_status",
        "communication_channel_states",
        ["provider", "status"],
        unique=False,
    )

    op.create_table(
        "communication_route_links",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("account_id", sa.String(length=255), nullable=True),
        sa.Column("peer_id", sa.String(length=255), nullable=True),
        sa.Column("thread_id", sa.String(length=255), nullable=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("agent_id", sa.String(length=128), nullable=True),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_communication_route_links_provider_business_enabled",
        "communication_route_links",
        ["provider", "business_profile_id", "enabled"],
        unique=False,
    )
    op.create_index(
        "ix_communication_route_links_provider_match",
        "communication_route_links",
        ["provider", "account_id", "peer_id", "thread_id"],
        unique=False,
    )
    op.create_index(
        "uq_communication_route_links_active_target",
        "communication_route_links",
        ["provider", "business_profile_id", "account_id", "peer_id", "thread_id"],
        unique=True,
        postgresql_where=sa.text("enabled = true"),
    )

    op.execute("ALTER TABLE communication_channel_states ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE communication_channel_states FORCE ROW LEVEL SECURITY")
    _create_policy_if_missing("communication_channel_states", "service_role_bypass", "service_role")
    _create_policy_if_missing("communication_channel_states", "postgres_bypass", "postgres")

    op.execute("ALTER TABLE communication_route_links ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE communication_route_links FORCE ROW LEVEL SECURITY")
    _create_policy_if_missing("communication_route_links", "service_role_bypass", "service_role")
    _create_policy_if_missing("communication_route_links", "postgres_bypass", "postgres")

    op.alter_column("communication_channel_states", "metadata", server_default=None)
    op.alter_column("communication_channel_states", "status", server_default=None)
    op.alter_column("communication_route_links", "priority", server_default=None)
    op.alter_column("communication_route_links", "enabled", server_default=None)
    op.alter_column("communication_route_links", "metadata", server_default=None)


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS service_role_bypass ON communication_route_links")
    op.execute("DROP POLICY IF EXISTS postgres_bypass ON communication_route_links")
    op.execute("ALTER TABLE communication_route_links NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE communication_route_links DISABLE ROW LEVEL SECURITY")

    op.execute("DROP POLICY IF EXISTS service_role_bypass ON communication_channel_states")
    op.execute("DROP POLICY IF EXISTS postgres_bypass ON communication_channel_states")
    op.execute("ALTER TABLE communication_channel_states NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE communication_channel_states DISABLE ROW LEVEL SECURITY")

    op.drop_index("uq_communication_route_links_active_target", table_name="communication_route_links")
    op.drop_index("ix_communication_route_links_provider_match", table_name="communication_route_links")
    op.drop_index("ix_communication_route_links_provider_business_enabled", table_name="communication_route_links")
    op.drop_table("communication_route_links")

    op.drop_index("ix_communication_channel_states_provider_status", table_name="communication_channel_states")
    op.drop_index("uq_communication_channel_states_provider_account", table_name="communication_channel_states")
    op.drop_table("communication_channel_states")
