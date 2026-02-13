"""add platform and linkedin_groups to growth_topics

Revision ID: e39daccc0b17
Revises: f52f7f4bc6e3
Create Date: 2026-01-19 22:09:14.552970

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = 'e39daccc0b17'
down_revision = 'f52f7f4bc6e3'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add platform column to growth_topics
    op.add_column('growth_topics', sa.Column('platform', sa.String(), nullable=True))
    # Add linkedin_groups column to growth_topics
    op.add_column('growth_topics', sa.Column('linkedin_groups', postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    op.drop_column('growth_topics', 'linkedin_groups')
    op.drop_column('growth_topics', 'platform')
