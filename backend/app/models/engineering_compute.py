"""Engineering compute platform models — P0.

See docs/ENGINEERING_COMPUTE_PLATFORM_PLAN.md §3 for the data-model intent.

Three workspace-scoped tables:

- ``ApiKey`` — Stimulir-issued bearer tokens. ``prefix`` is the public,
  redacted view; ``api_key_hash`` is the blake3 hash of the full key (see
  ``app.services.api_key_factory``). Keys are revealed once at create time.

- ``ByokCredential`` — Customer-provided vendor credentials encrypted at
  rest via ``app.services.integration_crypto.encrypt_secret`` (matches the
  ``engineering_oauth`` pattern).

- ``UsageEvent`` — High-volume telemetry sink. Written either by the SDK
  callback ingest (BYOK direct-routing) or server-side (MI).

All three tables are RLS-enabled — see alembic engcmpt001.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import relationship

from app.core.database import Base


class ApiKey(Base):
    __tablename__ = "api_keys"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    env = Column(String(16), nullable=False, default="prod")  # prod | staging | dev
    name = Column(String(255), nullable=False)
    prefix = Column(String(24), nullable=False)  # public, redacted view
    api_key_hash = Column(Text, nullable=False)  # blake3 hex of full key
    hash_algorithm = Column(String(32), nullable=False, default="blake3")

    # Empty list = no IP restriction. CIDR / IP strings; validation lives in
    # the API layer (we accept whatever the user submits, the network layer
    # enforces).
    ip_allowlist = Column(ARRAY(Text), nullable=False, default=list)

    # ── OpenRouter-style per-key controls (engcmpt003) ────────────────────
    # Per-key spend cap in pence (1/100 GBP). NULL means unlimited — the
    # workspace-level quota in ``quota_guard.check_quota`` is still
    # authoritative regardless.
    credit_limit_pence = Column(BigInteger, nullable=True)
    # Rolling window: 'daily' | 'weekly' | 'monthly' | NULL (lifetime).
    # The check constraint lives in the migration (engcmpt003) since it
    # bundles cleanly with the column add.
    credit_limit_reset_period = Column(String(16), nullable=True)
    # Anchors spend counting. Filled at create-time to ``created_at`` if a
    # ``credit_limit_pence`` is set, else NULL until the limit is added via
    # PATCH. The nightly rollover worker advances it once the active period
    # ends.
    credit_period_start = Column(DateTime(timezone=True), nullable=True)
    # Absolute expiration. NULL means the key never expires.
    expires_at = Column(DateTime(timezone=True), nullable=True)

    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    last_used_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    revoked_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)

    business_profile = relationship("app.models.task.BusinessProfile")
    creator = relationship("app.models.user.User", foreign_keys=[created_by])
    revoker = relationship("app.models.user.User", foreign_keys=[revoked_by])

    __table_args__ = (
        CheckConstraint("env IN ('prod', 'staging', 'dev')", name="api_keys_env_check"),
        Index("ix_api_keys_business_profile_revoked", "business_profile_id", "revoked_at"),
        UniqueConstraint("api_key_hash", name="uq_api_keys_api_key_hash"),
        # Active (non-revoked) name+env uniqueness lives as a partial unique
        # index in the migration (postgresql_where=revoked_at IS NULL) —
        # cannot be expressed as a plain UniqueConstraint, kept in alembic only.
    )

    @property
    def is_expired(self) -> bool:
        """True if ``expires_at`` is set and in the past.

        NULL ``expires_at`` means "never expires" — returns False.
        """
        if self.expires_at is None:
            return False
        return datetime.now(timezone.utc) >= self.expires_at

    @property
    def is_active(self) -> bool:
        """True only when the row is neither revoked nor expired.

        Note: the existing inference-proxy authentication path filters with
        a ``revoked_at IS NULL`` SQL clause directly, so this property
        change does not retroactively re-route existing queries — they must
        opt in by reading ``row.is_active`` (or by adding ``expires_at``
        clauses in their WHERE).
        """
        return self.revoked_at is None and not self.is_expired


class ByokCredential(Base):
    __tablename__ = "byok_credentials"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Free-form lower-case slug: openai, anthropic, google_gemini, mistral, ...
    provider = Column(String(64), nullable=False)
    label = Column(String(255), nullable=False)  # user-supplied display name

    encrypted_secret = Column(Text, nullable=False)  # integration_crypto.encrypt_secret(...).value
    scopes = Column(ARRAY(Text), nullable=False, default=list)
    status = Column(String(32), nullable=False, default="active")  # active|disabled|invalid
    extra_metadata = Column("metadata", JSONB, nullable=False, default=dict)

    last_verified_at = Column(DateTime(timezone=True), nullable=True)
    last_error = Column(Text, nullable=True)

    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
    disabled_at = Column(DateTime(timezone=True), nullable=True)

    business_profile = relationship("app.models.task.BusinessProfile")
    creator = relationship("app.models.user.User", foreign_keys=[created_by])

    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'disabled', 'invalid')",
            name="byok_credentials_status_check",
        ),
        UniqueConstraint(
            "business_profile_id",
            "provider",
            "label",
            name="uq_byok_credentials_business_provider_label",
        ),
        Index("ix_byok_credentials_business_status", "business_profile_id", "status"),
    )


class UsageEvent(Base):
    __tablename__ = "usage_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ts = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)

    api_key_id = Column(
        UUID(as_uuid=True),
        ForeignKey("api_keys.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    provider = Column(String(64), nullable=False)
    model = Column(String(128), nullable=False)
    mode = Column(String(16), nullable=False)  # mi | byok | byoc

    input_tokens = Column(Integer, nullable=False, default=0)
    output_tokens = Column(Integer, nullable=False, default=0)
    cached_tokens = Column(Integer, nullable=False, default=0)
    minutes_voice = Column(Numeric(10, 3), nullable=False, default=0)
    cost_gbp = Column(Numeric(12, 6), nullable=False, default=0)
    latency_ms = Column(Integer, nullable=True)

    status = Column(String(32), nullable=False, default="success")
    route_decision = Column(String(64), nullable=True)

    # MI-only: which adapter served this request + the workspace's coverage % at
    # the time of the request. NULL in BYOK/BYOC.
    adapter_id = Column(String(255), nullable=True)
    adapter_coverage_pct = Column(Numeric(5, 2), nullable=True)

    # Idempotency: the SDK posts the same request_id on retry; the partial
    # unique index in the migration enforces deduplication.
    request_id = Column(String(255), nullable=True)
    extra_metadata = Column("metadata", JSONB, nullable=False, default=dict)

    # Autumn billing idempotency. `metered_at` is set on successful
    # `autumn_service.track_feature` for this row; the meter helper skips
    # any row with metered_at != NULL. `metered_error_at` records the
    # timestamp of the last failed Autumn call so the backfill can decide
    # whether to retry.
    metered_at = Column(DateTime(timezone=True), nullable=True)
    metered_error_at = Column(DateTime(timezone=True), nullable=True)

    business_profile = relationship("app.models.task.BusinessProfile")
    api_key = relationship("ApiKey")

    __table_args__ = (
        CheckConstraint("mode IN ('mi', 'byok', 'byoc')", name="usage_events_mode_check"),
        # Composite + partial indexes live in the migration where the
        # ``ts DESC`` and ``request_id IS NOT NULL`` clauses are expressible.
    )
