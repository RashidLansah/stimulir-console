"""add_task_leasing_fields

Revision ID: f0205a68e645
Revises: 33d3893813f5
Create Date: 2026-01-02 20:44:06.483352

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = 'f0205a68e645'
down_revision = '33d3893813f5'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add leasing fields to tasks table
    op.add_column('tasks', sa.Column(
        'lease_id',
        postgresql.UUID(as_uuid=True),
        nullable=True
    ))
    op.add_column('tasks', sa.Column(
        'leased_by',
        sa.String(),
        nullable=True
    ))
    op.add_column('tasks', sa.Column(
        'leased_at',
        sa.DateTime(),
        nullable=True
    ))
    op.add_column('tasks', sa.Column(
        'lease_expires_at',
        sa.DateTime(),
        nullable=True
    ))
    op.add_column('tasks', sa.Column(
        'attempt_count',
        sa.Integer(),
        server_default='0',
        nullable=False
    ))
    op.add_column('tasks', sa.Column(
        'last_attempt_at',
        sa.DateTime(),
        nullable=True
    ))
    op.add_column('tasks', sa.Column(
        'max_attempts',
        sa.Integer(),
        server_default='3',
        nullable=False
    ))

    # Create indexes for efficient queries
    op.create_index(
        'ix_tasks_lease_expires_at',
        'tasks',
        ['lease_expires_at']
    )
    op.create_index(
        'ix_tasks_leased_by',
        'tasks',
        ['leased_by']
    )
    # Composite index for runnable task queries
    op.create_index(
        'ix_tasks_status_business_profile_pending',
        'tasks',
        ['status', 'business_profile_id', 'task_type']
    )


def downgrade() -> None:
    # Drop indexes
    op.drop_index('ix_tasks_status_business_profile_pending', table_name='tasks')
    op.drop_index('ix_tasks_leased_by', table_name='tasks')
    op.drop_index('ix_tasks_lease_expires_at', table_name='tasks')

    # Drop columns
    op.drop_column('tasks', 'max_attempts')
    op.drop_column('tasks', 'last_attempt_at')
    op.drop_column('tasks', 'attempt_count')
    op.drop_column('tasks', 'lease_expires_at')
    op.drop_column('tasks', 'leased_at')
    op.drop_column('tasks', 'leased_by')
    op.drop_column('tasks', 'lease_id')
