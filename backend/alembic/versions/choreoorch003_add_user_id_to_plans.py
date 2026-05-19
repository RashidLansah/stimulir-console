"""add user_id to choreo_plans for per-tenant-user attribution

Revision ID: choreoorch003
Revises: chatbranch001
Create Date: 2026-05-13

Choreo plans were previously scoped only at the business profile
(organisation) level via choreoorch002. The orchestrator already
captures which user initiated the chat turn that spawned a plan, but
that identity wasn't persisted as a queryable column — it lived only
inside plan_json. This migration adds a nullable, indexed user_id
column with a CASCADE FK to users.id so:

  - Plans can be filtered per tenant user (not just per organisation).
  - User deletion takes their plans with them.
  - The choreo API can surface "my plans" vs "team plans" without
    re-parsing plan_json on every list call.

The column is nullable for forward-compat with rows created before
choreoorch003 lands; new writes from the orchestrator path stamp it
unconditionally.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "choreoorch003"
down_revision = "chatbranch001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "choreo_plans",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
    )
    op.create_foreign_key(
        "fk_choreo_plans_user_id",
        "choreo_plans",
        "users",
        ["user_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        "ix_choreo_plans_user_id",
        "choreo_plans",
        ["user_id"],
        postgresql_where=sa.text("user_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_choreo_plans_user_id",
        table_name="choreo_plans",
    )
    op.drop_constraint(
        "fk_choreo_plans_user_id",
        "choreo_plans",
        type_="foreignkey",
    )
    op.drop_column("choreo_plans", "user_id")
