from __future__ import annotations

import logging
import urllib.parse
from datetime import datetime
from typing import Any
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Header, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.v1 import integrations as integrations_api
from app.api.business_scope import resolve_authorized_business_scope
from app.core.config import settings
from app.core.database import get_db
from app.models.capability_invocation import CapabilityInvocation
from app.models.business_settings import BusinessSettings
from app.models.integration import PlatformIntegrationSetting
from app.models.user import User
from app.services.tool_endpoint_resolver import resolve_tool_base_url
from app.services.tool_connection_state import sync_accounting_projection_from_tool_truth

router = APIRouter()
logger = logging.getLogger(__name__)

PROVIDER_DEFAULTS: dict[str, dict[str, bool]] = {
    "xero": {"enabled": True, "superadmin_only": False},
    "quickbooks": {"enabled": True, "superadmin_only": False},
    "free_agent": {"enabled": True, "superadmin_only": False},
}


def _callback_url(request: Request) -> str:
    origin = (getattr(settings, "BACKEND_PUBLIC_ORIGIN", "") or "http://localhost:8000").rstrip("/")
    path = request.url.path
    query = request.url.query
    return f"{origin}{path}?{query}" if query else f"{origin}{path}"


def _query_param_value(value: str | None, key: str) -> str:
    raw_value = str(value or "").strip()
    if not raw_value:
        return ""
    try:
        parsed = urllib.parse.urlparse(raw_value)
        return str(urllib.parse.parse_qs(parsed.query).get(key, [""])[0] or "").strip()
    except Exception:
        return ""


def _business_profile_id_from_invocation(invocation: CapabilityInvocation) -> str:
    scope = invocation.scope if isinstance(invocation.scope, dict) else {}
    args = invocation.args if isinstance(invocation.args, dict) else {}
    return str(
        scope.get("businessProfileId")
        or scope.get("business_profile_id")
        or args.get("business_profile_id")
        or args.get("businessProfileId")
        or ""
    ).strip()


def _update_invocation_cards(cards: Any, *, provider: str, next_status: str) -> list[dict[str, Any]]:
    updated_cards: list[dict[str, Any]] = []
    matched = False
    normalized_provider = str(provider or "").strip().lower()
    for item in cards or []:
        if not isinstance(item, dict):
            continue
        next_card = dict(item)
        if not matched and next_card.get("type") == "integration_connect":
            payload_obj = next_card.get("payload")
            payload: dict[str, Any] = dict(payload_obj) if isinstance(payload_obj, dict) else {}
            card_provider = str(payload.get("provider") or "").strip().lower()
            if not normalized_provider or not card_provider or card_provider == normalized_provider:
                next_card["status"] = next_status
                matched = True
        updated_cards.append(next_card)
    if not matched and len(updated_cards) == 1:
        updated_cards[0]["status"] = next_status
    return updated_cards


async def _find_pending_invocation_by_oauth_state(
    db: AsyncSession,
    *,
    provider: str,
    oauth_state: str,
) -> CapabilityInvocation | None:
    normalized_state = str(oauth_state or "").strip()
    normalized_provider = str(provider or "").strip().lower()
    if not normalized_state or not normalized_provider:
        return None

    result = await db.execute(
        select(CapabilityInvocation)
        .where(
            CapabilityInvocation.capability_key == "connect_integration",
            CapabilityInvocation.status.in_(("pending", "running", "pending_confirmation")),
            CapabilityInvocation.ui_state["oauthState"].astext == normalized_state,
            CapabilityInvocation.args["provider"].astext == normalized_provider,
        )
        .order_by(CapabilityInvocation.created_at.desc())
    )
    return result.scalars().first()


async def _finalize_invocation_from_oauth_callback(
    db: AsyncSession,
    *,
    invocation: CapabilityInvocation,
    provider: str,
    success: bool,
    source: str,
    connection_id: str | None = None,
    business_profile_id: str | None = None,
    error: str | None = None,
) -> None:
    result_payload = invocation.result if isinstance(invocation.result, dict) else {}
    next_status = "complete" if success else "failed"
    updated_cards = _update_invocation_cards(result_payload.get("cards"), provider=provider, next_status=next_status)
    effective_business_profile_id = str(business_profile_id or _business_profile_id_from_invocation(invocation) or "").strip()
    oauth_payload = {
        key: value
        for key, value in {
            "provider": provider,
            "source": source,
            "businessProfileId": effective_business_profile_id or None,
            "connectionId": str(connection_id or "").strip() or None,
        }.items()
        if value not in (None, "")
    }
    invocation.status = "completed" if success else "failed"
    invocation.completed_at = datetime.utcnow()
    invocation.error = None if success else (str(error or "OAuth failed").strip() or "OAuth failed")
    invocation.result = {
        **result_payload,
        "success": success,
        "data": {
            **dict(result_payload.get("data") or {}),
            "oauth": oauth_payload,
        },
        "error": None if success else invocation.error,
        "cards": updated_cards,
        "uiActions": [
            {"type": "refresh", "targets": ["integrations", "setup"]},
            {
                "type": "toast",
                "tone": "success" if success else "error",
                "message": "OAuth flow completed." if success else invocation.error,
            },
        ],
    }

    created_by = getattr(invocation, "created_by", None)
    if success and effective_business_profile_id and created_by:
        try:
            await sync_accounting_projection_from_tool_truth(
                db,
                business_profile_id=UUID(effective_business_profile_id),
                provider=provider,
                owner_user_id=str(created_by),
            )
        except Exception:
            logger.warning(
                "Failed to sync accounting projection after OAuth callback provider=%s business_profile_id=%s invocation_id=%s",
                provider,
                effective_business_profile_id,
                invocation.id,
                exc_info=True,
            )
    await db.flush()

def _internal_headers() -> dict[str, str]:
    if not settings.ACCOUNTINGCLI_INTERNAL_API_KEY:
        raise HTTPException(status_code=500, detail="ACCOUNTINGCLI_INTERNAL_API_KEY not configured")
    return {"X-Internal-API-Key": settings.ACCOUNTINGCLI_INTERNAL_API_KEY}


def _accountingcli_base_url() -> str:
    raw = str(settings.ACCOUNTINGCLI_URL or "").strip()
    base = resolve_tool_base_url(raw)
    if not base:
        raise HTTPException(status_code=500, detail="ACCOUNTINGCLI_URL not configured")
    return base.rstrip("/")


async def _accountingcli_post(path: str, *, json_body: dict[str, Any], params: dict[str, Any] | None = None) -> dict[str, Any]:
    base = _accountingcli_base_url()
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
            detail = ""
            try:
                payload = resp.json()
                if isinstance(payload, dict):
                    detail = str(payload.get("detail") or payload.get("error") or "").strip()
            except Exception:
                detail = ""
            if not detail:
                detail = str(resp.text or "").strip()
            if detail:
                raise HTTPException(status_code=resp.status_code, detail=detail) from exc
            raise
        return resp.json()


async def _accountingcli_get(path: str, *, params: dict[str, Any] | None = None) -> Any:
    base = _accountingcli_base_url()
    async with httpx.AsyncClient(timeout=120.0) as client:
        resp = await client.get(
            f"{base}{path}",
            headers=_internal_headers(),
            params=params,
        )
        resp.raise_for_status()
        return resp.json()


def _normalize_provider_overrides(raw_value: Any) -> dict[str, bool]:
    if not isinstance(raw_value, dict):
        return {}
    cleaned: dict[str, bool] = {}
    for key, value in raw_value.items():
        provider = str(key).strip().lower()
        if provider in PROVIDER_DEFAULTS:
            cleaned[provider] = bool(value)
    return cleaned


async def _is_user_superadmin(db: AsyncSession, user_id: str) -> bool:
    try:
        user_uuid = UUID(str(user_id))
    except Exception:
        return False
    result = await db.execute(select(User.is_superadmin).where(User.id == user_uuid))
    return bool(result.scalar_one_or_none())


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


async def _assert_accounting_provider_access(
    db: AsyncSession,
    provider: str,
    business_profile_id: UUID,
    current_user: dict,
) -> None:
    normalized_provider = str(provider or "").strip().lower()
    defaults = PROVIDER_DEFAULTS.get(normalized_provider)
    if not defaults:
        raise HTTPException(status_code=400, detail=f"Unsupported provider: {provider}")

    settings_row = (
        await db.execute(
            select(
                PlatformIntegrationSetting.enabled,
                PlatformIntegrationSetting.superadmin_only,
            ).where(PlatformIntegrationSetting.provider == normalized_provider)
        )
    ).first()
    platform_enabled = bool(defaults["enabled"]) if settings_row is None else bool(settings_row[0])
    superadmin_only = bool(defaults["superadmin_only"]) if settings_row is None else bool(settings_row[1])
    if not platform_enabled:
        raise HTTPException(status_code=403, detail=f"{normalized_provider} is disabled at platform level")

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
    provider_enabled_for_business = provider_overrides.get(normalized_provider, bool(defaults["enabled"]))
    if not business_enabled:
        raise HTTPException(status_code=403, detail="Integrations are disabled for this business")
    if not provider_enabled_for_business:
        raise HTTPException(status_code=403, detail=f"{normalized_provider} is disabled for this business")

    if superadmin_only and not await _is_user_superadmin(db, str(current_user.get("id") or "")):
        raise HTTPException(status_code=403, detail=f"{normalized_provider} is restricted to superadmins")


@router.post("/oauth/{provider}/authorize-url")
async def authorize_url(
    provider: str,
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
        context=f"{provider} accounting authorize",
    )
    await _assert_accounting_provider_access(db, provider, business_uuid, current_user)
    end_user_id = f"bp:{business_uuid}:u:{current_user['id']}"
    return await _accountingcli_post(
        f"/internal/oauth/{provider}/authorize-url",
        json_body={
            "business_profile_id": str(business_uuid),
            "user_id": current_user["id"],
            "end_user_id": end_user_id,
            "referrer_url": referrer_url,
        },
    )


@router.get("/oauth/callback/{provider}")
async def callback(
    provider: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    callback_url = _callback_url(request)
    oauth_state = _query_param_value(callback_url, "state")
    invocation = await _find_pending_invocation_by_oauth_state(
        db,
        provider=provider,
        oauth_state=oauth_state,
    )
    try:
        out = await _accountingcli_post(
            f"/internal/oauth/{provider}/exchange",
            json_body={"callback_url": callback_url},
        )
        business_profile_id = str(
            out.get("business_profile_id")
            or out.get("businessProfileId")
            or (invocation and _business_profile_id_from_invocation(invocation))
            or ""
        ).strip()
        connection_id = str(out.get("connection_id") or out.get("id") or "").strip()
        created_by = getattr(invocation, "created_by", None) if invocation is not None else None
        if invocation is not None and business_profile_id and created_by:
            owner_result = await db.execute(select(User).where(User.id == created_by))
            owner = owner_result.scalar_one_or_none()
            if owner is not None:
                await integrations_api.handle_oauth_callback(
                    provider=provider,
                    connection_id=connection_id or f"tool_accounting:{provider}:{created_by}",
                    business_profile_id=UUID(business_profile_id),
                    req=request,
                    db=db,
                    current_user={
                        "id": str(owner.id),
                        "email": str(owner.email or "").strip(),
                    },
                )
        if invocation is not None:
            await _finalize_invocation_from_oauth_callback(
                db,
                invocation=invocation,
                provider=provider,
                success=True,
                source="tool_accounting",
                connection_id=connection_id or None,
                business_profile_id=business_profile_id or None,
            )
            await db.commit()
        params = {
            "provider": provider,
            "status": "success",
            "source": "tool_accounting",
        }
        if isinstance(out, dict):
            if business_profile_id:
                params["business_profile_id"] = business_profile_id
            if connection_id:
                params["connection_id"] = connection_id
        q = urllib.parse.urlencode(params)
    except Exception as e:
        if invocation is not None:
            try:
                await _finalize_invocation_from_oauth_callback(
                    db,
                    invocation=invocation,
                    provider=provider,
                    success=False,
                    source="tool_accounting",
                    error=str(e),
                )
                await db.commit()
            except Exception:
                await db.rollback()
        q = urllib.parse.urlencode(
            {
                "provider": provider,
                "status": "error",
                "source": "tool_accounting",
                "error": str(e),
            }
        )
    return RedirectResponse(f"{settings.CONSOLE_PUBLIC_ORIGIN}/integrations/callback?{q}", status_code=302)


@router.get("/oauth/{provider}/status")
async def status(
    provider: str,
    request: Request,
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        db=db,
        current_user=current_user,
        context=f"{provider} accounting status",
    )
    await _assert_accounting_provider_access(db, provider, resolved_business_profile_id, current_user)
    out = await _accountingcli_get(
        f"/internal/oauth/{provider}/status",
        params={
            "business_profile_id": str(resolved_business_profile_id),
            "user_id": str(current_user["id"]),
        },
    )
    owner_user_id = str(out.get("owner_user_id") or current_user["id"]).strip() or str(current_user["id"])
    await sync_accounting_projection_from_tool_truth(
        db,
        business_profile_id=resolved_business_profile_id,
        provider=provider,
        owner_user_id=owner_user_id,
    )
    return out


@router.post("/oauth/{provider}/disconnect")
async def disconnect(
    provider: str,
    payload: dict[str, Any],
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.get("business_profile_id"),
        db=db,
        current_user=current_user,
        context=f"{provider} accounting disconnect",
    )
    await _assert_accounting_provider_access(db, provider, business_uuid, current_user)
    return await _accountingcli_post(
        f"/internal/oauth/{provider}/disconnect",
        json_body={
            "business_profile_id": str(business_uuid),
            "user_id": current_user["id"],
        },
    )


@router.post("/sync/{provider}")
async def trigger_sync(
    provider: str,
    payload: dict[str, Any],
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.get("business_profile_id"),
        db=db,
        current_user=current_user,
        context=f"{provider} accounting sync",
    )
    sync_types = payload.get("sync_types") or ["bank-transactions"]
    await _assert_accounting_provider_access(db, provider, business_uuid, current_user)
    return await _accountingcli_post(
        f"/internal/sync/{provider}",
        json_body={
            "business_profile_id": str(business_uuid),
            "user_id": current_user["id"],
            "sync_types": sync_types,
        },
    )


@router.get("/bank-transactions")
async def list_bank_transactions(
    request: Request,
    provider: str,
    business_profile_id: UUID | None = None,
    since: str | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        db=db,
        current_user=current_user,
        context=f"{provider} bank transactions",
    )
    await _assert_accounting_provider_access(db, provider, resolved_business_profile_id, current_user)
    params: dict[str, Any] = {
        "business_profile_id": str(resolved_business_profile_id),
        "provider": provider,
        "user_id": str(current_user["id"]),
    }
    if since:
        params["since"] = since
    return await _accountingcli_get(
        "/internal/data/bank-transactions",
        params=params,
    )


@router.get("/invoices")
async def list_invoices(
    request: Request,
    provider: str,
    business_profile_id: UUID | None = None,
    since: str | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        db=db,
        current_user=current_user,
        context=f"{provider} invoices",
    )
    await _assert_accounting_provider_access(db, provider, resolved_business_profile_id, current_user)
    params: dict[str, Any] = {
        "business_profile_id": str(resolved_business_profile_id),
        "provider": provider,
        "user_id": str(current_user["id"]),
    }
    if since:
        params["since"] = since
    return await _accountingcli_get(
        "/internal/data/invoices",
        params=params,
    )


@router.post("/publish/{provider}")
async def publish_invoice(
    provider: str,
    payload: dict[str, Any],
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.get("business_profile_id"),
        db=db,
        current_user=current_user,
        context=f"{provider} invoice publish",
    )
    publish_payload = payload.get("payload")
    idempotency_key = payload.get("idempotency_key")
    await _assert_accounting_provider_access(db, provider, business_uuid, current_user)
    if not isinstance(publish_payload, dict) or not publish_payload:
        raise HTTPException(status_code=422, detail="payload must include non-empty 'payload' object")
    body: dict[str, Any] = {
        "business_profile_id": str(business_uuid),
        "user_id": str(current_user["id"]),
        "payload": publish_payload,
    }
    if idempotency_key:
        body["idempotency_key"] = str(idempotency_key)
    return await _accountingcli_post(
        f"/internal/publish/{provider}",
        json_body=body,
    )
