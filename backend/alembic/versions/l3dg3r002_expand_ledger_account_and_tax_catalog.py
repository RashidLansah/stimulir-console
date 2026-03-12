"""expand ledger account and tax catalog

Revision ID: l3dg3r002
Revises: l3dg3r001
Create Date: 2026-03-12
"""

from alembic import op
import sqlalchemy as sa


revision = "l3dg3r002"
down_revision = "l3dg3r001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("accounts", sa.Column("default_tax_code", sa.String(), nullable=True))
    op.add_column("accounts", sa.Column("normal_balance", sa.String(), nullable=True))
    op.add_column("accounts", sa.Column("reporting_group", sa.String(), nullable=True))
    op.add_column("accounts", sa.Column("conversation_tags", sa.JSON(), nullable=False, server_default=sa.text("'[]'::json")))
    op.add_column("accounts", sa.Column("external_mappings", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")))
    op.alter_column("accounts", "conversation_tags", server_default=None)
    op.alter_column("accounts", "external_mappings", server_default=None)

    op.add_column("tax_codes", sa.Column("price_basis", sa.String(), nullable=False, server_default="exclusive"))
    op.add_column("tax_codes", sa.Column("allowed_account_types", sa.JSON(), nullable=False, server_default=sa.text("'[]'::json")))
    op.add_column("tax_codes", sa.Column("posting_components", sa.JSON(), nullable=False, server_default=sa.text("'[]'::json")))
    op.add_column("tax_codes", sa.Column("review_required", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.alter_column("tax_codes", "price_basis", server_default=None)
    op.alter_column("tax_codes", "allowed_account_types", server_default=None)
    op.alter_column("tax_codes", "posting_components", server_default=None)
    op.alter_column("tax_codes", "review_required", server_default=None)


def downgrade() -> None:
    op.drop_column("tax_codes", "review_required")
    op.drop_column("tax_codes", "posting_components")
    op.drop_column("tax_codes", "allowed_account_types")
    op.drop_column("tax_codes", "price_basis")

    op.drop_column("accounts", "external_mappings")
    op.drop_column("accounts", "conversation_tags")
    op.drop_column("accounts", "reporting_group")
    op.drop_column("accounts", "normal_balance")
    op.drop_column("accounts", "default_tax_code")
