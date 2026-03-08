"""fix growth_metrics uniqueness to be tenant-scoped

Revision ID: grwthmtnt002
Revises: grwthmtnt001
Create Date: 2026-03-07 17:25:00.000000
"""

from alembic import op


# revision identifiers, used by Alembic.
revision = "grwthmtnt002"
down_revision = "grwthmtnt001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index("ix_growth_metrics_date", table_name="growth_metrics")
    op.create_index("ix_growth_metrics_date", "growth_metrics", ["date"], unique=False)
    op.create_unique_constraint(
        "uq_growth_metrics_business_profile_date",
        "growth_metrics",
        ["business_profile_id", "date"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_growth_metrics_business_profile_date",
        "growth_metrics",
        type_="unique",
    )
    op.drop_index("ix_growth_metrics_date", table_name="growth_metrics")
    op.create_index("ix_growth_metrics_date", "growth_metrics", ["date"], unique=True)
