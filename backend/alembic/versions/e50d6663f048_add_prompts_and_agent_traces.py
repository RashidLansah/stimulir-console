"""add_prompts_and_agent_traces

Revision ID: e50d6663f048
Revises: 6a7b8c9d0e1f
Create Date: 2026-01-08 22:16:36.597432

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = 'e50d6663f048'
down_revision = '6a7b8c9d0e1f'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Create prompts table
    op.create_table(
        'prompts',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('key', sa.String(255), nullable=False),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('prompt_type', sa.Enum('system', 'utility', 'task', name='prompttype'), nullable=True),
        sa.Column('variables', postgresql.JSON(), nullable=True),
        sa.Column('version', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('label', sa.String(100), nullable=True),
        sa.Column('active', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('change_notes', sa.Text(), nullable=True),
        sa.Column('parent_prompt_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('seed_file', sa.String(255), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('created_by', postgresql.UUID(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(['parent_prompt_id'], ['prompts.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('key', 'version', name='uq_prompt_key_version'),
    )
    op.create_index('ix_prompts_key', 'prompts', ['key'])
    op.create_index(
        'ix_prompt_key_label',
        'prompts',
        ['key', 'label'],
        unique=True,
        postgresql_where=sa.text('label IS NOT NULL')
    )

    # Create agent_chats table
    op.create_table(
        'agent_chats',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('task_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('business_profile_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('model_name', sa.String(255), nullable=True),
        sa.Column('model_provider', sa.String(100), nullable=True),
        sa.Column('title', sa.String(500), nullable=True),
        sa.Column('context_type', sa.String(100), nullable=True),
        sa.Column('prompt_key', sa.String(255), nullable=True),
        sa.Column('prompt_version', sa.Integer(), nullable=True),
        sa.Column('status', sa.String(50), nullable=True, server_default='running'),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('started_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('completed_at', sa.DateTime(), nullable=True),
        sa.Column('duration_ms', sa.Integer(), nullable=True),
        sa.Column('input_tokens', sa.Integer(), nullable=True),
        sa.Column('output_tokens', sa.Integer(), nullable=True),
        sa.Column('total_tokens', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(['task_id'], ['tasks.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['business_profile_id'], ['business_profiles.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_agent_chats_task_id', 'agent_chats', ['task_id'])
    op.create_index('ix_agent_chats_business_profile_id', 'agent_chats', ['business_profile_id'])
    op.create_index('ix_agent_chats_created_at', 'agent_chats', ['created_at'])

    # Create agent_messages table
    op.create_table(
        'agent_messages',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('chat_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('role', sa.Enum('user', 'assistant', 'system', 'tool', name='messagerole'), nullable=False),
        sa.Column('content', sa.Text(), nullable=True),
        sa.Column('json_response', postgresql.JSON(), nullable=True),
        sa.Column('tool_call_id', sa.String(255), nullable=True),
        sa.Column('sequence_number', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(['chat_id'], ['agent_chats.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_agent_messages_chat_id', 'agent_messages', ['chat_id'])

    # Create agent_tool_calls table
    op.create_table(
        'agent_tool_calls',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('message_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('tool_call_id', sa.String(255), nullable=True),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('arguments', postgresql.JSON(), nullable=True),
        sa.Column('input_data', postgresql.JSON(), nullable=True),
        sa.Column('output_data', postgresql.JSON(), nullable=True),
        sa.Column('status', sa.Enum('pending', 'executing', 'completed', 'failed', name='toolcallstatus'), nullable=True, server_default='pending'),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('started_at', sa.DateTime(), nullable=True),
        sa.Column('completed_at', sa.DateTime(), nullable=True),
        sa.Column('duration_ms', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(['message_id'], ['agent_messages.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_agent_tool_calls_message_id', 'agent_tool_calls', ['message_id'])

    # Create agent_debug_logs table
    op.create_table(
        'agent_debug_logs',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('chat_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('message_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('event_type', sa.String(100), nullable=False),
        sa.Column('severity', sa.Enum('info', 'warn', 'error', name='debugseverity'), nullable=True, server_default='info'),
        sa.Column('message', sa.Text(), nullable=True),
        sa.Column('data', postgresql.JSON(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(['chat_id'], ['agent_chats.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['message_id'], ['agent_messages.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_agent_debug_logs_chat_id', 'agent_debug_logs', ['chat_id'])
    op.create_index('ix_agent_debug_logs_event_type', 'agent_debug_logs', ['event_type'])


def downgrade() -> None:
    op.drop_table('agent_debug_logs')
    op.drop_table('agent_tool_calls')
    op.drop_table('agent_messages')
    op.drop_table('agent_chats')
    op.drop_index('ix_prompt_key_label', 'prompts')
    op.drop_index('ix_prompts_key', 'prompts')
    op.drop_table('prompts')

    # Drop enum types
    op.execute('DROP TYPE IF EXISTS prompttype')
    op.execute('DROP TYPE IF EXISTS messagerole')
    op.execute('DROP TYPE IF EXISTS toolcallstatus')
    op.execute('DROP TYPE IF EXISTS debugseverity')
