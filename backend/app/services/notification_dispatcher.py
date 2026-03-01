from __future__ import annotations

import asyncio
import json
import logging
import html
from email.utils import formataddr
from typing import Iterable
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
from app.models.notification import NotificationType
from app.services.notification_delivery import enqueue_email_fallback_for_outbox

logger = logging.getLogger(__name__)


def _to_html(value: Any) -> str:
    return html.escape(str(value or ""))


def _to_line_items(values: Iterable[Any]) -> str:
    return "".join(f"<li>{_to_html(v)}</li>" for v in values)


def _build_cta_link(path: str | None) -> str | None:
    base = (getattr(settings, "APP_BASE_URL", "") or "").strip().rstrip("/")
    if not path:
        return None

    if path.startswith("http://") or path.startswith("https://"):
        return path

    if not base:
        return None

    safe_path = path if path.startswith("/") else f"/{path}"
    return f"{base}{safe_path}"


def _build_ses_source() -> str:
    from_email = (settings.AWS_SES_FROM_EMAIL or "").strip()
    if not from_email:
        raise RuntimeError("AWS_SES_FROM_EMAIL is not configured")
    from_name = (getattr(settings, "AWS_SES_FROM_NAME", "") or "").strip()
    return formataddr((from_name, from_email)) if from_name else from_email


def _build_email_shell(
    title: str,
    preheader: str,
    body: str,
    cta_label: str | None = None,
    cta_url: str | None = None,
    action_buttons: list[dict[str, Any]] | None = None,
) -> str:
    button = ""
    if action_buttons:
        button_rows = []
        for action in action_buttons:
            label = str(action.get("label") or "Open")
            url = str(action.get("url") or "").strip()
            variant = str(action.get("variant") or "primary")
            if not url:
                continue
            if variant == "danger":
                style = "background:#ef4444;color:#ffffff;"
            else:
                style = "background:linear-gradient(135deg,#c9a07a 0%,#FFC800 45%,#f97316 100%);color:#1d1d1d;"
            button_rows.append(
                f'<a href="{html.escape(url)}" style="display:inline-block;padding:12px 20px;{style}font-weight:700;border-radius:10px;text-decoration:none;font-size:14px;">{html.escape(label)}</a>'
            )
        if button_rows:
            button = f"""
            <tr>
              <td align="center" style="padding: 18px 0;">
                <table role="presentation" cellspacing="0" cellpadding="0" border="0">
                  <tr>
                    <td style="padding-right:8px;">{button_rows[0]}</td>
                    <td style="padding-left:8px;">{button_rows[1] if len(button_rows) > 1 else ""}</td>
                  </tr>
                </table>
              </td>
            </tr>
            """
    elif cta_label and cta_url:
        button = f"""
        <tr>
          <td align="center" style="padding: 18px 0;">
            <a href="{html.escape(cta_url)}" style="display:inline-block;padding:12px 20px;background: linear-gradient(135deg, #c9a07a 0%, #FFC800 45%, #f97316 100%);color:#1d1d1d;font-weight:700;border-radius:10px;text-decoration:none;font-size:14px;">{html.escape(cta_label)}</a>
          </td>
        </tr>
        """

    return f"""
    <!doctype html>
    <html>
      <body style="margin:0;background:#0f172a;color:#111827;font-family:Inter,system-ui,-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background:#0f172a;padding:28px 0;">
          <tr>
            <td align="center">
              <table role="presentation" width="620" cellspacing="0" cellpadding="0" border="0" style="width:min(92%,620px);background:#ffffff;border-radius:16px;overflow:hidden;box-shadow:0 18px 40px rgba(0,0,0,0.12);">
                <tr>
                  <td style="height:8px;background:linear-gradient(90deg,#c9a07a 0%, #FFC800 50%, #FFB700 100%);"></td>
                </tr>
                <tr>
                  <td style="padding:30px 32px 24px 32px;">
                    <p style="margin:0 0 12px;font-size:12px;color:#6b7280;">Stimulir Console</p>
                    <h1 style="margin:0;font-size:26px;line-height:1.2;color:#111827;">{html.escape(title)}</h1>
                    <p style="margin:10px 0 0;font-size:14px;color:#6b7280;">{_to_html(preheader)}</p>
                  </td>
                </tr>
                <tr>
                  <td style="padding:0 32px 24px 32px;">
                    {body}
                  </td>
                </tr>
                {button}
                <tr>
                  <td style="background:#f8fafc;padding:18px 32px;color:#6b7280;font-size:11px;">
                    This is an automated Stimulir notification.
                  </td>
                </tr>
              </table>
            </td>
          </tr>
        </table>
      </body>
    </html>
    """


def _build_signup_notification_html(notification: Notification) -> tuple[str, str | None]:
    data = notification.data or {}
    if not isinstance(data, dict):
        data = {}

    if notification.type in {
        NotificationType.USER_SIGNUP_APPROVAL_REQUESTED.value,
        NotificationType.ADMIN_SIGNUP_REVIEW_REMINDER.value,
    }:
        signup_user_id = data.get("signup_user_id")
        is_reminder = notification.type == NotificationType.ADMIN_SIGNUP_REVIEW_REMINDER.value
        details = [
            f"Email: {data.get('signup_email', '—')}",
            f"Business: {data.get('signup_business_name', '—')}",
            f"Industry: {data.get('signup_industry', '—')}",
            f"Role: {data.get('signup_job_role', '—')}",
            f"Requested at: {data.get('signup_requested_at', '—')}",
            f"User ID: {signup_user_id or '—'}",
        ]
        body = f"""
          <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="border-collapse:collapse;">
            <tr>
              <td style="padding:4px 0;font-size:14px;color:#374151;">{"A pending signup still needs review." if is_reminder else "A new user is requesting access."}</td>
            </tr>
            <tr>
              <td style="padding:16px 0 0;"><ul style="margin:0;padding-left:18px;line-height:1.7;color:#1f2937;">{_to_line_items(details)}</ul></td>
            </tr>
          </table>
        """
        approve_url = _build_cta_link(data.get("approve_url"))
        reject_url = _build_cta_link(data.get("reject_url"))
        cta_url = _build_cta_link(data.get("admin_url") or "/admin/users")
        action_buttons = []
        if approve_url:
            action_buttons.append({"label": "Approve", "url": approve_url, "variant": "primary"})
        if reject_url:
            action_buttons.append({"label": "Reject", "url": reject_url, "variant": "danger"})
        return (
            "Pending signup needs approval",
            _build_email_shell(
                title="Pending signup review",
                preheader="A user is waiting for account approval.",
                body=body,
                cta_label="Open signup review" if cta_url else None,
                cta_url=cta_url,
                action_buttons=action_buttons,
            ),
        )

    if notification.type == NotificationType.USER_SIGNUP_DETAILS_REMINDER.value:
        missing_fields = data.get("missing_fields") if isinstance(data.get("missing_fields"), list) else []
        pretty_missing = [
            "Business name" if field == "business_name" else
            "Industry" if field == "industry" else
            "Role" if field == "job_role" else str(field)
            for field in missing_fields
        ]
        body = f"""
          <p style="margin:0 0 16px;color:#111827;">Your signup is almost done. Add your business details so an admin can review your request.</p>
          <p style="margin:0 0 10px;color:#374151;">Missing fields:</p>
          <ul style="margin:0;padding-left:18px;line-height:1.7;color:#1f2937;">{_to_line_items(pretty_missing or ["Business details"])}</ul>
        """
        cta_url = _build_cta_link(data.get("details_url") or "/signup/details")
        return (
            "Complete your Stimulir signup details",
            _build_email_shell(
                title="Finish your signup details",
                preheader="Add your business details to continue.",
                body=body,
                cta_label="Complete details" if cta_url else None,
                cta_url=cta_url,
            ),
        )

    if notification.type == NotificationType.USER_SIGNUP_APPROVED.value:
        body = f"""
          <p style="margin:0 0 16px;color:#111827;">Hi there,</p>
          <p style="margin:0 0 16px;color:#111827;">Your Stimulir signup request has been approved. You can now access the workspace.</p>
          <ul style="margin:0;padding-left:18px;line-height:1.7;color:#1f2937;">
            <li>Signup status: approved</li>
            <li>Business profile created if needed</li>
          </ul>
        """
        cta_url = _build_cta_link(data.get("app_url") or "/login")
        return (
            "Your Stimulir account is approved",
            _build_email_shell(
                title="Welcome to Stimulir",
                preheader="Your signup request was approved.",
                body=body,
                cta_label="Open Stimulir" if cta_url else None,
                cta_url=cta_url,
            ),
        )

    if notification.type == NotificationType.USER_SIGNUP_REJECTED.value:
        notes = _to_html(data.get("approval_notes") or "No notes provided.")
        body = f"""
          <p style="margin:0 0 16px;color:#111827;">Hi there,</p>
          <p style="margin:0 0 16px;color:#111827;">Your Stimulir signup request was not approved.</p>
          <p style="margin:0 0 10px;color:#374151;">Admin notes:</p>
          <p style="margin:0;background:#fef3c7;padding:10px 12px;border-left:4px solid #d97706;border-radius:8px;color:#78350f;">{notes}</p>
          <p style="margin:16px 0 0;color:#374151;font-size:14px;">If you need to reapply, contact your admin to update your request details.</p>
        """
        return (
            "Your Stimulir signup request was declined",
            _build_email_shell(
                title="Signup request declined",
                preheader="Your signup request has not been approved.",
                body=body,
            ),
        )

    return (
        notification.title,
        notification.message or "",
    )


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
    deep_link_path = None
    try:
        if isinstance(notification.data, dict):
            deep_link_path = notification.data.get("deep_link_path")
    except Exception:
        deep_link_path = None

    aps_payload = {
        "aps": {
            "alert": {
                "title": notification.title,
                "body": notification.message or "",
            },
            "sound": "default",
        },
        # Flattened fields for client SDKs that surface only top-level data.
        # Mobile (Expo) expects `data.path` or similar to construct a deep link.
        "path": deep_link_path,
        "notificationId": str(notification.id),
        "stimulir": {
            "notification_id": str(notification.id),
            "type": notification.type,
            "task_id": str(notification.task_id) if notification.task_id else None,
            "context_request_id": str(notification.context_request_id) if notification.context_request_id else None,
            "target_type": (notification.data or {}).get("target_type") if isinstance(notification.data, dict) else None,
            "target_id": (notification.data or {}).get("target_id") if isinstance(notification.data, dict) else None,
            "deep_link_path": deep_link_path,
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
    if not user.email:
        raise RuntimeError("User has no email for fallback delivery")

    source = _build_ses_source()
    subject, html_body = _build_signup_notification_html(notification)

    if html_body is None:
        html_body = _to_html(notification.message or "You have a new Stimulir notification.").replace("\n", "<br />")
    else:
        html_body = html_body

    text_fallback = notification.message or subject or "You have a new Stimulir notification."

    def _send():
        ses = _get_boto3_client("ses")
        return ses.send_email(
            Source=source,
            Destination={"ToAddresses": [user.email]},
            Message={
                "Subject": {"Data": subject, "Charset": "UTF-8"},
                "Body": {
                    "Text": {
                        "Data": text_fallback,
                        "Charset": "UTF-8",
                    },
                    "Html": {
                        "Data": html_body,
                        "Charset": "UTF-8",
                    },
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
