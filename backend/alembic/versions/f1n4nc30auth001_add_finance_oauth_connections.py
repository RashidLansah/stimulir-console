"""add finance oauth connections

Revision ID: f1n4nc30auth001
Revises: trlyr002
Create Date: 2026-03-09 23:05:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "f1n4nc30auth001"
down_revision = "trlyr002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "finance_oauth_states",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("state", sa.String(length=128), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("state"),
    )
    op.create_index(
        "ix_finance_oauth_states_provider_business_expires",
        "finance_oauth_states",
        ["provider", "business_profile_id", "expires_at"],
        unique=False,
    )

    op.create_table(
        "finance_oauth_connections",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="active"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("scopes", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("owner_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("external_account_id", sa.String(length=255), nullable=True),
        sa.Column("external_account_name", sa.String(length=255), nullable=True),
        sa.Column("external_workspace_id", sa.String(length=255), nullable=True),
        sa.Column("external_workspace_name", sa.String(length=255), nullable=True),
        sa.Column("is_livemode", sa.Boolean(), nullable=True),
        sa.Column("secret_name", sa.String(length=512), nullable=True),
        sa.Column("secret_arn", sa.String(length=512), nullable=True),
        sa.Column("access_token_expires_at", sa.DateTime(), nullable=True),
        sa.Column("refresh_token_expires_at", sa.DateTime(), nullable=True),
        sa.Column("last_validated_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("connected_at", sa.DateTime(), nullable=False),
        sa.Column("disconnected_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("secret_arn"),
        sa.UniqueConstraint("secret_name"),
    )
    op.create_index(
        "ix_finance_oauth_connections_business_profile_id",
        "finance_oauth_connections",
        ["business_profile_id"],
        unique=False,
    )
    op.create_index(
        "ix_finance_oauth_connections_owner_user_id",
        "finance_oauth_connections",
        ["owner_user_id"],
        unique=False,
    )
    op.create_index(
        "uq_finance_oauth_connection_active_provider",
        "finance_oauth_connections",
        ["business_profile_id", "provider"],
        unique=True,
        postgresql_where=sa.text("status <> 'disconnected'"),
    )
    op.create_index(
        "ix_finance_oauth_connections_provider_status_updated",
        "finance_oauth_connections",
        ["provider", "status", "updated_at"],
        unique=False,
    )
    op.alter_column("finance_oauth_connections", "status", server_default=None)
    op.alter_column("finance_oauth_connections", "enabled", server_default=None)
    op.alter_column("finance_oauth_connections", "scopes", server_default=None)
    op.alter_column("finance_oauth_connections", "metadata", server_default=None)


def downgrade() -> None:
    op.drop_index(
        "ix_finance_oauth_connections_provider_status_updated",
        table_name="finance_oauth_connections",
    )
    op.drop_index(
        "uq_finance_oauth_connection_active_provider",
        table_name="finance_oauth_connections",
    )
    op.drop_index(
        "ix_finance_oauth_connections_owner_user_id",
        table_name="finance_oauth_connections",
    )
    op.drop_index(
        "ix_finance_oauth_connections_business_profile_id",
        table_name="finance_oauth_connections",
    )
    op.drop_table("finance_oauth_connections")

    op.drop_index(
        "ix_finance_oauth_states_provider_business_expires",
        table_name="finance_oauth_states",
    )
    op.drop_table("finance_oauth_states")
