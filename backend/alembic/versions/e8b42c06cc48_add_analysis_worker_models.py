"""add_analysis_worker_models

Revision ID: e8b42c06cc48
Revises: a4fde1dc1c74
Create Date: 2026-01-19 09:06:48.194312

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = 'e8b42c06cc48'
down_revision = 'a4fde1dc1c74'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Create growth_analysis_configs table
    op.create_table('growth_analysis_configs',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('project_id', sa.UUID(), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=True, default=True),
        sa.Column('min_engagement_score', sa.Integer(), nullable=True, default=0),
        sa.Column('required_keywords', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('excluded_keywords', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('analyze_pain_points', sa.Boolean(), nullable=True, default=True),
        sa.Column('analyze_competitors', sa.Boolean(), nullable=True, default=True),
        sa.Column('analyze_trends', sa.Boolean(), nullable=True, default=True),
        sa.Column('generate_responses', sa.Boolean(), nullable=True, default=True),
        sa.Column('use_playbook', sa.Boolean(), nullable=True, default=True),
        sa.Column('playbook_id', sa.UUID(), nullable=True),
        sa.Column('model_name', sa.String(), nullable=True, default='moonshotai/Kimi-K2-Instruct'),
        sa.Column('temperature', sa.Float(), nullable=True, default=0.7),
        sa.Column('max_tokens', sa.Integer(), nullable=True, default=4096),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['playbook_id'], ['growth_playbooks.id'], ),
        sa.ForeignKeyConstraint(['project_id'], ['growth_projects.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('project_id')
    )
    
    # Create growth_insights table
    op.create_table('growth_insights',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('signal_id', sa.UUID(), nullable=False),
        sa.Column('project_id', sa.UUID(), nullable=True),
        sa.Column('intent_score', sa.Integer(), nullable=True, default=0),
        sa.Column('recommended_action', sa.String(), nullable=True, default='monitor'),
        sa.Column('action_rationale', sa.Text(), nullable=True),
        sa.Column('pain_points', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('suggested_response', sa.Text(), nullable=True),
        sa.Column('response_platform', sa.String(), nullable=True),
        sa.Column('response_rationale', sa.Text(), nullable=True),
        sa.Column('competitor_mentions', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('content_opportunities', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('trend_tags', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('playbook_used', sa.Boolean(), nullable=True, default=False),
        sa.Column('playbook_id', sa.UUID(), nullable=True),
        sa.Column('model_used', sa.String(), nullable=True),
        sa.Column('tokens_used', sa.Integer(), nullable=True),
        sa.Column('analysis_duration_ms', sa.Integer(), nullable=True),
        sa.Column('raw_analysis', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('status', sa.String(), nullable=True, default='completed'),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['playbook_id'], ['growth_playbooks.id'], ),
        sa.ForeignKeyConstraint(['project_id'], ['growth_projects.id'], ),
        sa.ForeignKeyConstraint(['signal_id'], ['demand_signals.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_growth_insights_created_at'), 'growth_insights', ['created_at'], unique=False)
    op.create_index(op.f('ix_growth_insights_project_id'), 'growth_insights', ['project_id'], unique=False)
    op.create_index(op.f('ix_growth_insights_signal_id'), 'growth_insights', ['signal_id'], unique=False)
    
    # Create growth_analysis_tasks table
    op.create_table('growth_analysis_tasks',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('signal_id', sa.UUID(), nullable=False),
        sa.Column('project_id', sa.UUID(), nullable=True),
        sa.Column('current_step', sa.String(), nullable=True, default='queued'),
        sa.Column('step_progress', sa.Integer(), nullable=True, default=0),
        sa.Column('step_message', sa.String(), nullable=True),
        sa.Column('completed_steps', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('total_steps', sa.Integer(), nullable=True, default=6),
        sa.Column('insight_id', sa.UUID(), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('retry_count', sa.Integer(), nullable=True, default=0),
        sa.Column('max_retries', sa.Integer(), nullable=True, default=3),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('started_at', sa.DateTime(), nullable=True),
        sa.Column('completed_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['insight_id'], ['growth_insights.id'], ),
        sa.ForeignKeyConstraint(['project_id'], ['growth_projects.id'], ),
        sa.ForeignKeyConstraint(['signal_id'], ['demand_signals.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_growth_analysis_tasks_created_at'), 'growth_analysis_tasks', ['created_at'], unique=False)
    op.create_index(op.f('ix_growth_analysis_tasks_signal_id'), 'growth_analysis_tasks', ['signal_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_growth_analysis_tasks_signal_id'), table_name='growth_analysis_tasks')
    op.drop_index(op.f('ix_growth_analysis_tasks_created_at'), table_name='growth_analysis_tasks')
    op.drop_table('growth_analysis_tasks')
    op.drop_index(op.f('ix_growth_insights_signal_id'), table_name='growth_insights')
    op.drop_index(op.f('ix_growth_insights_project_id'), table_name='growth_insights')
    op.drop_index(op.f('ix_growth_insights_created_at'), table_name='growth_insights')
    op.drop_table('growth_insights')
    op.drop_table('growth_analysis_configs')
