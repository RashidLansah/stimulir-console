from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any, Optional

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import sessionmaker

from app.api.v1.integrations import (
    _business_ledger_enabled,
    _create_tasks_from_truelayer_bank_transactions,
    _fetch_truelayer_bank_transactions,
    _get_open_banking_connection,
    _ingest_truelayer_bank_transactions_to_ledger,
    _parse_optional_datetime,
    _refresh_truelayer_access_token_if_needed,
    _set_truelayer_sync_state,
    _sync_truelayer_connection_metadata,
)
from app.core.config import settings
from app.core.database import engine, get_async_session
from app.models.business_settings import BusinessSettings
from app.models.integration import (
    ConnectionStatus,
    IntegrationProvider,
    ConnectionSource,
    IntegrationAuditLog,
    IntegrationConnection,
    PlatformIntegrationSetting,
    SyncStatus,
    SyncTelemetry,
    SyncTrigger,
)
from app.services.integration_crypto import has_configured_key
from app.services.truelayer import TrueLayerError, truelayer_service

logger = logging.getLogger(__name__)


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


async def _platform_provider_enabled(db: AsyncSession, provider: str) -> bool:
    result = await db.execute(
        select(PlatformIntegrationSetting.enabled).where(PlatformIntegrationSetting.provider == provider)
    )
    enabled_value = result.scalar_one_or_none()
    return True if enabled_value is None else bool(enabled_value)


async def _business_provider_enabled(db: AsyncSession, business_profile_id, provider: str) -> bool:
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


def _mark_connection_expired(connection: IntegrationConnection, message: str) -> None:
    connection.status = ConnectionStatus.EXPIRED.value
    connection.error_message = message
    connection.error_code = "consent_expired"


async def _sync_connection(db: AsyncSession, connection: IntegrationConnection, *, now: datetime) -> bool:
    open_banking = await _get_open_banking_connection(db, connection.id)
    if open_banking is None:
        logger.warning("Skipping TrueLayer sync for connection=%s: metadata row missing", connection.id)
        connection.status = ConnectionStatus.ERROR.value
        connection.error_message = "TrueLayer metadata not found for this connection"
        connection.error_code = "missing_open_banking_metadata"
        _record_audit(
            db,
            connection=connection,
            action="sync_failed",
            details={
                "source": ConnectionSource.TRUELAYER.value,
                "trigger": SyncTrigger.SCHEDULE.value,
                "error": connection.error_message,
            },
        )
        await db.commit()
        return False

    consent_expires_at = open_banking.consent_expires_at
    if consent_expires_at and consent_expires_at <= now:
        _mark_connection_expired(connection, "Bank consent expired. Reconnect required.")
        open_banking.credentials_status = open_banking.credentials_status or "expired"
        open_banking.updated_at = now
        _record_audit(
            db,
            connection=connection,
            action="sync_failed",
            details={
                "source": ConnectionSource.TRUELAYER.value,
                "trigger": SyncTrigger.SCHEDULE.value,
                "error": "consent_expired",
            },
        )
        await db.commit()
        return False

    telemetry = SyncTelemetry(
        connection_id=connection.id,
        sync_type="bank-transactions",
        status=SyncStatus.RUNNING.value,
        started_at=now,
        triggered_by=SyncTrigger.SCHEDULE.value,
        triggered_by_user_id=None,
    )
    db.add(telemetry)
    await db.flush()

    try:
        access_token = await _refresh_truelayer_access_token_if_needed(db, open_banking)
        await _sync_truelayer_connection_metadata(db, connection, open_banking, access_token=access_token)
        rows, windows, account_count = await _fetch_truelayer_bank_transactions(
            db,
            connection,
            open_banking,
            access_token=access_token,
            now=now,
        )
        if await _business_ledger_enabled(db, business_profile_id=connection.business_profile_id):
            tasks_created = await _ingest_truelayer_bank_transactions_to_ledger(db, connection, rows)
        else:
            tasks_created = await _create_tasks_from_truelayer_bank_transactions(db, connection, rows)

        synced_at = datetime.utcnow()
        _set_truelayer_sync_state(
            open_banking,
            {
                "last_successful_sync_at": synced_at.isoformat(),
                "window_start": windows[0][0].isoformat() if windows else None,
                "window_end": windows[-1][1].isoformat() if windows else None,
                "transactions_fetched": len(rows),
                "tasks_created": tasks_created,
                "accounts_scanned": account_count,
            },
        )
        open_banking.updated_at = synced_at
        connection.last_sync_at = synced_at
        connection.status = ConnectionStatus.ACTIVE.value
        connection.error_message = None
        connection.error_code = None

        telemetry.status = SyncStatus.SUCCESS.value
        telemetry.completed_at = synced_at
        telemetry.duration_ms = int((synced_at - now).total_seconds() * 1000)
        telemetry.records_added = tasks_created

        _record_audit(
            db,
            connection=connection,
            action="sync_triggered",
            details={
                "source": ConnectionSource.TRUELAYER.value,
                "trigger": SyncTrigger.SCHEDULE.value,
                "sync_frequency": connection.sync_frequency,
                "transactions_fetched": len(rows),
                "tasks_created": tasks_created,
                "accounts_scanned": account_count,
                "sync_windows": [
                    {"from": window_start.isoformat(), "to": window_end.isoformat()}
                    for window_start, window_end in windows
                ],
            },
        )
        await db.commit()
        return True
    except Exception as exc:
        failed_at = datetime.utcnow()
        message = exc.message if isinstance(exc, TrueLayerError) else str(exc)

        telemetry.status = SyncStatus.FAILED.value
        telemetry.completed_at = failed_at
        telemetry.duration_ms = int((failed_at - now).total_seconds() * 1000)
        telemetry.error_message = message[:2000]

        consent_expires_at = open_banking.consent_expires_at or _parse_optional_datetime(
            ((open_banking.metadata_json or {}).get("me") or {}).get("consent_expires_at")
            if isinstance(open_banking.metadata_json, dict)
            else None
        )
        if (
            (consent_expires_at and consent_expires_at <= failed_at)
            or (isinstance(exc, TrueLayerError) and (exc.status_code or 0) in {401, 403})
        ):
            _mark_connection_expired(connection, "Bank consent expired. Reconnect required.")
            open_banking.credentials_status = "expired"
        else:
            connection.status = ConnectionStatus.ERROR.value
            connection.error_message = message[:500]
            connection.error_code = "scheduled_sync_failed"
            open_banking.credentials_status = open_banking.credentials_status or "error"

        open_banking.updated_at = failed_at
        _record_audit(
            db,
            connection=connection,
            action="sync_failed",
            details={
                "source": ConnectionSource.TRUELAYER.value,
                "trigger": SyncTrigger.SCHEDULE.value,
                "sync_frequency": connection.sync_frequency,
                "error": message[:800],
            },
        )
        await db.commit()
        logger.error(
            "TrueLayer scheduled sync failed for connection=%s business=%s error=%s",
            connection.id,
            connection.business_profile_id,
            message,
            exc_info=True,
        )
        return False


async def run_once(limit: Optional[int] = None) -> dict[str, int]:
    summary = {"eligible": 0, "synced": 0, "skipped": 0, "failed": 0}
    if not getattr(settings, "TRUELAYER_SYNC_SCHEDULER_ENABLED", False):
        return summary
    if not truelayer_service.available():
        logger.warning("TrueLayer sync scheduler disabled: TrueLayer credentials are not configured")
        return summary
    if not has_configured_key():
        logger.warning("TrueLayer sync scheduler disabled: INTEGRATION_ENCRYPTION_KEY not configured")
        return summary

    max_rows = max(1, int(limit or getattr(settings, "TRUELAYER_SYNC_MAX_CONNECTIONS_PER_PASS", 25) or 25))
    now = datetime.utcnow()

    async with get_async_session() as db:
        result = await db.execute(
            select(IntegrationConnection)
            .where(
                IntegrationConnection.provider == IntegrationProvider.TRUELAYER.value,
                IntegrationConnection.enabled.is_(True),
                IntegrationConnection.disconnected_at.is_(None),
                IntegrationConnection.status != ConnectionStatus.DISCONNECTED.value,
            )
            .order_by(IntegrationConnection.last_sync_at.asc().nullsfirst(), desc(IntegrationConnection.updated_at))
            .limit(max_rows)
        )
        connections = list(result.scalars().all())

        platform_enabled = await _platform_provider_enabled(db, ConnectionSource.TRUELAYER.value)
        if not platform_enabled:
            logger.info("TrueLayer sync scheduler skipped: provider disabled at platform level")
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


async def run_loop() -> None:
    if not getattr(settings, "TRUELAYER_SYNC_SCHEDULER_ENABLED", False):
        logger.info("TrueLayer sync scheduler disabled; exiting")
        return

    poll_interval = max(60, int(getattr(settings, "TRUELAYER_SYNC_POLL_INTERVAL_SECONDS", 900) or 900))
    lock_id = int(getattr(settings, "TRUELAYER_SYNC_LEADER_LOCK_ID", 438723) or 438723)
    logger.info("TrueLayer sync scheduler starting (poll=%ss lock_id=%s)", poll_interval, lock_id)

    async_session_factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    lock_session = async_session_factory()
    try:
        result = await lock_session.execute(select(func.pg_try_advisory_lock(lock_id)))
        acquired = bool(result.scalar())
        if not acquired:
            logger.info("TrueLayer sync scheduler not elected leader; exiting")
            return

        logger.info("TrueLayer sync scheduler acquired leader lock")
        while True:
            try:
                summary = await run_once()
                if summary["eligible"] or summary["failed"]:
                    logger.info("TrueLayer sync scheduler pass=%s", summary)
            except asyncio.CancelledError:
                logger.info("TrueLayer sync scheduler cancelled")
                raise
            except Exception:
                logger.exception("TrueLayer sync scheduler loop failed")
            await asyncio.sleep(poll_interval)
    finally:
        logger.info("TrueLayer sync scheduler releasing leader lock")
        await lock_session.close()
