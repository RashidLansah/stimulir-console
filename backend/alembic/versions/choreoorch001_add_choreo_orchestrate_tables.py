"""add choreo_orchestrate plan and handoff tables

Revision ID: choreoorch001
Revises: rls003
Create Date: 2026-05-09

Persistence for the choreo_orchestrate planner / worker / verifier
pattern. `choreo_plans` carries the immutable Plan blob the planner
published; `choreo_handoffs` carries one row per attempt per task so we
can replay history, classify failure modes for analytics, and surface
verdicts to the planner on the next loop iteration.

Both tables follow CLAUDE.md's RLS contract: ENABLE + FORCE row-level
security with `service_role` and `postgres` bypass policies. Idempotent
policy creation via the canonical _create_policy_if_missing helper.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "choreoorch001"
down_revision = "rls003"
branch_labels = None
depends_on = None


def _create_policy_if_missing(table_name: str, policy_name: str, role_name: str) -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_policies
                WHERE schemaname = 'public'
                  AND tablename = '{table_name}'
                  AND policyname = '{policy_name}'
            ) THEN
                EXECUTE 'CREATE POLICY {policy_name} ON {table_name} FOR ALL TO {role_name} USING (true) WITH CHECK (true)';
            END IF;
        END
        $$;
        """
    )


def upgrade() -> None:
    # -- choreo_plans --
    op.create_table(
        "choreo_plans",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("session_id", sa.String(length=120), nullable=False),
        sa.Column("root_slug", sa.String(length=80), nullable=False),
        sa.Column("goal", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column(
            "plan_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "state_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("andon", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_choreo_plans_session_id",
        "choreo_plans",
        ["session_id"],
    )
    op.alter_column("choreo_plans", "summary", server_default=None)
    op.alter_column("choreo_plans", "state_json", server_default=None)
    op.alter_column("choreo_plans", "andon", server_default=None)

    op.execute("ALTER TABLE choreo_plans ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE choreo_plans FORCE ROW LEVEL SECURITY")
    _create_policy_if_missing("choreo_plans", "service_role_bypass", "service_role")
    _create_policy_if_missing("choreo_plans", "postgres_bypass", "postgres")

    # -- choreo_handoffs --
    op.create_table(
        "choreo_handoffs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("plan_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("task_name", sa.String(length=80), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column(
            "artifacts",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "notes",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "follow_ups",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("verdict", sa.String(length=40), nullable=True),
        sa.Column(
            "evidence",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("failure_mode", sa.String(length=20), nullable=True),
        sa.Column("error_text", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(["plan_id"], ["choreo_plans.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("plan_id", "task_name", "attempt", name="uq_choreo_handoffs_plan_task_attempt"),
    )
    op.create_index("ix_choreo_handoffs_plan_id_task_name", "choreo_handoffs", ["plan_id", "task_name"])
    op.create_index(
        "ix_choreo_handoffs_failure_mode",
        "choreo_handoffs",
        ["failure_mode"],
        postgresql_where=sa.text("failure_mode IS NOT NULL"),
    )

    op.alter_column("choreo_handoffs", "summary", server_default=None)
    op.alter_column("choreo_handoffs", "artifacts", server_default=None)
    op.alter_column("choreo_handoffs", "notes", server_default=None)
    op.alter_column("choreo_handoffs", "follow_ups", server_default=None)
    op.alter_column("choreo_handoffs", "evidence", server_default=None)

    op.execute("ALTER TABLE choreo_handoffs ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE choreo_handoffs FORCE ROW LEVEL SECURITY")
    _create_policy_if_missing("choreo_handoffs", "service_role_bypass", "service_role")
    _create_policy_if_missing("choreo_handoffs", "postgres_bypass", "postgres")


def downgrade() -> None:
    op.drop_index("ix_choreo_handoffs_failure_mode", table_name="choreo_handoffs")
    op.drop_index("ix_choreo_handoffs_plan_id_task_name", table_name="choreo_handoffs")
    op.drop_table("choreo_handoffs")

    op.drop_index("ix_choreo_plans_session_id", table_name="choreo_plans")
    op.drop_table("choreo_plans")
