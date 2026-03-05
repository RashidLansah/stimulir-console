from __future__ import annotations

import urllib.parse
from typing import Any
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.v1.business_settings import check_business_access
from app.core.config import settings
from app.core.database import get_db
from app.models.business_settings import BusinessSettings
from app.models.integration import PlatformIntegrationSetting
from app.models.user import User
from app.services.tool_endpoint_resolver import resolve_tool_base_url

router = APIRouter()

PROVIDER_DEFAULTS: dict[str, dict[str, bool]] = {
    "xero": {"enabled": True, "superadmin_only": False},
    "quickbooks": {"enabled": True, "superadmin_only": False},
    "free_agent": {"enabled": True, "superadmin_only": False},
}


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
        resp.raise_for_status()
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


def _parse_business_profile_uuid(raw_business_profile_id: Any) -> UUID:
    if not raw_business_profile_id:
        raise HTTPException(status_code=400, detail="business_profile_id required")
    try:
        return UUID(str(raw_business_profile_id))
    except Exception as exc:
        raise HTTPException(status_code=400, detail="business_profile_id must be a valid UUID") from exc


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
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_profile_id = payload.get("business_profile_id")
    referrer_url = payload.get("referrer_url")
    business_uuid = _parse_business_profile_uuid(business_profile_id)
    await check_business_access(db, business_uuid, current_user["id"])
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
async def callback(provider: str, request: Request):
    callback_url = str(request.url)
    try:
        result = await _accountingcli_post(
            f"/internal/oauth/{provider}/exchange",
            json_body={"callback_url": callback_url},
        )
        connection_id = str(result.get("business_profile_id") or "")
        params = {
            "provider": provider,
            "status": "success",
        }
        if connection_id:
            params["connection_id"] = connection_id
        q = urllib.parse.urlencode(params)
    except Exception as e:
        q = urllib.parse.urlencode(
            {
                "provider": provider,
                "status": "error",
                "error": str(e),
            }
        )
    return RedirectResponse(f"{settings.CONSOLE_PUBLIC_ORIGIN}/integrations/callback?{q}", status_code=302)


@router.get("/oauth/{provider}/status")
async def status(
    provider: str,
    business_profile_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    await check_business_access(db, business_profile_id, current_user["id"])
    await _assert_accounting_provider_access(db, provider, business_profile_id, current_user)
    return await _accountingcli_get(
        f"/internal/oauth/{provider}/status",
        params={
            "business_profile_id": str(business_profile_id),
            "user_id": str(current_user["id"]),
        },
    )


@router.post("/oauth/{provider}/disconnect")
async def disconnect(
    provider: str,
    payload: dict[str, Any],
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = _parse_business_profile_uuid(payload.get("business_profile_id"))
    await check_business_access(db, business_uuid, current_user["id"])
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
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = _parse_business_profile_uuid(payload.get("business_profile_id"))
    sync_types = payload.get("sync_types") or ["bank-transactions"]
    await check_business_access(db, business_uuid, current_user["id"])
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
    business_profile_id: UUID,
    provider: str,
    since: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    await check_business_access(db, business_profile_id, current_user["id"])
    await _assert_accounting_provider_access(db, provider, business_profile_id, current_user)
    params: dict[str, Any] = {
        "business_profile_id": str(business_profile_id),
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
    business_profile_id: UUID,
    provider: str,
    since: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    await check_business_access(db, business_profile_id, current_user["id"])
    await _assert_accounting_provider_access(db, provider, business_profile_id, current_user)
    params: dict[str, Any] = {
        "business_profile_id": str(business_profile_id),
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
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = _parse_business_profile_uuid(payload.get("business_profile_id"))
    publish_payload = payload.get("payload")
    idempotency_key = payload.get("idempotency_key")
    await check_business_access(db, business_uuid, current_user["id"])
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
