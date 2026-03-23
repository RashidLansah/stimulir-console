from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.core.database import Base


class CapabilityInvocation(Base):
    __tablename__ = "capability_invocations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    capability_key = Column(String, nullable=False, index=True)
    scope = Column(JSONB, default=dict, nullable=False)
    args = Column(JSONB, default=dict, nullable=False)
    status = Column(String, nullable=False, default="pending")
    result = Column(JSONB, default=dict, nullable=False)
    resume_token = Column(String, nullable=True, unique=True, index=True)
    ui_state = Column(JSONB, default=dict, nullable=False)
    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True, index=True)
    confirmed_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    error = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    # Chain tracking
    parent_invocation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("capability_invocations.id"),
        nullable=True,
        index=True,
    )
    chain_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    step_number = Column(Integer, nullable=False, default=0)
