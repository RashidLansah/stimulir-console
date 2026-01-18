"""add_growth_worker_tasks_table

Revision ID: a4fde1dc1c74
Revises: ag3nt4ct10ns
Create Date: 2026-01-17 12:39:21.525908

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = 'a4fde1dc1c74'
down_revision = 'ag3nt4ct10ns'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Create growth_worker_tasks table for the task queue
    op.create_table('growth_worker_tasks',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('task_type', sa.String(), nullable=True, default='radar_scan'),
        sa.Column('topic_id', sa.UUID(), nullable=True),
        sa.Column('lead_id', sa.UUID(), nullable=True),
        sa.Column('signal_id', sa.UUID(), nullable=True),
        sa.Column('artifact_id', sa.UUID(), nullable=True),
        sa.Column('experiment_id', sa.UUID(), nullable=True),
        sa.Column('platform', sa.String(), nullable=True),
        sa.Column('prompt_name', sa.String(), nullable=True),
        sa.Column('config', postgresql.JSONB(astext_type=sa.Text()), nullable=True, default={}),
        sa.Column('status', sa.String(), nullable=True, default='pending'),
        sa.Column('priority', sa.Integer(), nullable=True, default=0),
        sa.Column('lease_id', sa.UUID(), nullable=True),
        sa.Column('leased_by', sa.String(), nullable=True),
        sa.Column('leased_at', sa.DateTime(), nullable=True),
        sa.Column('lease_expires_at', sa.DateTime(), nullable=True),
        sa.Column('attempt_count', sa.Integer(), nullable=True, default=0),
        sa.Column('max_attempts', sa.Integer(), nullable=True, default=3),
        sa.Column('last_attempt_at', sa.DateTime(), nullable=True),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column('result', postgresql.JSONB(astext_type=sa.Text()), nullable=True, default={}),
        sa.Column('signals_captured', sa.Integer(), nullable=True, default=0),
        sa.Column('trace_id', sa.UUID(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('started_at', sa.DateTime(), nullable=True),
        sa.Column('completed_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['artifact_id'], ['growth_artifacts.id'], ),
        sa.ForeignKeyConstraint(['experiment_id'], ['growth_experiments.id'], ),
        sa.ForeignKeyConstraint(['lead_id'], ['growth_leads.id'], ),
        sa.ForeignKeyConstraint(['signal_id'], ['demand_signals.id'], ),
        sa.ForeignKeyConstraint(['topic_id'], ['growth_topics.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    
    # Create indexes for efficient querying
    op.create_index('ix_growth_worker_tasks_created_at', 'growth_worker_tasks', ['created_at'], unique=False)
    op.create_index('ix_growth_worker_tasks_lease_expires_at', 'growth_worker_tasks', ['lease_expires_at'], unique=False)
    op.create_index('ix_growth_worker_tasks_status', 'growth_worker_tasks', ['status'], unique=False)
    op.create_index('ix_growth_worker_tasks_task_type', 'growth_worker_tasks', ['task_type'], unique=False)
    op.create_index('ix_growth_worker_tasks_topic_id', 'growth_worker_tasks', ['topic_id'], unique=False)


def downgrade() -> None:
    # Drop indexes first
    op.drop_index('ix_growth_worker_tasks_topic_id', table_name='growth_worker_tasks')
    op.drop_index('ix_growth_worker_tasks_task_type', table_name='growth_worker_tasks')
    op.drop_index('ix_growth_worker_tasks_status', table_name='growth_worker_tasks')
    op.drop_index('ix_growth_worker_tasks_lease_expires_at', table_name='growth_worker_tasks')
    op.drop_index('ix_growth_worker_tasks_created_at', table_name='growth_worker_tasks')
    
    # Drop the table
    op.drop_table('growth_worker_tasks')
