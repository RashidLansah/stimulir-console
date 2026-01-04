"""
Browser Context Request and Response models for extension context provision.

This is different from the manual context_requests - this is specifically for
the browser extension to provide cookies, localStorage, tabs, and history
for browser-use task execution.

Flow:
1. Backend worker leases a browser-mode task
2. Backend creates a BrowserContextRequest specifying domains needed
3. Extension polls for pending requests
4. Extension extracts scoped context and encrypts it
5. Extension provides context via /provide endpoint
6. Backend decrypts and uses for browser-use execution
"""
import uuid
from datetime import datetime
from sqlalchemy import Column, String, Text, DateTime, ForeignKey, JSON, Integer
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from app.core.database import Base
import enum


class BrowserContextRequestStatus(str, enum.Enum):
    """Status of a browser context request"""
    PENDING = "pending"        # Awaiting extension to provide context
    PROVIDED = "provided"      # Extension has provided context
    DECLINED = "declined"      # Extension/user declined to provide context
    EXPIRED = "expired"        # Request timed out
    NEEDS_REAUTH = "needs_reauth"  # Auth failed, needs user to re-authenticate


class BrowserContextRequest(Base):
    """
    A request for browser context from the extension.
    Created by backend worker when executing a browser-mode task.
    """
    __tablename__ = "browser_context_requests"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    task_id = Column(UUID(as_uuid=True), ForeignKey("tasks.id"), nullable=False)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False)

    # What context is being requested
    domains = Column(JSON, nullable=False, default=[])  # e.g., [".google.com", ".slack.com"]
    storage_types = Column(JSON, nullable=False, default=["cookies", "localStorage"])  # cookies, localStorage, tabs, history

    # Status
    status = Column(String, default=BrowserContextRequestStatus.PENDING.value)
    decline_reason = Column(String, nullable=True)  # Reason if declined

    # Encryption (RSA keypair per request)
    public_key = Column(Text, nullable=True)  # RSA public key PEM (sent to extension)
    private_key_encrypted = Column(Text, nullable=True)  # RSA private key encrypted with server key

    # Context data (encrypted by extension with public key)
    encrypted_context = Column(JSON, nullable=True)  # Encrypted cookies, localStorage, etc.

    # Metadata
    context_metadata = Column(JSON, default={})  # tabs, history, etc. (not sensitive)

    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=True)  # Request expiry (default 5 min)
    provided_at = Column(DateTime, nullable=True)

    # Relationships
    task = relationship("Task", back_populates="browser_context_requests")
    business_profile = relationship("BusinessProfile")


class BrowserContextAuditLog(Base):
    """
    Audit trail for browser context extractions.
    Tracks each time the extension provides or declines context.
    """
    __tablename__ = "browser_context_audit_logs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False)
    request_id = Column(UUID(as_uuid=True), ForeignKey("browser_context_requests.id"), nullable=False)
    task_id = Column(UUID(as_uuid=True), ForeignKey("tasks.id"), nullable=False)

    # Action: context_provided, context_declined, context_expired
    action = Column(String, nullable=False)

    # Context stats (no sensitive data, just counts)
    domains = Column(JSON, default=[])
    cookie_count = Column(Integer, default=0)
    local_storage_count = Column(Integer, default=0)
    history_count = Column(Integer, default=0)
    tab_count = Column(Integer, default=0)

    # Decline reason if action is context_declined
    decline_reason = Column(String, nullable=True)

    # Request metadata for security audit
    ip_address = Column(String, nullable=True)
    user_agent = Column(String, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)

    # Relationships
    browser_context_request = relationship("BrowserContextRequest")
    business_profile = relationship("BusinessProfile")
