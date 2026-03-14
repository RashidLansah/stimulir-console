from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import sessionmaker

from app.api.v1.integrations import (
    _ensure_integration_alert,
    _mark_truelayer_consent_reminder_sent,
    _parse_optional_datetime,
    _resolve_integration_alerts,
    _truelayer_consent_reminder_state,
)
from app.api.v1.notifications import create_notification
from app.core.config import settings
from app.core.database import engine, get_async_session
from app.models.integration import AlertSeverity, AlertType, ConnectionSource, ConnectionStatus, IntegrationConnection
from app.models.notification import NotificationPriority, NotificationType
from app.models.open_banking import OpenBankingConnection
from app.models.user import ProfileMember, User, UserRole

logger = logging.getLogger(__name__)


def _reminder_thresholds() -> list[int]:
    raw = str(getattr(settings, "TRUELAYER_CONSENT_REMINDER_DAYS", "14 7 3 1") or "14 7 3 1")
    values: list[int] = []
    for chunk in raw.replace(",", " ").split():
        try:
            day_value = int(chunk)
        except ValueError:
            continue
        if day_value > 0:
            values.append(day_value)
    return sorted(set(values), reverse=True) or [14, 7, 3, 1]


def _matching_reminder_key(consent_expires_at: datetime, *, now: datetime) -> str | None:
    state = consent_expires_at - now
    if state <= timedelta(0):
        return "expired"
    for day_count in reversed(_reminder_thresholds()):
        if now >= (consent_expires_at - timedelta(days=day_count)):
            return f"{day_count}_day"
    return None


async def _list_business_admins(db: AsyncSession, business_profile_id) -> list[User]:
    result = await db.execute(
        select(User)
        .join(ProfileMember, ProfileMember.user_id == User.id)
        .where(
            ProfileMember.profile_id == business_profile_id,
            ProfileMember.role.in_([UserRole.OWNER.value, UserRole.ACCOUNTANT.value]),
        )
    )
    return list(result.scalars().all())


async def _send_reminder_notifications(
    db: AsyncSession,
    *,
    connection: IntegrationConnection,
    consent_expires_at: datetime,
    reminder_key: str,
    now: datetime,
) -> int:
    recipients = await _list_business_admins(db, connection.business_profile_id)
    if not recipients:
        return 0

    if reminder_key == "expired":
        notification_type = NotificationType.INTEGRATION_CONSENT_EXPIRED.value
        title = "Bank consent expired"
        message = "TrueLayer bank access has expired. Renew consent to keep bank feeds running."
        priority = NotificationPriority.HIGH.value
    else:
        day_count = int(reminder_key.split("_", 1)[0])
        notification_type = NotificationType.INTEGRATION_CONSENT_EXPIRING.value
        title = f"Bank consent expires in {day_count} day{'s' if day_count != 1 else ''}"
        message = "Renew your TrueLayer consent soon to avoid bank feed interruptions."
        priority = NotificationPriority.NORMAL.value

    sent = 0
    for user in recipients:
        try:
            await create_notification(
                db=db,
                user_id=user.id,
                business_profile_id=connection.business_profile_id,
                notification_type=notification_type,
                title=title,
                message=message,
                priority=priority,
                data={
                    "provider": connection.provider,
                    "source": ConnectionSource.TRUELAYER.value,
                    "integration_id": str(connection.id),
                    "business_profile_id": str(connection.business_profile_id),
                    "consent_expires_at": consent_expires_at.isoformat(),
                    "reminder_key": reminder_key,
                    "deep_link_path": "/profiles",
                    "profile_editor_tab": "integrations",
                    "target_type": "integration",
                    "target_id": str(connection.id),
                },
            )
            sent += 1
        except Exception:
            logger.exception(
                "Failed to create TrueLayer consent reminder notification user=%s connection=%s reminder=%s",
                user.id,
                connection.id,
                reminder_key,
            )
    return sent


async def process_truelayer_consent_reminders(limit: int | None = None) -> dict[str, int]:
    summary = {"processed": 0, "notified": 0, "expired": 0}
    if not getattr(settings, "TRUELAYER_CONSENT_REMINDER_ENABLED", True):
        return summary

    max_rows = max(1, int(limit or getattr(settings, "TRUELAYER_CONSENT_REMINDER_MAX_CONNECTIONS_PER_PASS", 250) or 250))
    now = datetime.utcnow()

    async with get_async_session() as db:
        result = await db.execute(
            select(IntegrationConnection, OpenBankingConnection)
            .join(
                OpenBankingConnection,
                OpenBankingConnection.integration_connection_id == IntegrationConnection.id,
            )
            .where(
                IntegrationConnection.provider == "truelayer",
                IntegrationConnection.disconnected_at.is_(None),
                OpenBankingConnection.consent_expires_at.is_not(None),
            )
            .order_by(OpenBankingConnection.consent_expires_at.asc())
            .limit(max_rows)
        )

        for connection, open_banking in result.all():
            consent_expires_at = open_banking.consent_expires_at
            if consent_expires_at is None:
                continue

            state = _truelayer_consent_reminder_state(open_banking)
            state_expiry = _parse_optional_datetime(state.get("consent_expires_at"))
            sent = dict(state.get("sent") or {}) if state_expiry == consent_expires_at else {}
            reminder_key = _matching_reminder_key(consent_expires_at, now=now)
            if not reminder_key or sent.get(reminder_key):
                continue

            summary["processed"] += 1
            if reminder_key == "expired":
                connection.status = ConnectionStatus.EXPIRED.value
                connection.error_message = "Bank consent expired. Reconnect required."
                connection.error_code = "consent_expired"
                open_banking.credentials_status = "expired"
                await _ensure_integration_alert(
                    db,
                    connection=connection,
                    alert_type=AlertType.CONNECTION_EXPIRED.value,
                    severity=AlertSeverity.WARNING.value,
                    title="Connection expired: TrueLayer",
                    message="Bank consent expired. Renew consent to resume the bank feed.",
                    auto_resolve_on_success=False,
                )
            else:
                await _resolve_integration_alerts(
                    db,
                    connection=connection,
                    alert_type=AlertType.CONNECTION_EXPIRED.value,
                    resolution_note="Consent is still active",
                )

            sent_count = await _send_reminder_notifications(
                db,
                connection=connection,
                consent_expires_at=consent_expires_at,
                reminder_key=reminder_key,
                now=now,
            )
            if sent_count <= 0:
                continue

            _mark_truelayer_consent_reminder_sent(
                open_banking,
                consent_expires_at=consent_expires_at,
                reminder_key=reminder_key,
                sent_at=now,
            )
            open_banking.updated_at = now
            summary["notified"] += sent_count
            if reminder_key == "expired":
                summary["expired"] += 1
            await db.commit()

    return summary


async def run_loop() -> None:
    if not getattr(settings, "TRUELAYER_CONSENT_REMINDER_ENABLED", True):
        logger.info("TrueLayer consent reminder scheduler disabled; exiting")
        return

    poll_interval = max(300, int(getattr(settings, "TRUELAYER_CONSENT_REMINDER_POLL_INTERVAL_SECONDS", 3600) or 3600))
    lock_id = int(getattr(settings, "TRUELAYER_CONSENT_REMINDER_LEADER_LOCK_ID", 438724) or 438724)
    logger.info("TrueLayer consent reminder scheduler starting (poll=%ss lock_id=%s)", poll_interval, lock_id)

    async_session_factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    lock_session = async_session_factory()
    try:
        result = await lock_session.execute(select(func.pg_try_advisory_lock(lock_id)))
        if not bool(result.scalar()):
            logger.info("TrueLayer consent reminder scheduler not elected leader; exiting")
            return

        logger.info("TrueLayer consent reminder scheduler acquired leader lock")
        while True:
            try:
                summary = await process_truelayer_consent_reminders()
                if summary["processed"] or summary["expired"]:
                    logger.info("TrueLayer consent reminder pass=%s", summary)
            except asyncio.CancelledError:
                logger.info("TrueLayer consent reminder scheduler cancelled")
                raise
            except Exception:
                logger.exception("TrueLayer consent reminder scheduler failed")

            await asyncio.sleep(poll_interval)
    finally:
        logger.info("TrueLayer consent reminder scheduler releasing leader lock")
        await lock_session.close()
