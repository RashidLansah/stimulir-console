"""add_business_settings_table

Revision ID: ddee89665950
Revises: edb96ac48037
Create Date: 2025-12-30 21:06:51.702457

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = 'ddee89665950'
down_revision = 'edb96ac48037'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Create business_settings table
    op.create_table(
        'business_settings',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('business_profile_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('business_profiles.id', ondelete='CASCADE'), nullable=False, unique=True),
        
        # Firewall settings
        sa.Column('firewall_enabled', sa.Boolean(), nullable=False, default=True),
        sa.Column('firewall_allow_list', postgresql.JSON(), nullable=False, server_default='[]'),
        sa.Column('firewall_deny_list', postgresql.JSON(), nullable=False, server_default='[]'),
        
        # Agent general settings
        sa.Column('agent_max_steps', sa.Integer(), nullable=False, default=100),
        sa.Column('agent_max_actions_per_step', sa.Integer(), nullable=False, default=5),
        sa.Column('agent_max_failures', sa.Integer(), nullable=False, default=3),
        sa.Column('agent_use_vision', sa.Boolean(), nullable=False, default=False),
        sa.Column('agent_use_vision_for_planner', sa.Boolean(), nullable=False, default=False),
        sa.Column('agent_planning_interval', sa.Integer(), nullable=False, default=3),
        sa.Column('agent_display_highlights', sa.Boolean(), nullable=False, default=False),
        sa.Column('agent_min_wait_page_load', sa.Integer(), nullable=False, default=250),
        sa.Column('agent_replay_historical_tasks', sa.Boolean(), nullable=False, default=False),
        
        # LLM provider settings
        sa.Column('llm_providers', postgresql.JSON(), nullable=False, server_default='{}'),
        sa.Column('agent_models', postgresql.JSON(), nullable=False, server_default='{}'),
        
        # Task automation settings
        sa.Column('auto_approve_threshold', sa.Float(), nullable=False, default=0.95),
        sa.Column('auto_reject_threshold', sa.Float(), nullable=False, default=0.1),
        sa.Column('require_human_review', sa.Boolean(), nullable=False, default=True),
        
        # Metadata
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.text('NOW()')),
        sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.text('NOW()')),
    )
    
    # Create index on business_profile_id for faster lookups
    op.create_index('ix_business_settings_business_profile_id', 'business_settings', ['business_profile_id'], unique=True)


def downgrade() -> None:
    op.drop_index('ix_business_settings_business_profile_id', table_name='business_settings')
    op.drop_table('business_settings')
