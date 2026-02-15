"""merge heads (oauth states + signup approval)

Revision ID: bf1b0447df18
Revises: e1ng0psmcp003, f9a8c7d6e5b4
Create Date: 2026-02-15 21:25:42.539756

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'bf1b0447df18'
down_revision = ('e1ng0psmcp003', 'f9a8c7d6e5b4')
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
