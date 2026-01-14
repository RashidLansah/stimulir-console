"""add_avatar_caching_fields

Revision ID: e3bcdd097704
Revises: 8c5b16b00c83
Create Date: 2026-01-13 12:13:32.326707

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'e3bcdd097704'
down_revision = '8c5b16b00c83'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column('original_avatar_url', sa.String(), nullable=True))
    op.add_column('users', sa.Column('avatar_synced_at', sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'avatar_synced_at')
    op.drop_column('users', 'original_avatar_url')
