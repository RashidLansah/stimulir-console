"""Enable RLS + bypass policies on the remaining unprotected tables.

Revision ID: rls003
Revises: pradm002
Create Date: 2026-05-04

Two classes of tables were flagged by Supabase Security Advisor in both
dev (zyyghatmavsrouddltkp) and prod (obccniiozoncjzsvtbnj):

1. Six tables in `public` with RLS DISABLED (Supabase ERROR
   `rls_disabled_in_public`). These were created outside of stimulir-console
   alembic — most likely by the chat-adapters / execution-engine sidecar —
   but they live in the same Supabase project and must be hardened.

2. Twenty-seven legacy tables that had RLS enabled by the old
   `bb23cd45ef67_enable_rls_on_all_tables` migration but were never given
   bypass policies (or FORCE). With no policies, anon/authenticated roles
   are correctly denied, but the project's CLAUDE.md security rule requires
   FORCE RLS + explicit `service_role`/`postgres` bypass policies on every
   public table so migrations and the backend (which connects through the
   pooler) are not surprised if connection routing changes.

The migration is idempotent: it skips ENABLE / FORCE / policy creation
when the desired state is already in place, so re-running against a
partially-fixed database is safe.
"""

from alembic import op


revision = "rls003"
down_revision = "pradm002"
branch_labels = None
depends_on = None


# Tables flagged by Supabase as "Unrestricted" (rowsecurity = false).
# These belong to the chat-adapters / execution-engine sidecar but sit in
# our shared Supabase public schema, so we must enable RLS here.
_TABLES_NEEDING_ENABLE = [
    "bank_statement_jobs",
    "deliveries",
    "inbound_outbox",
    "messages",
    "pairing_requests",
    "sessions",
]

# Tables that already have RLS enabled but lack bypass policies and FORCE.
# These were enabled by the legacy bb23cd45ef67 migration which predates
# the FORCE + bypass-policy convention in CLAUDE.md.
_TABLES_NEEDING_POLICIES = [
    "agent_chats",
    "agent_debug_logs",
    "agent_messages",
    "agent_tool_calls",
    "browser_context_audit_logs",
    "browser_context_requests",
    "browser_sessions",
    "business_profiles",
    "business_settings",
    "context_requests",
    "context_responses",
    "durable_session_events",
    "durable_session_forks",
    "integration_alerts",
    "integration_audit_logs",
    "integration_connections",
    "kv_store_4d31302c",
    "notifications",
    "pre_authorized_domains",
    "profile_members",
    "prompts",
    "session_actions",
    "stored_browser_contexts",
    "sync_telemetry",
    "tasks",
    "users",
]


def _create_policy_if_missing(table: str, policy_name: str, role_name: str) -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_policies
                WHERE schemaname = 'public'
                  AND tablename = '{table}'
                  AND policyname = '{policy_name}'
            ) THEN
                EXECUTE 'CREATE POLICY {policy_name} ON {table} FOR ALL TO {role_name} USING (true) WITH CHECK (true)';
            END IF;
        END
        $$;
        """
    )


def _harden(table: str) -> None:
    op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
    _create_policy_if_missing(table, "service_role_bypass", "service_role")
    _create_policy_if_missing(table, "postgres_bypass", "postgres")


def upgrade() -> None:
    for table in _TABLES_NEEDING_ENABLE + _TABLES_NEEDING_POLICIES:
        _harden(table)


def downgrade() -> None:
    for table in _TABLES_NEEDING_POLICIES + _TABLES_NEEDING_ENABLE:
        op.execute(f'DROP POLICY IF EXISTS service_role_bypass ON "{table}"')
        op.execute(f'DROP POLICY IF EXISTS postgres_bypass ON "{table}"')
        op.execute(f'ALTER TABLE "{table}" NO FORCE ROW LEVEL SECURITY')

    # Only disable RLS on tables we originally enabled it on. The 27
    # legacy tables had RLS enabled long before this migration and we
    # leave them with RLS still on.
    for table in _TABLES_NEEDING_ENABLE:
        op.execute(f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY')
