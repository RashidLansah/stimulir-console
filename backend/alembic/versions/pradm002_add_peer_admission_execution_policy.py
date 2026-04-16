"""add peer admission execution policy columns

Revision ID: pradm002
Revises: pradm001
Create Date: 2026-04-16
"""

from alembic import op
import sqlalchemy as sa


revision = "pradm002"
down_revision = "pradm001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "peer_admissions",
        sa.Column(
            "allow_inference_execution",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
    )
    op.add_column(
        "peer_admissions",
        sa.Column(
            "allow_adapter_generation",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "peer_admissions",
        sa.Column(
            "allow_adapter_mount_access",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "peer_admissions",
        sa.Column(
            "allow_reciprocal_compute",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )

    op.execute(
        """
        UPDATE peer_admissions
        SET
            allow_inference_execution = CASE
                WHEN compute_profile IN ('overflow_inference', 'hybrid_compute') THEN true
                ELSE false
            END,
            allow_adapter_generation = CASE
                WHEN compute_profile IN ('adapter_generation', 'hybrid_compute') THEN true
                ELSE false
            END,
            allow_adapter_mount_access = CASE
                WHEN compute_profile IN ('adapter_generation', 'hybrid_compute') THEN true
                ELSE false
            END
        """
    )

    op.alter_column("peer_admissions", "allow_inference_execution", server_default=None)
    op.alter_column("peer_admissions", "allow_adapter_generation", server_default=None)
    op.alter_column("peer_admissions", "allow_adapter_mount_access", server_default=None)
    op.alter_column("peer_admissions", "allow_reciprocal_compute", server_default=None)


def downgrade() -> None:
    op.drop_column("peer_admissions", "allow_reciprocal_compute")
    op.drop_column("peer_admissions", "allow_adapter_mount_access")
    op.drop_column("peer_admissions", "allow_adapter_generation")
    op.drop_column("peer_admissions", "allow_inference_execution")
