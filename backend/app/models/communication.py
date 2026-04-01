from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from app.core.config import settings
from app.core.database import Base


class CommunicationChannelState(Base):
    __tablename__ = "communication_channel_states"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    provider = Column(String(32), nullable=False, index=True)
    account_key = Column(String(255), nullable=False, index=True)
    state_encrypted = Column(Text, nullable=True)
    metadata_json = Column("metadata", JSONB, default=dict, nullable=False)
    status = Column(String(32), nullable=False, default="disconnected")
    connected_identity = Column(String(255), nullable=True)
    linked_at = Column(DateTime, nullable=True)
    disconnected_at = Column(DateTime, nullable=True)
    last_error = Column(Text, nullable=True)

    # User-level scoping (added for multi-user workspace support)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    ownership_scope = Column(String(16), nullable=False, default="workspace")

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        # Workspace-level: one entry per (provider, account_key) when user_id is NULL
        Index(
            "uq_communication_channel_states_provider_account_workspace",
            "provider",
            "account_key",
            unique=True,
            postgresql_where=text("user_id IS NULL"),
        ),
        # User-level: one entry per (provider, account_key, user_id)
        Index(
            "uq_communication_channel_states_provider_account_user",
            "provider",
            "account_key",
            "user_id",
            unique=True,
            postgresql_where=text("user_id IS NOT NULL"),
        ),
        Index(
            "ix_communication_channel_states_provider_status",
            "provider",
            "status",
        ),
        Index(
            "ix_communication_channel_states_business_user",
            "business_profile_id",
            "user_id",
        ),
    )


class CommunicationOAuthState(Base):
    __tablename__ = "communication_oauth_states"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    state = Column(String(128), nullable=False, unique=True, index=True)
    provider = Column(String(32), nullable=False, index=True)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_by = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    return_to = Column(String(1024), nullable=True)
    expires_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.utcnow()
        + timedelta(seconds=int(getattr(settings, "COMMUNICATION_OAUTH_STATE_TTL_SECONDS", 900) or 900)),
    )
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    business_profile = relationship("app.models.task.BusinessProfile")
    creator = relationship("app.models.user.User")

    __table_args__ = (
        Index(
            "ix_communication_oauth_states_provider_business_expires",
            "provider",
            "business_profile_id",
            "expires_at",
        ),
    )


class CommunicationRouteLink(Base):
    __tablename__ = "communication_route_links"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    provider = Column(String(32), nullable=False, index=True)
    account_id = Column(String(255), nullable=True, index=True)
    peer_id = Column(String(255), nullable=True, index=True)
    thread_id = Column(String(255), nullable=True, index=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    ops_domain = Column(String(32), nullable=True)  # finance_ops, growth_ops, engineering_ops
    agent_id = Column(String(128), nullable=True)
    contact_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_contacts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    priority = Column(Integer, nullable=False, default=0)
    enabled = Column(Boolean, nullable=False, default=True)
    metadata_json = Column("metadata", JSONB, default=dict, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    business_profile = relationship("app.models.task.BusinessProfile")
    user = relationship("app.models.user.User")
    contact = relationship("app.models.business_contact.BusinessContact")

    __table_args__ = (
        Index(
            "ix_communication_route_links_provider_business_enabled",
            "provider",
            "business_profile_id",
            "enabled",
        ),
        Index(
            "ix_communication_route_links_provider_match",
            "provider",
            "account_id",
            "peer_id",
            "thread_id",
        ),
        Index(
            "uq_communication_route_links_active_target",
            "provider",
            "business_profile_id",
            "account_id",
            "peer_id",
            "thread_id",
            unique=True,
            postgresql_where=text("enabled = true"),
        ),
    )


class SlackWorkspaceMember(Base):
    """Cached Slack workspace member — synced after OAuth install."""

    __tablename__ = "slack_workspace_members"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    team_id = Column(String(64), nullable=False, index=True)
    slack_user_id = Column(String(64), nullable=False, index=True)
    display_name = Column(String(255), nullable=True)
    real_name = Column(String(255), nullable=True)
    email = Column(String(320), nullable=True, index=True)
    is_bot = Column(Boolean, nullable=False, default=False)
    is_admin = Column(Boolean, nullable=False, default=False)
    is_deleted = Column(Boolean, nullable=False, default=False)
    avatar_url = Column(String(1024), nullable=True)
    timezone = Column(String(128), nullable=True)
    metadata_json = Column("metadata", JSONB, default=dict, nullable=False)
    synced_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        Index(
            "uq_slack_member_team_user",
            "business_profile_id",
            "team_id",
            "slack_user_id",
            unique=True,
        ),
        Index(
            "ix_slack_member_name_search",
            "business_profile_id",
            "team_id",
            "display_name",
        ),
    )
