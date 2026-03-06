from datetime import datetime
import uuid

from sqlalchemy import Boolean, Column, DateTime, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID

from app.core.database import Base


class PlatformAIAccessSetting(Base):
    """
    Platform-level access controls for AI workspaces/workers/features.

    Scope values:
    - workspace
    - worker
    - feature
    """

    __tablename__ = "platform_ai_access_settings"
    __table_args__ = (
        UniqueConstraint("scope", "key", name="uq_platform_ai_access_scope_key"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    scope = Column(String, nullable=False, index=True)
    key = Column(String, nullable=False, index=True)
    enabled = Column(Boolean, default=True, nullable=False)
    is_preview = Column(Boolean, default=False, nullable=False)
    superadmin_only = Column(Boolean, default=False, nullable=False)
    business_admin_toggleable = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
