from __future__ import annotations

import enum
import uuid
from datetime import datetime, timedelta

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from app.core.config import settings
from app.core.database import Base
from app.models.integration import ConnectionStatus


class FinanceOAuthProvider(str, enum.Enum):
    ATTIO = "attio"
    STRIPE = "stripe"


class FinanceOAuthState(Base):
    __tablename__ = "finance_oauth_states"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    state = Column(String(128), nullable=False, unique=True, index=True)
    provider = Column(String(32), nullable=False)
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
    redirect_uri = Column(String(1024), nullable=True)
    expires_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.utcnow()
        + timedelta(seconds=int(getattr(settings, "FINANCE_OAUTH_STATE_TTL_SECONDS", 900) or 900)),
    )
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    business_profile = relationship("app.models.task.BusinessProfile")
    creator = relationship("app.models.user.User")

    __table_args__ = (
        Index(
            "ix_finance_oauth_states_provider_business_expires",
            "provider",
            "business_profile_id",
            "expires_at",
        ),
    )


class FinanceOAuthConnection(Base):
    __tablename__ = "finance_oauth_connections"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    provider = Column(String(32), nullable=False)
    status = Column(String(32), nullable=False, default=ConnectionStatus.ACTIVE.value)
    enabled = Column(Boolean, default=True, nullable=False)
    scopes = Column(JSONB, default=list, nullable=False)

    owner_user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    external_account_id = Column(String(255), nullable=True)
    external_account_name = Column(String(255), nullable=True)
    external_workspace_id = Column(String(255), nullable=True)
    external_workspace_name = Column(String(255), nullable=True)
    is_livemode = Column(Boolean, nullable=True)

    secret_name = Column(String(512), nullable=True)
    secret_arn = Column(String(512), nullable=True)
    token_data_encrypted = Column(Text, nullable=True)

    access_token_expires_at = Column(DateTime, nullable=True)
    refresh_token_expires_at = Column(DateTime, nullable=True)
    last_validated_at = Column(DateTime, nullable=True)
    last_error = Column(Text, nullable=True)
    metadata_json = Column("metadata", JSONB, default=dict, nullable=False)

    connected_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    disconnected_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    business_profile = relationship("app.models.task.BusinessProfile")
    owner_user = relationship("app.models.user.User", foreign_keys=[owner_user_id])

    __table_args__ = (
        Index(
            "uq_finance_oauth_connection_active_provider",
            "business_profile_id",
            "provider",
            unique=True,
            postgresql_where=text("status <> 'disconnected'"),
        ),
        Index(
            "ix_finance_oauth_connections_provider_status_updated",
            "provider",
            "status",
            "updated_at",
        ),
    )
