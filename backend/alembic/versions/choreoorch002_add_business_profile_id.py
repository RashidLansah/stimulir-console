"""add business_profile_id to choreo_plans for multi-tenant scoping

Revision ID: choreoorch002
Revises: choreoorch001
Create Date: 2026-05-09

Closes the documented multi-tenancy gap from choreoorch001. choreo_plans
gains a nullable business_profile_id with a CASCADE foreign key so a
profile deletion takes its plans with it. The column is nullable for
forward compatibility with any rows persisted between choreoorch001 and
this migration; new writes from the API layer require it.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "choreoorch002"
down_revision = "choreoorch001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "choreo_plans",
        sa.Column(
            "business_profile_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
    )
    op.create_foreign_key(
        "fk_choreo_plans_business_profile_id",
        "choreo_plans",
        "business_profiles",
        ["business_profile_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        "ix_choreo_plans_business_profile_id",
        "choreo_plans",
        ["business_profile_id"],
        postgresql_where=sa.text("business_profile_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_choreo_plans_business_profile_id",
        table_name="choreo_plans",
    )
    op.drop_constraint(
        "fk_choreo_plans_business_profile_id",
        "choreo_plans",
        type_="foreignkey",
    )
    op.drop_column("choreo_plans", "business_profile_id")
