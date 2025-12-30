"""Add context requests and responses

Revision ID: babf503bd3dc
Revises: d687ecc2786d
Create Date: 2025-12-29 23:50:18.486981

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = 'babf503bd3dc'
down_revision = 'd687ecc2786d'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Create context_requests table
    op.create_table('context_requests',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('task_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('requested_by', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('request_type', sa.String(), nullable=True, server_default='note'),
        sa.Column('message', sa.Text(), nullable=False),
        sa.Column('requested_fields', postgresql.JSON(), nullable=True, server_default='[]'),
        sa.Column('status', sa.String(), nullable=True, server_default='pending'),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('fulfilled_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['task_id'], ['tasks.id'], ),
        sa.ForeignKeyConstraint(['requested_by'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id')
    )

    # Create context_responses table
    op.create_table('context_responses',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('request_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('provided_by', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('context_type', sa.String(), nullable=True, server_default='note'),
        sa.Column('title', sa.String(), nullable=False),
        sa.Column('content', sa.Text(), nullable=True),
        sa.Column('url', sa.String(), nullable=True),
        sa.Column('file_url', sa.String(), nullable=True),
        sa.Column('file_name', sa.String(), nullable=True),
        sa.Column('file_type', sa.String(), nullable=True),
        sa.Column('metadata', postgresql.JSON(), nullable=True, server_default='{}'),
        sa.Column('source', sa.String(), nullable=True, server_default='manual'),
        sa.Column('source_id', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['request_id'], ['context_requests.id'], ),
        sa.ForeignKeyConstraint(['provided_by'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id')
    )


def downgrade() -> None:
    op.drop_table('context_responses')
    op.drop_table('context_requests')
