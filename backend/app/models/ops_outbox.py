from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import Column, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.core.database import Base


class OpsOutboxStatus(str, enum.Enum):
    PENDING = "pending"
    SENDING = "sending"
    DELIVERED = "delivered"
    FAILED = "failed"
    DEAD = "dead"


class OpsOutboxEvent(Base):
    """
    Durable outbox for EngineeringOps/GrowthOps/FinanceOps external sync actions.

    v1 usage: Linear sync-back events (comments/labels/state).
    """

    __tablename__ = "ops_outbox_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), nullable=True, index=True)

    provider = Column(String(32), nullable=False)  # linear | github | notion
    event_type = Column(String(64), nullable=False)
    payload = Column(JSONB, nullable=False, default=dict)
    dedupe_key = Column(String(256), nullable=False)

    status = Column(String(32), nullable=False, default=OpsOutboxStatus.PENDING.value)
    attempt_count = Column(Integer, nullable=False, default=0)
    last_error = Column(Text, nullable=True)
    last_attempt_at = Column(DateTime, nullable=True)
    next_attempt_at = Column(DateTime, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (UniqueConstraint("dedupe_key", name="uq_ops_outbox_events_dedupe_key"),)

