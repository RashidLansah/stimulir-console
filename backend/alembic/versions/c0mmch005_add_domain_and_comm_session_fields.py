"""add ops_domain to route links and communication session fields to agent_chats

Revision ID: c0mmch005
Revises: c0mmch004
Create Date: 2026-04-01 02:00:00.000000

"""
from alembic import op
import sqlalchemy as sa

revision = "c0mmch005"
down_revision = "c0mmch004"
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
    # 1. Add ops_domain to communication_route_links
    op.add_column(
        "communication_route_links",
        sa.Column("ops_domain", sa.String(32), nullable=True),
    )

    # 2. Add communication session fields to agent_chats
    op.add_column(
        "agent_chats",
        sa.Column("communication_session_key", sa.String(512), nullable=True),
    )
    op.add_column(
        "agent_chats",
        sa.Column("communication_provider", sa.String(32), nullable=True),
    )
    op.create_index(
        "ix_agent_chats_communication_session_key",
        "agent_chats",
        ["communication_session_key"],
    )


def downgrade() -> None:
    op.drop_index("ix_agent_chats_communication_session_key", table_name="agent_chats")
    op.drop_column("agent_chats", "communication_provider")
    op.drop_column("agent_chats", "communication_session_key")
    op.drop_column("communication_route_links", "ops_domain")
