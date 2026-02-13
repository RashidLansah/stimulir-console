"""add_engineering_ops_mcp_and_linear_ingestion

Revision ID: e1ng0psmcp001
Revises: n0t1f13d3l1v0ry1
Create Date: 2026-02-12

Adds:
- Per-business EngineeringOps integration configs (GitHub/Linear/Notion MCP)
- Linear mirror tables for issue ingestion
- Link table to map Linear issues to internal tasks
- Per-user/business sandbox session mapping for EngineeringOps chat
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "e1ng0psmcp001"
down_revision = "n0t1f13d3l1v0ry1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "engineering_integration_configs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "business_profile_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("business_profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("auth_type", sa.String(length=16), server_default=sa.text("'token'"), nullable=False),
        sa.Column("token_encrypted", sa.Text(), nullable=True),
        sa.Column("config", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("last_validated_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint(
            "business_profile_id",
            "provider",
            name="uq_engineering_integration_config_business_provider",
        ),
    )
    op.create_index(
        "ix_engineering_integration_configs_business_profile_id",
        "engineering_integration_configs",
        ["business_profile_id"],
    )
    op.create_index(
        "ix_engineering_integration_configs_created_by",
        "engineering_integration_configs",
        ["created_by"],
    )

    op.create_table(
        "linear_issues",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "business_profile_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("business_profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("linear_issue_id", sa.String(length=128), nullable=False),
        sa.Column("identifier", sa.String(length=64), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("state", sa.String(length=128), nullable=True),
        sa.Column("state_type", sa.String(length=64), nullable=True),
        sa.Column("priority", sa.Integer(), nullable=True),
        sa.Column("team_id", sa.String(length=128), nullable=True),
        sa.Column("team_name", sa.String(length=256), nullable=True),
        sa.Column("project_id", sa.String(length=128), nullable=True),
        sa.Column("project_name", sa.String(length=256), nullable=True),
        sa.Column("assignee_id", sa.String(length=128), nullable=True),
        sa.Column("assignee_name", sa.String(length=256), nullable=True),
        sa.Column("pm_id", sa.String(length=128), nullable=True),
        sa.Column("pm_name", sa.String(length=256), nullable=True),
        sa.Column("labels", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("created_at_remote", sa.DateTime(), nullable=True),
        sa.Column("updated_at_remote", sa.DateTime(), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint(
            "business_profile_id",
            "linear_issue_id",
            name="uq_linear_issue_business_issue",
        ),
    )
    op.create_index("ix_linear_issues_business_profile_id", "linear_issues", ["business_profile_id"])
    op.create_index(
        "ix_linear_issues_business_updated_remote",
        "linear_issues",
        ["business_profile_id", "updated_at_remote"],
    )

    op.create_table(
        "linear_sync_state",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "business_profile_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("business_profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=32), server_default=sa.text("'linear_mcp'"), nullable=False),
        sa.Column("watermark_updated_at", sa.DateTime(), nullable=True),
        sa.Column("cursor", sa.String(length=256), nullable=True),
        sa.Column("last_run_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint(
            "business_profile_id",
            "provider",
            name="uq_linear_sync_state_business_provider",
        ),
    )
    op.create_index("ix_linear_sync_state_business_profile_id", "linear_sync_state", ["business_profile_id"])

    op.create_table(
        "engineering_ops_links",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "business_profile_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("business_profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "task_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tasks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("external_id", sa.String(length=256), nullable=False),
        sa.Column("external_url", sa.Text(), nullable=True),
        sa.Column("external_updated_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint(
            "business_profile_id",
            "provider",
            "external_id",
            name="uq_engineering_ops_link_business_provider_external",
        ),
    )
    op.create_index("ix_engineering_ops_links_business_profile_id", "engineering_ops_links", ["business_profile_id"])
    op.create_index("ix_engineering_ops_links_task_id", "engineering_ops_links", ["task_id"])

    op.create_table(
        "engineering_sandbox_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "business_profile_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("business_profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("chat_session_id", sa.String(length=128), nullable=False),
        sa.Column("sandbox_session_id", sa.String(length=128), nullable=False),
        sa.Column("last_used_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint(
            "user_id",
            "business_profile_id",
            "chat_session_id",
            name="uq_engineering_sandbox_session_user_business_chat",
        ),
    )
    op.create_index("ix_engineering_sandbox_sessions_user_id", "engineering_sandbox_sessions", ["user_id"])
    op.create_index("ix_engineering_sandbox_sessions_business_profile_id", "engineering_sandbox_sessions", ["business_profile_id"])
    op.create_index("ix_engineering_sandbox_sessions_chat_session_id", "engineering_sandbox_sessions", ["chat_session_id"])
    op.create_index("ix_engineering_sandbox_sessions_sandbox_session_id", "engineering_sandbox_sessions", ["sandbox_session_id"])


def downgrade() -> None:
    op.drop_index("ix_engineering_sandbox_sessions_sandbox_session_id", table_name="engineering_sandbox_sessions")
    op.drop_index("ix_engineering_sandbox_sessions_chat_session_id", table_name="engineering_sandbox_sessions")
    op.drop_index("ix_engineering_sandbox_sessions_business_profile_id", table_name="engineering_sandbox_sessions")
    op.drop_index("ix_engineering_sandbox_sessions_user_id", table_name="engineering_sandbox_sessions")
    op.drop_table("engineering_sandbox_sessions")

    op.drop_index("ix_engineering_ops_links_task_id", table_name="engineering_ops_links")
    op.drop_index("ix_engineering_ops_links_business_profile_id", table_name="engineering_ops_links")
    op.drop_table("engineering_ops_links")

    op.drop_index("ix_linear_sync_state_business_profile_id", table_name="linear_sync_state")
    op.drop_table("linear_sync_state")

    op.drop_index("ix_linear_issues_business_updated_remote", table_name="linear_issues")
    op.drop_index("ix_linear_issues_business_profile_id", table_name="linear_issues")
    op.drop_table("linear_issues")

    op.drop_index("ix_engineering_integration_configs_created_by", table_name="engineering_integration_configs")
    op.drop_index("ix_engineering_integration_configs_business_profile_id", table_name="engineering_integration_configs")
    op.drop_table("engineering_integration_configs")

