from sqlalchemy import Column, String, DateTime, ForeignKey, Integer, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from app.core.database import Base
import uuid


class UserFeatureProficiency(Base):
    __tablename__ = "user_feature_proficiency"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False)
    feature_key = Column(String(100), nullable=False)
    completions = Column(Integer, default=0, nullable=False)
    last_completed_at = Column(DateTime(timezone=True), nullable=True)
    tutor_shown_count = Column(Integer, default=0, nullable=False)
    tutor_followed_count = Column(Integer, default=0, nullable=False)
    tutor_dismissed_count = Column(Integer, default=0, nullable=False)
    last_tutor_shown_at = Column(DateTime(timezone=True), nullable=True)
    registry_version = Column(Integer, default=1, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("user_id", "business_profile_id", "feature_key", name="uq_user_profile_feature"),
    )
