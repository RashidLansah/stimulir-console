"""add_browser_context_audit_logs

Revision ID: ed89bce229a4
Revises: g1a2b3c4d5e6
Create Date: 2026-01-04 17:07:20.902086

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = 'ed89bce229a4'
down_revision = 'g1a2b3c4d5e6'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Create browser_context_audit_logs table
    op.create_table('browser_context_audit_logs',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('business_profile_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('request_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('task_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('action', sa.String(), nullable=False),
        sa.Column('domains', postgresql.JSON(), nullable=False, server_default='[]'),
        sa.Column('cookie_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('local_storage_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('history_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('tab_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('decline_reason', sa.String(), nullable=True),
        sa.Column('ip_address', sa.String(), nullable=True),
        sa.Column('user_agent', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['business_profile_id'], ['business_profiles.id']),
        sa.ForeignKeyConstraint(['request_id'], ['browser_context_requests.id']),
        sa.ForeignKeyConstraint(['task_id'], ['tasks.id']),
        sa.PrimaryKeyConstraint('id')
    )

    # Create indexes for efficient queries
    op.create_index(
        'ix_browser_context_audit_logs_business_profile_id',
        'browser_context_audit_logs',
        ['business_profile_id']
    )
    op.create_index(
        'ix_browser_context_audit_logs_request_id',
        'browser_context_audit_logs',
        ['request_id']
    )
    op.create_index(
        'ix_browser_context_audit_logs_task_id',
        'browser_context_audit_logs',
        ['task_id']
    )
    op.create_index(
        'ix_browser_context_audit_logs_action',
        'browser_context_audit_logs',
        ['action']
    )
    op.create_index(
        'ix_browser_context_audit_logs_created_at',
        'browser_context_audit_logs',
        ['created_at']
    )


def downgrade() -> None:
    # Drop indexes
    op.drop_index('ix_browser_context_audit_logs_created_at', table_name='browser_context_audit_logs')
    op.drop_index('ix_browser_context_audit_logs_action', table_name='browser_context_audit_logs')
    op.drop_index('ix_browser_context_audit_logs_task_id', table_name='browser_context_audit_logs')
    op.drop_index('ix_browser_context_audit_logs_request_id', table_name='browser_context_audit_logs')
    op.drop_index('ix_browser_context_audit_logs_business_profile_id', table_name='browser_context_audit_logs')

    # Drop table
    op.drop_table('browser_context_audit_logs')
