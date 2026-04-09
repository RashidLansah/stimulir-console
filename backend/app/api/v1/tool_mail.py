from __future__ import annotations

import html
import logging
import os
import re
import urllib.parse
from typing import Any, Optional
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import PlainTextResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.business_scope import resolve_authorized_business_scope
from app.api.v1.business_settings import is_business_ai_feature_accessible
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
MAIL_CONNECTED_STATUSES = {"connected", "active"}
MAIL_SCOPE_USER = "user"
MAIL_SCOPE_BUSINESS = "business"
MAIL_SCOPE_PROBE_USER_IDS = (
    "00000000-0000-0000-0000-000000000000",
    "ffffffff-ffff-ffff-ffff-ffffffffffff",
)


def _callback_url(request: Request) -> str:
    origin = (getattr(settings, "BACKEND_PUBLIC_ORIGIN", "") or "http://localhost:8000").rstrip("/")
    path = request.url.path
    query = request.url.query
    return f"{origin}{path}?{query}" if query else f"{origin}{path}"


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


def _mail_send_requires_reauth(detail: str) -> bool:
    normalized = str(detail or "").strip().lower()
    if not normalized:
        return False
    return (
        "insufficient authentication scopes" in normalized
        or "request had insufficient authentication scopes" in normalized
        or ("gmail send failed" in normalized and "403" in normalized)
        or ("mail.send" in normalized and "insufficient" in normalized)
    )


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


def _normalize_mail_status(raw_status: Any) -> str:
    status = str(raw_status or "").strip().lower()
    if status in MAIL_CONNECTED_STATUSES:
        return "connected"
    if not status:
        return "not_connected"
    return status


def _normalize_mail_scope(raw_scope: Any) -> str:
    scope = str(raw_scope or "").strip().lower()
    if scope == MAIL_SCOPE_BUSINESS:
        return MAIL_SCOPE_BUSINESS
    return MAIL_SCOPE_USER


def _normalize_optional_uuid(raw_value: Any) -> Optional[str]:
    if raw_value is None:
        return None
    value = str(raw_value).strip()
    if not value:
        return None
    try:
        return str(UUID(value))
    except Exception:
        return None


def _extract_mail_owner_user_id(payload: dict[str, Any]) -> Optional[str]:
    direct = _normalize_optional_uuid(payload.get("owner_user_id"))
    if direct:
        return direct
    connected_by = _normalize_optional_uuid(payload.get("connected_by"))
    if connected_by:
        return connected_by
    nested_owner = payload.get("owner")
    if isinstance(nested_owner, dict):
        nested_id = _normalize_optional_uuid(nested_owner.get("id"))
        if nested_id:
            return nested_id
    return None


async def _resolve_required_business_profile_id(
    *,
    request: Request,
    x_business_profile_id: str | None,
    body_business_profile_id: UUID | str | None,
    db: AsyncSession,
    current_user: dict,
    context: str,
) -> UUID:
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=body_business_profile_id,
        required=True,
        context=context,
    )
    if scope is None:
        raise HTTPException(status_code=400, detail=f"business_profile_id is required for {context}")
    return scope.business_profile_id


async def _mail_status_leaks_cross_user_connection(
    *,
    provider: str,
    business_profile_id: str,
    current_user_id: Optional[str],
) -> bool:
    probe_user_id = next((v for v in MAIL_SCOPE_PROBE_USER_IDS if v != (current_user_id or "")), MAIL_SCOPE_PROBE_USER_IDS[0])
    try:
        probe_status = await _mailcli_get(
            f"/internal/oauth/{provider}/status",
            params={
                "business_profile_id": business_profile_id,
                "user_id": probe_user_id,
            },
        )
    except HTTPException as exc:
        if int(exc.status_code) in {400, 401, 403, 404, 422}:
            return False
        logger.warning(
            "Mail ownership probe failed closed provider=%s business_profile_id=%s status=%s",
            provider,
            business_profile_id,
            exc.status_code,
        )
        return True
    except Exception:
        logger.warning(
            "Mail ownership probe failed closed provider=%s business_profile_id=%s",
            provider,
            business_profile_id,
        )
        return True
    return _normalize_mail_status(probe_status.get("status")) == "connected"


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
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    referrer_url = payload.get("referrer_url")
    business_uuid = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.get("business_profile_id"),
        db=db,
        current_user=current_user,
        context="gmail mail authorize",
    )
    await _assert_mail_provider_access(db, "gmail", business_uuid, current_user)

    out = await _mailcli_post(
        "/internal/oauth/gmail/authorize-url",
        json_body={
            "business_profile_id": str(business_uuid),
            "user_id": current_user["id"],
            "ownership_scope": MAIL_SCOPE_USER,
            "referrer_url": referrer_url,
        },
    )
    return out


@router.post("/oauth/outlook/authorize-url")
async def outlook_authorize_url(
    payload: dict[str, Any],
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    referrer_url = payload.get("referrer_url")
    business_uuid = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.get("business_profile_id"),
        db=db,
        current_user=current_user,
        context="outlook mail authorize",
    )
    await _assert_mail_provider_access(db, "outlook", business_uuid, current_user)

    out = await _mailcli_post(
        "/internal/oauth/outlook/authorize-url",
        json_body={
            "business_profile_id": str(business_uuid),
            "user_id": current_user["id"],
            "ownership_scope": MAIL_SCOPE_USER,
            "referrer_url": referrer_url,
        },
    )
    return out


@router.post("/artifacts/send", response_model=ArtifactEmailSendOut)
async def send_artifact_email(
    payload: ArtifactEmailSendIn,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.business_profile_id,
        db=db,
        current_user=current_user,
        context="artifact email send",
    )
    can_publish_email = await is_business_ai_feature_accessible(
        db,
        resolved_business_profile_id,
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
                "business_profile_id": str(resolved_business_profile_id),
                "user_id": str(current_user["id"]),
                "ownership_scope": MAIL_SCOPE_USER,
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
        elif _mail_send_requires_reauth(detail):
            error_code = "mail_provider_reauth_required"
        elif "invalid recipient email" in detail_lower:
            error_code = "invalid_recipient_email"
        logger.warning("Artifact email send failed via mailcli: %s", detail)
        return ArtifactEmailSendOut(
            success=False,
            provider="mailcli",
            error_code=error_code,
            error=(
                "Connected Gmail needs reauthorization with send permission. Reconnect Gmail in Integrations and try again."
                if error_code == "mail_provider_reauth_required"
                else detail
            ),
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
    request: Request,
    business_profile_id: str | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    if provider not in {"gmail", "outlook"}:
        raise HTTPException(status_code=400, detail="provider must be gmail|outlook")
    business_uuid = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        db=db,
        current_user=current_user,
        context=f"{provider} mail status",
    )
    business_profile_id_str = str(business_uuid)
    try:
        await _assert_mail_provider_access(db, provider, business_uuid, current_user)
    except HTTPException as exc:
        if exc.status_code == 403:
            return {
                "status": "disabled",
                "connected_email": None,
                "owner_user_id": None,
                "owner_email": None,
                "ownership_scope": MAIL_SCOPE_USER,
            }
        raise

    try:
        out = await _mailcli_get(
            f"/internal/oauth/{provider}/status",
            params={
                "business_profile_id": business_profile_id_str,
                "user_id": str(current_user["id"]),
                "ownership_scope": MAIL_SCOPE_USER,
            },
        )
    except HTTPException as exc:
        if exc.status_code in {403, 404}:
            return {
                "status": "disabled",
                "connected_email": None,
                "owner_user_id": None,
                "owner_email": None,
                "ownership_scope": MAIL_SCOPE_USER,
            }
        raise
    normalized_status = _normalize_mail_status(out.get("status"))
    current_user_id = _normalize_optional_uuid(current_user.get("id"))
    owner_user_id = _extract_mail_owner_user_id(out)
    owner_email = out.get("owner_email")
    ownership_scope = _normalize_mail_scope(out.get("ownership_scope"))
    connected_email = out.get("connected_email")
    caller_email = str(current_user.get("email") or "").strip().lower() or None

    if normalized_status != "connected":
        # Backward compatibility: some mailcli builds persist a shared/business-scoped
        # connection while user-scoped status reports not_connected. Probe without
        # explicit ownership scope and only adopt when ownership can be safely inferred.
        try:
            legacy_out = await _mailcli_get(
                f"/internal/oauth/{provider}/status",
                params={
                    "business_profile_id": business_profile_id_str,
                    "user_id": str(current_user["id"]),
                },
            )
            legacy_status = _normalize_mail_status(legacy_out.get("status"))
            if legacy_status == "connected":
                legacy_owner_user_id = _extract_mail_owner_user_id(legacy_out)
                legacy_connected_email = legacy_out.get("connected_email")
                legacy_owner_email = legacy_out.get("owner_email")
                legacy_connected_email_norm = (
                    str(legacy_connected_email or "").strip().lower() or None
                )
                legacy_owner_email_norm = (
                    str(legacy_owner_email or "").strip().lower() or None
                )
                if legacy_owner_user_id:
                    if current_user_id and legacy_owner_user_id != current_user_id:
                        logger.warning(
                            "Blocked cross-user legacy mail status provider=%s business_profile_id=%s owner_user_id=%s current_user_id=%s",
                            provider,
                            business_profile_id_str,
                            legacy_owner_user_id,
                            current_user_id,
                        )
                    else:
                        normalized_status = "connected"
                        owner_user_id = current_user_id or legacy_owner_user_id
                        owner_email = legacy_owner_email or caller_email
                        ownership_scope = MAIL_SCOPE_USER
                        connected_email = legacy_connected_email
                        logger.info(
                            "Recovered legacy mail status provider=%s business_profile_id=%s current_user_id=%s",
                            provider,
                            business_profile_id_str,
                            current_user_id,
                        )
                elif caller_email and (
                    legacy_connected_email_norm == caller_email
                    or legacy_owner_email_norm == caller_email
                ):
                    normalized_status = "connected"
                    owner_user_id = current_user_id
                    owner_email = caller_email
                    ownership_scope = MAIL_SCOPE_USER
                    connected_email = legacy_connected_email or caller_email
                    logger.info(
                        "Recovered legacy ownerless mail status by email provider=%s business_profile_id=%s current_user_id=%s",
                        provider,
                        business_profile_id_str,
                        current_user_id,
                    )
        except Exception:
            logger.debug(
                "Legacy mail status probe failed provider=%s business_profile_id=%s",
                provider,
                business_profile_id_str,
            )

    if normalized_status == "connected":
        if owner_user_id:
            if current_user_id and owner_user_id != current_user_id:
                logger.warning(
                    "Blocked cross-user mail status provider=%s business_profile_id=%s owner_user_id=%s current_user_id=%s",
                    provider,
                    business_profile_id_str,
                    owner_user_id,
                    current_user_id,
                )
                return {
                    "status": "not_connected",
                    "connected_email": None,
                    "owner_user_id": owner_user_id,
                    "owner_email": owner_email,
                    "ownership_scope": MAIL_SCOPE_USER,
                }
            ownership_scope = MAIL_SCOPE_USER
        else:
            leaked = await _mail_status_leaks_cross_user_connection(
                provider=provider,
                business_profile_id=business_profile_id_str,
                current_user_id=current_user_id,
            )
            if leaked:
                # mailcli can return connected without owner metadata in some builds.
                # Keep UI/status usable for the authenticated user by binding ownership
                # to the caller when owner_user_id is absent.
                if current_user_id:
                    logger.warning(
                        "Mail status fallback-to-current-user provider=%s business_profile_id=%s current_user_id=%s",
                        provider,
                        business_profile_id_str,
                        current_user_id,
                    )
                    owner_user_id = current_user_id
                    if not owner_email:
                        owner_email = current_user.get("email")
                    ownership_scope = MAIL_SCOPE_USER
                else:
                    logger.warning(
                        "Blocked business-scoped mail status provider=%s business_profile_id=%s current_user_id=%s",
                        provider,
                        business_profile_id_str,
                        current_user_id,
                    )
                    return {
                        "status": "not_connected",
                        "connected_email": None,
                        "owner_user_id": None,
                        "owner_email": None,
                        "ownership_scope": MAIL_SCOPE_USER,
                    }
            owner_user_id = current_user_id
            ownership_scope = MAIL_SCOPE_USER

    return {
        "status": normalized_status,
        "connected_email": connected_email if normalized_status == "connected" else None,
        "owner_user_id": owner_user_id,
        "owner_email": owner_email,
        "ownership_scope": ownership_scope,
    }


@router.post("/oauth/{provider}/disconnect")
async def oauth_disconnect(
    provider: str,
    payload: dict[str, Any],
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    if provider not in {"gmail", "outlook"}:
        raise HTTPException(status_code=400, detail="provider must be gmail|outlook")
    business_uuid = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.get("business_profile_id"),
        db=db,
        current_user=current_user,
        context=f"{provider} mail disconnect",
    )
    await _assert_mail_provider_access(db, provider, business_uuid, current_user)
    out = await _mailcli_post(
        f"/internal/oauth/{provider}/disconnect",
        json_body={
            "business_profile_id": str(business_uuid),
            "user_id": current_user["id"],
            "ownership_scope": MAIL_SCOPE_USER,
        },
    )
    return {"disconnected": bool(out.get("disconnected", True))}


@router.get("/oauth/callback/gmail")
async def gmail_callback(request: Request):
    callback_url = _callback_url(request)
    try:
        out = await _mailcli_post("/internal/oauth/gmail/exchange", json_body={"callback_url": callback_url})
        params = {"provider": "gmail", "status": "success", "source": "tool_mail"}
        if isinstance(out, dict):
            business_profile_id = str(out.get("business_profile_id") or "").strip()
            connection_id = str(out.get("connection_id") or out.get("id") or "").strip()
            if business_profile_id:
                params["business_profile_id"] = business_profile_id
            if connection_id:
                params["connection_id"] = connection_id
        q = urllib.parse.urlencode(params)
    except Exception as exc:
        q = urllib.parse.urlencode(
            {
                "provider": "gmail",
                "status": "error",
                "source": "tool_mail",
                "error": str(exc),
            }
        )
    return RedirectResponse(f"{settings.CONSOLE_PUBLIC_ORIGIN}/integrations/callback?{q}", status_code=302)


@router.get("/oauth/callback/outlook")
async def outlook_callback(request: Request):
    callback_url = _callback_url(request)
    try:
        out = await _mailcli_post("/internal/oauth/outlook/exchange", json_body={"callback_url": callback_url})
        params = {"provider": "outlook", "status": "success", "source": "tool_mail"}
        if isinstance(out, dict):
            business_profile_id = str(out.get("business_profile_id") or "").strip()
            connection_id = str(out.get("connection_id") or out.get("id") or "").strip()
            if business_profile_id:
                params["business_profile_id"] = business_profile_id
            if connection_id:
                params["connection_id"] = connection_id
        q = urllib.parse.urlencode(params)
    except Exception as exc:
        q = urllib.parse.urlencode(
            {
                "provider": "outlook",
                "status": "error",
                "source": "tool_mail",
                "error": str(exc),
            }
        )
    return RedirectResponse(f"{settings.CONSOLE_PUBLIC_ORIGIN}/integrations/callback?{q}", status_code=302)


async def _create_tasks_for_attachments(
    db: AsyncSession,
    business_profile_id: str,
    provider: str,
    attachments: list[dict[str, Any]],
    owner_user_id: Optional[str] = None,
) -> int:
    created = 0
    try:
        bp_uuid = UUID(business_profile_id)
    except Exception:
        bp_uuid = None  # type: ignore[assignment]
    normalized_owner_user_id = _normalize_optional_uuid(owner_user_id)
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
                **(
                    {
                        "mail_owner_user_id": normalized_owner_user_id,
                        "source_connection_user_id": normalized_owner_user_id,
                        "source_connection_owner_user_id": normalized_owner_user_id,
                    }
                    if normalized_owner_user_id
                    else {}
                ),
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
    owner_user_id = _extract_mail_owner_user_id(out)
    if bp_id and attachments:
        await _create_tasks_for_attachments(
            db,
            str(bp_id),
            "gmail",
            list(attachments),
            owner_user_id=owner_user_id,
        )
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
    owner_user_id = _normalize_optional_uuid(user_id) or _extract_mail_owner_user_id(out)
    if bp_id and attachments:
        await _create_tasks_for_attachments(
            db,
            str(bp_id),
            "outlook",
            list(attachments),
            owner_user_id=owner_user_id,
        )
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
    owner_user_id = _extract_mail_owner_user_id(out)
    if bp_id and attachments:
        await _create_tasks_for_attachments(
            db,
            str(bp_id),
            "email_forwarding_ses",
            list(attachments),
            owner_user_id=owner_user_id,
        )
    return {"status": "ok"}
