"""
Webhook Handlers

Handles incoming webhooks from external services:
- Nango: Sync events, auth events, connection events
"""

from fastapi import APIRouter, Depends, HTTPException, status, Request, Header
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from typing import Optional, Dict, Any
from datetime import datetime
import hmac
import hashlib
import json
import logging

from app.core.database import get_db
from app.core.config import settings
from app.models.integration import (
    NangoConnection,
    SyncTelemetry,
    IntegrationAuditLog,
    IntegrationAlert,
    ConnectionStatus,
    SyncStatus,
    SyncTrigger,
    AlertType,
    AlertSeverity,
    AlertStatus
)

logger = logging.getLogger(__name__)

router = APIRouter()


# =============================================================================
# WEBHOOK SIGNATURE VERIFICATION
# =============================================================================

def verify_nango_signature(payload: bytes, signature: str, secret: str) -> bool:
    """
    Verify Nango webhook signature.
    
    Nango signs webhooks using HMAC-SHA256.
    """
    if not secret:
        logger.warning("NANGO_WEBHOOK_SECRET not configured, skipping signature verification")
        return True
    
    expected = hmac.new(
        secret.encode(),
        payload,
        hashlib.sha256
    ).hexdigest()
    
    return hmac.compare_digest(expected, signature)


# =============================================================================
# NANGO WEBHOOKS
# =============================================================================

@router.post("/nango")
async def handle_nango_webhook(
    request: Request,
    x_nango_signature: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db)
):
    """
    Handle Nango webhook events.
    
    Event types:
    - sync: Sync completed/failed
    - auth: Token refresh events
    - connection: Connection created/deleted
    
    Webhook payload structure:
    {
        "type": "sync" | "auth" | "connection",
        "connectionId": "...",
        "providerConfigKey": "xero",
        "success": true | false,
        "error": { "type": "...", "description": "..." },
        ...
    }
    """
    # Get raw body for signature verification
    body = await request.body()
    
    # Verify signature if secret is configured
    if settings.NANGO_WEBHOOK_SECRET and x_nango_signature:
        if not verify_nango_signature(body, x_nango_signature, settings.NANGO_WEBHOOK_SECRET):
            logger.warning("Invalid Nango webhook signature")
            raise HTTPException(status_code=401, detail="Invalid signature")
    
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")
    
    event_type = payload.get("type")
    connection_id = payload.get("connectionId")
    provider = payload.get("providerConfigKey")
    success = payload.get("success", True)
    
    logger.info(f"Nango webhook: type={event_type}, connection={connection_id}, success={success}")
    
    # Find our local connection record
    connection = None
    if connection_id:
        result = await db.execute(
            select(NangoConnection).where(NangoConnection.connection_id == connection_id)
        )
        connection = result.scalar_one_or_none()
    
    if not connection and event_type not in ["connection.created"]:
        logger.warning(f"No local connection found for {connection_id}")
        # Return 200 to acknowledge receipt even if we can't process
        return {"received": True, "processed": False, "reason": "Connection not found locally"}
    
    # Route to appropriate handler
    if event_type == "sync":
        await handle_sync_event(db, connection, payload)
    elif event_type == "auth":
        await handle_auth_event(db, connection, payload)
    elif event_type == "connection":
        await handle_connection_event(db, connection, payload)
    else:
        logger.info(f"Unhandled webhook type: {event_type}")
    
    await db.commit()
    
    return {"received": True, "processed": True}


async def handle_sync_event(
    db: AsyncSession, 
    connection: NangoConnection, 
    payload: Dict[str, Any]
):
    """Handle sync completion/failure events"""
    
    success = payload.get("success", True)
    sync_type = payload.get("syncType", "unknown")
    nango_sync_id = payload.get("syncId")
    records_added = payload.get("recordsAdded", 0)
    records_updated = payload.get("recordsUpdated", 0)
    records_deleted = payload.get("recordsDeleted", 0)
    error = payload.get("error", {})
    
    # Create telemetry record
    telemetry = SyncTelemetry(
        connection_id=connection.id,
        sync_type=sync_type,
        nango_sync_id=nango_sync_id,
        status=SyncStatus.SUCCESS.value if success else SyncStatus.FAILED.value,
        started_at=datetime.utcnow(),  # Approximate
        completed_at=datetime.utcnow(),
        records_added=records_added,
        records_updated=records_updated,
        records_deleted=records_deleted,
        triggered_by=SyncTrigger.WEBHOOK.value,
        error_message=error.get("description") if error else None,
        error_code=error.get("type") if error else None
    )
    db.add(telemetry)
    
    if success:
        # Update connection last sync time
        connection.last_sync_at = datetime.utcnow()
        connection.status = ConnectionStatus.ACTIVE.value
        connection.error_message = None
        connection.error_code = None
        
        # Auto-resolve any sync_failed alerts
        await db.execute(
            select(IntegrationAlert)
            .where(
                IntegrationAlert.connection_id == connection.id,
                IntegrationAlert.alert_type == AlertType.SYNC_FAILED.value,
                IntegrationAlert.status == AlertStatus.ACTIVE.value,
                IntegrationAlert.auto_resolve_on_success == True
            )
        )
        result = await db.execute(
            select(IntegrationAlert).where(
                IntegrationAlert.connection_id == connection.id,
                IntegrationAlert.alert_type == AlertType.SYNC_FAILED.value,
                IntegrationAlert.status == AlertStatus.ACTIVE.value
            )
        )
        for alert in result.scalars().all():
            if alert.auto_resolve_on_success:
                alert.status = AlertStatus.RESOLVED.value
                alert.resolved_at = datetime.utcnow()
                alert.resolution_note = "Auto-resolved on successful sync"
    else:
        # Update connection with error
        connection.status = ConnectionStatus.ERROR.value
        connection.error_message = error.get("description")
        connection.error_code = error.get("type")
        
        # Check for consecutive failures
        recent_failures = await db.execute(
            select(SyncTelemetry)
            .where(
                SyncTelemetry.connection_id == connection.id,
                SyncTelemetry.status == SyncStatus.FAILED.value
            )
            .order_by(SyncTelemetry.created_at.desc())
            .limit(settings.ALERT_CONSECUTIVE_FAILURES_THRESHOLD)
        )
        failure_count = len(recent_failures.scalars().all())
        
        if failure_count >= settings.ALERT_CONSECUTIVE_FAILURES_THRESHOLD:
            # Check if alert already exists
            existing_alert = await db.execute(
                select(IntegrationAlert).where(
                    IntegrationAlert.connection_id == connection.id,
                    IntegrationAlert.alert_type == AlertType.SYNC_FAILED.value,
                    IntegrationAlert.status == AlertStatus.ACTIVE.value
                )
            )
            if not existing_alert.scalar_one_or_none():
                alert = IntegrationAlert(
                    business_profile_id=connection.business_profile_id,
                    connection_id=connection.id,
                    alert_type=AlertType.SYNC_FAILED.value,
                    severity=AlertSeverity.CRITICAL.value,
                    title=f"Sync Failed: {connection.provider}",
                    message=f"Sync has failed {failure_count} consecutive times. Last error: {error.get('description', 'Unknown')}",
                    auto_resolve_on_success=True
                )
                db.add(alert)
    
    # Log audit
    audit = IntegrationAuditLog(
        business_profile_id=connection.business_profile_id,
        action="sync_completed" if success else "sync_failed",
        provider=connection.provider,
        connection_id=connection.id,
        details={
            "sync_type": sync_type,
            "records_added": records_added,
            "records_updated": records_updated,
            "records_deleted": records_deleted,
            "error": error if error else None
        }
    )
    db.add(audit)
    
    logger.info(f"Processed sync event for {connection.provider}: success={success}")


async def handle_auth_event(
    db: AsyncSession, 
    connection: NangoConnection, 
    payload: Dict[str, Any]
):
    """Handle auth/token refresh events"""
    
    operation = payload.get("operation")  # "refresh"
    success = payload.get("success", True)
    error = payload.get("error", {})
    
    if not success and operation == "refresh":
        # Token refresh failed - mark as expired
        connection.status = ConnectionStatus.EXPIRED.value
        connection.error_message = error.get("description", "Token refresh failed")
        connection.error_code = error.get("type")
        
        # Create alert
        existing_alert = await db.execute(
            select(IntegrationAlert).where(
                IntegrationAlert.connection_id == connection.id,
                IntegrationAlert.alert_type == AlertType.CONNECTION_EXPIRED.value,
                IntegrationAlert.status == AlertStatus.ACTIVE.value
            )
        )
        if not existing_alert.scalar_one_or_none():
            alert = IntegrationAlert(
                business_profile_id=connection.business_profile_id,
                connection_id=connection.id,
                alert_type=AlertType.CONNECTION_EXPIRED.value,
                severity=AlertSeverity.WARNING.value,
                title=f"Connection Expired: {connection.provider}",
                message=f"OAuth token refresh failed. User needs to re-authenticate.",
                auto_resolve_on_success=False  # Requires re-auth
            )
            db.add(alert)
        
        # Log audit
        audit = IntegrationAuditLog(
            business_profile_id=connection.business_profile_id,
            action="auth_expired",
            provider=connection.provider,
            connection_id=connection.id,
            details={"error": error}
        )
        db.add(audit)
        
        logger.warning(f"Auth expired for {connection.provider}, connection {connection.id}")


async def handle_connection_event(
    db: AsyncSession, 
    connection: Optional[NangoConnection], 
    payload: Dict[str, Any]
):
    """Handle connection lifecycle events"""
    
    operation = payload.get("operation")  # "creation", "deletion"
    connection_id = payload.get("connectionId")
    provider = payload.get("providerConfigKey")
    
    if operation == "deletion" and connection:
        # Connection was deleted from Nango side
        connection.status = ConnectionStatus.DISCONNECTED.value
        connection.disconnected_at = datetime.utcnow()
        
        # Log audit
        audit = IntegrationAuditLog(
            business_profile_id=connection.business_profile_id,
            action="connection_deleted_external",
            provider=connection.provider,
            connection_id=connection.id,
            details={"source": "nango_webhook"}
        )
        db.add(audit)
        
        logger.info(f"Connection {connection.id} marked as disconnected via webhook")
    
    elif operation == "creation":
        # New connection created - this would typically be handled by our callback endpoint
        # but we log it here for completeness
        logger.info(f"New connection created via Nango: {connection_id} for {provider}")

