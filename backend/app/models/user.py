from sqlalchemy import Column, String, DateTime, ForeignKey, Boolean, JSON, Enum as SQLEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from app.core.database import Base
import uuid
from datetime import datetime
import enum

class UserRole(str, enum.Enum):
    OWNER = "owner"           # Business owner, full control
    ACCOUNTANT = "accountant"  # Can manage multiple businesses, verify tasks
    STAFF = "staff"           # Employee, can provide context, limited verify
    VIEWER = "viewer"         # Read-only access

class User(Base):
    __tablename__ = "users"

    id = Column(UUID(as_uuid=True), primary_key=True)  # Matches Supabase Auth ID
    email = Column(String, nullable=False, unique=True)
    full_name = Column(String, nullable=True)
    avatar_url = Column(String, nullable=True)  # Cached avatar URL (Supabase Storage)
    original_avatar_url = Column(String, nullable=True)  # Original URL from OAuth provider
    avatar_synced_at = Column(DateTime, nullable=True)  # When avatar was last cached
    is_superadmin = Column(Boolean, default=False)  # Global Stimulir admin

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    memberships = relationship("ProfileMember", back_populates="user", cascade="all, delete-orphan")

class ProfileMember(Base):
    __tablename__ = "profile_members"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    role = Column(String, default=UserRole.STAFF.value)
    
    # Granular permissions (stored as JSON for flexibility)
    # e.g., {"tasks": "write", "profiles": "read", "users": "none"}
    permissions = Column(JSON, default={})
    
    joined_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="memberships")
    profile = relationship("BusinessProfile", back_populates="members")
