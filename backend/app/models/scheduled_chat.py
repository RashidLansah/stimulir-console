from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.core.database import Base


class ScheduledChat(Base):
    """A recurring schedule that replays a chat prompt at a cron interval."""

    __tablename__ = "scheduled_chats"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id"),
        nullable=False,
        index=True,
    )
    created_by = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
        index=True,
    )

    # What to run
    prompt = Column(Text, nullable=False)
    description = Column(String, nullable=True)
    skill_hint = Column(String, nullable=True)
    capability_chain = Column(JSONB, default=list, nullable=False)
    domain = Column(String, nullable=True)

    # When to run
    cron_expression = Column(String, nullable=False)
    timezone = Column(String, nullable=False, default="UTC")

    # State
    enabled = Column(Boolean, nullable=False, default=True)
    run_count = Column(Integer, nullable=False, default=0)
    last_run_at = Column(DateTime, nullable=True)
    last_run_status = Column(String, nullable=True)
    last_run_result = Column(JSONB, default=dict, nullable=True)
    next_run_at = Column(DateTime, nullable=True, index=True)

    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )
