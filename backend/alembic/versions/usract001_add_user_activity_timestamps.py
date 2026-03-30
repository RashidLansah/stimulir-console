"""add user activity timestamps

Revision ID: usract001
Revises: rls002
Create Date: 2026-03-30 10:45:00.000000
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "usract001"
down_revision = "rls002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("last_sign_in_at", sa.DateTime(), nullable=True))
    op.add_column("users", sa.Column("auth_created_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "auth_created_at")
    op.drop_column("users", "last_sign_in_at")
