from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text, JSON, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.core.config import settings
from app.core.database import Base


class OpenBankingConnection(Base):
    __tablename__ = "open_banking_connections"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    integration_connection_id = Column(
        UUID(as_uuid=True),
        ForeignKey("integration_connections.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    consent_owner_user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Provider discriminator: "truelayer" (default for backward compat) or "plaid".
    provider = Column(String(50), nullable=False, default="truelayer", server_default="truelayer")

    environment = Column(String(16), nullable=False, default="sandbox")

    # --- TrueLayer-specific columns (remain populated only when provider == "truelayer") ---
    truelayer_credentials_id = Column(String(128), nullable=True, unique=True, index=True)
    credentials_status = Column(String(64), nullable=True)
    consent_expires_at = Column(DateTime, nullable=True)
    access_token_expires_at = Column(DateTime, nullable=True)
    access_token_encrypted = Column(Text, nullable=False)
    refresh_token_encrypted = Column(Text, nullable=True)

    # --- Plaid-specific columns (populated only when provider == "plaid") ---
    plaid_item_id = Column(String(255), nullable=True, unique=True, index=True)
    plaid_cursor = Column(Text, nullable=True)

    # --- Shared columns ---
    provider_id = Column(String(128), nullable=True)
    provider_display_name = Column(String(255), nullable=True)
    connected_account_count = Column(Integer, nullable=False, default=0)
    metadata_json = Column("metadata", JSON, nullable=False, default={})

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    integration_connection = relationship("IntegrationConnection", back_populates="open_banking_connection")
    business_profile = relationship("BusinessProfile")
    consent_owner = relationship("User", foreign_keys=[consent_owner_user_id])


class OpenBankingOAuthState(Base):
    __tablename__ = "open_banking_oauth_states"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    state = Column(String(128), nullable=False, unique=True, index=True)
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
    frontend_redirect_uri = Column(Text, nullable=True)
    flow_type = Column(String(32), nullable=False, default="connect")
    integration_connection_id = Column(
        UUID(as_uuid=True),
        ForeignKey("integration_connections.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    expires_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.utcnow()
        + timedelta(seconds=int(getattr(settings, "TRUELAYER_OAUTH_STATE_TTL_SECONDS", 900) or 900)),
    )
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    business_profile = relationship("BusinessProfile")
    creator = relationship("User", foreign_keys=[created_by])
    integration_connection = relationship("IntegrationConnection", foreign_keys=[integration_connection_id])

    __table_args__ = (
        Index(
            "ix_open_banking_oauth_states_business_expires",
            "business_profile_id",
            "expires_at",
        ),
    )
