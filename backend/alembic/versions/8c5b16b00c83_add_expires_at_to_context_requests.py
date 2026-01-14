"""add_expires_at_to_context_requests

Revision ID: 8c5b16b00c83
Revises: b3c2d1e4f5a6
Create Date: 2026-01-12 15:43:00.815697

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '8c5b16b00c83'
down_revision = 'b3c2d1e4f5a6'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('context_requests', sa.Column('expires_at', sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column('context_requests', 'expires_at')
