"""merge heads

Revision ID: m3rg3h34ds01
Revises: 765d29b97bf9, c3f7a9b2d1e4
Create Date: 2026-01-31

Merges the two migration branches:
- 765d29b97bf9 (add_agent_session_tables)
- c3f7a9b2d1e4 (add_completed_at_to_tasks)
"""
from alembic import op
import sqlalchemy as sa


revision = "m3rg3h34ds01"
down_revision = ("765d29b97bf9", "c3f7a9b2d1e4")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
