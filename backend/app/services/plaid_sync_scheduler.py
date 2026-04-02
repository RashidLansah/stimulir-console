"""
Plaid transaction sync scheduler.

Periodically syncs transactions for all active Plaid connections using
Plaid's cursor-based /transactions/sync endpoint.

Architecture mirrors truelayer_sync_scheduler.py:
- Leader election via PostgreSQL advisory lock
- Configurable poll interval and batch size
- Per-connection error isolation

Key difference from TrueLayer: Plaid uses cursor-based pagination instead
of date-range windows. The cursor is persisted in
``OpenBankingConnection.plaid_cursor`` between scheduler passes.

Plaid amount convention: **positive = debit** (money out),
**negative = credit** (money in). This is the OPPOSITE of TrueLayer.
We normalise by storing a ``normalised_amount`` field (positive = credit,
negative = debit) alongside the raw ``amount``.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta
from typing import Any, Optional
from uuid import UUID

from sqlalchemy import String, cast, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.core.database import engine, get_async_session
from app.models.business_settings import BusinessSettings
from app.models.integration import (
    ConnectionSource,
    ConnectionStatus,
    IntegrationAuditLog,
    IntegrationConnection,
    IntegrationProvider,
    PlatformIntegrationSetting,
    SyncStatus,
    SyncTelemetry,
    SyncTrigger,
)
from app.models.open_banking import OpenBankingConnection
from app.models.task import SourceStatus, Task, TaskStatus, TaskType
from app.services.integration_crypto import decrypt_secret, has_configured_key
from app.services.plaid_service import PlaidError, plaid_service

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Sync frequency helpers (shared logic with TrueLayer scheduler)
# ---------------------------------------------------------------------------

SYNC_INTERVALS = {
    "daily": timedelta(days=1),
    "weekly": timedelta(days=7),
    "twice_weekly": timedelta(days=3, hours=12),
}


def _sync_interval_for_frequency(sync_frequency: Optional[str]) -> Optional[timedelta]:
    normalized = str(sync_frequency or "").strip().lower()
    if normalized in {"", "manual"}:
        return None
    return SYNC_INTERVALS.get(normalized)


def _is_due_for_sync(
    sync_frequency: Optional[str],
    *,
    last_sync_at: Optional[datetime],
    now: datetime,
) -> bool:
    interval = _sync_interval_for_frequency(sync_frequency)
    if interval is None:
        return False
    if last_sync_at is None:
        return True
    return now >= (last_sync_at + interval)


# ---------------------------------------------------------------------------
# Provider / business enablement checks
# ---------------------------------------------------------------------------

async def _platform_provider_enabled(db: AsyncSession, provider: str) -> bool:
    result = await db.execute(
        select(PlatformIntegrationSetting.enabled).where(PlatformIntegrationSetting.provider == provider)
    )
    enabled_value = result.scalar_one_or_none()
    return True if enabled_value is None else bool(enabled_value)


async def _business_provider_enabled(db: AsyncSession, business_profile_id: UUID, provider: str) -> bool:
    result = await db.execute(
        select(
            BusinessSettings.integrations_enabled,
            BusinessSettings.integration_provider_overrides,
        ).where(BusinessSettings.business_profile_id == business_profile_id)
    )
    row = result.first()
    if row is None:
        return True

    integrations_enabled = bool(row[0])
    overrides = row[1] if isinstance(row[1], dict) else {}
    provider_enabled = True if provider not in overrides else bool(overrides.get(provider))
    return integrations_enabled and provider_enabled


# ---------------------------------------------------------------------------
# Audit log helper
# ---------------------------------------------------------------------------

def _record_audit(
    db: AsyncSession,
    *,
    connection: IntegrationConnection,
    action: str,
    details: dict[str, Any],
) -> None:
    db.add(
        IntegrationAuditLog(
            business_profile_id=connection.business_profile_id,
            user_id=None,
            is_admin_action=False,
            action=action,
            provider=connection.provider,
            connection_id=connection.id,
            details=details,
        )
    )


# ---------------------------------------------------------------------------
# Open banking connection lookup
# ---------------------------------------------------------------------------

async def _get_open_banking_connection(
    db: AsyncSession, integration_connection_id: UUID
) -> Optional[OpenBankingConnection]:
    result = await db.execute(
        select(OpenBankingConnection).where(
            OpenBankingConnection.integration_connection_id == integration_connection_id
        )
    )
    return result.scalar_one_or_none()


# ---------------------------------------------------------------------------
# Transaction -> Task mapping
# ---------------------------------------------------------------------------

def _build_plaid_tx_summary(txn: dict[str, Any]) -> str:
    """Build a human-readable summary for a Plaid transaction.

    Plaid amounts: positive = debit (money out), negative = credit (money in).
    """
    amount = txn.get("amount")
    currency = txn.get("iso_currency_code") or txn.get("unofficial_currency_code") or ""
    name = str(txn.get("merchant_name") or txn.get("name") or "bank transaction")

    try:
        amount_val = float(amount) if amount is not None else None
    except Exception:
        amount_val = None

    if amount_val is None:
        return f"Review Plaid transaction: {name}"

    # Plaid: positive = debit, negative = credit
    direction = "payment" if amount_val > 0 else "receipt"
    return f"Review Plaid {direction} {currency} {abs(amount_val):.2f} - {name}"


def _plaid_txn_to_extracted_data(txn: dict[str, Any]) -> dict[str, Any]:
    """Map a Plaid transaction dict to our extracted_data schema.

    Includes a ``normalised_amount`` field where positive = credit (money in)
    and negative = debit (money out), matching TrueLayer convention.
    """
    raw_amount = txn.get("amount")
    try:
        amount_float = float(raw_amount) if raw_amount is not None else None
    except Exception:
        amount_float = None

    # Normalise: Plaid positive = debit -> normalised negative
    normalised_amount = -amount_float if amount_float is not None else None

    return {
        "provider": "plaid",
        "bank_feed_provider": "plaid",
        "plaid_transaction_id": txn.get("transaction_id"),
        "amount": raw_amount,
        "normalised_amount": normalised_amount,
        "currency": txn.get("iso_currency_code") or txn.get("unofficial_currency_code"),
        "date": txn.get("date"),
        "name": txn.get("name"),
        "merchant_name": txn.get("merchant_name"),
        "description": txn.get("name"),  # Populate description for shared summary builder
        "category": (txn.get("personal_finance_category") or {}).get("primary"),
        "category_detail": (txn.get("personal_finance_category") or {}).get("detailed"),
        "account_id": txn.get("account_id"),
        "pending": txn.get("pending", False),
        "raw_transaction": txn,
    }


async def _create_task_from_plaid_transaction(
    db: AsyncSession,
    connection: IntegrationConnection,
    ob_conn: OpenBankingConnection,
    txn: dict[str, Any],
    *,
    audit_mode_preference: Optional[str] = None,
) -> Optional[Task]:
    """Create a Task from a Plaid 'added' transaction, deduplicating by transaction_id."""
    plaid_tx_id = str(txn.get("transaction_id") or "").strip()
    if not plaid_tx_id:
        return None

    # Deduplicate: check if we already have a task for this Plaid transaction_id
    existing = await db.execute(
        select(Task.id).where(
            Task.business_profile_id == connection.business_profile_id,
            Task.deleted_at.is_(None),
            cast(Task.extracted_data["bank_feed_provider"], String) == "plaid",
            cast(Task.extracted_data["plaid_transaction_id"], String) == plaid_tx_id,
        )
    )
    if existing.scalar_one_or_none():
        return None

    extracted = _plaid_txn_to_extracted_data(txn)
    task = Task(
        task_type=TaskType.BANK_TRANSACTION.value,
        summary=_build_plaid_tx_summary(txn),
        status=TaskStatus.LEASED.value,
        confidence_score=0.1,
        business_profile_id=connection.business_profile_id,
        source_connection_id=connection.id,
        source_status=SourceStatus.ACTIVE.value,
        audit_mode_preference=audit_mode_preference,
        extracted_data=extracted,
    )
    db.add(task)
    return task


async def _upsert_task_from_plaid_transaction(
    db: AsyncSession,
    connection: IntegrationConnection,
    ob_conn: OpenBankingConnection,
    txn: dict[str, Any],
    *,
    audit_mode_preference: Optional[str] = None,
) -> tuple[Optional[Task], bool]:
    """Upsert a task from a Plaid transaction.

    Returns ``(task, created)``. Existing tasks are updated in place.
    """
    plaid_tx_id = str(txn.get("transaction_id") or "").strip()
    if not plaid_tx_id:
        return None, False

    result = await db.execute(
        select(Task).where(
            Task.business_profile_id == connection.business_profile_id,
            Task.deleted_at.is_(None),
            cast(Task.extracted_data["bank_feed_provider"], String) == "plaid",
            cast(Task.extracted_data["plaid_transaction_id"], String) == plaid_tx_id,
        )
    )
    existing_task = result.scalar_one_or_none()
    if existing_task is None:
        task = await _create_task_from_plaid_transaction(
            db,
            connection,
            ob_conn,
            txn,
            audit_mode_preference=audit_mode_preference,
        )
        return task, task is not None

    existing_task.extracted_data = _plaid_txn_to_extracted_data(txn)
    existing_task.summary = _build_plaid_tx_summary(txn)
    existing_task.source_status = SourceStatus.ACTIVE.value
    existing_task.deleted_at = None
    return existing_task, False


async def _handle_modified_transaction(
    db: AsyncSession,
    connection: IntegrationConnection,
    txn: dict[str, Any],
) -> bool:
    """Update an existing task when Plaid reports a transaction was modified.

    Returns True if a task was found and updated.
    """
    plaid_tx_id = str(txn.get("transaction_id") or "").strip()
    if not plaid_tx_id:
        return False

    result = await db.execute(
        select(Task).where(
            Task.business_profile_id == connection.business_profile_id,
            Task.deleted_at.is_(None),
            cast(Task.extracted_data["bank_feed_provider"], String) == "plaid",
            cast(Task.extracted_data["plaid_transaction_id"], String) == plaid_tx_id,
        )
    )
    task = result.scalar_one_or_none()
    if task is None:
        return False

    task.extracted_data = _plaid_txn_to_extracted_data(txn)
    task.summary = _build_plaid_tx_summary(txn)
    return True


async def _handle_removed_transaction(
    db: AsyncSession,
    connection: IntegrationConnection,
    txn: dict[str, Any],
) -> bool:
    """Soft-delete a task when Plaid reports a transaction was removed.

    Plaid 'removed' entries only contain ``transaction_id``.
    Returns True if a task was found and soft-deleted.
    """
    plaid_tx_id = str(txn.get("transaction_id") or "").strip()
    if not plaid_tx_id:
        return False

    result = await db.execute(
        select(Task).where(
            Task.business_profile_id == connection.business_profile_id,
            Task.deleted_at.is_(None),
            cast(Task.extracted_data["bank_feed_provider"], String) == "plaid",
            cast(Task.extracted_data["plaid_transaction_id"], String) == plaid_tx_id,
        )
    )
    task = result.scalar_one_or_none()
    if task is None:
        return False

    task.deleted_at = datetime.utcnow()
    return True


# ---------------------------------------------------------------------------
# Core sync logic for one connection
# ---------------------------------------------------------------------------

async def _sync_connection_core(
    db: AsyncSession,
    connection: IntegrationConnection,
    ob_conn: OpenBankingConnection,
) -> dict[str, Any]:
    """Run a full cursor-based sync mutation for a single Plaid connection."""
    # Decrypt access token
    access_token = decrypt_secret(ob_conn.access_token_encrypted)

    # Resolve audit mode for new tasks
    try:
        from app.services.audit_mode import resolve_audit_mode_for_new_task
        audit_mode = await resolve_audit_mode_for_new_task(
            db, connection.business_profile_id, "finance"
        )
    except Exception:
        audit_mode = None

    # Drain all pages from Plaid's cursor-based sync
    cursor = ob_conn.plaid_cursor
    total_added = 0
    total_modified = 0
    total_removed = 0
    tasks_created = 0
    tasks_updated = 0
    tasks_deleted = 0
    pages = 0

    while True:
        page = await plaid_service.sync_transactions(access_token, cursor=cursor)
        pages += 1

        added = page.get("added") or []
        modified = page.get("modified") or []
        removed = page.get("removed") or []

        total_added += len(added)
        total_modified += len(modified)
        total_removed += len(removed)

        # Process added transactions
        for txn in added:
            task = await _create_task_from_plaid_transaction(
                db, connection, ob_conn, txn,
                audit_mode_preference=audit_mode,
            )
            if task is not None:
                tasks_created += 1

        # Process modified transactions
        for txn in modified:
            if await _handle_modified_transaction(db, connection, txn):
                tasks_updated += 1

        # Process removed transactions
        for txn in removed:
            if await _handle_removed_transaction(db, connection, txn):
                tasks_deleted += 1

        cursor = page.get("next_cursor")
        if not page.get("has_more"):
            break

    # Persist the cursor for the next sync pass
    ob_conn.plaid_cursor = cursor
    synced_at = datetime.utcnow()
    ob_conn.updated_at = synced_at
    connection.last_sync_at = synced_at
    connection.status = ConnectionStatus.ACTIVE.value
    connection.error_message = None
    connection.error_code = None

    return {
        "provider_display_name": ob_conn.provider_display_name,
        "credentials_status": ob_conn.credentials_status,
        "connected_account_count": ob_conn.connected_account_count,
        "pages_fetched": pages,
        "transactions_added": total_added,
        "transactions_modified": total_modified,
        "transactions_removed": total_removed,
        "tasks_created": tasks_created,
        "tasks_updated": tasks_updated,
        "tasks_deleted": tasks_deleted,
        "cursor": cursor,
        "synced_at": synced_at,
    }


async def _sync_connection_month_window_core(
    db: AsyncSession,
    connection: IntegrationConnection,
    ob_conn: OpenBankingConnection,
    *,
    start_date: date,
    end_date: date,
) -> dict[str, Any]:
    """Run a month-scoped Plaid backfill without advancing the cursor."""
    access_token = decrypt_secret(ob_conn.access_token_encrypted)

    try:
        from app.services.audit_mode import resolve_audit_mode_for_new_task
        audit_mode = await resolve_audit_mode_for_new_task(
            db, connection.business_profile_id, "finance"
        )
    except Exception:
        audit_mode = None

    page = await plaid_service.get_transactions_all(
        access_token,
        start_date=start_date,
        end_date=end_date,
    )
    transactions = list(page.get("transactions") or [])
    tasks_created = 0
    tasks_updated = 0

    for txn in transactions:
        _, created = await _upsert_task_from_plaid_transaction(
            db,
            connection,
            ob_conn,
            txn,
            audit_mode_preference=audit_mode,
        )
        if created:
            tasks_created += 1
        else:
            tasks_updated += 1

    synced_at = datetime.utcnow()
    ob_conn.updated_at = synced_at
    connection.last_sync_at = synced_at
    connection.status = ConnectionStatus.ACTIVE.value
    connection.error_message = None
    connection.error_code = None

    return {
        "provider_display_name": ob_conn.provider_display_name,
        "credentials_status": ob_conn.credentials_status,
        "connected_account_count": ob_conn.connected_account_count,
        "pages_fetched": 1,
        "transactions_added": len(transactions),
        "transactions_modified": 0,
        "transactions_removed": 0,
        "tasks_created": tasks_created,
        "tasks_updated": tasks_updated,
        "tasks_deleted": 0,
        "cursor": ob_conn.plaid_cursor,
        "synced_at": synced_at,
        "month_window_start": start_date.isoformat(),
        "month_window_end": end_date.isoformat(),
    }


async def sync_connection_now(
    db: AsyncSession,
    connection: IntegrationConnection,
    *,
    trigger: SyncTrigger,
    triggered_by_user_id: UUID | None = None,
    sync_type: str = "bank-transactions",
    month_window: tuple[date, date] | None = None,
) -> dict[str, Any]:
    """Run a Plaid sync immediately and persist telemetry/audit state."""
    ob_conn = await _get_open_banking_connection(db, connection.id)
    if ob_conn is None:
        raise ValueError("Plaid metadata not found for this connection")

    started_at = datetime.utcnow()
    # Create telemetry record
    telemetry = SyncTelemetry(
        connection_id=connection.id,
        sync_type=sync_type,
        status=SyncStatus.RUNNING.value,
        started_at=started_at,
        triggered_by=trigger.value,
        triggered_by_user_id=triggered_by_user_id,
    )
    db.add(telemetry)
    await db.flush()

    try:
        if month_window is not None:
            summary = await _sync_connection_month_window_core(
                db,
                connection,
                ob_conn,
                start_date=month_window[0],
                end_date=month_window[1],
            )
        else:
            summary = await _sync_connection_core(db, connection, ob_conn)
        synced_at = summary["synced_at"]

        telemetry.status = SyncStatus.SUCCESS.value
        telemetry.completed_at = synced_at
        telemetry.duration_ms = int((synced_at - started_at).total_seconds() * 1000)
        telemetry.records_added = int(summary["tasks_created"])
        telemetry.records_updated = int(summary["tasks_updated"])
        telemetry.records_deleted = int(summary["tasks_deleted"])

        _record_audit(
            db,
            connection=connection,
            action="sync_triggered",
            details={
                "source": ConnectionSource.PLAID.value,
                "trigger": trigger.value,
                "sync_frequency": connection.sync_frequency,
                "pages_fetched": summary["pages_fetched"],
                "transactions_added": summary["transactions_added"],
                "transactions_modified": summary["transactions_modified"],
                "transactions_removed": summary["transactions_removed"],
                "tasks_created": summary["tasks_created"],
                "tasks_updated": summary["tasks_updated"],
                "tasks_deleted": summary["tasks_deleted"],
                "cursor": summary["cursor"],
                "month_window_start": summary.get("month_window_start"),
                "month_window_end": summary.get("month_window_end"),
            },
        )
        await db.commit()

        if summary["tasks_created"] or summary["tasks_updated"] or summary["tasks_deleted"]:
            logger.info(
                "Plaid sync connection=%s created=%s updated=%s deleted=%s pages=%s",
                connection.id,
                summary["tasks_created"],
                summary["tasks_updated"],
                summary["tasks_deleted"],
                summary["pages_fetched"],
            )
        return summary

    except Exception as exc:
        failed_at = datetime.utcnow()
        message = exc.message if isinstance(exc, PlaidError) else str(exc)

        telemetry.status = SyncStatus.FAILED.value
        telemetry.completed_at = failed_at
        telemetry.duration_ms = int((failed_at - started_at).total_seconds() * 1000)
        telemetry.error_message = message[:2000]

        # Plaid ITEM_LOGIN_REQUIRED means the user needs to re-authenticate
        is_login_required = (
            isinstance(exc, PlaidError)
            and exc.error_code == "ITEM_LOGIN_REQUIRED"
        )
        is_auth_error = (
            isinstance(exc, PlaidError)
            and (exc.status_code or 0) in {401, 403}
        )

        if is_login_required or is_auth_error:
            connection.status = ConnectionStatus.EXPIRED.value
            connection.error_message = "Plaid login expired. Reconnect required."
            connection.error_code = "item_login_required"
            ob_conn.credentials_status = "expired"
        else:
            connection.status = ConnectionStatus.ERROR.value
            connection.error_message = message[:500]
            connection.error_code = "scheduled_sync_failed"
            ob_conn.credentials_status = ob_conn.credentials_status or "error"

        ob_conn.updated_at = failed_at
        _record_audit(
            db,
            connection=connection,
            action="sync_failed",
            details={
                "source": ConnectionSource.PLAID.value,
                "trigger": trigger.value,
                "sync_frequency": connection.sync_frequency,
                "error": message[:800],
            },
        )
        await db.commit()
        logger.error(
            "Plaid scheduled sync failed for connection=%s business=%s error=%s",
            connection.id,
            connection.business_profile_id,
            message,
            exc_info=True,
        )
        raise


async def _sync_connection(
    db: AsyncSession,
    connection: IntegrationConnection,
    *,
    now: datetime,
) -> bool:
    """Run a full cursor-based sync for a single Plaid connection.

    Returns True on success, False on failure.
    """
    try:
        await sync_connection_now(
            db,
            connection,
            trigger=SyncTrigger.SCHEDULE,
            triggered_by_user_id=None,
        )
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Single pass
# ---------------------------------------------------------------------------

async def run_once(limit: Optional[int] = None) -> dict[str, int]:
    """Execute a single pass of the Plaid sync scheduler.

    Returns a summary dict with counts of eligible, synced, skipped, failed.
    """
    summary: dict[str, int] = {"eligible": 0, "synced": 0, "skipped": 0, "failed": 0}

    if not getattr(settings, "PLAID_SYNC_SCHEDULER_ENABLED", False):
        return summary
    if not plaid_service.available():
        logger.warning("Plaid sync scheduler disabled: Plaid credentials are not configured")
        return summary
    if not has_configured_key():
        logger.warning("Plaid sync scheduler disabled: INTEGRATION_ENCRYPTION_KEY not configured")
        return summary

    max_rows = max(1, int(limit or getattr(settings, "PLAID_SYNC_MAX_CONNECTIONS_PER_PASS", 25) or 25))
    now = datetime.utcnow()

    async with get_async_session() as db:
        # Find active Plaid connections, ordered by least-recently-synced first
        result = await db.execute(
            select(IntegrationConnection)
            .where(
                IntegrationConnection.provider == IntegrationProvider.PLAID.value,
                IntegrationConnection.enabled.is_(True),
                IntegrationConnection.disconnected_at.is_(None),
                IntegrationConnection.status != ConnectionStatus.DISCONNECTED.value,
            )
            .order_by(
                IntegrationConnection.last_sync_at.asc().nullsfirst(),
                desc(IntegrationConnection.updated_at),
            )
            .limit(max_rows)
        )
        connections = list(result.scalars().all())

        platform_enabled = await _platform_provider_enabled(db, ConnectionSource.PLAID.value)
        if not platform_enabled:
            logger.info("Plaid sync scheduler skipped: provider disabled at platform level")
            return summary

        for connection in connections:
            if not await _business_provider_enabled(db, connection.business_profile_id, connection.provider):
                summary["skipped"] += 1
                continue
            if not _is_due_for_sync(connection.sync_frequency, last_sync_at=connection.last_sync_at, now=now):
                summary["skipped"] += 1
                continue

            summary["eligible"] += 1
            synced = await _sync_connection(db, connection, now=datetime.utcnow())
            if synced:
                summary["synced"] += 1
            else:
                summary["failed"] += 1

    return summary


# ---------------------------------------------------------------------------
# Infinite loop with leader election
# ---------------------------------------------------------------------------

async def run_loop() -> None:
    """Run the Plaid sync scheduler in an infinite loop with advisory lock leader election."""
    if not getattr(settings, "PLAID_SYNC_SCHEDULER_ENABLED", False):
        logger.info("Plaid sync scheduler disabled; exiting")
        return

    poll_interval = max(60, int(getattr(settings, "PLAID_SYNC_POLL_INTERVAL_SECONDS", 900) or 900))
    lock_id = int(getattr(settings, "PLAID_SYNC_LEADER_LOCK_ID", 438725) or 438725)
    logger.info("Plaid sync scheduler starting (poll=%ss lock_id=%s)", poll_interval, lock_id)

    async_session_factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    lock_session = async_session_factory()
    try:
        result = await lock_session.execute(select(func.pg_try_advisory_lock(lock_id)))
        acquired = bool(result.scalar())
        if not acquired:
            logger.info("Plaid sync scheduler not elected leader; exiting")
            return

        logger.info("Plaid sync scheduler acquired leader lock")
        while True:
            try:
                summary = await run_once()
                if summary["eligible"] or summary["failed"]:
                    logger.info("Plaid sync scheduler pass=%s", summary)
            except asyncio.CancelledError:
                logger.info("Plaid sync scheduler cancelled")
                raise
            except Exception:
                logger.exception("Plaid sync scheduler loop failed")
            await asyncio.sleep(poll_interval)
    finally:
        logger.info("Plaid sync scheduler releasing leader lock")
        await lock_session.close()
