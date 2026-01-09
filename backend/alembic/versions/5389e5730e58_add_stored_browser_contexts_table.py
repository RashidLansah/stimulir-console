"""add_stored_browser_contexts_table

Revision ID: 5389e5730e58
Revises: c1d2e3f4a5b6
Create Date: 2026-01-07 00:53:58.592406

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = '5389e5730e58'
down_revision = 'c1d2e3f4a5b6'
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create stored_browser_contexts table for simple direct cookie push."""
    op.create_table('stored_browser_contexts',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('business_profile_id', sa.UUID(), nullable=False),
        sa.Column('cookies', sa.JSON(), nullable=True),
        sa.Column('domains', sa.JSON(), nullable=True),
        sa.Column('user_agent', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.Column('created_by', sa.UUID(), nullable=True),
        sa.Column('updated_by', sa.UUID(), nullable=True),
        sa.ForeignKeyConstraint(['business_profile_id'], ['business_profiles.id'], ),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], ),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('business_profile_id')
    )


def downgrade() -> None:
    """Drop stored_browser_contexts table."""
    op.drop_table('stored_browser_contexts')
