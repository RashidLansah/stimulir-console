"""Operator-side Managed Inference (MI) provider configuration.

Singleton-per-provider table that holds the upstream credential for each
managed-inference provider (nebius today; aws_bedrock / together_ai /
azure_openai later). Replaces the old env-only ``HYBRIE_API_KEY`` flow —
Overlord/Superadmin can now rotate without restart.

Schema constraints:

- ``status``                — active | disabled | invalid (CHECK pinned)
- partial UNIQUE on provider WHERE status='active' — only one active row
  per provider, enforced at the DB level. Activation transactionally
  demotes the prior active row to 'disabled' (see admin endpoint).
- ``encrypted_secret``     — AES-GCM ciphertext via
  ``app.services.integration_crypto`` (same scheme byok_credentials uses).
- ``upstream_base_url``    — per-row URL pin (e.g. Nebius EU vs US). NULL
  means the resolver falls back to ``settings.HYBRIE_API_URL``.

RLS is enabled + forced on this table (CLAUDE.md project rule), see
``alembic/versions/engcmpt004_add_platform_inference_config.py``.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.core.database import Base


class PlatformInferenceConfig(Base):
    """Operator-managed upstream credential for a Managed Inference provider."""

    __tablename__ = "platform_inference_config"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    provider = Column(String(64), nullable=False)
    display_name = Column(String(255), nullable=True)
    encrypted_secret = Column(Text, nullable=False)
    status = Column(String(32), nullable=False, default="active")
    upstream_base_url = Column(String(512), nullable=True)
    last_verified_at = Column(DateTime(timezone=True), nullable=True)
    last_error = Column(Text, nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )
    updated_by = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    updater = relationship("app.models.user.User", foreign_keys=[updated_by])

    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'disabled', 'invalid')",
            name="platform_inference_config_status_check",
        ),
        Index(
            "ix_platform_inference_config_provider_status",
            "provider",
            "status",
        ),
        Index("ix_platform_inference_config_status", "status"),
        # The partial UNIQUE index for the singleton-per-provider invariant
        # lives in the migration (postgresql_where=status='active') — cannot
        # be expressed as a plain SQLAlchemy UniqueConstraint.
    )

    @property
    def is_active(self) -> bool:
        """True only when ``status == 'active'``.

        Mirrors the ``ByokCredential`` / ``ApiKey`` ``is_active`` convention
        so the inference proxy + admin layer can ask one consistent
        question regardless of which credential surface they're holding.
        """
        return self.status == "active"
