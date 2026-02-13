"""add queue status fields to growth_analysis_tasks

Revision ID: f52f7f4bc6e3
Revises: e8b42c06cc48
Create Date: 2026-01-19 13:30:19.187809

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'f52f7f4bc6e3'
down_revision = 'e8b42c06cc48'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add queue status fields to growth_analysis_tasks
    op.add_column('growth_analysis_tasks', sa.Column('status', sa.String(), nullable=True, server_default='pending'))
    op.add_column('growth_analysis_tasks', sa.Column('priority', sa.Integer(), nullable=True, server_default='0'))
    op.add_column('growth_analysis_tasks', sa.Column('worker_id', sa.String(), nullable=True))
    op.add_column('growth_analysis_tasks', sa.Column('claimed_at', sa.DateTime(), nullable=True))
    
    # Create index on status for efficient polling
    op.create_index('ix_growth_analysis_tasks_status', 'growth_analysis_tasks', ['status'])
    
    # Update existing rows to have 'completed' status based on current_step
    op.execute("""
        UPDATE growth_analysis_tasks 
        SET status = CASE 
            WHEN current_step = 'completed' THEN 'completed'
            WHEN current_step = 'failed' THEN 'failed'
            ELSE 'pending'
        END
    """)


def downgrade() -> None:
    op.drop_index('ix_growth_analysis_tasks_status', 'growth_analysis_tasks')
    op.drop_column('growth_analysis_tasks', 'claimed_at')
    op.drop_column('growth_analysis_tasks', 'worker_id')
    op.drop_column('growth_analysis_tasks', 'priority')
    op.drop_column('growth_analysis_tasks', 'status')
