"""add adaptive execution control plane

Revision ID: a9c7d2f4b8c1
Revises: ed3507617d2a
Create Date: 2026-04-06 06:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = "a9c7d2f4b8c1"
down_revision = "ed3507617d2a"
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


def _create_manifest_active_index(table_name: str) -> None:
    op.create_index(
        "uq_adapter_manifests_active_scope_model",
        table_name,
        ["business_profile_id", "scope_type", "scope_key", "base_model_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )


def _create_policy_active_index(table_name: str) -> None:
    op.create_index(
        "uq_runtime_activation_policies_active_scope_model",
        table_name,
        ["business_profile_id", "scope_type", "scope_key", "base_model_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )


def _create_job_dedupe_index(table_name: str) -> None:
    op.create_index(
        "uq_adapter_generation_jobs_active_dedupe",
        table_name,
        ["business_profile_id", "scope_type", "scope_key", "input_pack_hash", "base_model_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )


def upgrade() -> None:
    op.create_table(
        "internalization_packs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("business_profile_id", sa.UUID(), nullable=False),
        sa.Column("scope_type", sa.String(), nullable=False),
        sa.Column("scope_key", sa.String(), nullable=False),
        sa.Column("base_skill_id", sa.String(), nullable=True),
        sa.Column("base_skill_version", sa.String(), nullable=True),
        sa.Column("base_model_id", sa.String(), nullable=False),
        sa.Column("pack_version", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("source_kind", sa.String(), nullable=False),
        sa.Column("source_refs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("compiled_input", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("promotion_reason", sa.Text(), nullable=True),
        sa.Column("quality_score", sa.Float(), nullable=True),
        sa.Column("created_by", sa.UUID(), nullable=True),
        sa.Column("approved_by", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("approved_at", sa.DateTime(), nullable=True),
        sa.Column("supersedes_pack_id", sa.UUID(), nullable=True),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.ForeignKeyConstraint(["supersedes_pack_id"], ["internalization_packs.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "business_profile_id",
            "scope_type",
            "scope_key",
            "pack_version",
            name="uq_internalization_packs_business_scope_version",
        ),
    )
    op.create_index(op.f("ix_internalization_packs_business_profile_id"), "internalization_packs", ["business_profile_id"], unique=False)
    op.create_index(op.f("ix_internalization_packs_scope_type"), "internalization_packs", ["scope_type"], unique=False)
    op.create_index(op.f("ix_internalization_packs_scope_key"), "internalization_packs", ["scope_key"], unique=False)
    op.create_index(op.f("ix_internalization_packs_status"), "internalization_packs", ["status"], unique=False)
    _enable_rls("internalization_packs")

    op.create_table(
        "adapter_manifests",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("internalization_pack_id", sa.UUID(), nullable=False),
        sa.Column("business_profile_id", sa.UUID(), nullable=False),
        sa.Column("scope_type", sa.String(), nullable=False),
        sa.Column("scope_key", sa.String(), nullable=False),
        sa.Column("base_skill_id", sa.String(), nullable=True),
        sa.Column("base_skill_version", sa.String(), nullable=True),
        sa.Column("base_model_id", sa.String(), nullable=False),
        sa.Column("adapter_version", sa.Integer(), nullable=False),
        sa.Column("artifact_uri", sa.String(), nullable=False),
        sa.Column("artifact_hash", sa.String(), nullable=False),
        sa.Column("adapter_id", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("quality_score", sa.Float(), nullable=True),
        sa.Column("validation_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("promotion_reason", sa.Text(), nullable=True),
        sa.Column("supersedes_manifest_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("validated_at", sa.DateTime(), nullable=True),
        sa.Column("activated_at", sa.DateTime(), nullable=True),
        sa.Column("last_used_at", sa.DateTime(), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["internalization_pack_id"], ["internalization_packs.id"]),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.ForeignKeyConstraint(["supersedes_manifest_id"], ["adapter_manifests.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "business_profile_id",
            "scope_type",
            "scope_key",
            "adapter_version",
            name="uq_adapter_manifests_business_scope_version",
        ),
        sa.UniqueConstraint("adapter_id", name="uq_adapter_manifests_adapter_id"),
    )
    op.create_index(op.f("ix_adapter_manifests_business_profile_id"), "adapter_manifests", ["business_profile_id"], unique=False)
    op.create_index(op.f("ix_adapter_manifests_internalization_pack_id"), "adapter_manifests", ["internalization_pack_id"], unique=False)
    op.create_index(op.f("ix_adapter_manifests_scope_type"), "adapter_manifests", ["scope_type"], unique=False)
    op.create_index(op.f("ix_adapter_manifests_scope_key"), "adapter_manifests", ["scope_key"], unique=False)
    op.create_index(op.f("ix_adapter_manifests_base_skill_id"), "adapter_manifests", ["base_skill_id"], unique=False)
    op.create_index(op.f("ix_adapter_manifests_base_model_id"), "adapter_manifests", ["base_model_id"], unique=False)
    op.create_index(op.f("ix_adapter_manifests_status"), "adapter_manifests", ["status"], unique=False)
    _create_manifest_active_index("adapter_manifests")
    _enable_rls("adapter_manifests")

    op.create_table(
        "adapter_generation_jobs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("internalization_pack_id", sa.UUID(), nullable=False),
        sa.Column("business_profile_id", sa.UUID(), nullable=False),
        sa.Column("scope_type", sa.String(), nullable=False),
        sa.Column("scope_key", sa.String(), nullable=False),
        sa.Column("base_skill_id", sa.String(), nullable=True),
        sa.Column("base_skill_version", sa.String(), nullable=True),
        sa.Column("base_model_id", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("trigger_kind", sa.String(), nullable=False),
        sa.Column("input_pack_hash", sa.String(), nullable=False),
        sa.Column("input_payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("runtime_policy", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("result_manifest_id", sa.UUID(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("error_payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("requested_by", sa.UUID(), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["internalization_pack_id"], ["internalization_packs.id"]),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.ForeignKeyConstraint(["result_manifest_id"], ["adapter_manifests.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_adapter_generation_jobs_business_profile_id"), "adapter_generation_jobs", ["business_profile_id"], unique=False)
    op.create_index(op.f("ix_adapter_generation_jobs_internalization_pack_id"), "adapter_generation_jobs", ["internalization_pack_id"], unique=False)
    op.create_index(op.f("ix_adapter_generation_jobs_scope_type"), "adapter_generation_jobs", ["scope_type"], unique=False)
    op.create_index(op.f("ix_adapter_generation_jobs_scope_key"), "adapter_generation_jobs", ["scope_key"], unique=False)
    op.create_index(op.f("ix_adapter_generation_jobs_base_model_id"), "adapter_generation_jobs", ["base_model_id"], unique=False)
    op.create_index(op.f("ix_adapter_generation_jobs_status"), "adapter_generation_jobs", ["status"], unique=False)
    _create_job_dedupe_index("adapter_generation_jobs")
    _enable_rls("adapter_generation_jobs")

    op.create_table(
        "adapter_source_links",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("adapter_manifest_id", sa.UUID(), nullable=False),
        sa.Column("source_type", sa.String(), nullable=False),
        sa.Column("source_id", sa.String(), nullable=False),
        sa.Column("role", sa.String(), nullable=False),
        sa.Column("weight", sa.Float(), nullable=True),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["adapter_manifest_id"], ["adapter_manifests.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "adapter_manifest_id",
            "source_type",
            "source_id",
            "role",
            name="uq_adapter_source_links_manifest_source_role",
        ),
    )
    op.create_index(op.f("ix_adapter_source_links_adapter_manifest_id"), "adapter_source_links", ["adapter_manifest_id"], unique=False)
    op.create_index(op.f("ix_adapter_source_links_source_type"), "adapter_source_links", ["source_type"], unique=False)
    op.create_index(op.f("ix_adapter_source_links_source_id"), "adapter_source_links", ["source_id"], unique=False)
    _enable_rls("adapter_source_links")

    op.create_table(
        "adapter_validations",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("adapter_manifest_id", sa.UUID(), nullable=False),
        sa.Column("validator_kind", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("report", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["adapter_manifest_id"], ["adapter_manifests.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_adapter_validations_adapter_manifest_id"), "adapter_validations", ["adapter_manifest_id"], unique=False)
    op.create_index(op.f("ix_adapter_validations_status"), "adapter_validations", ["status"], unique=False)
    _enable_rls("adapter_validations")

    op.create_table(
        "runtime_activation_policies",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("business_profile_id", sa.UUID(), nullable=False),
        sa.Column("scope_type", sa.String(), nullable=False),
        sa.Column("scope_key", sa.String(), nullable=False),
        sa.Column("base_skill_id", sa.String(), nullable=True),
        sa.Column("base_model_id", sa.String(), nullable=False),
        sa.Column("manifest_id", sa.UUID(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("requires_adapter", sa.Boolean(), nullable=False),
        sa.Column("selection_mode", sa.String(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.ForeignKeyConstraint(["manifest_id"], ["adapter_manifests.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "business_profile_id",
            "scope_type",
            "scope_key",
            "base_model_id",
            "manifest_id",
            name="uq_runtime_activation_policies_business_scope_manifest",
        ),
    )
    op.create_index(op.f("ix_runtime_activation_policies_business_profile_id"), "runtime_activation_policies", ["business_profile_id"], unique=False)
    op.create_index(op.f("ix_runtime_activation_policies_scope_type"), "runtime_activation_policies", ["scope_type"], unique=False)
    op.create_index(op.f("ix_runtime_activation_policies_scope_key"), "runtime_activation_policies", ["scope_key"], unique=False)
    op.create_index(op.f("ix_runtime_activation_policies_base_skill_id"), "runtime_activation_policies", ["base_skill_id"], unique=False)
    op.create_index(op.f("ix_runtime_activation_policies_manifest_id"), "runtime_activation_policies", ["manifest_id"], unique=False)
    op.create_index(op.f("ix_runtime_activation_policies_status"), "runtime_activation_policies", ["status"], unique=False)
    _create_policy_active_index("runtime_activation_policies")
    _enable_rls("runtime_activation_policies")

    op.create_table(
        "runtime_activations",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("business_profile_id", sa.UUID(), nullable=False),
        sa.Column("skill_execution_id", sa.UUID(), nullable=True),
        sa.Column("adapter_manifest_id", sa.UUID(), nullable=False),
        sa.Column("activation_policy_id", sa.UUID(), nullable=False),
        sa.Column("request_scope", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("runtime_mode", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("failure_code", sa.String(), nullable=True),
        sa.Column("failure_detail", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.ForeignKeyConstraint(["skill_execution_id"], ["skill_executions.id"]),
        sa.ForeignKeyConstraint(["adapter_manifest_id"], ["adapter_manifests.id"]),
        sa.ForeignKeyConstraint(["activation_policy_id"], ["runtime_activation_policies.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_runtime_activations_business_profile_id"), "runtime_activations", ["business_profile_id"], unique=False)
    op.create_index(op.f("ix_runtime_activations_skill_execution_id"), "runtime_activations", ["skill_execution_id"], unique=False)
    op.create_index(op.f("ix_runtime_activations_adapter_manifest_id"), "runtime_activations", ["adapter_manifest_id"], unique=False)
    op.create_index(op.f("ix_runtime_activations_activation_policy_id"), "runtime_activations", ["activation_policy_id"], unique=False)
    op.create_index(op.f("ix_runtime_activations_status"), "runtime_activations", ["status"], unique=False)
    _enable_rls("runtime_activations")

    op.create_table(
        "skill_overlays",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("business_profile_id", sa.UUID(), nullable=False),
        sa.Column("base_skill_id", sa.String(), nullable=False),
        sa.Column("base_skill_version", sa.String(), nullable=True),
        sa.Column("overlay_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("overlay_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("source_pack_id", sa.UUID(), nullable=True),
        sa.Column("linked_manifest_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.ForeignKeyConstraint(["source_pack_id"], ["internalization_packs.id"]),
        sa.ForeignKeyConstraint(["linked_manifest_id"], ["adapter_manifests.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "business_profile_id",
            "base_skill_id",
            "overlay_version",
            name="uq_skill_overlays_business_skill_version",
        ),
    )
    op.create_index(op.f("ix_skill_overlays_business_profile_id"), "skill_overlays", ["business_profile_id"], unique=False)
    op.create_index(op.f("ix_skill_overlays_base_skill_id"), "skill_overlays", ["base_skill_id"], unique=False)
    op.create_index(op.f("ix_skill_overlays_status"), "skill_overlays", ["status"], unique=False)
    _enable_rls("skill_overlays")


def downgrade() -> None:
    for table_name in (
        "skill_overlays",
        "runtime_activations",
        "runtime_activation_policies",
        "adapter_validations",
        "adapter_source_links",
        "adapter_generation_jobs",
        "adapter_manifests",
        "internalization_packs",
    ):
        _disable_rls(table_name)

    op.drop_table("skill_overlays")
    op.drop_table("runtime_activations")
    op.drop_table("runtime_activation_policies")
    op.drop_table("adapter_validations")
    op.drop_table("adapter_source_links")
    op.drop_table("adapter_generation_jobs")
    op.drop_table("adapter_manifests")
    op.drop_table("internalization_packs")
