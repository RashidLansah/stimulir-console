"""add_task_source_tracking_and_soft_delete

Revision ID: 33d3893813f5
Revises: ddee89665950
Create Date: 2025-12-31 12:36:30.431344

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = '33d3893813f5'
down_revision = 'ddee89665950'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add source tracking columns to tasks table
    op.add_column('tasks', sa.Column(
        'source_connection_id',
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey('nango_connections.id'),
        nullable=True
    ))
    op.add_column('tasks', sa.Column(
        'source_status',
        sa.String(),
        server_default='active',
        nullable=True
    ))
    op.add_column('tasks', sa.Column(
        'deleted_at',
        sa.DateTime(),
        nullable=True
    ))

    # Create index for efficient queries on source_connection_id
    op.create_index(
        'ix_tasks_source_connection_id',
        'tasks',
        ['source_connection_id']
    )

    # Create index for soft delete queries
    op.create_index(
        'ix_tasks_deleted_at',
        'tasks',
        ['deleted_at']
    )


def downgrade() -> None:
    # Drop indexes
    op.drop_index('ix_tasks_deleted_at', table_name='tasks')
    op.drop_index('ix_tasks_source_connection_id', table_name='tasks')

    # Drop columns
    op.drop_column('tasks', 'deleted_at')
    op.drop_column('tasks', 'source_status')
    op.drop_column('tasks', 'source_connection_id')
