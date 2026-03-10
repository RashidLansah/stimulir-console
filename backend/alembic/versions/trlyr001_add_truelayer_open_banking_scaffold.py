"""add TrueLayer open banking scaffold

Revision ID: trlyr001
Revises: grwthmtnt002, wrkspctgl001
Create Date: 2026-03-09 16:45:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import Connection


# revision identifiers, used by Alembic.
revision = "trlyr001"
down_revision = ("grwthmtnt002", "wrkspctgl001")
branch_labels = None
depends_on = None


def _has_table(bind: Connection, table_name: str) -> bool:
    inspector = sa.inspect(bind)
    return bool(inspector.has_table(table_name))


def _has_column(bind: Connection, table_name: str, column_name: str) -> bool:
    if not _has_table(bind, table_name):
        return False
    inspector = sa.inspect(bind)
    return any(column.get("name") == column_name for column in inspector.get_columns(table_name))


def _has_index(bind: Connection, table_name: str, index_name: str) -> bool:
    if not _has_table(bind, table_name):
        return False
    inspector = sa.inspect(bind)
    return any(index.get("name") == index_name for index in inspector.get_indexes(table_name))


def _drop_index_if_exists(bind: Connection, table_name: str, index_name: str) -> None:
    if _has_index(bind, table_name, index_name):
        op.drop_index(index_name, table_name=table_name)


def upgrade() -> None:
    bind = op.get_bind()

    # Existing environments can enforce low statement timeouts. The source-column
    # addition should stay cheap; keep it nullable and skip expensive backfills.
    op.execute(sa.text("SET LOCAL statement_timeout = 0"))
    op.execute(sa.text("SET LOCAL lock_timeout = '15s'"))

    if _has_table(bind, "nango_connections") and not _has_column(bind, "nango_connections", "source"):
        op.add_column(
            "nango_connections",
            sa.Column("source", sa.String(), nullable=True),
        )
    if _has_table(bind, "nango_connections") and _has_column(bind, "nango_connections", "source"):
        if not _has_index(bind, "nango_connections", "ix_nango_connections_source"):
            op.create_index("ix_nango_connections_source", "nango_connections", ["source"], unique=False)

    if not _has_table(bind, "open_banking_connections"):
        op.create_table(
            "open_banking_connections",
            sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("integration_connection_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("consent_owner_user_id", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column("environment", sa.String(length=16), nullable=False, server_default="sandbox"),
            sa.Column("truelayer_credentials_id", sa.String(length=128), nullable=False),
            sa.Column("credentials_status", sa.String(length=64), nullable=True),
            sa.Column("consent_expires_at", sa.DateTime(), nullable=True),
            sa.Column("access_token_expires_at", sa.DateTime(), nullable=True),
            sa.Column("access_token_encrypted", sa.Text(), nullable=False),
            sa.Column("refresh_token_encrypted", sa.Text(), nullable=True),
            sa.Column("provider_id", sa.String(length=128), nullable=True),
            sa.Column("provider_display_name", sa.String(length=255), nullable=True),
            sa.Column("connected_account_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("metadata", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["consent_owner_user_id"], ["users.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["integration_connection_id"], ["nango_connections.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("integration_connection_id"),
            sa.UniqueConstraint("truelayer_credentials_id"),
        )
        op.alter_column("open_banking_connections", "environment", server_default=None)
        op.alter_column("open_banking_connections", "connected_account_count", server_default=None)
        op.alter_column("open_banking_connections", "metadata", server_default=None)
    if _has_table(bind, "open_banking_connections"):
        if not _has_index(bind, "open_banking_connections", "ix_open_banking_connections_business_profile_id"):
            op.create_index(
                "ix_open_banking_connections_business_profile_id",
                "open_banking_connections",
                ["business_profile_id"],
                unique=False,
            )
        if not _has_index(bind, "open_banking_connections", "ix_open_banking_connections_consent_owner_user_id"):
            op.create_index(
                "ix_open_banking_connections_consent_owner_user_id",
                "open_banking_connections",
                ["consent_owner_user_id"],
                unique=False,
            )
        if not _has_index(bind, "open_banking_connections", "ix_open_banking_connections_integration_connection_id"):
            op.create_index(
                "ix_open_banking_connections_integration_connection_id",
                "open_banking_connections",
                ["integration_connection_id"],
                unique=False,
            )
        if not _has_index(bind, "open_banking_connections", "ix_open_banking_connections_truelayer_credentials_id"):
            op.create_index(
                "ix_open_banking_connections_truelayer_credentials_id",
                "open_banking_connections",
                ["truelayer_credentials_id"],
                unique=False,
            )

    if not _has_table(bind, "open_banking_oauth_states"):
        op.create_table(
            "open_banking_oauth_states",
            sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("state", sa.String(length=128), nullable=False),
            sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column("frontend_redirect_uri", sa.Text(), nullable=True),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("state"),
        )
    if _has_table(bind, "open_banking_oauth_states"):
        if not _has_index(bind, "open_banking_oauth_states", "ix_open_banking_oauth_states_business_expires"):
            op.create_index(
                "ix_open_banking_oauth_states_business_expires",
                "open_banking_oauth_states",
                ["business_profile_id", "expires_at"],
                unique=False,
            )
        if not _has_index(bind, "open_banking_oauth_states", "ix_open_banking_oauth_states_business_profile_id"):
            op.create_index(
                "ix_open_banking_oauth_states_business_profile_id",
                "open_banking_oauth_states",
                ["business_profile_id"],
                unique=False,
            )
        if not _has_index(bind, "open_banking_oauth_states", "ix_open_banking_oauth_states_created_by"):
            op.create_index(
                "ix_open_banking_oauth_states_created_by",
                "open_banking_oauth_states",
                ["created_by"],
                unique=False,
            )
        if not _has_index(bind, "open_banking_oauth_states", "ix_open_banking_oauth_states_state"):
            op.create_index(
                "ix_open_banking_oauth_states_state",
                "open_banking_oauth_states",
                ["state"],
                unique=False,
            )


def downgrade() -> None:
    bind = op.get_bind()

    if _has_table(bind, "open_banking_oauth_states"):
        _drop_index_if_exists(bind, "open_banking_oauth_states", "ix_open_banking_oauth_states_state")
        _drop_index_if_exists(bind, "open_banking_oauth_states", "ix_open_banking_oauth_states_created_by")
        _drop_index_if_exists(bind, "open_banking_oauth_states", "ix_open_banking_oauth_states_business_profile_id")
        _drop_index_if_exists(bind, "open_banking_oauth_states", "ix_open_banking_oauth_states_business_expires")
        op.drop_table("open_banking_oauth_states")

    if _has_table(bind, "open_banking_connections"):
        _drop_index_if_exists(bind, "open_banking_connections", "ix_open_banking_connections_truelayer_credentials_id")
        _drop_index_if_exists(bind, "open_banking_connections", "ix_open_banking_connections_integration_connection_id")
        _drop_index_if_exists(bind, "open_banking_connections", "ix_open_banking_connections_consent_owner_user_id")
        _drop_index_if_exists(bind, "open_banking_connections", "ix_open_banking_connections_business_profile_id")
        op.drop_table("open_banking_connections")

    if _has_table(bind, "nango_connections"):
        _drop_index_if_exists(bind, "nango_connections", "ix_nango_connections_source")
        if _has_column(bind, "nango_connections", "source"):
            op.drop_column("nango_connections", "source")
