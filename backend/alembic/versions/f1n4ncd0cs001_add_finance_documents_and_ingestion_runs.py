"""add finance documents and ingestion runs

Revision ID: f1n4ncd0cs001
Revises: grwthppl001
Create Date: 2026-02-24
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "f1n4ncd0cs001"
down_revision = "grwthppl001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "finance_documents",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("bucket", sa.String(), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("document_kind", sa.String(), nullable=False, server_default="document"),
        sa.Column("content_type", sa.String(), nullable=False, server_default="application/octet-stream"),
        sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sha256", sa.String(), nullable=True),
        sa.Column(
            "source",
            sa.String(),
            nullable=False,
            server_default="unknown",
        ),
        sa.Column(
            "source_ref",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.Column("retention_until", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("bucket", "storage_key", name="uq_finance_documents_bucket_key"),
    )
    op.create_index(op.f("ix_finance_documents_business_profile_id"), "finance_documents", ["business_profile_id"], unique=False)
    op.create_index(op.f("ix_finance_documents_task_id"), "finance_documents", ["task_id"], unique=False)

    op.create_table(
        "ingestion_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("business_profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(), nullable=False, server_default="queued"),
        sa.Column("input_signature", sa.String(), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column(
            "result_meta",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["business_profile_id"], ["business_profiles.id"]),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("task_id", "input_signature", name="uq_ingestion_runs_task_signature"),
    )
    op.create_index(op.f("ix_ingestion_runs_business_profile_id"), "ingestion_runs", ["business_profile_id"], unique=False)
    op.create_index(op.f("ix_ingestion_runs_task_id"), "ingestion_runs", ["task_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_ingestion_runs_task_id"), table_name="ingestion_runs")
    op.drop_index(op.f("ix_ingestion_runs_business_profile_id"), table_name="ingestion_runs")
    op.drop_table("ingestion_runs")

    op.drop_index(op.f("ix_finance_documents_task_id"), table_name="finance_documents")
    op.drop_index(op.f("ix_finance_documents_business_profile_id"), table_name="finance_documents")
    op.drop_table("finance_documents")
