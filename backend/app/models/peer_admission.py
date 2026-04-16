from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.core.database import Base


class PeerAdmissionStatus(str, enum.Enum):
    REQUESTED = "requested"
    ADMITTED = "admitted"
    REJECTED = "rejected"
    REVOKED = "revoked"


class PeerAdmissionComputeProfile(str, enum.Enum):
    OVERFLOW_INFERENCE = "overflow_inference"
    ADAPTER_GENERATION = "adapter_generation"
    HYBRID_COMPUTE = "hybrid_compute"


class PeerAdmission(Base):
    __tablename__ = "peer_admissions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    device_id = Column(UUID(as_uuid=True), ForeignKey("devices.id"), nullable=True)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False)
    requested_by_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    approved_by_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)

    peer_id = Column(String(128), nullable=False)
    peer_label = Column(String(255), nullable=False)
    peer_role = Column(String(32), nullable=False, default="desktop")
    compute_profile = Column(
        String(64),
        nullable=False,
        default=PeerAdmissionComputeProfile.OVERFLOW_INFERENCE.value,
    )
    status = Column(
        String(32),
        nullable=False,
        default=PeerAdmissionStatus.REQUESTED.value,
    )
    note = Column(Text, nullable=True)
    deep_link_path = Column(String(512), nullable=True)
    allow_inference_execution = Column(Boolean, nullable=False, default=True)
    allow_adapter_generation = Column(Boolean, nullable=False, default=False)
    allow_adapter_mount_access = Column(Boolean, nullable=False, default=False)
    allow_reciprocal_compute = Column(Boolean, nullable=False, default=False)

    requested_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    reviewed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    device = relationship("Device")
    business_profile = relationship("BusinessProfile")
    requested_by_user = relationship("User", foreign_keys=[requested_by_user_id])
    approved_by_user = relationship("User", foreign_keys=[approved_by_user_id])

    __table_args__ = (
        UniqueConstraint(
            "business_profile_id",
            "peer_id",
            name="uq_peer_admissions_profile_peer",
        ),
        Index("ix_peer_admissions_business_profile_status", "business_profile_id", "status"),
        Index("ix_peer_admissions_device_id", "device_id"),
        Index("ix_peer_admissions_peer_id", "peer_id"),
    )
