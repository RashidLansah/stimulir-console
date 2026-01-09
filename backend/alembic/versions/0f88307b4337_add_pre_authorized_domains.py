"""add_pre_authorized_domains

Revision ID: 0f88307b4337
Revises: 9d920cfa2605
Create Date: 2026-01-04 20:39:57.148362

Pre-authorized domains allow silent context provision for browser extension.
When an integration is connected (e.g., Gmail), domains like .google.com are
automatically authorized so the extension can provide context without prompting.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = '0f88307b4337'
down_revision = '9d920cfa2605'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'pre_authorized_domains',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('business_profile_id', postgresql.UUID(as_uuid=True),
                  sa.ForeignKey('business_profiles.id'), nullable=False),
        sa.Column('domain_pattern', sa.String(), nullable=False),
        sa.Column('reason', sa.String(), nullable=True),
        sa.Column('integration_type', sa.String(), nullable=True),
        sa.Column('connection_id', sa.String(), nullable=True),
        sa.Column('is_active', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
        sa.Column('disabled_at', sa.DateTime(), nullable=True),
    )

    # Index for fast lookup by business profile and active status
    op.create_index(
        'ix_pre_authorized_domains_profile_active',
        'pre_authorized_domains',
        ['business_profile_id', 'is_active']
    )

    # Index for connection lookup (to disable when integration disconnected)
    op.create_index(
        'ix_pre_authorized_domains_connection',
        'pre_authorized_domains',
        ['connection_id']
    )


def downgrade() -> None:
    op.drop_index('ix_pre_authorized_domains_connection')
    op.drop_index('ix_pre_authorized_domains_profile_active')
    op.drop_table('pre_authorized_domains')
