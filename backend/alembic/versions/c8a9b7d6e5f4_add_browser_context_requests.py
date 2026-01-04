"""add_browser_context_requests

Revision ID: c8a9b7d6e5f4
Revises: f0205a68e645
Create Date: 2026-01-03 12:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = 'c8a9b7d6e5f4'
down_revision = 'f0205a68e645'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add execution_mode to tasks table (if not exists)
    op.add_column('tasks', sa.Column(
        'execution_mode',
        sa.String(),
        server_default='api',
        nullable=False
    ))

    # Create browser_context_requests table
    op.create_table('browser_context_requests',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('task_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('business_profile_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('domains', postgresql.JSON(), nullable=False, server_default='[]'),
        sa.Column('storage_types', postgresql.JSON(), nullable=False, server_default='["cookies", "localStorage"]'),
        sa.Column('status', sa.String(), nullable=False, server_default='pending'),
        sa.Column('decline_reason', sa.String(), nullable=True),
        sa.Column('public_key', sa.String(), nullable=True),
        sa.Column('encrypted_context', postgresql.JSON(), nullable=True),
        sa.Column('context_metadata', postgresql.JSON(), nullable=True, server_default='{}'),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('expires_at', sa.DateTime(), nullable=True),
        sa.Column('provided_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['task_id'], ['tasks.id']),
        sa.ForeignKeyConstraint(['business_profile_id'], ['business_profiles.id']),
        sa.PrimaryKeyConstraint('id')
    )

    # Create indexes for efficient queries
    op.create_index(
        'ix_browser_context_requests_status',
        'browser_context_requests',
        ['status']
    )
    op.create_index(
        'ix_browser_context_requests_business_profile_id',
        'browser_context_requests',
        ['business_profile_id']
    )
    op.create_index(
        'ix_browser_context_requests_expires_at',
        'browser_context_requests',
        ['expires_at']
    )


def downgrade() -> None:
    # Drop indexes
    op.drop_index('ix_browser_context_requests_expires_at', table_name='browser_context_requests')
    op.drop_index('ix_browser_context_requests_business_profile_id', table_name='browser_context_requests')
    op.drop_index('ix_browser_context_requests_status', table_name='browser_context_requests')

    # Drop table
    op.drop_table('browser_context_requests')

    # Drop execution_mode column
    op.drop_column('tasks', 'execution_mode')
