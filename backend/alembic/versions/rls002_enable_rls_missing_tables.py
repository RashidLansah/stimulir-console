"""enable RLS on communication_oauth_states, scheduled_chats, slack_workspace_members

Revision ID: rls002
Revises: rls001
Create Date: 2026-03-30
"""

from alembic import op


revision = "rls002"
down_revision = "rls001"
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
    for table in ["communication_oauth_states", "scheduled_chats", "slack_workspace_members"]:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        _create_policy_if_missing(table, "service_role_bypass", "service_role")
        _create_policy_if_missing(table, "postgres_bypass", "postgres")


def downgrade() -> None:
    for table in ["slack_workspace_members", "scheduled_chats", "communication_oauth_states"]:
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
