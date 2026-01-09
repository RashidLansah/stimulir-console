"""add_agent_gui_protocol_fields

Revision ID: 9d920cfa2605
Revises: h2b3c4d5e6f7
Create Date: 2026-01-04 20:28:24.801733

Agent GUI Protocol: Add fields to context_requests for dynamic form rendering
when the Research Worker (browser agent) needs user input.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = '9d920cfa2605'
down_revision = 'h2b3c4d5e6f7'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add input_schema for JSON Schema defining dynamic form fields
    op.add_column('context_requests', sa.Column(
        'input_schema',
        postgresql.JSONB(),
        nullable=True
    ))

    # Add flag to indicate if request was created by agent vs user
    op.add_column('context_requests', sa.Column(
        'requested_by_agent',
        sa.Boolean(),
        server_default='false',
        nullable=False
    ))

    # Add context explaining why agent needs input
    op.add_column('context_requests', sa.Column(
        'agent_context',
        postgresql.JSONB(),
        nullable=True
    ))


def downgrade() -> None:
    op.drop_column('context_requests', 'agent_context')
    op.drop_column('context_requests', 'requested_by_agent')
    op.drop_column('context_requests', 'input_schema')
