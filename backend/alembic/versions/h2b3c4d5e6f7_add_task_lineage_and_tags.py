"""add_task_lineage_and_tags

Revision ID: h2b3c4d5e6f7
Revises: ed89bce229a4
Create Date: 2026-01-04

Adds source_task_id and tags fields to tasks table for:
- Task lineage (linking reconciliation -> bank_transaction)
- Task classification (needs_context, high_value, auto_matched, etc.)
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = 'h2b3c4d5e6f7'
down_revision = 'ed89bce229a4'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add source_task_id for task lineage (reconciliation -> bank_transaction)
    op.add_column('tasks', sa.Column(
        'source_task_id',
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey('tasks.id'),
        nullable=True
    ))

    # Add tags JSONB field for task classification (JSONB supports GIN indexing)
    op.add_column('tasks', sa.Column(
        'tags',
        postgresql.JSONB(),
        server_default='[]',
        nullable=False
    ))

    # Index for querying tasks by source
    op.create_index(
        'ix_tasks_source_task_id',
        'tasks',
        ['source_task_id']
    )

    # GIN index for efficient tags array querying (JSONB supports default GIN ops)
    op.create_index(
        'ix_tasks_tags_gin',
        'tasks',
        ['tags'],
        postgresql_using='gin'
    )


def downgrade() -> None:
    op.drop_index('ix_tasks_tags_gin', table_name='tasks')
    op.drop_index('ix_tasks_source_task_id', table_name='tasks')
    op.drop_column('tasks', 'tags')
    op.drop_column('tasks', 'source_task_id')
