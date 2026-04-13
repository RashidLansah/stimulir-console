from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, Index, String, Float
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.core.database import Base


class DeviceRole(str, enum.Enum):
    DESKTOP = "desktop"
    MOBILE = "mobile"
    CLOUD = "cloud"


class Device(Base):
    __tablename__ = "devices"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    business_profile_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    peer_id = Column(String(128), nullable=False, unique=True)
    hostname = Column(String(255), nullable=True)
    role = Column(String(32), nullable=False, default=DeviceRole.DESKTOP.value)
    endpoint_id = Column(String(128), nullable=True)
    active = Column(Boolean, nullable=False, default=True)

    # Capabilities snapshot from the device
    has_gpu = Column(Boolean, nullable=False, default=False)
    has_d2l_bridge = Column(Boolean, nullable=False, default=False)
    has_embedded_llm = Column(Boolean, nullable=False, default=False)
    total_memory_gb = Column(Float, nullable=True)

    capabilities_json = Column(JSONB, nullable=True)

    last_seen_at = Column(DateTime, nullable=True)
    registered_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        Index("ix_devices_user_active", "user_id", "active"),
        Index("ix_devices_peer_id", "peer_id", unique=True),
    )
