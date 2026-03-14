"""rename nango connections to integration connections and normalize accountingcli source

Revision ID: intgconn001
Revises: l3dg3r003
Create Date: 2026-03-14
"""

from alembic import op
import sqlalchemy as sa


revision = "intgconn001"
down_revision = "l3dg3r003"
branch_labels = None
depends_on = None


def _has_table(bind, table_name: str) -> bool:
    return bool(sa.inspect(bind).has_table(table_name))


def _rename_index_if_exists(bind, old_name: str, new_name: str) -> None:
    old_reg = bind.execute(sa.text("SELECT to_regclass(:name)"), {"name": old_name}).scalar()
    new_reg = bind.execute(sa.text("SELECT to_regclass(:name)"), {"name": new_name}).scalar()
    if old_reg and not new_reg:
        op.execute(sa.text(f'ALTER INDEX "{old_name}" RENAME TO "{new_name}"'))


def upgrade() -> None:
    bind = op.get_bind()

    if _has_table(bind, "nango_connections") and not _has_table(bind, "integration_connections"):
        op.rename_table("nango_connections", "integration_connections")

    if not _has_table(bind, "integration_connections"):
        return

    _rename_index_if_exists(bind, "ix_nango_connections_business_profile_id", "ix_integration_connections_business_profile_id")
    _rename_index_if_exists(bind, "ix_nango_connections_provider", "ix_integration_connections_provider")
    _rename_index_if_exists(bind, "ix_nango_connections_status", "ix_integration_connections_status")
    _rename_index_if_exists(bind, "ix_nango_connections_source", "ix_integration_connections_source")
    _rename_index_if_exists(
        bind,
        "uq_nango_connection_active_owner_provider",
        "uq_integration_connection_active_owner_provider",
    )

    op.execute(
        sa.text(
            """
            UPDATE integration_connections
            SET source = 'accountingcli'
            WHERE lower(coalesce(source, '')) = 'tool_accounting'
            """
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE integration_connections
            SET connection_id = regexp_replace(connection_id, '^tool_accounting:', 'accountingcli:')
            WHERE connection_id LIKE 'tool_accounting:%'
            """
        )
    )


def downgrade() -> None:
    bind = op.get_bind()

    if not _has_table(bind, "integration_connections"):
        return

    op.execute(
        sa.text(
            """
            UPDATE integration_connections
            SET source = 'tool_accounting'
            WHERE lower(coalesce(source, '')) = 'accountingcli'
            """
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE integration_connections
            SET connection_id = regexp_replace(connection_id, '^accountingcli:', 'tool_accounting:')
            WHERE connection_id LIKE 'accountingcli:%'
            """
        )
    )

    _rename_index_if_exists(bind, "ix_integration_connections_business_profile_id", "ix_nango_connections_business_profile_id")
    _rename_index_if_exists(bind, "ix_integration_connections_provider", "ix_nango_connections_provider")
    _rename_index_if_exists(bind, "ix_integration_connections_status", "ix_nango_connections_status")
    _rename_index_if_exists(bind, "ix_integration_connections_source", "ix_nango_connections_source")
    _rename_index_if_exists(
        bind,
        "uq_integration_connection_active_owner_provider",
        "uq_nango_connection_active_owner_provider",
    )

    if _has_table(bind, "integration_connections") and not _has_table(bind, "nango_connections"):
        op.rename_table("integration_connections", "nango_connections")
