"""add platform_inference_config — operator-side Managed Inference (MI) config

Revision ID: engcmpt004
Revises: engcmpt003
Create Date: 2026-05-24

Pulls the Nebius/HybrIE upstream bearer out of ``HYBRIE_API_KEY`` env var
into a database-backed singleton-per-provider config the Overlord /
Superadmin UI can rotate without restart.

Table layout (see ``app/models/platform_inference_config.py``):

- ``provider``        — slug; nebius today, aws_bedrock/together_ai/azure_openai later
- ``display_name``    — operator label, e.g. "Nebius EU prod"
- ``encrypted_secret``— AES-GCM ciphertext (same scheme as byok_credentials)
- ``status``          — active | disabled | invalid
- ``upstream_base_url`` — per-row URL pin; resolver falls back to settings.HYBRIE_API_URL
- ``last_verified_at`` / ``last_error`` — re-check audit trail
- ``updated_by``      — superadmin who last rotated

Constraints:

- Partial UNIQUE index on ``(provider) WHERE status = 'active'`` enforces
  one active row per provider. Activating a new row demotes the prior
  one to 'disabled' inside the admin endpoint transaction.
- Status CHECK pinned to the documented set.

Bootstrap step (idempotent): if ``HYBRIE_API_KEY`` env var is set AND no
nebius row exists, encrypt + insert a seed row with status='active' so
upgrades from the env-only world are zero-downtime. Skips cleanly when
``INTEGRATION_ENCRYPTION_KEY`` is missing — operator can rotate via the
UI later. The migration intentionally inlines a minimal AES-GCM block
(rather than importing app code) so it stays standalone.

RLS: enabled + forced with service_role / postgres bypass policies, per
the canonical pattern in c0mmch001 / engcmpt001 (CLAUDE.md project rule).
"""

from __future__ import annotations

import base64
import logging
import os
import uuid

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "engcmpt004"
down_revision = "engcmpt003"
branch_labels = None
depends_on = None


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# RLS helpers (mirror engcmpt001 — keep the pattern verbatim)
# ---------------------------------------------------------------------------


def _create_policy_if_missing(
    table_name: str, policy_name: str, role_name: str
) -> None:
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


# ---------------------------------------------------------------------------
# Bootstrap encryption (inlined — keep migrations standalone)
# ---------------------------------------------------------------------------


def _encrypt_with_aes_gcm(plaintext: str, b64_key: str) -> str:
    """Mirror of ``app.services.integration_crypto.encrypt_secret``.

    Returns ``base64(12-byte nonce ‖ AES-256-GCM ciphertext)``. Inlined so
    the migration does not import application code.
    """
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # local import

    key = base64.b64decode(b64_key)
    if len(key) != 32:
        raise ValueError(
            "INTEGRATION_ENCRYPTION_KEY must decode to 32 bytes for AES-256-GCM"
        )
    aesgcm = AESGCM(key)
    nonce = os.urandom(12)
    ct = aesgcm.encrypt(nonce, plaintext.encode("utf-8"), None)
    return base64.b64encode(nonce + ct).decode("utf-8")


def _bootstrap_from_env() -> None:
    """If HYBRIE_API_KEY is set + no nebius row exists, seed one.

    Skips cleanly when either env var is missing — operators can rotate
    via the UI on first boot.
    """
    api_key = (os.getenv("HYBRIE_API_KEY", "") or "").strip()
    if not api_key:
        logger.info(
            "engcmpt004 bootstrap: HYBRIE_API_KEY not set, skipping nebius seed"
        )
        return

    enc_key = (os.getenv("INTEGRATION_ENCRYPTION_KEY", "") or "").strip()
    if not enc_key:
        logger.warning(
            "engcmpt004 bootstrap: INTEGRATION_ENCRYPTION_KEY not set, "
            "skipping nebius seed (operator must rotate via UI)"
        )
        return

    bind = op.get_bind()
    existing = bind.execute(
        sa.text(
            "SELECT 1 FROM platform_inference_config "
            "WHERE provider = :provider LIMIT 1"
        ).bindparams(provider="nebius")
    ).scalar_one_or_none()
    if existing is not None:
        logger.info(
            "engcmpt004 bootstrap: nebius row already present, skipping seed"
        )
        return

    try:
        encrypted = _encrypt_with_aes_gcm(api_key, enc_key)
    except (ValueError, TypeError) as exc:
        logger.warning(
            "engcmpt004 bootstrap: encryption failed (%s), skipping nebius seed",
            exc,
        )
        return

    upstream = (os.getenv("HYBRIE_API_URL", "") or "").strip() or None

    bind.execute(
        sa.text(
            """
            INSERT INTO platform_inference_config
                (id, provider, display_name, encrypted_secret, status,
                 upstream_base_url, created_at, updated_at)
            VALUES
                (:id, :provider, :display_name, :encrypted_secret, :status,
                 :upstream_base_url, now(), now())
            """
        ).bindparams(
            id=uuid.uuid4(),
            provider="nebius",
            display_name="Nebius (bootstrapped from HYBRIE_API_KEY)",
            encrypted_secret=encrypted,
            status="active",
            upstream_base_url=upstream,
        )
    )
    logger.info(
        "engcmpt004 bootstrap: seeded active nebius row from HYBRIE_API_KEY env"
    )


# ---------------------------------------------------------------------------
# upgrade / downgrade
# ---------------------------------------------------------------------------


def upgrade() -> None:
    op.create_table(
        "platform_inference_config",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=255), nullable=True),
        sa.Column("encrypted_secret", sa.Text(), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            nullable=False,
            server_default="active",
        ),
        sa.Column("upstream_base_url", sa.String(length=512), nullable=True),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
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
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["updated_by"], ["users.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "status IN ('active', 'disabled', 'invalid')",
            name="platform_inference_config_status_check",
        ),
    )

    op.create_index(
        "ix_platform_inference_config_provider_status",
        "platform_inference_config",
        ["provider", "status"],
        unique=False,
    )
    op.create_index(
        "ix_platform_inference_config_status",
        "platform_inference_config",
        ["status"],
        unique=False,
    )
    # Singleton-per-provider invariant: only one active row per provider.
    # Partial UNIQUE index — supported on Postgres via postgresql_where.
    op.create_index(
        "uq_platform_inference_config_active_provider",
        "platform_inference_config",
        ["provider"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )

    _enable_rls("platform_inference_config")

    # Drop server_defaults that were only there for the create_table — app
    # layer fills these explicitly. (Mirrors engcmpt001's cleanup step.)
    op.alter_column("platform_inference_config", "status", server_default=None)
    op.alter_column(
        "platform_inference_config", "created_at", server_default=None
    )
    op.alter_column(
        "platform_inference_config", "updated_at", server_default=None
    )

    _bootstrap_from_env()


def downgrade() -> None:
    _disable_rls("platform_inference_config")
    op.drop_index(
        "uq_platform_inference_config_active_provider",
        table_name="platform_inference_config",
    )
    op.drop_index(
        "ix_platform_inference_config_status",
        table_name="platform_inference_config",
    )
    op.drop_index(
        "ix_platform_inference_config_provider_status",
        table_name="platform_inference_config",
    )
    op.drop_table("platform_inference_config")
