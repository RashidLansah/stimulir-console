import enum
import uuid
from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from app.core.database import Base


class NotificationChannel(str, enum.Enum):
    APNS = "apns"
    EMAIL = "email"


class NotificationOutboxStatus(str, enum.Enum):
    PENDING = "pending"
    SENDING = "sending"
    SENT = "sent"
    FAILED = "failed"
    DEAD_LETTER = "dead_letter"
    SKIPPED = "skipped"


class NotificationDeliveryStatus(str, enum.Enum):
    SUCCESS = "success"
    FAILURE = "failure"
    SKIPPED = "skipped"


class NotificationEndpoint(Base):
    __tablename__ = "notification_endpoints"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=True)
    platform = Column(String, nullable=False)  # ios | macos | web
    channel = Column(String, nullable=False, default=NotificationChannel.APNS.value)
    token = Column(Text, nullable=False)
    environment = Column(String, nullable=False, default="production")  # sandbox | production
    endpoint_arn = Column(String, nullable=True)
    endpoint_metadata = Column("metadata", JSONB, default={})
    is_active = Column(Boolean, default=True)
    last_seen_at = Column(DateTime, nullable=True)
    last_error = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user = relationship("User")
    business_profile = relationship("BusinessProfile")

    __table_args__ = (
        UniqueConstraint("user_id", "channel", "token", name="uq_notification_endpoint_user_channel_token"),
    )


class NotificationPreference(Base):
    __tablename__ = "notification_preferences"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, unique=True)
    push_enabled = Column(Boolean, default=True)
    email_fallback_enabled = Column(Boolean, default=True)
    quiet_hours = Column(JSONB, default={})
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user = relationship("User")


class NotificationOutbox(Base):
    __tablename__ = "notification_outbox"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    notification_id = Column(UUID(as_uuid=True), ForeignKey("notifications.id"), nullable=False)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    endpoint_id = Column(UUID(as_uuid=True), ForeignKey("notification_endpoints.id"), nullable=True)
    channel = Column(String, nullable=False)
    status = Column(String, nullable=False, default=NotificationOutboxStatus.PENDING.value)
    dedupe_key = Column(String, nullable=False, unique=True)
    payload = Column(JSONB, default={})
    attempt_count = Column(Integer, default=0)
    max_attempts = Column(Integer, default=6)
    next_attempt_at = Column(DateTime, default=datetime.utcnow)
    last_error = Column(Text, nullable=True)
    sent_at = Column(DateTime, nullable=True)
    dead_lettered_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    notification = relationship("Notification")
    user = relationship("User")
    endpoint = relationship("NotificationEndpoint")
    attempts = relationship("NotificationDeliveryAttempt", back_populates="outbox", cascade="all, delete-orphan")


class NotificationDeliveryAttempt(Base):
    __tablename__ = "notification_delivery_attempts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    outbox_id = Column(UUID(as_uuid=True), ForeignKey("notification_outbox.id"), nullable=False)
    notification_id = Column(UUID(as_uuid=True), ForeignKey("notifications.id"), nullable=False)
    endpoint_id = Column(UUID(as_uuid=True), ForeignKey("notification_endpoints.id"), nullable=True)
    channel = Column(String, nullable=False)
    attempt_number = Column(Integer, nullable=False, default=1)
    status = Column(String, nullable=False)
    provider_message_id = Column(String, nullable=True)
    provider_response = Column(JSONB, default={})
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    outbox = relationship("NotificationOutbox", back_populates="attempts")
    notification = relationship("Notification")
    endpoint = relationship("NotificationEndpoint")
