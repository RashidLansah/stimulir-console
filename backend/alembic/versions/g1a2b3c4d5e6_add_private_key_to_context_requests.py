"""Add private_key field to browser_context_requests

Revision ID: g1a2b3c4d5e6
Revises: c8a9b7d6e5f4
Create Date: 2025-01-03

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'g1a2b3c4d5e6'
down_revision = 'c8a9b7d6e5f4'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add private_key column to store RSA private key (encrypted at rest)
    op.add_column(
        'browser_context_requests',
        sa.Column('private_key_encrypted', sa.Text(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column('browser_context_requests', 'private_key_encrypted')
