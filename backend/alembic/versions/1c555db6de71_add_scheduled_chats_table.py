"""add scheduled_chats table

Revision ID: 1c555db6de71
Revises: e538582c1b4d
Create Date: 2026-03-29 08:09:28.375046

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '1c555db6de71'
down_revision = 'e538582c1b4d'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('scheduled_chats',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('business_profile_id', sa.UUID(), nullable=False),
    sa.Column('created_by', sa.UUID(), nullable=False),
    sa.Column('prompt', sa.Text(), nullable=False),
    sa.Column('description', sa.String(), nullable=True),
    sa.Column('skill_hint', sa.String(), nullable=True),
    sa.Column('capability_chain', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('domain', sa.String(), nullable=True),
    sa.Column('cron_expression', sa.String(), nullable=False),
    sa.Column('timezone', sa.String(), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('run_count', sa.Integer(), nullable=False),
    sa.Column('last_run_at', sa.DateTime(), nullable=True),
    sa.Column('last_run_status', sa.String(), nullable=True),
    sa.Column('last_run_result', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('next_run_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['business_profile_id'], ['business_profiles.id'], ),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_scheduled_chats_business_profile_id'), 'scheduled_chats', ['business_profile_id'], unique=False)
    op.create_index(op.f('ix_scheduled_chats_created_by'), 'scheduled_chats', ['created_by'], unique=False)
    op.create_index(op.f('ix_scheduled_chats_next_run_at'), 'scheduled_chats', ['next_run_at'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_scheduled_chats_next_run_at'), table_name='scheduled_chats')
    op.drop_index(op.f('ix_scheduled_chats_created_by'), table_name='scheduled_chats')
    op.drop_index(op.f('ix_scheduled_chats_business_profile_id'), table_name='scheduled_chats')
    op.drop_table('scheduled_chats')
