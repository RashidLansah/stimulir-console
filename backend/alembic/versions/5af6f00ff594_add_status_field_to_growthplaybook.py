"""Add status field to GrowthPlaybook

Revision ID: 5af6f00ff594
Revises: 614c21b15c7b
Create Date: 2026-01-20 16:58:21.632610

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = '5af6f00ff594'
down_revision = '614c21b15c7b'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add status column to growth_playbooks
    op.add_column('growth_playbooks', sa.Column('status', sa.String(), nullable=True))
    
    # Set default value for existing rows
    op.execute("UPDATE growth_playbooks SET status = 'active' WHERE status IS NULL")


def downgrade() -> None:
    # Remove status column
    op.drop_column('growth_playbooks', 'status')
