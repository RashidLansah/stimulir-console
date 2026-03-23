"""Enable RLS on all public tables and add service_role bypass policies.

Revision ID: rls001
Revises: cpbltinv002
Create Date: 2026-03-20 07:00:00.000000

Security: Ensures all tables have RLS enabled. Tables that were previously
unprotected are locked down with a service_role-only policy by default.
The backend connects as service_role and bypasses RLS, but any direct
Supabase client (anon, authenticated) will be denied access to tables
without explicit policies.
"""

from alembic import op


revision = "rls001"
down_revision = "cpbltinv002"
branch_labels = None
depends_on = None

# Tables that already have RLS enabled — skip these
_ALREADY_ENABLED = {
    "agent_chats", "agent_debug_logs", "agent_messages", "agent_tool_calls",
    "alembic_version", "browser_context_audit_logs", "browser_context_requests",
    "browser_sessions", "business_profiles", "business_settings",
    "context_requests", "context_responses", "durable_session_events",
    "durable_session_forks", "integration_alerts", "integration_audit_logs",
    "integration_connections", "kv_store_4d31302c", "notifications",
    "pre_authorized_domains", "profile_members", "prompts", "session_actions",
    "stimulir_analytics", "stimulir_beta_users", "stimulir_waitlist",
    "stored_browser_contexts", "sync_telemetry", "tasks", "users",
}

# All tables that need RLS enabled
_TABLES_TO_ENABLE = [
    "accounting_connections", "accounts", "agent_action_batches",
    "agent_action_logs", "agent_actions", "agent_intent_cache",
    "agent_sessions", "agent_worker_containers", "audit_chain",
    "bank_transactions", "business_operations", "capability_invocations",
    "demand_signals", "economic_event_members", "economic_events",
    "engineering_integration_configs", "engineering_oauth_states",
    "engineering_ops_links", "engineering_sandbox_sessions",
    "external_account_mappings", "external_sync_ops", "external_tax_mappings",
    "finance_documents", "finance_oauth_connections", "finance_oauth_states",
    "fx_rates", "growth_analysis_configs", "growth_analysis_tasks",
    "growth_artifacts", "growth_bottlenecks", "growth_experiments",
    "growth_icps", "growth_insights", "growth_leads", "growth_metrics",
    "growth_notion_config", "growth_personas", "growth_playbooks",
    "growth_projects", "growth_topics", "growth_worker_tasks",
    "ingestion_runs", "invoices", "journal_entries", "journal_lines",
    "journal_proposals", "ledger_drift_checks", "ledger_drift_items",
    "ledger_events", "ledger_projection_cursors", "linear_issues",
    "linear_sync_state", "mail_connections", "match_proposals",
    "notification_delivery_attempts", "notification_endpoints",
    "notification_outbox", "notification_preferences", "oauth_states",
    "open_banking_connections", "open_banking_oauth_states",
    "ops_outbox_events", "platform_ai_access_settings",
    "platform_integration_settings", "posting_batches", "profile_invites",
    "signup_action_tokens", "source_objects", "source_streams",
    "step_definitions", "sync_runs", "tax_codes", "tax_periods",
    "tax_rate_versions", "tax_registrations", "tax_return_lines",
    "tax_returns", "webhook_receipts",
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


def upgrade() -> None:
    for table in _TABLES_TO_ENABLE:
        # Enable RLS
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")

        # Force RLS for table owner too (defense in depth)
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")

        # Add service_role bypass policy so the backend can still access everything.
        # Without this, even service_role would be blocked by forced RLS.
        _create_policy_if_missing(table, "service_role_bypass", "service_role")

        # Add postgres role bypass (the superuser connection used by migrations)
        _create_policy_if_missing(table, "postgres_bypass", "postgres")


def downgrade() -> None:
    for table in _TABLES_TO_ENABLE:
        op.execute(f"DROP POLICY IF EXISTS service_role_bypass ON {table}")
        op.execute(f"DROP POLICY IF EXISTS postgres_bypass ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
