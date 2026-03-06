"""add business_profile_id scope to growth tables

Revision ID: grwthmtnt001
Revises: usrsc0p3int001
Create Date: 2026-03-06 16:42:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = "grwthmtnt001"
down_revision = "usrsc0p3int001"
branch_labels = None
depends_on = None


_TABLES = [
    "growth_projects",
    "growth_topics",
    "demand_signals",
    "growth_icps",
    "growth_leads",
    "growth_playbooks",
    "growth_artifacts",
    "growth_metrics",
    "growth_bottlenecks",
    "growth_personas",
    "growth_experiments",
    "growth_worker_tasks",
    "growth_analysis_configs",
    "growth_insights",
    "growth_analysis_tasks",
    "growth_notion_config",
]


def upgrade() -> None:
    for table in _TABLES:
        op.add_column(
            table,
            sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=True),
        )
        op.create_foreign_key(
            f"fk_{table}_business_profile_id",
            table,
            "business_profiles",
            ["business_profile_id"],
            ["id"],
            ondelete="CASCADE",
        )
        op.create_index(
            f"ix_{table}_business_profile_id",
            table,
            ["business_profile_id"],
            unique=False,
        )

    op.create_unique_constraint(
        "uq_growth_notion_config_business_profile_id",
        "growth_notion_config",
        ["business_profile_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_growth_notion_config_business_profile_id",
        "growth_notion_config",
        type_="unique",
    )

    for table in reversed(_TABLES):
        op.drop_index(f"ix_{table}_business_profile_id", table_name=table)
        op.drop_constraint(
            f"fk_{table}_business_profile_id",
            table_name=table,
            type_="foreignkey",
        )
        op.drop_column(table, "business_profile_id")
