"""add finance memory and autonomy tables

Revision ID: f1n4ncm3m001
Revises: rls001
Create Date: 2026-03-22 13:00:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "f1n4ncm3m001"
down_revision = "rls001"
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


def _enable_rls(table_name: str) -> None:
    op.execute(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY")
    _create_policy_if_missing(table_name, "service_role_bypass", "service_role")
    _create_policy_if_missing(table_name, "postgres_bypass", "postgres")


def _disable_rls(table_name: str) -> None:
    op.execute(f"DROP POLICY IF EXISTS service_role_bypass ON {table_name}")
    op.execute(f"DROP POLICY IF EXISTS postgres_bypass ON {table_name}")
    op.execute(f"ALTER TABLE {table_name} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table_name} DISABLE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.create_table(
        "daily_notes",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ops_domain", sa.String(length=32), nullable=False, server_default="finance"),
        sa.Column("note_date", sa.Date(), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False, server_default="Finance daily note"),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("freshness_status", sa.String(length=32), nullable=False, server_default="fresh"),
        sa.Column("source_counts", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_profile_id", "ops_domain", "note_date", name="uq_daily_note_profile_domain_date"),
    )
    op.create_index(op.f("ix_daily_notes_business_profile_id"), "daily_notes", ["business_profile_id"], unique=False)
    op.create_index(op.f("ix_daily_notes_note_date"), "daily_notes", ["note_date"], unique=False)
    op.create_index(op.f("ix_daily_notes_ops_domain"), "daily_notes", ["ops_domain"], unique=False)

    op.create_table(
        "daily_note_entries",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("daily_note_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("entry_type", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=32), nullable=False, server_default="info"),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False, server_default=""),
        sa.Column("source_kind", sa.String(length=64), nullable=True),
        sa.Column("source_id", sa.String(length=255), nullable=True),
        sa.Column("recommended_action", sa.String(length=255), nullable=True),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.ForeignKeyConstraint(["daily_note_id"], ["daily_notes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_daily_note_entries_business_profile_id"), "daily_note_entries", ["business_profile_id"], unique=False)
    op.create_index(op.f("ix_daily_note_entries_daily_note_id"), "daily_note_entries", ["daily_note_id"], unique=False)
    op.create_index(op.f("ix_daily_note_entries_entry_type"), "daily_note_entries", ["entry_type"], unique=False)
    op.create_index(op.f("ix_daily_note_entries_created_at"), "daily_note_entries", ["created_at"], unique=False)

    op.create_table(
        "knowledge_snapshots",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("snapshot_kind", sa.String(length=64), nullable=False, server_default="nightly_finance"),
        sa.Column("snapshot_date", sa.Date(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("source_counts", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="building"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_knowledge_snapshots_business_profile_id"), "knowledge_snapshots", ["business_profile_id"], unique=False)
    op.create_index(op.f("ix_knowledge_snapshots_snapshot_date"), "knowledge_snapshots", ["snapshot_date"], unique=False)
    op.create_index(op.f("ix_knowledge_snapshots_status"), "knowledge_snapshots", ["status"], unique=False)

    op.create_table(
        "knowledge_snapshot_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("snapshot_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("item_type", sa.String(length=64), nullable=False),
        sa.Column("item_key", sa.String(length=255), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["snapshot_id"], ["knowledge_snapshots.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_knowledge_snapshot_items_snapshot_id"), "knowledge_snapshot_items", ["snapshot_id"], unique=False)
    op.create_index(op.f("ix_knowledge_snapshot_items_item_key"), "knowledge_snapshot_items", ["item_key"], unique=False)
    op.create_index(op.f("ix_knowledge_snapshot_items_item_type"), "knowledge_snapshot_items", ["item_type"], unique=False)

    op.create_table(
        "business_patterns",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("pattern_type", sa.String(length=64), nullable=False),
        sa.Column("pattern_key", sa.String(length=255), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="0"),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("evidence_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_observed_at", sa.DateTime(), nullable=True),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_profile_id", "pattern_type", "pattern_key", name="uq_business_pattern_profile_type_key"),
    )
    op.create_index(op.f("ix_business_patterns_business_profile_id"), "business_patterns", ["business_profile_id"], unique=False)
    op.create_index(op.f("ix_business_patterns_pattern_type"), "business_patterns", ["pattern_type"], unique=False)

    op.create_table(
        "pattern_observations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("pattern_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_kind", sa.String(length=64), nullable=False),
        sa.Column("source_id", sa.String(length=255), nullable=False),
        sa.Column("weight", sa.Float(), nullable=True),
        sa.Column("observed_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.ForeignKeyConstraint(["pattern_id"], ["business_patterns.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_pattern_observations_pattern_id"), "pattern_observations", ["pattern_id"], unique=False)
    op.create_index(op.f("ix_pattern_observations_source_id"), "pattern_observations", ["source_id"], unique=False)
    op.create_index(op.f("ix_pattern_observations_observed_at"), "pattern_observations", ["observed_at"], unique=False)

    op.create_table(
        "heartbeat_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ops_domain", sa.String(length=32), nullable=False, server_default="finance"),
        sa.Column("run_reason", sa.String(length=32), nullable=False, server_default="interval"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="running"),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_heartbeat_runs_business_profile_id"), "heartbeat_runs", ["business_profile_id"], unique=False)
    op.create_index(op.f("ix_heartbeat_runs_ops_domain"), "heartbeat_runs", ["ops_domain"], unique=False)
    op.create_index(op.f("ix_heartbeat_runs_status"), "heartbeat_runs", ["status"], unique=False)

    op.create_table(
        "heartbeat_checks",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("heartbeat_run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("check_type", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="ok"),
        sa.Column("severity", sa.String(length=32), nullable=False, server_default="info"),
        sa.Column("entity_kind", sa.String(length=64), nullable=True),
        sa.Column("entity_id", sa.String(length=255), nullable=True),
        sa.Column("detail", sa.Text(), nullable=False, server_default=""),
        sa.Column("recommended_action", sa.String(length=255), nullable=True),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.ForeignKeyConstraint(["heartbeat_run_id"], ["heartbeat_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_heartbeat_checks_heartbeat_run_id"), "heartbeat_checks", ["heartbeat_run_id"], unique=False)
    op.create_index(op.f("ix_heartbeat_checks_business_profile_id"), "heartbeat_checks", ["business_profile_id"], unique=False)
    op.create_index(op.f("ix_heartbeat_checks_check_type"), "heartbeat_checks", ["check_type"], unique=False)
    op.create_index(op.f("ix_heartbeat_checks_status"), "heartbeat_checks", ["status"], unique=False)
    op.create_index(op.f("ix_heartbeat_checks_created_at"), "heartbeat_checks", ["created_at"], unique=False)

    op.create_table(
        "autonomy_intents",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_check_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("intent_type", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="open"),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.ForeignKeyConstraint(["source_check_id"], ["heartbeat_checks.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_autonomy_intents_business_profile_id"), "autonomy_intents", ["business_profile_id"], unique=False)
    op.create_index(op.f("ix_autonomy_intents_source_check_id"), "autonomy_intents", ["source_check_id"], unique=False)
    op.create_index(op.f("ix_autonomy_intents_intent_type"), "autonomy_intents", ["intent_type"], unique=False)
    op.create_index(op.f("ix_autonomy_intents_status"), "autonomy_intents", ["status"], unique=False)

    op.create_table(
        "autonomy_actions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("intent_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("action_type", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="queued"),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["intent_id"], ["autonomy_intents.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_autonomy_actions_intent_id"), "autonomy_actions", ["intent_id"], unique=False)
    op.create_index(op.f("ix_autonomy_actions_status"), "autonomy_actions", ["status"], unique=False)

    op.create_table(
        "memory_projection_outbox",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("entity_type", sa.String(length=64), nullable=False),
        sa.Column("entity_id", sa.String(length=255), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False, server_default="upsert"),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("last_attempt_at", sa.DateTime(), nullable=True),
        sa.Column("next_attempt_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key", name="uq_memory_projection_outbox_idempotency_key"),
    )
    op.create_index(op.f("ix_memory_projection_outbox_business_profile_id"), "memory_projection_outbox", ["business_profile_id"], unique=False)
    op.create_index(op.f("ix_memory_projection_outbox_entity_type"), "memory_projection_outbox", ["entity_type"], unique=False)
    op.create_index(op.f("ix_memory_projection_outbox_entity_id"), "memory_projection_outbox", ["entity_id"], unique=False)
    op.create_index(op.f("ix_memory_projection_outbox_status"), "memory_projection_outbox", ["status"], unique=False)

    for table in [
        "daily_notes",
        "daily_note_entries",
        "knowledge_snapshots",
        "knowledge_snapshot_items",
        "business_patterns",
        "pattern_observations",
        "heartbeat_runs",
        "heartbeat_checks",
        "autonomy_intents",
        "autonomy_actions",
        "memory_projection_outbox",
    ]:
        _enable_rls(table)


def downgrade() -> None:
    for table in [
        "memory_projection_outbox",
        "autonomy_actions",
        "autonomy_intents",
        "heartbeat_checks",
        "heartbeat_runs",
        "pattern_observations",
        "business_patterns",
        "knowledge_snapshot_items",
        "knowledge_snapshots",
        "daily_note_entries",
        "daily_notes",
    ]:
        _disable_rls(table)

    op.drop_index(op.f("ix_memory_projection_outbox_status"), table_name="memory_projection_outbox")
    op.drop_index(op.f("ix_memory_projection_outbox_entity_id"), table_name="memory_projection_outbox")
    op.drop_index(op.f("ix_memory_projection_outbox_entity_type"), table_name="memory_projection_outbox")
    op.drop_index(op.f("ix_memory_projection_outbox_business_profile_id"), table_name="memory_projection_outbox")
    op.drop_table("memory_projection_outbox")

    op.drop_index(op.f("ix_autonomy_actions_status"), table_name="autonomy_actions")
    op.drop_index(op.f("ix_autonomy_actions_intent_id"), table_name="autonomy_actions")
    op.drop_table("autonomy_actions")

    op.drop_index(op.f("ix_autonomy_intents_status"), table_name="autonomy_intents")
    op.drop_index(op.f("ix_autonomy_intents_intent_type"), table_name="autonomy_intents")
    op.drop_index(op.f("ix_autonomy_intents_source_check_id"), table_name="autonomy_intents")
    op.drop_index(op.f("ix_autonomy_intents_business_profile_id"), table_name="autonomy_intents")
    op.drop_table("autonomy_intents")

    op.drop_index(op.f("ix_heartbeat_checks_created_at"), table_name="heartbeat_checks")
    op.drop_index(op.f("ix_heartbeat_checks_status"), table_name="heartbeat_checks")
    op.drop_index(op.f("ix_heartbeat_checks_check_type"), table_name="heartbeat_checks")
    op.drop_index(op.f("ix_heartbeat_checks_business_profile_id"), table_name="heartbeat_checks")
    op.drop_index(op.f("ix_heartbeat_checks_heartbeat_run_id"), table_name="heartbeat_checks")
    op.drop_table("heartbeat_checks")

    op.drop_index(op.f("ix_heartbeat_runs_status"), table_name="heartbeat_runs")
    op.drop_index(op.f("ix_heartbeat_runs_ops_domain"), table_name="heartbeat_runs")
    op.drop_index(op.f("ix_heartbeat_runs_business_profile_id"), table_name="heartbeat_runs")
    op.drop_table("heartbeat_runs")

    op.drop_index(op.f("ix_pattern_observations_observed_at"), table_name="pattern_observations")
    op.drop_index(op.f("ix_pattern_observations_source_id"), table_name="pattern_observations")
    op.drop_index(op.f("ix_pattern_observations_pattern_id"), table_name="pattern_observations")
    op.drop_table("pattern_observations")

    op.drop_index(op.f("ix_business_patterns_pattern_type"), table_name="business_patterns")
    op.drop_index(op.f("ix_business_patterns_business_profile_id"), table_name="business_patterns")
    op.drop_table("business_patterns")

    op.drop_index(op.f("ix_knowledge_snapshot_items_item_type"), table_name="knowledge_snapshot_items")
    op.drop_index(op.f("ix_knowledge_snapshot_items_item_key"), table_name="knowledge_snapshot_items")
    op.drop_index(op.f("ix_knowledge_snapshot_items_snapshot_id"), table_name="knowledge_snapshot_items")
    op.drop_table("knowledge_snapshot_items")

    op.drop_index(op.f("ix_knowledge_snapshots_status"), table_name="knowledge_snapshots")
    op.drop_index(op.f("ix_knowledge_snapshots_snapshot_date"), table_name="knowledge_snapshots")
    op.drop_index(op.f("ix_knowledge_snapshots_business_profile_id"), table_name="knowledge_snapshots")
    op.drop_table("knowledge_snapshots")

    op.drop_index(op.f("ix_daily_note_entries_created_at"), table_name="daily_note_entries")
    op.drop_index(op.f("ix_daily_note_entries_entry_type"), table_name="daily_note_entries")
    op.drop_index(op.f("ix_daily_note_entries_daily_note_id"), table_name="daily_note_entries")
    op.drop_index(op.f("ix_daily_note_entries_business_profile_id"), table_name="daily_note_entries")
    op.drop_table("daily_note_entries")

    op.drop_index(op.f("ix_daily_notes_ops_domain"), table_name="daily_notes")
    op.drop_index(op.f("ix_daily_notes_note_date"), table_name="daily_notes")
    op.drop_index(op.f("ix_daily_notes_business_profile_id"), table_name="daily_notes")
    op.drop_table("daily_notes")
