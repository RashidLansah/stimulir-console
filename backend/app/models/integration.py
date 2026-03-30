from sqlalchemy import Column, String, Integer, DateTime, ForeignKey, Boolean, Text, JSON, Index, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import deferred, relationship
from app.core.database import Base
import uuid
from datetime import datetime
import enum


# =============================================================================
# ENUMS
# =============================================================================

class IntegrationProvider(str, enum.Enum):
    XERO = "xero"
    QUICKBOOKS = "quickbooks"
    FREE_AGENT = "free_agent"
    TRUELAYER = "truelayer"
    PLAID = "plaid"


class ConnectionSource(str, enum.Enum):
    LEGACY = "legacy"
    ACCOUNTINGCLI = "accountingcli"
    TRUELAYER = "truelayer"
    PLAID = "plaid"


class ConnectionStatus(str, enum.Enum):
    ACTIVE = "active"
    EXPIRED = "expired"
    ERROR = "error"
    DISCONNECTED = "disconnected"


class SyncStatus(str, enum.Enum):
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    PARTIAL = "partial"


class SyncTrigger(str, enum.Enum):
    WEBHOOK = "webhook"
    SCHEDULE = "schedule"
    MANUAL = "manual"
    ADMIN = "admin"


class AlertType(str, enum.Enum):
    SYNC_FAILED = "sync_failed"
    CONNECTION_EXPIRED = "connection_expired"
    DATA_STALE = "data_stale"
    RATE_LIMIT = "rate_limit"
    ANOMALY = "anomaly"


class AlertSeverity(str, enum.Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class AlertStatus(str, enum.Enum):
    ACTIVE = "active"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"


# =============================================================================
# PLATFORM INTEGRATION SETTINGS
# =============================================================================


class PlatformIntegrationSetting(Base):
    """
    Workspace-wide provider switch controlled by Overlord admin.
    Missing rows are resolved via provider defaults in API/service layers.
    """

    __tablename__ = "platform_integration_settings"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    provider = Column(String, nullable=False, unique=True, index=True)
    enabled = Column(Boolean, default=True, nullable=False)
    is_preview = Column(Boolean, default=False, nullable=False)
    superadmin_only = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


# =============================================================================
# INTEGRATION CONNECTION
# =============================================================================

class IntegrationConnection(Base):
    """
    Stores OAuth connections to accounting providers.
    This table stores historical legacy connections as well as current
    accountingcli-sourced connections.

    User-scoped semantics: each user can have at most one active credential per
    (business_profile_id, provider). Historical/disconnected rows are retained.
    """
    __tablename__ = "integration_connections"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False)

    # Provider identifiers
    provider = Column(String, nullable=False)  # "xero", "quickbooks", "free_agent"
    connection_id = Column(String, nullable=False, unique=True)
    # Some legacy databases do not yet have this column. Keep it deferred so
    # read paths that load IntegrationConnection rows do not fail by selecting it.
    _source = deferred(Column("source", String, nullable=True))

    # Multi-tenant support (e.g., Xero organizations)
    tenant_id = Column(String, nullable=True)
    tenant_name = Column(String, nullable=True)

    # Status tracking
    status = Column(String, default=ConnectionStatus.ACTIVE.value)
    error_message = Column(Text, nullable=True)
    error_code = Column(String, nullable=True)

    # Connection metadata
    connected_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    connected_at = Column(DateTime, default=datetime.utcnow)
    disconnected_at = Column(DateTime, nullable=True)
    disconnected_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)

    # Sync configuration
    enabled = Column(Boolean, default=True, nullable=False)
    last_sync_at = Column(DateTime, nullable=True)
    sync_frequency = Column(String, default="realtime")  # realtime, hourly, daily
    enabled_syncs = Column(JSON, default=["bank-transactions"])

    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    business_profile = relationship("BusinessProfile", back_populates="integration_connections")
    connected_by_user = relationship("User", foreign_keys=[connected_by])
    disconnected_by_user = relationship("User", foreign_keys=[disconnected_by])
    sync_telemetry = relationship("SyncTelemetry", back_populates="connection", cascade="all, delete-orphan")
    alerts = relationship("IntegrationAlert", back_populates="connection", cascade="all, delete-orphan")
    tasks = relationship("Task", back_populates="source_connection")
    open_banking_connection = relationship(
        "OpenBankingConnection",
        back_populates="integration_connection",
        cascade="all, delete-orphan",
        uselist=False,
    )

    __table_args__ = (
        Index(
            "uq_integration_connection_active_owner_provider",
            "business_profile_id",
            "provider",
            "connected_by",
            unique=True,
            postgresql_where=text("status <> 'disconnected' AND provider NOT IN ('truelayer','plaid')"),
        ),
    )

    @property
    def source(self) -> str:
        """Connection source, falling back to legacy connection_id prefixes."""
        # Access __dict__ directly so deferred column load is not triggered on
        # deployments where the `source` column does not exist yet.
        raw = str(self.__dict__.get("_source", "") or "").strip().lower()
        if raw:
            if raw == "tool_accounting":
                return ConnectionSource.ACCOUNTINGCLI.value
            if raw not in {
                ConnectionSource.ACCOUNTINGCLI.value,
                ConnectionSource.TRUELAYER.value,
                ConnectionSource.PLAID.value,
            }:
                return ConnectionSource.LEGACY.value
            return raw
        if (self.connection_id or "").startswith(("accountingcli:", "tool_accounting:")):
            return ConnectionSource.ACCOUNTINGCLI.value
        if (self.connection_id or "").startswith("truelayer:"):
            return ConnectionSource.TRUELAYER.value
        if (self.connection_id or "").startswith("plaid:"):
            return ConnectionSource.PLAID.value
        return ConnectionSource.LEGACY.value

    @source.setter
    def source(self, value: str) -> None:
        self.__dict__["_source"] = value


# =============================================================================
# SYNC TELEMETRY
# =============================================================================

class SyncTelemetry(Base):
    """
    Logs each data synchronization run with metrics for monitoring and debugging.
    """
    __tablename__ = "sync_telemetry"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    connection_id = Column(UUID(as_uuid=True), ForeignKey("integration_connections.id"), nullable=False)

    # Sync details
    sync_type = Column(String, nullable=False)  # "bank-transactions", "invoices", etc.
    legacy_sync_id = Column("nango_sync_id", String, nullable=True)  # Historical webhook sync identifier

    # Status
    status = Column(String, nullable=False, default=SyncStatus.RUNNING.value)
    error_message = Column(Text, nullable=True)
    error_code = Column(String, nullable=True)

    # Timing
    started_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)
    duration_ms = Column(Integer, nullable=True)

    # Record counts
    records_added = Column(Integer, default=0)
    records_updated = Column(Integer, default=0)
    records_deleted = Column(Integer, default=0)

    # Trigger info
    triggered_by = Column(String, nullable=False, default=SyncTrigger.WEBHOOK.value)
    triggered_by_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)

    # Relationships
    connection = relationship("IntegrationConnection", back_populates="sync_telemetry")
    triggered_by_user = relationship("User", foreign_keys=[triggered_by_user_id])


# =============================================================================
# INTEGRATION AUDIT LOG
# =============================================================================

class IntegrationAuditLog(Base):
    """
    Audit trail for all integration-related actions.
    Tracks who connected, disconnected, triggered syncs, accessed data, etc.
    """
    __tablename__ = "integration_audit_logs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False)

    # Actor
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)  # Null for system events
    is_admin_action = Column(Boolean, default=False)

    # Action details
    action = Column(String, nullable=False)
    # Actions: connected, disconnected, sync_triggered, sync_failed,
    #          data_accessed, settings_changed, admin_resync, admin_disconnect

    provider = Column(String, nullable=True)  # xero, quickbooks, free_agent
    connection_id = Column(UUID(as_uuid=True), ForeignKey("integration_connections.id", ondelete="SET NULL"), nullable=True)

    # Additional context
    details = Column(JSON, default={})  # Action-specific data

    # Request metadata
    ip_address = Column(String, nullable=True)
    user_agent = Column(String, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)

    # Relationships
    business_profile = relationship("BusinessProfile")
    user = relationship("User", foreign_keys=[user_id])


# =============================================================================
# INTEGRATION ALERT
# =============================================================================

class IntegrationAlert(Base):
    """
    Alerts for integration issues: sync failures, expired connections, stale data.
    Supports acknowledgment and auto-resolution workflows.
    """
    __tablename__ = "integration_alerts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False)
    connection_id = Column(UUID(as_uuid=True), ForeignKey("integration_connections.id", ondelete="SET NULL"), nullable=True)

    # Alert details
    alert_type = Column(String, nullable=False)
    # Types: sync_failed, connection_expired, data_stale, rate_limit, anomaly

    severity = Column(String, nullable=False, default=AlertSeverity.WARNING.value)
    title = Column(String, nullable=False)
    message = Column(Text, nullable=False)

    # Status tracking
    status = Column(String, default=AlertStatus.ACTIVE.value)
    acknowledged_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    acknowledged_at = Column(DateTime, nullable=True)
    resolved_at = Column(DateTime, nullable=True)
    resolved_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    resolution_note = Column(Text, nullable=True)

    # Auto-resolution
    auto_resolve_on_success = Column(Boolean, default=True)

    created_at = Column(DateTime, default=datetime.utcnow)

    # Relationships
    business_profile = relationship("BusinessProfile")
    connection = relationship("IntegrationConnection", back_populates="alerts")
    acknowledged_by_user = relationship("User", foreign_keys=[acknowledged_by])
    resolved_by_user = relationship("User", foreign_keys=[resolved_by])
