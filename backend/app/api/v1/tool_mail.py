from __future__ import annotations

import html
import logging
import os
import re
import urllib.parse
from typing import Any, Optional
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.v1.business_settings import check_business_access, is_business_ai_feature_accessible
from app.core.config import settings
from app.core.database import get_db
from app.models.business_settings import BusinessSettings
from app.models.integration import PlatformIntegrationSetting
from app.models.task import Task, TaskStatus, TaskType
from app.models.user import User
from app.services.audit_mode import resolve_audit_mode_for_new_task
from app.services.tool_endpoint_resolver import resolve_tool_base_url

logger = logging.getLogger(__name__)
router = APIRouter()

MAIL_PROVIDER_DEFAULTS: dict[str, dict[str, bool]] = {
    "gmail": {"enabled": True, "superadmin_only": False},
    "outlook": {"enabled": False, "superadmin_only": False},
}
FEATURE_ARTIFACT_PUBLISH_EMAIL = "artifact_publish_email"


class ArtifactEmailSendIn(BaseModel):
    business_profile_id: UUID
    to_email: str = Field(..., min_length=3, max_length=320)
    subject: str = Field(..., min_length=1, max_length=240)
    artifact_title: str = Field(default="Generated artifact", min_length=1, max_length=2000)
    artifact_type: str = Field(default="text/markdown", max_length=120)
    artifact_content: str = Field(default="", max_length=120000)
    artifact_rendered_html: Optional[str] = Field(default=None, max_length=300000)
    artifact_rendered_text: Optional[str] = Field(default=None, max_length=120000)


class ArtifactEmailSendOut(BaseModel):
    success: bool
    provider: str = "mailcli"
    provider_message_id: Optional[str] = None
    error_code: Optional[str] = None
    error: Optional[str] = None


def _internal_headers() -> dict[str, str]:
    api_key = str(settings.MAILCLI_INTERNAL_API_KEY or "").strip()
    if not api_key and str(getattr(settings, "ENVIRONMENT", "development")).lower() in {
        "development",
        "dev",
        "local",
        "test",
    }:
        api_key = str(os.getenv("MAILCLI_DEV_FALLBACK_INTERNAL_API_KEY", "mailcli-dev-token")).strip()
    if not api_key:
        return {}
    return {"X-Internal-API-Key": api_key}


def _mailcli_error_detail(exc: httpx.HTTPStatusError) -> str:
    resp = exc.response
    if resp is None:
        return str(exc)
    try:
        payload = resp.json()
        if isinstance(payload, dict):
            detail = payload.get("detail")
            if isinstance(detail, str) and detail.strip():
                return detail.strip()
    except Exception:
        pass
    body = (resp.text or "").strip()
    if body:
        return body[:512]
    return str(exc)


def _artifact_to_text(
    artifact_type: str,
    artifact_content: str,
    artifact_rendered_html: Optional[str] = None,
    artifact_rendered_text: Optional[str] = None,
) -> str:
    rendered_text = (artifact_rendered_text or "").strip()
    if rendered_text:
        return rendered_text[:8000]

    rendered_html = (artifact_rendered_html or "").strip()
    if rendered_html:
        text = re.sub(r"<\s*br\s*/?>", "\n", rendered_html, flags=re.IGNORECASE)
        text = re.sub(
            r"</\s*(p|div|section|article|li|tr|h[1-6]|pre|blockquote|table|thead|tbody|tfoot|ul|ol)\s*>",
            "\n",
            text,
            flags=re.IGNORECASE,
        )
        text = re.sub(r"<[^>]+>", "", text)
        text = html.unescape(text)
        normalized_lines: list[str] = []
        empty_pending = False
        for line in text.splitlines():
            cleaned = re.sub(r"[ \t]+", " ", line).strip()
            if cleaned:
                if empty_pending and normalized_lines:
                    normalized_lines.append("")
                normalized_lines.append(cleaned)
                empty_pending = False
            elif normalized_lines:
                empty_pending = True
        text = "\n".join(normalized_lines).strip()
        if text:
            return text[:8000]

    content = (artifact_content or "").strip()
    if not content:
        return ""
    if (artifact_type or "").strip().lower() == "text/html":
        text = re.sub(r"<[^>]+>", " ", content)
        text = html.unescape(text)
        return re.sub(r"\s+", " ", text).strip()[:8000]
    return content[:8000]


def _artifact_to_html(
    artifact_type: str,
    artifact_content: str,
    artifact_rendered_html: Optional[str] = None,
    artifact_rendered_text: Optional[str] = None,
) -> str:
    rendered_html = (artifact_rendered_html or "").strip()
    if rendered_html:
        return rendered_html[:50000]

    rendered_text = (artifact_rendered_text or "").strip()
    if rendered_text:
        escaped = html.escape(rendered_text[:50000])
        return f"<pre style=\"white-space:pre-wrap;font-family:system-ui,sans-serif;\">{escaped}</pre>"

    content = (artifact_content or "").strip()
    normalized = (artifact_type or "").strip().lower()
    if normalized == "text/html" and content:
        return content[:50000]
    escaped = html.escape(content[:50000])
    return f"<pre style=\"white-space:pre-wrap;font-family:system-ui,sans-serif;\">{escaped}</pre>"


def _is_valid_email(value: str) -> bool:
    return bool(re.match(r"^[^\s@]+@[^\s@]+\.[^\s@]+$", str(value or "").strip()))


async def _mailcli_post(path: str, *, json_body: dict[str, Any], params: dict[str, Any] | None = None) -> dict[str, Any]:
    base = resolve_tool_base_url(settings.MAILCLI_URL)
    async with httpx.AsyncClient(timeout=120.0) as client:
        resp = await client.post(
            f"{base}{path}",
            headers=_internal_headers(),
            params=params,
            json=json_body,
        )
        try:
            resp.raise_for_status()
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code if exc.response is not None else 502
            raise HTTPException(status_code=status, detail=_mailcli_error_detail(exc)) from exc
        return resp.json()


async def _mailcli_get(path: str, *, params: dict[str, Any] | None = None) -> dict[str, Any]:
    base = resolve_tool_base_url(settings.MAILCLI_URL)
    async with httpx.AsyncClient(timeout=120.0) as client:
        resp = await client.get(
            f"{base}{path}",
            headers=_internal_headers(),
            params=params,
        )
        try:
            resp.raise_for_status()
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code if exc.response is not None else 502
            raise HTTPException(status_code=status, detail=_mailcli_error_detail(exc)) from exc
        return resp.json()


def _normalize_provider_overrides(raw_value: Any) -> dict[str, bool]:
    if not isinstance(raw_value, dict):
        return {}
    cleaned: dict[str, bool] = {}
    for key, value in raw_value.items():
        provider = str(key).strip().lower()
        if provider in {"gmail", "outlook"}:
            cleaned[provider] = bool(value)
    return cleaned


async def _is_user_superadmin(db: AsyncSession, user_id: str) -> bool:
    try:
        user_uuid = UUID(str(user_id))
    except Exception:
        return False
    result = await db.execute(select(User.is_superadmin).where(User.id == user_uuid))
    return bool(result.scalar_one_or_none())


async def _assert_mail_provider_access(
    db: AsyncSession,
    provider: str,
    business_profile_id: UUID,
    current_user: dict,
) -> None:
    defaults = MAIL_PROVIDER_DEFAULTS.get(provider, {"enabled": False, "superadmin_only": False})
    settings_row = (
        await db.execute(
            select(
                PlatformIntegrationSetting.enabled,
                PlatformIntegrationSetting.superadmin_only,
            ).where(PlatformIntegrationSetting.provider == provider)
        )
    ).first()
    platform_enabled = bool(defaults["enabled"]) if settings_row is None else bool(settings_row[0])
    superadmin_only = bool(defaults["superadmin_only"]) if settings_row is None else bool(settings_row[1])
    if not platform_enabled:
        raise HTTPException(status_code=403, detail=f"{provider} is disabled at platform level")

    business_row = (
        await db.execute(
            select(
                BusinessSettings.integrations_enabled,
                BusinessSettings.integration_provider_overrides,
            ).where(BusinessSettings.business_profile_id == business_profile_id)
        )
    ).first()
    business_enabled = True if business_row is None else bool(business_row[0])
    provider_overrides = {} if business_row is None else _normalize_provider_overrides(business_row[1])
    provider_enabled_for_business = provider_overrides.get(provider, bool(defaults["enabled"]))
    if not business_enabled:
        raise HTTPException(status_code=403, detail="Integrations are disabled for this business")
    if not provider_enabled_for_business:
        raise HTTPException(status_code=403, detail=f"{provider} is disabled for this business")

    if superadmin_only and not await _is_user_superadmin(db, str(current_user.get("id") or "")):
        raise HTTPException(status_code=403, detail=f"{provider} is restricted to superadmins")


@router.post("/oauth/gmail/authorize-url")
async def gmail_authorize_url(
    payload: dict[str, Any],
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_profile_id = payload.get("business_profile_id")
    referrer_url = payload.get("referrer_url")
    if not business_profile_id:
        raise HTTPException(status_code=400, detail="business_profile_id required")
    try:
        business_uuid = UUID(str(business_profile_id))
    except Exception:
        raise HTTPException(status_code=400, detail="business_profile_id must be a valid UUID")
    await check_business_access(db, business_uuid, current_user["id"])
    await _assert_mail_provider_access(db, "gmail", business_uuid, current_user)

    out = await _mailcli_post(
        "/internal/oauth/gmail/authorize-url",
        json_body={
            "business_profile_id": business_profile_id,
            "user_id": current_user["id"],
            "referrer_url": referrer_url,
        },
    )
    return out


@router.post("/oauth/outlook/authorize-url")
async def outlook_authorize_url(
    payload: dict[str, Any],
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_profile_id = payload.get("business_profile_id")
    referrer_url = payload.get("referrer_url")
    if not business_profile_id:
        raise HTTPException(status_code=400, detail="business_profile_id required")
    try:
        business_uuid = UUID(str(business_profile_id))
    except Exception:
        raise HTTPException(status_code=400, detail="business_profile_id must be a valid UUID")
    await check_business_access(db, business_uuid, current_user["id"])
    await _assert_mail_provider_access(db, "outlook", business_uuid, current_user)

    out = await _mailcli_post(
        "/internal/oauth/outlook/authorize-url",
        json_body={
            "business_profile_id": business_profile_id,
            "user_id": current_user["id"],
            "referrer_url": referrer_url,
        },
    )
    return out


@router.post("/artifacts/send", response_model=ArtifactEmailSendOut)
async def send_artifact_email(
    payload: ArtifactEmailSendIn,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    await check_business_access(db, payload.business_profile_id, current_user["id"])
    can_publish_email = await is_business_ai_feature_accessible(
        db,
        payload.business_profile_id,
        current_user,
        FEATURE_ARTIFACT_PUBLISH_EMAIL,
    )
    if not can_publish_email:
        raise HTTPException(
            status_code=403,
            detail="Artifact publish via email is disabled for this workspace",
        )

    to_email = (payload.to_email or "").strip()
    if not _is_valid_email(to_email):
        raise HTTPException(status_code=400, detail="Invalid recipient email")

    subject = (payload.subject or "").strip()[:240] or "Stimulir artifact"
    artifact_title = (payload.artifact_title or "Generated artifact").strip()[:2000] or "Generated artifact"
    text_body = _artifact_to_text(
        payload.artifact_type,
        payload.artifact_content,
        artifact_rendered_html=payload.artifact_rendered_html,
        artifact_rendered_text=payload.artifact_rendered_text,
    )
    html_body = _artifact_to_html(
        payload.artifact_type,
        payload.artifact_content,
        artifact_rendered_html=payload.artifact_rendered_html,
        artifact_rendered_text=payload.artifact_rendered_text,
    )

    wrapped_html = (
        "<!doctype html><html><body style=\"margin:0;padding:24px;background:#f7f4ef;"
        "font-family:system-ui,-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;color:#111827;\">"
        f"<h2 style=\"margin:0 0 12px;\">{html.escape(artifact_title)}</h2>"
        f"<p style=\"margin:0 0 16px;color:#6b7280;\">Sent from Stimulir artifact publish.</p>"
        f"{html_body}"
        "</body></html>"
    )

    try:
        result = await _mailcli_post(
            "/internal/mail/send",
            json_body={
                "business_profile_id": str(payload.business_profile_id),
                "to_email": to_email,
                "subject": subject,
                "text": text_body or artifact_title,
                "html": wrapped_html,
                "provider": "auto",
            },
        )
    except HTTPException as exc:
        detail = str(exc.detail) if exc.detail is not None else str(exc)
        detail_lower = detail.strip().lower()
        error_code = None
        if "no connected mail provider" in detail_lower:
            error_code = "mail_provider_not_connected"
        elif "invalid recipient email" in detail_lower:
            error_code = "invalid_recipient_email"
        logger.warning("Artifact email send failed via mailcli: %s", detail)
        return ArtifactEmailSendOut(
            success=False,
            provider="mailcli",
            error_code=error_code,
            error=detail,
        )

    return ArtifactEmailSendOut(
        success=str(result.get("status") or "").lower() == "sent",
        provider=str(result.get("provider") or "mailcli"),
        provider_message_id=(
            str(result.get("provider_message_id") or "").strip() or None
        ),
    )


@router.get("/oauth/{provider}/status")
async def oauth_status(
    provider: str,
    business_profile_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    if provider not in {"gmail", "outlook"}:
        raise HTTPException(status_code=400, detail="provider must be gmail|outlook")
    if not business_profile_id:
        raise HTTPException(status_code=400, detail="business_profile_id required")
    try:
        business_uuid = UUID(str(business_profile_id))
    except Exception:
        raise HTTPException(status_code=400, detail="business_profile_id must be a valid UUID")
    await check_business_access(db, business_uuid, current_user["id"])
    await _assert_mail_provider_access(db, provider, business_uuid, current_user)

    out = await _mailcli_get(
        f"/internal/oauth/{provider}/status",
        params={
            "business_profile_id": business_profile_id,
            "user_id": str(current_user["id"]),
        },
    )
    return {
        "status": str(out.get("status") or "not_connected"),
        "connected_email": out.get("connected_email"),
    }


@router.post("/oauth/{provider}/disconnect")
async def oauth_disconnect(
    provider: str,
    payload: dict[str, Any],
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    if provider not in {"gmail", "outlook"}:
        raise HTTPException(status_code=400, detail="provider must be gmail|outlook")
    business_profile_id = payload.get("business_profile_id")
    if not business_profile_id:
        raise HTTPException(status_code=400, detail="business_profile_id required")
    try:
        business_uuid = UUID(str(business_profile_id))
    except Exception:
        raise HTTPException(status_code=400, detail="business_profile_id must be a valid UUID")
    await check_business_access(db, business_uuid, current_user["id"])
    await _assert_mail_provider_access(db, provider, business_uuid, current_user)
    out = await _mailcli_post(
        f"/internal/oauth/{provider}/disconnect",
        json_body={
            "business_profile_id": business_profile_id,
            "user_id": current_user["id"],
        },
    )
    return {"disconnected": bool(out.get("disconnected", True))}


@router.get("/oauth/callback/gmail")
async def gmail_callback(request: Request):
    callback_url = str(request.url)
    try:
        await _mailcli_post("/internal/oauth/gmail/exchange", json_body={"callback_url": callback_url})
        q = urllib.parse.urlencode({"provider": "gmail", "status": "success"})
    except Exception as exc:
        q = urllib.parse.urlencode(
            {
                "provider": "gmail",
                "status": "error",
                "error": str(exc),
            }
        )
    return RedirectResponse(f"{settings.CONSOLE_PUBLIC_ORIGIN}/integrations/callback?{q}", status_code=302)


@router.get("/oauth/callback/outlook")
async def outlook_callback(request: Request):
    callback_url = str(request.url)
    try:
        await _mailcli_post("/internal/oauth/outlook/exchange", json_body={"callback_url": callback_url})
        q = urllib.parse.urlencode({"provider": "outlook", "status": "success"})
    except Exception as exc:
        q = urllib.parse.urlencode(
            {
                "provider": "outlook",
                "status": "error",
                "error": str(exc),
            }
        )
    return RedirectResponse(f"{settings.CONSOLE_PUBLIC_ORIGIN}/integrations/callback?{q}", status_code=302)


async def _create_tasks_for_attachments(
    db: AsyncSession,
    business_profile_id: str,
    provider: str,
    attachments: list[dict[str, Any]],
) -> int:
    created = 0
    try:
        bp_uuid = UUID(business_profile_id)
    except Exception:
        bp_uuid = None  # type: ignore[assignment]
    audit_mode_preference = await resolve_audit_mode_for_new_task(db, bp_uuid, "finance")

    for a in attachments:
        url = a.get("url")
        filename = a.get("filename")
        if not url:
            continue
        t = Task(
            task_type=TaskType.INVOICE.value,
            summary=f"Incoming document from {provider}: {filename or 'attachment'}",
            status=TaskStatus.PENDING.value,
            business_profile_id=bp_uuid,
            audit_mode_preference=audit_mode_preference,
            extracted_data={
                "source": "mailcli",
                "provider": provider,
                "attachment_url": url,
                "filename": filename,
                "content_type": a.get("content_type"),
                "message_id": a.get("message_id"),
            },
        )
        db.add(t)
        created += 1

    if created:
        await db.commit()
    return created


@router.post("/webhooks/gmail")
async def gmail_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    payload = await request.json()
    out = await _mailcli_post("/internal/webhooks/gmail", json_body=payload)
    attachments = out.get("attachments") or []
    bp_id = out.get("business_profile_id")
    if bp_id and attachments:
        await _create_tasks_for_attachments(db, str(bp_id), "gmail", list(attachments))
    return {"status": "ok"}


@router.get("/webhooks/outlook")
async def outlook_webhook_validation(validationToken: Optional[str] = None):
    # Microsoft Graph subscription validation handshake.
    if validationToken:
        return PlainTextResponse(validationToken)
    raise HTTPException(status_code=400, detail="validationToken required")


@router.post("/webhooks/outlook")
async def outlook_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    payload = await request.json()
    bp_id = request.query_params.get("bpId")
    user_id = request.query_params.get("userId")
    out = await _mailcli_post(
        "/internal/webhooks/outlook",
        json_body=payload,
        params={"bpId": bp_id, "userId": user_id},
    )
    attachments = out.get("attachments") or []
    if bp_id and attachments:
        await _create_tasks_for_attachments(db, str(bp_id), "outlook", list(attachments))
    return {"status": "ok"}


@router.api_route("/webhooks/outlook-lifecycle", methods=["GET", "POST"])
async def outlook_lifecycle(request: Request):
    # Some Graph lifecycle flows include validationToken.
    if request.method == "GET":
        token = request.query_params.get("validationToken")
        if token:
            return PlainTextResponse(token)
        raise HTTPException(status_code=400, detail="validationToken required")

    payload = await request.json()
    bp_id = request.query_params.get("bpId")
    user_id = request.query_params.get("userId")
    await _mailcli_post(
        "/internal/webhooks/outlook-lifecycle",
        json_body=payload,
        params={"bpId": bp_id, "userId": user_id},
    )
    return {"status": "ok"}


@router.post("/webhooks/email-forwarding-ses")
async def email_forwarding_ses_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    payload = await request.json()
    out = await _mailcli_post("/internal/webhooks/email-forwarding-ses", json_body=payload)
    attachments = out.get("attachments") or []
    bp_id = out.get("business_profile_id")
    if bp_id and attachments:
        await _create_tasks_for_attachments(db, str(bp_id), "email_forwarding_ses", list(attachments))
    return {"status": "ok"}
