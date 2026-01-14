"""add agent input response fields

Revision ID: b3c2d1e4f5a6
Revises: 14ff7a06f2d5
Create Date: 2026-01-15 10:08:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = 'b3c2d1e4f5a6'
down_revision = '14ff7a06f2d5'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('context_requests', sa.Column('input_response', postgresql.JSONB(), nullable=True))
    op.add_column('context_requests', sa.Column('input_response_at', sa.DateTime(), nullable=True))
    op.add_column('context_requests', sa.Column('browser_context_request_id', postgresql.UUID(as_uuid=True), nullable=True))


def downgrade() -> None:
    op.drop_column('context_requests', 'browser_context_request_id')
    op.drop_column('context_requests', 'input_response_at')
    op.drop_column('context_requests', 'input_response')
