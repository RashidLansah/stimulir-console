from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.core.database import Base


class SkillExecution(Base):
    """Tracks every skill activation and its outcome for the feedback loop."""

    __tablename__ = "skill_executions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id"),
        nullable=False,
        index=True,
    )

    # Skill match context
    skill_id = Column(String, nullable=False, index=True)
    skill_version = Column(String, nullable=True)
    match_tier = Column(String, nullable=True)  # keyword, tfidf, semantic, forced
    match_score = Column(Float, nullable=True)
    user_message = Column(Text, nullable=True)
    ops_domain = Column(String, nullable=True)

    # Execution context
    capability_keys = Column(JSONB, default=list, nullable=False)  # tool_intents produced
    invocation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("capability_invocations.id"),
        nullable=True,
        index=True,
    )
    chat_session_id = Column(String, nullable=True)

    # Outcome
    outcome = Column(String, nullable=False, default="pending")
    # pending | completed | failed | corrected | no_tool_intent | dismissed | superseded | abandoned | backfill_unresolved
    user_corrected = Column(Boolean, nullable=False, default=False)
    correction_diff = Column(JSONB, nullable=True)  # {field: {before, after}} from draftValues
    execution_time_ms = Column(Integer, nullable=True)

    # Reflection pipeline
    reflection_status = Column(String, nullable=False, default="pending")
    # pending | reflected | evolved
    reflection_result = Column(JSONB, nullable=True)
    reflected_at = Column(DateTime, nullable=True)

    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )
