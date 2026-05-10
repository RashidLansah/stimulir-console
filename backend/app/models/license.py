"""SQLAlchemy models for the hybrie license-mint service.

The `License` row holds everything needed to validate a deployed hybrie
runtime against the issuer (stimulir-console). The `LicenseEvent` table is
an append-only audit trail keyed by license id.

The JWT itself is signed elsewhere (see ``app.services.license_signing``)
and stored verbatim in the ``jwt`` column once approved. Plaintext API
keys are *never* stored — only the blake3 hash.
"""
from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import relationship

from app.core.database import Base


class LicenseStatus(str, enum.Enum):
    PENDING = "pending"
    ACTIVE = "active"
    REVOKED = "revoked"
    EXPIRED = "expired"


class LicenseInferenceMode(str, enum.Enum):
    BYO_KEYS = "byo_keys"
    BYO_CLOUD = "byo_cloud"
    HYBRIE_CLOUD = "hybrie_cloud"


class LicenseTier(str, enum.Enum):
    STARTER = "starter"
    PRO = "pro"
    ENTERPRISE = "enterprise"


class LicenseEventType(str, enum.Enum):
    REQUESTED = "requested"
    APPROVED = "approved"
    REVOKED = "revoked"
    ROTATED = "rotated"
    HEARTBEAT = "heartbeat"
    DENIED = "denied"
    BYOK_STORED = "byok_stored"
    BYOK_DELETED = "byok_deleted"


class License(Base):
    __tablename__ = "licenses"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id"),
        nullable=False,
    )
    customer_user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
    )

    jwt = Column(Text, nullable=False, default="")
    api_key_hash = Column(Text, nullable=False, default="")
    status = Column(Text, nullable=False, default=LicenseStatus.PENDING.value)

    inference_mode = Column(Text, nullable=False)
    inference_config = Column(JSONB, nullable=False, default=dict)

    features = Column(ARRAY(Text), nullable=False, default=list)
    tier = Column(Text, nullable=False)
    max_qps = Column(Integer, nullable=True)

    expires_at = Column(DateTime(timezone=True), nullable=False)
    grace_period_s = Column(Integer, nullable=False, default=3600)

    byok_secret_arn = Column(Text, nullable=True)
    customer_billing_id = Column(Text, nullable=True)
    monthly_request_quota = Column(BigInteger, nullable=True)
    byok_overage_pct = Column(Float, nullable=False, default=5.0)
    free_tier_daily_requests = Column(Integer, nullable=False, default=50)

    created_at = Column(
        DateTime(timezone=True), nullable=False, default=datetime.utcnow
    )
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )
    approved_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    last_used_at = Column(DateTime(timezone=True), nullable=True)
    last_heartbeat_at = Column(DateTime(timezone=True), nullable=True)

    business_profile = relationship("BusinessProfile")
    customer_user = relationship("User", foreign_keys=[customer_user_id])
    events = relationship(
        "LicenseEvent",
        back_populates="license",
        cascade="all, delete-orphan",
        order_by="LicenseEvent.created_at",
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','active','revoked','expired')",
            name="licenses_status_check",
        ),
        CheckConstraint(
            "tier IN ('starter','pro','enterprise')",
            name="licenses_tier_check",
        ),
        CheckConstraint(
            "inference_mode IN ('byo_keys','byo_cloud','hybrie_cloud')",
            name="licenses_inference_mode_check",
        ),
        Index("licenses_business_profile_idx", "business_profile_id"),
        Index("licenses_user_idx", "customer_user_id"),
        Index("licenses_status_idx", "status"),
        Index("licenses_api_key_hash_idx", "api_key_hash"),
    )


class LicenseEvent(Base):
    __tablename__ = "license_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    license_id = Column(
        UUID(as_uuid=True),
        ForeignKey("licenses.id", ondelete="CASCADE"),
        nullable=False,
    )
    event_type = Column(Text, nullable=False)
    actor_user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=True,
    )
    payload = Column(JSONB, nullable=False, default=dict)
    created_at = Column(
        DateTime(timezone=True), nullable=False, default=datetime.utcnow
    )

    license = relationship("License", back_populates="events")

    __table_args__ = (
        CheckConstraint(
            "event_type IN ('requested','approved','revoked','rotated','heartbeat','denied','byok_stored','byok_deleted')",
            name="license_events_event_type_check",
        ),
        Index("license_events_license_idx", "license_id"),
        Index("license_events_event_type_idx", "event_type"),
    )
