from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

from sqlalchemy import and_, select

from app.core.config import settings
from app.core.database import get_async_session
from app.models.notification import Notification
from app.models.notification_delivery import (
    NotificationChannel,
    NotificationDeliveryAttempt,
    NotificationDeliveryStatus,
    NotificationEndpoint,
    NotificationOutbox,
    NotificationOutboxStatus,
)
from app.models.user import User
from app.services.notification_delivery import enqueue_email_fallback_for_outbox

logger = logging.getLogger(__name__)


def _get_boto3_client(service_name: str):
    try:
        import boto3
    except ImportError as exc:
        raise RuntimeError("boto3 is required for notification dispatcher") from exc

    return boto3.client(service_name, region_name=settings.AWS_REGION)


async def _ensure_sns_endpoint(endpoint: NotificationEndpoint) -> str:
    if endpoint.endpoint_arn:
        return endpoint.endpoint_arn

    if not settings.AWS_SNS_APNS_PLATFORM_ARN:
        raise RuntimeError("AWS_SNS_APNS_PLATFORM_ARN is not configured")

    def _create_endpoint():
        sns = _get_boto3_client("sns")
        result = sns.create_platform_endpoint(
            PlatformApplicationArn=settings.AWS_SNS_APNS_PLATFORM_ARN,
            Token=endpoint.token,
            CustomUserData=str(endpoint.user_id),
            Attributes={"Enabled": "true"},
        )
        return result["EndpointArn"]

    endpoint_arn = await asyncio.to_thread(_create_endpoint)
    endpoint.endpoint_arn = endpoint_arn
    return endpoint_arn


async def _send_apns(notification: Notification, endpoint: NotificationEndpoint) -> Dict[str, Any]:
    endpoint_arn = await _ensure_sns_endpoint(endpoint)
    aps_payload = {
        "aps": {
            "alert": {
                "title": notification.title,
                "body": notification.message or "",
            },
            "sound": "default",
        },
        "stimulir": {
            "notification_id": str(notification.id),
            "type": notification.type,
            "task_id": str(notification.task_id) if notification.task_id else None,
            "context_request_id": str(notification.context_request_id) if notification.context_request_id else None,
            "target_type": (notification.data or {}).get("target_type") if isinstance(notification.data, dict) else None,
            "target_id": (notification.data or {}).get("target_id") if isinstance(notification.data, dict) else None,
            "deep_link_path": (notification.data or {}).get("deep_link_path") if isinstance(notification.data, dict) else None,
        },
    }

    message = {
        "default": notification.title,
        "APNS": json.dumps(aps_payload),
        "APNS_SANDBOX": json.dumps(aps_payload),
    }

    def _publish():
        sns = _get_boto3_client("sns")
        return sns.publish(
            TargetArn=endpoint_arn,
            Message=json.dumps(message),
            MessageStructure="json",
        )

    result = await asyncio.to_thread(_publish)
    return {
        "provider_message_id": result.get("MessageId"),
        "provider_response": {"status_code": result.get("ResponseMetadata", {}).get("HTTPStatusCode")},
    }


async def _send_email(notification: Notification, user: User) -> Dict[str, Any]:
    if not settings.AWS_SES_FROM_EMAIL:
        raise RuntimeError("AWS_SES_FROM_EMAIL is not configured")
    if not user.email:
        raise RuntimeError("User has no email for fallback delivery")

    def _send():
        ses = _get_boto3_client("ses")
        return ses.send_email(
            Source=settings.AWS_SES_FROM_EMAIL,
            Destination={"ToAddresses": [user.email]},
            Message={
                "Subject": {"Data": notification.title, "Charset": "UTF-8"},
                "Body": {
                    "Text": {
                        "Data": notification.message or "You have a new Stimulir notification.",
                        "Charset": "UTF-8",
                    }
                },
            },
        )

    result = await asyncio.to_thread(_send)
    return {
        "provider_message_id": result.get("MessageId"),
        "provider_response": {"status_code": result.get("ResponseMetadata", {}).get("HTTPStatusCode")},
    }


def _compute_backoff_seconds(attempt_count: int) -> int:
    base = max(1, settings.NOTIFICATION_DISPATCHER_RETRY_BASE_SECONDS)
    return base * (2 ** max(0, attempt_count - 1))


async def _record_attempt(
    *,
    outbox: NotificationOutbox,
    status: NotificationDeliveryStatus,
    attempt_number: int,
    provider_message_id: Optional[str] = None,
    provider_response: Optional[Dict[str, Any]] = None,
    error_message: Optional[str] = None,
) -> NotificationDeliveryAttempt:
    return NotificationDeliveryAttempt(
        outbox_id=outbox.id,
        notification_id=outbox.notification_id,
        endpoint_id=outbox.endpoint_id,
        channel=outbox.channel,
        attempt_number=attempt_number,
        status=status.value,
        provider_message_id=provider_message_id,
        provider_response=provider_response or {},
        error_message=error_message,
    )


async def process_outbox_item(outbox_id) -> None:
    async with get_async_session() as db:
        result = await db.execute(
            select(NotificationOutbox).where(NotificationOutbox.id == outbox_id)
        )
        outbox = result.scalar_one_or_none()
        if not outbox:
            return

        if outbox.status not in {
            NotificationOutboxStatus.PENDING.value,
            NotificationOutboxStatus.FAILED.value,
            NotificationOutboxStatus.SENDING.value,
        }:
            return

        notification_result = await db.execute(
            select(Notification).where(Notification.id == outbox.notification_id)
        )
        notification = notification_result.scalar_one_or_none()
        if not notification:
            outbox.status = NotificationOutboxStatus.SKIPPED.value
            outbox.last_error = "Notification no longer exists"
            await db.commit()
            return

        user_result = await db.execute(select(User).where(User.id == outbox.user_id))
        user = user_result.scalar_one_or_none()
        if not user:
            outbox.status = NotificationOutboxStatus.SKIPPED.value
            outbox.last_error = "User not found"
            await db.commit()
            return

        endpoint = None
        if outbox.endpoint_id:
            endpoint_result = await db.execute(
                select(NotificationEndpoint).where(NotificationEndpoint.id == outbox.endpoint_id)
            )
            endpoint = endpoint_result.scalar_one_or_none()

        outbox.status = NotificationOutboxStatus.SENDING.value
        outbox.updated_at = datetime.utcnow()
        outbox.attempt_count = (outbox.attempt_count or 0) + 1
        attempt_number = outbox.attempt_count
        await db.flush()

        try:
            if outbox.channel == NotificationChannel.APNS.value:
                if endpoint is None or not endpoint.is_active:
                    raise RuntimeError("Notification endpoint inactive or missing")
                send_result = await _send_apns(notification, endpoint)
                endpoint.last_seen_at = datetime.utcnow()
                endpoint.last_error = None
            elif outbox.channel == NotificationChannel.EMAIL.value:
                send_result = await _send_email(notification, user)
            else:
                raise RuntimeError(f"Unsupported channel: {outbox.channel}")

            outbox.status = NotificationOutboxStatus.SENT.value
            outbox.sent_at = datetime.utcnow()
            outbox.last_error = None

            attempt = await _record_attempt(
                outbox=outbox,
                status=NotificationDeliveryStatus.SUCCESS,
                attempt_number=attempt_number,
                provider_message_id=send_result.get("provider_message_id"),
                provider_response=send_result.get("provider_response") or {},
            )
            db.add(attempt)
            await db.commit()
        except Exception as exc:
            err = str(exc)
            should_dead_letter = attempt_number >= (outbox.max_attempts or settings.NOTIFICATION_DISPATCHER_MAX_ATTEMPTS)
            if should_dead_letter:
                outbox.status = NotificationOutboxStatus.DEAD_LETTER.value
                outbox.dead_lettered_at = datetime.utcnow()
            else:
                outbox.status = NotificationOutboxStatus.FAILED.value
                outbox.next_attempt_at = datetime.utcnow() + timedelta(seconds=_compute_backoff_seconds(attempt_number))

            outbox.last_error = err

            if endpoint is not None:
                endpoint.last_error = err

            attempt = await _record_attempt(
                outbox=outbox,
                status=NotificationDeliveryStatus.FAILURE,
                attempt_number=attempt_number,
                error_message=err,
            )
            db.add(attempt)

            if should_dead_letter and outbox.channel == NotificationChannel.APNS.value:
                try:
                    await enqueue_email_fallback_for_outbox(db, outbox)
                except Exception as fallback_exc:
                    logger.warning("Failed to enqueue email fallback for outbox=%s: %s", outbox.id, fallback_exc)

            await db.commit()


async def dispatch_pending_notifications(batch_size: Optional[int] = None) -> int:
    limit = batch_size or settings.NOTIFICATION_DISPATCHER_BATCH_SIZE
    now = datetime.utcnow()

    async with get_async_session() as db:
        result = await db.execute(
            select(NotificationOutbox.id)
            .where(
                and_(
                    NotificationOutbox.status.in_(
                        [
                            NotificationOutboxStatus.PENDING.value,
                            NotificationOutboxStatus.FAILED.value,
                        ]
                    ),
                    NotificationOutbox.next_attempt_at <= now,
                )
            )
            .order_by(NotificationOutbox.next_attempt_at.asc(), NotificationOutbox.created_at.asc())
            .limit(limit)
        )
        outbox_ids = list(result.scalars().all())

    for outbox_id in outbox_ids:
        await process_outbox_item(outbox_id)

    return len(outbox_ids)


async def start_notification_dispatcher() -> None:
    logger.info(
        "Notification dispatcher starting (enabled=%s, region=%s)",
        settings.NOTIFICATION_DISPATCHER_ENABLED,
        settings.AWS_REGION,
    )

    if not settings.NOTIFICATION_DISPATCHER_ENABLED:
        logger.info("Notification dispatcher disabled; exiting")
        return

    while True:
        try:
            processed = await dispatch_pending_notifications()
            if processed > 0:
                logger.info("Notification dispatcher processed %s outbox item(s)", processed)
        except asyncio.CancelledError:
            logger.info("Notification dispatcher cancelled")
            raise
        except Exception as exc:
            logger.error("Notification dispatcher error: %s", exc, exc_info=True)

        await asyncio.sleep(max(1, settings.NOTIFICATION_DISPATCHER_POLL_INTERVAL_SECONDS))
