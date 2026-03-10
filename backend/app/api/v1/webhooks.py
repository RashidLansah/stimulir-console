"""
Webhook Handlers

Handles incoming webhooks from external services:
- Nango: Sync events, auth events, connection events
"""

from fastapi import APIRouter, Depends, HTTPException, status, Request, Header
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import cast, String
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
    PlatformIntegrationSetting,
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
from app.models.task import Task, TaskStatus, TaskType, SourceStatus
from app.models.business_settings import BusinessSettings
from app.services.nango import nango_service, NangoError
from app.services.audit_mode import resolve_audit_mode_for_new_task
from app.api.websocket import broadcast_task_created

logger = logging.getLogger(__name__)


def task_to_broadcast_dict(task: Task) -> dict:
    """Convert a Task model to a dictionary for WebSocket broadcast"""
    return {
        "id": str(task.id),
        "task_type": task.task_type,
        "summary": task.summary,
        "status": task.status,
        "confidence_score": task.confidence_score,
        "extracted_data": task.extracted_data,
        "business_profile_id": str(task.business_profile_id) if task.business_profile_id else None,
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "verified_at": task.verified_at.isoformat() if task.verified_at else None,
        "verified_by": str(task.verified_by) if task.verified_by else None,
        "source_connection_id": str(task.source_connection_id) if task.source_connection_id else None,
        "source_status": task.source_status or "active",
    }

router = APIRouter()

DEPRECATED_PROVIDER_KEYS = {"sage", "meta"}
PROVIDER_DEFAULTS: Dict[str, Dict[str, bool]] = {
    "xero": {"enabled": True},
    "quickbooks": {"enabled": True},
    "free_agent": {"enabled": True},
    "truelayer": {"enabled": True},
    "gmail": {"enabled": True},
    "outlook": {"enabled": False},
    "github_mcp": {"enabled": True},
    "linear_mcp": {"enabled": True},
    "notion_mcp": {"enabled": True},
}


def _default_provider_enabled(provider: str) -> bool:
    return bool(PROVIDER_DEFAULTS.get(provider, {}).get("enabled", False))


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
# TASK CREATION FROM BANK TRANSACTIONS
# =============================================================================

async def _business_integrations_enabled(db: AsyncSession, business_profile_id) -> bool:
    result = await db.execute(
        select(BusinessSettings.integrations_enabled).where(
            BusinessSettings.business_profile_id == business_profile_id
        )
    )
    enabled_value = result.scalar_one_or_none()
    return True if enabled_value is None else bool(enabled_value)


def _normalize_provider_overrides(raw_value: Any) -> Dict[str, bool]:
    if not isinstance(raw_value, dict):
        return {}
    cleaned: Dict[str, bool] = {}
    for key, value in raw_value.items():
        provider = str(key).strip()
        if not provider or provider in DEPRECATED_PROVIDER_KEYS:
            continue
        cleaned[provider] = bool(value)
    return cleaned


async def _business_provider_enabled(db: AsyncSession, business_profile_id, provider: str) -> bool:
    result = await db.execute(
        select(BusinessSettings.integration_provider_overrides).where(
            BusinessSettings.business_profile_id == business_profile_id
        )
    )
    raw_value = result.scalar_one_or_none()
    overrides = _normalize_provider_overrides(raw_value)
    return overrides.get(provider, _default_provider_enabled(provider))


async def _platform_provider_enabled(db: AsyncSession, provider: str) -> bool:
    result = await db.execute(
        select(PlatformIntegrationSetting.enabled).where(PlatformIntegrationSetting.provider == provider)
    )
    enabled_value = result.scalar_one_or_none()
    return _default_provider_enabled(provider) if enabled_value is None else bool(enabled_value)


async def create_tasks_from_bank_transactions(
    db: AsyncSession,
    connection: NangoConnection
) -> int:
    """
    Fetch bank transactions from Nango and create tasks for new ones.

    Returns the number of tasks created.
    """
    if connection.provider in DEPRECATED_PROVIDER_KEYS:
        logger.info(
            "Skipping task creation for deprecated integration provider=%s connection=%s",
            connection.provider,
            connection.id,
        )
        return 0

    if not bool(getattr(connection, "enabled", True)):
        logger.info(
            "Skipping task creation for disabled integration connection=%s business=%s",
            connection.id,
            connection.business_profile_id,
        )
        return 0

    if not await _business_integrations_enabled(db, connection.business_profile_id):
        logger.info(
            "Skipping task creation because business integrations are disabled connection=%s business=%s",
            connection.id,
            connection.business_profile_id,
        )
        return 0

    if not await _business_provider_enabled(db, connection.business_profile_id, connection.provider):
        logger.info(
            "Skipping task creation because provider is disabled for business connection=%s provider=%s",
            connection.id,
            connection.provider,
        )
        return 0

    if not await _platform_provider_enabled(db, connection.provider):
        logger.info(
            "Skipping task creation because provider is disabled at platform level connection=%s provider=%s",
            connection.id,
            connection.provider,
        )
        return 0

    tasks_created = 0
    created_tasks = []  # Store tasks for broadcasting after commit
    audit_mode_preference = await resolve_audit_mode_for_new_task(
        db,
        connection.business_profile_id,
        "finance",
    )

    try:
        # Fetch bank transactions from Xero via Nango
        response = await nango_service.get_xero_bank_transactions(
            connection_id=connection.connection_id
        )

        transactions = response.get("BankTransactions", [])
        logger.info(f"Fetched {len(transactions)} bank transactions for connection {connection.id}")

        for txn in transactions:
            txn_id = txn.get("BankTransactionID")
            if not txn_id:
                continue

            # Check if task already exists for this transaction (deduplication)
            existing = await db.execute(
                select(Task).where(
                    Task.business_profile_id == connection.business_profile_id,
                    cast(Task.extracted_data["xero_transaction_id"], String) == txn_id
                )
            )
            if existing.scalar_one_or_none():
                continue  # Already processed

            # Extract transaction details
            txn_type = txn.get("Type", "UNKNOWN")  # SPEND, RECEIVE
            contact = txn.get("Contact", {})
            contact_name = contact.get("Name", "Unknown")

            # Calculate total amount from line items
            line_items = txn.get("LineItems", [])
            total_amount = sum(
                float(item.get("LineAmount", 0))
                for item in line_items
            )

            # Get currency
            currency = txn.get("CurrencyCode", "GBP")

            # Build summary
            if txn_type == "SPEND":
                summary = f"Categorize payment of {currency} {abs(total_amount):.2f} to {contact_name}"
            elif txn_type == "RECEIVE":
                summary = f"Categorize receipt of {currency} {abs(total_amount):.2f} from {contact_name}"
            else:
                summary = f"Review bank transaction: {currency} {total_amount:.2f} - {contact_name}"

            # Create task as LEASED for direct Choreo pickup (skip PENDING state)
            task = Task(
                task_type=TaskType.BANK_TRANSACTION.value,
                summary=summary,
                status=TaskStatus.LEASED.value,  # Direct to LEASED - Choreo polls immediately
                confidence_score=0.1,  # LOW - needs context from browser agent
                business_profile_id=connection.business_profile_id,
                source_connection_id=connection.id,  # Track which integration created this
                source_status=SourceStatus.ACTIVE.value,
                audit_mode_preference=audit_mode_preference,
                extracted_data={
                    "xero_transaction_id": txn_id,
                    "transaction_type": txn_type,
                    "contact_name": contact_name,
                    "contact_id": contact.get("ContactID"),
                    "amount": total_amount,
                    "currency": currency,
                    "date": txn.get("Date"),
                    "reference": txn.get("Reference"),
                    "bank_account": txn.get("BankAccount", {}).get("Name"),
                    "line_items": [
                        {
                            "description": item.get("Description"),
                            "amount": item.get("LineAmount"),
                            "account_code": item.get("AccountCode"),
                            "tax_type": item.get("TaxType")
                        }
                        for item in line_items
                    ],
                    "source": "nango_xero_sync",
                    "needs_context": True  # Flag for browser agent
                }
            )
            db.add(task)
            created_tasks.append(task)
            tasks_created += 1

        # Flush to get task IDs assigned
        await db.flush()

        # Broadcast task_created events for each new task
        profile_id = str(connection.business_profile_id) if connection.business_profile_id else None
        if profile_id:
            for task in created_tasks:
                await db.refresh(task)  # Ensure we have the generated ID and timestamp
                await broadcast_task_created(profile_id, task_to_broadcast_dict(task))

                # Emit Choreo event for low-confidence tasks that need research
                # Confidence is stored on a 0–100 scale across the app.
                if settings.CHOREO_ENABLED and task.confidence_score < 50:
                    try:
                        from app.services.choreo_worker import emit_research_event
                        await emit_research_event(str(task.id), profile_id, db=db)
                        logger.debug(f"Enqueued Choreo research event for task {task.id}")
                    except Exception as e:
                        logger.warning(f"Failed to enqueue Choreo event for task {task.id}: {e}")

        logger.info(f"Created {tasks_created} tasks from bank transactions for business {connection.business_profile_id}")
        return tasks_created

    except NangoError as e:
        logger.error(f"Nango error fetching bank transactions: {e.message}")
        return 0
    except Exception as e:
        logger.error(f"Error creating tasks from bank transactions: {e}")
        return 0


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

        # Create tasks from bank transactions if this was a bank transaction sync
        if "bank" in sync_type.lower() or sync_type == "unknown":
            # Sync type might be "bank-transactions", "BankTransactions", or similar
            tasks_created = await create_tasks_from_bank_transactions(db, connection)
            logger.info(f"Sync webhook created {tasks_created} new bank transaction tasks")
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
