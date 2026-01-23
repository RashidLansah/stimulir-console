"""Add agent session tables for Auto mode

Revision ID: 765d29b97bf9
Revises: 5af6f00ff594
Create Date: 2026-01-21 13:54:05.458481

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '765d29b97bf9'
down_revision = '5af6f00ff594'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Create agent_sessions table
    op.create_table(
        'agent_sessions',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('chat_session_id', sa.String(), nullable=False),
        sa.Column('user_id', sa.String(), nullable=True),
        sa.Column('mode', sa.String(), server_default='auto'),
        sa.Column('auto_execute', sa.Boolean(), server_default='false'),
        sa.Column('auto_execute_delay_ms', sa.Integer(), server_default='3000'),
        sa.Column('context_snapshot', postgresql.JSONB(), server_default='{}'),
        sa.Column('status', sa.String(), server_default='active'),
        sa.Column('total_actions', sa.Integer(), server_default='0'),
        sa.Column('successful_actions', sa.Integer(), server_default='0'),
        sa.Column('failed_actions', sa.Integer(), server_default='0'),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.text('now()')),
        sa.Column('last_activity_at', sa.DateTime(), server_default=sa.text('now()')),
    )
    op.create_index('ix_agent_sessions_chat_session_id', 'agent_sessions', ['chat_session_id'])
    
    # Create agent_worker_containers table
    op.create_table(
        'agent_worker_containers',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('container_type', sa.String(), nullable=False),
        sa.Column('docker_container_id', sa.String(), nullable=True),
        sa.Column('container_name', sa.String(), nullable=True),
        sa.Column('agent_session_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('agent_sessions.id', ondelete='CASCADE'), nullable=False),
        sa.Column('status', sa.String(), server_default='pending'),
        sa.Column('status_message', sa.Text(), nullable=True),
        sa.Column('host', sa.String(), nullable=True),
        sa.Column('port', sa.Integer(), nullable=True),
        sa.Column('internal_url', sa.String(), nullable=True),
        sa.Column('last_heartbeat', sa.DateTime(), nullable=True),
        sa.Column('health_check_failures', sa.Integer(), server_default='0'),
        sa.Column('tasks_executed', sa.Integer(), server_default='0'),
        sa.Column('total_execution_time_ms', sa.Integer(), server_default='0'),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()')),
        sa.Column('started_at', sa.DateTime(), nullable=True),
        sa.Column('stopped_at', sa.DateTime(), nullable=True),
    )
    op.create_index('ix_agent_worker_containers_agent_session_id', 'agent_worker_containers', ['agent_session_id'])
    
    # Create agent_action_logs table
    op.create_table(
        'agent_action_logs',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('agent_session_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('agent_sessions.id', ondelete='CASCADE'), nullable=False),
        sa.Column('intent_type', sa.String(), nullable=False),
        sa.Column('intent_confidence', sa.Float(), server_default='0.0'),
        sa.Column('intent_reasoning', sa.Text(), nullable=True),
        sa.Column('user_message', sa.Text(), nullable=False),
        sa.Column('attachments', postgresql.JSONB(), server_default='[]'),
        sa.Column('action_type', sa.String(), nullable=True),
        sa.Column('action_title', sa.String(), nullable=True),
        sa.Column('action_description', sa.Text(), nullable=True),
        sa.Column('action_payload', postgresql.JSONB(), server_default='{}'),
        sa.Column('target_type', sa.String(), nullable=True),
        sa.Column('target_id', sa.String(), nullable=True),
        sa.Column('target_name', sa.String(), nullable=True),
        sa.Column('status', sa.String(), server_default='proposed'),
        sa.Column('auto_executed', sa.Boolean(), server_default='false'),
        sa.Column('container_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('agent_worker_containers.id', ondelete='SET NULL'), nullable=True),
        sa.Column('result', postgresql.JSONB(), server_default='{}'),
        sa.Column('result_summary', sa.Text(), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('code_output', sa.Text(), nullable=True),
        sa.Column('code_variables', postgresql.JSONB(), server_default='{}'),
        sa.Column('screenshots', postgresql.JSONB(), server_default='[]'),
        sa.Column('proposed_at', sa.DateTime(), server_default=sa.text('now()')),
        sa.Column('approved_at', sa.DateTime(), nullable=True),
        sa.Column('started_at', sa.DateTime(), nullable=True),
        sa.Column('completed_at', sa.DateTime(), nullable=True),
        sa.Column('execution_time_ms', sa.Integer(), nullable=True),
    )
    op.create_index('ix_agent_action_logs_agent_session_id', 'agent_action_logs', ['agent_session_id'])
    op.create_index('ix_agent_action_logs_status', 'agent_action_logs', ['status'])
    
    # Create agent_intent_cache table
    op.create_table(
        'agent_intent_cache',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('message_fingerprint', sa.String(), nullable=False, unique=True),
        sa.Column('intent_type', sa.String(), nullable=False),
        sa.Column('action_type', sa.String(), nullable=True),
        sa.Column('confidence', sa.Float(), server_default='0.0'),
        sa.Column('hit_count', sa.Integer(), server_default='0'),
        sa.Column('last_hit_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()')),
        sa.Column('expires_at', sa.DateTime(), nullable=True),
    )
    op.create_index('ix_agent_intent_cache_message_fingerprint', 'agent_intent_cache', ['message_fingerprint'])


def downgrade() -> None:
    op.drop_table('agent_intent_cache')
    op.drop_table('agent_action_logs')
    op.drop_table('agent_worker_containers')
    op.drop_table('agent_sessions')
