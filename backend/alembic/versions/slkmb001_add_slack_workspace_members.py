"""Add slack_workspace_members table

Revision ID: slkmb001
Revises: None
Create Date: 2026-03-27
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID, JSONB


revision = "slkmb001"
down_revision = None
branch_labels = ("slack_members",)
depends_on = None


def upgrade() -> None:
    op.create_table(
        "slack_workspace_members",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("business_profile_id", UUID(as_uuid=True), sa.ForeignKey("business_profiles.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("team_id", sa.String(64), nullable=False, index=True),
        sa.Column("slack_user_id", sa.String(64), nullable=False, index=True),
        sa.Column("display_name", sa.String(255), nullable=True),
        sa.Column("real_name", sa.String(255), nullable=True),
        sa.Column("email", sa.String(320), nullable=True, index=True),
        sa.Column("is_bot", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("avatar_url", sa.String(1024), nullable=True),
        sa.Column("timezone", sa.String(128), nullable=True),
        sa.Column("metadata", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("synced_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index(
        "uq_slack_member_team_user",
        "slack_workspace_members",
        ["business_profile_id", "team_id", "slack_user_id"],
        unique=True,
    )
    op.create_index(
        "ix_slack_member_name_search",
        "slack_workspace_members",
        ["business_profile_id", "team_id", "display_name"],
    )


def downgrade() -> None:
    op.drop_index("ix_slack_member_name_search", table_name="slack_workspace_members")
    op.drop_index("uq_slack_member_team_user", table_name="slack_workspace_members")
    op.drop_table("slack_workspace_members")
