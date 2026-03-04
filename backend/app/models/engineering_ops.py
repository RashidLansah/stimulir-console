from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from app.core.database import Base


class EngineeringIntegrationConfig(Base):
    __tablename__ = "engineering_integration_configs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id", ondelete="CASCADE"), nullable=False, index=True)

    provider = Column(String(32), nullable=False)  # github_mcp | linear_mcp | notion_mcp
    enabled = Column(Boolean, default=False, nullable=False)

    auth_type = Column(String(16), default="token", nullable=False)
    token_encrypted = Column(Text, nullable=True)

    config = Column(JSONB, default=dict, nullable=False)

    last_validated_at = Column(DateTime, nullable=True)
    last_error = Column(Text, nullable=True)

    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    owner_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    business_profile = relationship("app.models.task.BusinessProfile")
    creator = relationship("app.models.user.User", foreign_keys=[created_by])
    owner_user = relationship("app.models.user.User", foreign_keys=[owner_user_id])

    __table_args__ = (
        UniqueConstraint(
            "business_profile_id",
            "provider",
            "owner_user_id",
            name="uq_engineering_integration_config_business_provider_owner",
        ),
    )


class LinearIssue(Base):
    __tablename__ = "linear_issues"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id", ondelete="CASCADE"), nullable=False, index=True)

    linear_issue_id = Column(String(128), nullable=False)
    identifier = Column(String(64), nullable=False)
    title = Column(Text, nullable=False)
    description = Column(Text, nullable=True)
    url = Column(Text, nullable=False)

    state = Column(String(128), nullable=True)
    state_type = Column(String(64), nullable=True)
    priority = Column(Integer, nullable=True)

    team_id = Column(String(128), nullable=True)
    team_name = Column(String(256), nullable=True)
    project_id = Column(String(128), nullable=True)
    project_name = Column(String(256), nullable=True)

    assignee_id = Column(String(128), nullable=True)
    assignee_name = Column(String(256), nullable=True)

    pm_id = Column(String(128), nullable=True)
    pm_name = Column(String(256), nullable=True)

    labels = Column(JSONB, default=list, nullable=False)

    created_at_remote = Column(DateTime, nullable=True)
    updated_at_remote = Column(DateTime, nullable=True)
    last_synced_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    business_profile = relationship("app.models.task.BusinessProfile")

    __table_args__ = (
        UniqueConstraint("business_profile_id", "linear_issue_id", name="uq_linear_issue_business_issue"),
        Index("ix_linear_issues_business_updated_remote", "business_profile_id", "updated_at_remote"),
    )


class LinearSyncState(Base):
    __tablename__ = "linear_sync_state"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id", ondelete="CASCADE"), nullable=False, index=True)
    provider = Column(String(32), nullable=False, default="linear_mcp")

    watermark_updated_at = Column(DateTime, nullable=True)
    cursor = Column(String(256), nullable=True)

    last_run_at = Column(DateTime, nullable=True)
    last_error = Column(Text, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    business_profile = relationship("app.models.task.BusinessProfile")

    __table_args__ = (
        UniqueConstraint("business_profile_id", "provider", name="uq_linear_sync_state_business_provider"),
    )


class EngineeringOpsLink(Base):
    __tablename__ = "engineering_ops_links"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id", ondelete="CASCADE"), nullable=False, index=True)
    task_id = Column(UUID(as_uuid=True), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True)

    provider = Column(String(32), nullable=False)  # linear | github
    external_id = Column(String(256), nullable=False)
    external_type = Column(String(32), nullable=True)  # issue | pr | comment | unknown
    external_url = Column(Text, nullable=True)
    external_updated_at = Column(DateTime, nullable=True)
    # SQLAlchemy Declarative reserves attribute name "metadata"; use a distinct
    # python attribute while keeping the column name as "metadata".
    link_metadata = Column("metadata", JSONB, default=dict, nullable=False)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    business_profile = relationship("app.models.task.BusinessProfile")
    task = relationship("app.models.task.Task")

    __table_args__ = (
        UniqueConstraint("business_profile_id", "provider", "external_id", name="uq_engineering_ops_link_business_provider_external"),
    )


class EngineeringSandboxSession(Base):
    __tablename__ = "engineering_sandbox_sessions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id", ondelete="CASCADE"), nullable=False, index=True)
    chat_session_id = Column(String(128), nullable=False, index=True)
    sandbox_session_id = Column(String(128), nullable=False, index=True)

    last_used_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    user = relationship("app.models.user.User")
    business_profile = relationship("app.models.task.BusinessProfile")

    __table_args__ = (
        UniqueConstraint("user_id", "business_profile_id", "chat_session_id", name="uq_engineering_sandbox_session_user_business_chat"),
    )
