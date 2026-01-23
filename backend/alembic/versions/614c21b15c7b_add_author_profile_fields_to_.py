"""Add author profile fields to DemandSignal

Revision ID: 614c21b15c7b
Revises: 4a794e94d370
Create Date: 2026-01-20 16:41:31.931082

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '614c21b15c7b'
down_revision = '4a794e94d370'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add author profile fields to demand_signals
    op.add_column('demand_signals', sa.Column('author_title', sa.String(), nullable=True))
    op.add_column('demand_signals', sa.Column('author_company', sa.String(), nullable=True))
    op.add_column('demand_signals', sa.Column('author_bio', sa.String(), nullable=True))
    op.add_column('demand_signals', sa.Column('author_data', postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default='{}'))


def downgrade() -> None:
    # Remove author profile fields
    op.drop_column('demand_signals', 'author_data')
    op.drop_column('demand_signals', 'author_bio')
    op.drop_column('demand_signals', 'author_company')
    op.drop_column('demand_signals', 'author_title')
