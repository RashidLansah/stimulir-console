"""add Plaid open banking columns

Revision ID: plaid001
Revises: usract001
Create Date: 2026-03-30 12:00:00.000000

Adds Plaid-specific columns to the open_banking_connections table and
makes truelayer_credentials_id nullable so Plaid connections can be stored
in the same table.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.engine import Connection


# revision identifiers, used by Alembic.
revision = "plaid001"
down_revision = ("1c555db6de71", "usract001")
branch_labels = None
depends_on = None


def _has_table(bind: Connection, table_name: str) -> bool:
    inspector = sa.inspect(bind)
    return bool(inspector.has_table(table_name))


def _has_column(bind: Connection, table_name: str, column_name: str) -> bool:
    if not _has_table(bind, table_name):
        return False
    inspector = sa.inspect(bind)
    return any(col.get("name") == column_name for col in inspector.get_columns(table_name))


def _has_index(bind: Connection, table_name: str, index_name: str) -> bool:
    if not _has_table(bind, table_name):
        return False
    inspector = sa.inspect(bind)
    return any(idx.get("name") == index_name for idx in inspector.get_indexes(table_name))


def upgrade() -> None:
    bind = op.get_bind()

    if not _has_table(bind, "open_banking_connections"):
        return

    # 1. Add provider discriminator column with server default for backward compat.
    if not _has_column(bind, "open_banking_connections", "provider"):
        op.add_column(
            "open_banking_connections",
            sa.Column(
                "provider",
                sa.String(50),
                nullable=False,
                server_default="truelayer",
            ),
        )

    # 2. Make truelayer_credentials_id nullable (Plaid connections won't have one).
    #    ALTER COLUMN ... DROP NOT NULL is safe and idempotent in Postgres.
    op.alter_column(
        "open_banking_connections",
        "truelayer_credentials_id",
        existing_type=sa.String(128),
        nullable=True,
    )

    # 3. Add Plaid-specific columns.
    if not _has_column(bind, "open_banking_connections", "plaid_item_id"):
        op.add_column(
            "open_banking_connections",
            sa.Column("plaid_item_id", sa.String(255), nullable=True, unique=True),
        )
        if not _has_index(bind, "open_banking_connections", "ix_open_banking_connections_plaid_item_id"):
            op.create_index(
                "ix_open_banking_connections_plaid_item_id",
                "open_banking_connections",
                ["plaid_item_id"],
                unique=True,
            )

    if not _has_column(bind, "open_banking_connections", "plaid_cursor"):
        op.add_column(
            "open_banking_connections",
            sa.Column("plaid_cursor", sa.Text(), nullable=True),
        )


def downgrade() -> None:
    bind = op.get_bind()

    if not _has_table(bind, "open_banking_connections"):
        return

    if _has_column(bind, "open_banking_connections", "plaid_cursor"):
        op.drop_column("open_banking_connections", "plaid_cursor")

    if _has_index(bind, "open_banking_connections", "ix_open_banking_connections_plaid_item_id"):
        op.drop_index("ix_open_banking_connections_plaid_item_id", table_name="open_banking_connections")
    if _has_column(bind, "open_banking_connections", "plaid_item_id"):
        op.drop_column("open_banking_connections", "plaid_item_id")

    # Restore NOT NULL on truelayer_credentials_id (only safe if no plaid rows exist).
    op.alter_column(
        "open_banking_connections",
        "truelayer_credentials_id",
        existing_type=sa.String(128),
        nullable=False,
    )

    if _has_column(bind, "open_banking_connections", "provider"):
        op.drop_column("open_banking_connections", "provider")
