"""user_scoped_integrations_hardening

Revision ID: usrsc0p3int001
Revises: a1w0rkspc001
Create Date: 2026-03-03

Adds user-scoped ownership constraints for integrations:
- Partial unique index for active accounting connections by owner.
- owner_user_id on engineering integration configs with deterministic backfill.
- Unique constraint update for engineering config ownership scope.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = "usrsc0p3int001"
down_revision = "a1w0rkspc001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "uq_nango_connection_active_owner_provider",
        "nango_connections",
        ["business_profile_id", "provider", "connected_by"],
        unique=True,
        postgresql_where=sa.text("status <> 'disconnected'"),
    )

    op.add_column(
        "engineering_integration_configs",
        sa.Column("owner_user_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_engineering_integration_configs_owner_user_id",
        "engineering_integration_configs",
        "users",
        ["owner_user_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        "ix_engineering_integration_configs_owner_user_id",
        "engineering_integration_configs",
        ["owner_user_id"],
        unique=False,
    )

    # 1) Use explicit creator where available.
    op.execute(
        """
        UPDATE engineering_integration_configs
        SET owner_user_id = created_by
        WHERE owner_user_id IS NULL
          AND created_by IS NOT NULL
        """
    )

    # 2) Deterministic fallback: business owner first, otherwise earliest member.
    op.execute(
        """
        UPDATE engineering_integration_configs AS cfg
        SET owner_user_id = (
            SELECT pm.user_id
            FROM profile_members AS pm
            WHERE pm.profile_id = cfg.business_profile_id
            ORDER BY
                CASE WHEN pm.role = 'owner' THEN 0 ELSE 1 END,
                pm.joined_at ASC NULLS LAST,
                pm.user_id ASC
            LIMIT 1
        )
        WHERE cfg.owner_user_id IS NULL
        """
    )

    bind = op.get_bind()
    fallback_rows = bind.execute(
        sa.text(
            """
            SELECT id::text AS config_id,
                   business_profile_id::text AS business_profile_id,
                   owner_user_id::text AS owner_user_id
            FROM engineering_integration_configs
            WHERE created_by IS NULL
              AND owner_user_id IS NOT NULL
            ORDER BY business_profile_id, id
            """
        )
    ).mappings().all()
    if fallback_rows:
        print(
            "[migration usrsc0p3int001] Backfilled engineering integration owner_user_id "
            f"for {len(fallback_rows)} legacy rows using business owner/member fallback."
        )
        for row in fallback_rows[:50]:
            print(
                "[migration usrsc0p3int001] mapping "
                f"config_id={row['config_id']} "
                f"business_profile_id={row['business_profile_id']} "
                f"owner_user_id={row['owner_user_id']}"
            )
        if len(fallback_rows) > 50:
            print(
                "[migration usrsc0p3int001] mapping output truncated at 50 rows."
            )

    remaining_unowned = bind.execute(
        sa.text(
            """
            SELECT COUNT(*) FROM engineering_integration_configs
            WHERE owner_user_id IS NULL
            """
        )
    ).scalar_one()
    if int(remaining_unowned or 0) > 0:
        raise RuntimeError(
            "Cannot complete migration: some engineering_integration_configs rows "
            "still have NULL owner_user_id after backfill."
        )

    op.drop_constraint(
        "uq_engineering_integration_config_business_provider",
        "engineering_integration_configs",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_engineering_integration_config_business_provider_owner",
        "engineering_integration_configs",
        ["business_profile_id", "provider", "owner_user_id"],
    )
    op.alter_column(
        "engineering_integration_configs",
        "owner_user_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        "engineering_integration_configs",
        "owner_user_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=True,
    )
    op.drop_constraint(
        "uq_engineering_integration_config_business_provider_owner",
        "engineering_integration_configs",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_engineering_integration_config_business_provider",
        "engineering_integration_configs",
        ["business_profile_id", "provider"],
    )

    op.drop_index(
        "ix_engineering_integration_configs_owner_user_id",
        table_name="engineering_integration_configs",
    )
    op.drop_constraint(
        "fk_engineering_integration_configs_owner_user_id",
        "engineering_integration_configs",
        type_="foreignkey",
    )
    op.drop_column("engineering_integration_configs", "owner_user_id")

    op.drop_index(
        "uq_nango_connection_active_owner_provider",
        table_name="nango_connections",
    )
