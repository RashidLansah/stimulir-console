from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import Column, DateTime, ForeignKey, Index, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.core.config import settings
from app.core.database import Base


class EngineeringOAuthState(Base):
    """
    Short-lived OAuth state tracker for EngineeringOps integrations.

    This lets non-devs connect GitHub/Linear/Notion via OAuth without pasting tokens.
    """

    __tablename__ = "engineering_oauth_states"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    state = Column(String(128), nullable=False, unique=True, index=True)

    provider = Column(String(32), nullable=False)  # github_mcp | linear_mcp | notion_mcp | anthropic | openai_codex
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)

    expires_at = Column(DateTime, nullable=False, default=lambda: datetime.utcnow() + timedelta(seconds=int(getattr(settings, "ENGINEERING_OAUTH_STATE_TTL_SECONDS", 900) or 900)))

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    business_profile = relationship("app.models.task.BusinessProfile")
    creator = relationship("app.models.user.User")

    __table_args__ = (
        Index("ix_engineering_oauth_states_provider_business_expires", "provider", "business_profile_id", "expires_at"),
    )
