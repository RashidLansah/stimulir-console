"""merge_screenshot_timeline_heads

Revision ID: merge_heads_screenshot_timeline
Revises: 0bba205366fb, add_screenshot_timeline_support
Create Date: 2026-02-08 18:40:00

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic
revision = 'merge_heads_screenshot_timeline'
down_revision = ('0bba205366fb', 'add_screenshot_timeline_support')
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass