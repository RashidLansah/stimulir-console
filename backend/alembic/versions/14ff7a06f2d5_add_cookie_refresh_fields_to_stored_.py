"""add cookie refresh fields to stored_browser_contexts

Revision ID: 14ff7a06f2d5
Revises: e50d6663f048
Create Date: 2026-01-12 12:11:16.951509

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '14ff7a06f2d5'
down_revision = 'e50d6663f048'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add cookie refresh mechanism fields to stored_browser_contexts
    op.add_column('stored_browser_contexts', sa.Column('refresh_requested', sa.Boolean(), nullable=True))
    op.add_column('stored_browser_contexts', sa.Column('refresh_requested_at', sa.DateTime(), nullable=True))
    op.add_column('stored_browser_contexts', sa.Column('refresh_reason', sa.String(), nullable=True))
    op.add_column('stored_browser_contexts', sa.Column('refresh_domains', sa.JSON(), nullable=True))


def downgrade() -> None:
    # Remove cookie refresh mechanism fields
    op.drop_column('stored_browser_contexts', 'refresh_domains')
    op.drop_column('stored_browser_contexts', 'refresh_reason')
    op.drop_column('stored_browser_contexts', 'refresh_requested_at')
    op.drop_column('stored_browser_contexts', 'refresh_requested')
