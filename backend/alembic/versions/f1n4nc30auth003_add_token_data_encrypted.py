"""add token_data_encrypted to finance_oauth_connections

Revision ID: f1n4nc30auth003
Revises: cpbltinv001
Create Date: 2026-03-18 12:00:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "f1n4nc30auth003"
down_revision = "cpbltinv001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "finance_oauth_connections",
        sa.Column("token_data_encrypted", sa.Text(), nullable=True),
    )
    op.drop_constraint(
        "finance_oauth_connections_secret_name_key",
        "finance_oauth_connections",
        type_="unique",
    )
    op.drop_constraint(
        "finance_oauth_connections_secret_arn_key",
        "finance_oauth_connections",
        type_="unique",
    )


def downgrade() -> None:
    op.create_unique_constraint(
        "finance_oauth_connections_secret_arn_key",
        "finance_oauth_connections",
        ["secret_arn"],
    )
    op.create_unique_constraint(
        "finance_oauth_connections_secret_name_key",
        "finance_oauth_connections",
        ["secret_name"],
    )
    op.drop_column("finance_oauth_connections", "token_data_encrypted")
