"""add_notifications

Revision ID: 1a9a2a21ae01
Revises: 0f88307b4337
Create Date: 2026-01-04 21:10:00.753998

Notifications for human review and context flows.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = '1a9a2a21ae01'
down_revision = '0f88307b4337'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'notifications',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('user_id', postgresql.UUID(as_uuid=True),
                  sa.ForeignKey('users.id'), nullable=False),
        sa.Column('business_profile_id', postgresql.UUID(as_uuid=True),
                  sa.ForeignKey('business_profiles.id'), nullable=True),
        sa.Column('type', sa.String(), nullable=False),
        sa.Column('title', sa.String(), nullable=False),
        sa.Column('message', sa.Text(), nullable=True),
        sa.Column('priority', sa.String(), server_default='normal'),
        sa.Column('task_id', postgresql.UUID(as_uuid=True),
                  sa.ForeignKey('tasks.id'), nullable=True),
        sa.Column('context_request_id', postgresql.UUID(as_uuid=True),
                  sa.ForeignKey('context_requests.id'), nullable=True),
        sa.Column('data', postgresql.JSONB(), server_default='{}'),
        sa.Column('is_read', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('read_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
        sa.Column('expires_at', sa.DateTime(), nullable=True),
    )

    # Index for fast lookup of unread notifications per user
    op.create_index(
        'ix_notifications_user_unread',
        'notifications',
        ['user_id', 'is_read'],
        postgresql_where=sa.text('is_read = false')
    )

    # Index for profile-based notifications
    op.create_index(
        'ix_notifications_profile',
        'notifications',
        ['business_profile_id', 'created_at']
    )

    # Index for notification type filtering
    op.create_index(
        'ix_notifications_type',
        'notifications',
        ['type']
    )


def downgrade() -> None:
    op.drop_index('ix_notifications_type')
    op.drop_index('ix_notifications_profile')
    op.drop_index('ix_notifications_user_unread')
    op.drop_table('notifications')
