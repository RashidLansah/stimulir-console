"""enable RLS on all tables

Revision ID: bb23cd45ef67
Revises: aa12bc34de56
Create Date: 2026-01-14

Enables Row Level Security on all application tables.
Since the backend uses service_role (which bypasses RLS),
this primarily satisfies Supabase's security requirements.
"""

from alembic import op


# revision identifiers, used by Alembic.
revision = "bb23cd45ef67"
down_revision = "aa12bc34de56"
branch_labels = None
depends_on = None

# All application tables that need RLS enabled
TABLES = [
    "users",
    "profile_members",
    "business_profiles",
    "tasks",
    "browser_sessions",
    "session_actions",
    "nango_connections",
    "sync_telemetry",
    "integration_audit_logs",
    "integration_alerts",
    "notifications",
    "context_requests",
    "context_responses",
    "browser_context_requests",
    "browser_context_audit_logs",
    "pre_authorized_domains",
    "stored_browser_contexts",
    "business_settings",
    "prompts",
    "agent_chats",
    "agent_messages",
    "agent_tool_calls",
    "agent_debug_logs",
    "durable_session_forks",
    "durable_session_events",
    "alembic_version",
]


def upgrade() -> None:
    """Enable RLS on all tables."""
    for table in TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')


def downgrade() -> None:
    """Disable RLS on all tables."""
    for table in TABLES:
        op.execute(f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY')
