from __future__ import annotations

import urllib.parse
from typing import Any
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse

from app.api import deps
from app.core.config import settings

router = APIRouter()


def _internal_headers() -> dict[str, str]:
    if not settings.ACCOUNTINGCLI_INTERNAL_API_KEY:
        raise HTTPException(status_code=500, detail="ACCOUNTINGCLI_INTERNAL_API_KEY not configured")
    return {"X-Internal-API-Key": settings.ACCOUNTINGCLI_INTERNAL_API_KEY}


async def _accountingcli_post(path: str, *, json_body: dict[str, Any], params: dict[str, Any] | None = None) -> dict[str, Any]:
    base = settings.ACCOUNTINGCLI_URL.rstrip("/")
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
    base = settings.ACCOUNTINGCLI_URL.rstrip("/")
    async with httpx.AsyncClient(timeout=120.0) as client:
        resp = await client.get(
            f"{base}{path}",
            headers=_internal_headers(),
            params=params,
        )
        resp.raise_for_status()
        return resp.json()


@router.post("/oauth/{provider}/authorize-url")
async def authorize_url(
    provider: str,
    payload: dict[str, Any],
    current_user: dict = Depends(deps.get_current_user),
):
    business_profile_id = payload.get("business_profile_id")
    referrer_url = payload.get("referrer_url")
    if not business_profile_id:
        raise HTTPException(status_code=400, detail="business_profile_id required")
    return await _accountingcli_post(
        f"/internal/oauth/{provider}/authorize-url",
        json_body={
            "business_profile_id": business_profile_id,
            "user_id": current_user["id"],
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
async def status(provider: str, business_profile_id: UUID, current_user: dict = Depends(deps.get_current_user)):
    return await _accountingcli_get(
        f"/internal/oauth/{provider}/status",
        params={"business_profile_id": str(business_profile_id)},
    )


@router.post("/oauth/{provider}/disconnect")
async def disconnect(
    provider: str,
    payload: dict[str, Any],
    current_user: dict = Depends(deps.get_current_user),
):
    business_profile_id = payload.get("business_profile_id")
    if not business_profile_id:
        raise HTTPException(status_code=400, detail="business_profile_id required")
    return await _accountingcli_post(
        f"/internal/oauth/{provider}/disconnect",
        json_body={
            "business_profile_id": business_profile_id,
            "user_id": current_user["id"],
        },
    )


@router.post("/sync/{provider}")
async def trigger_sync(provider: str, payload: dict[str, Any], current_user: dict = Depends(deps.get_current_user)):
    business_profile_id = payload.get("business_profile_id")
    sync_types = payload.get("sync_types") or ["bank-transactions"]
    if not business_profile_id:
        raise HTTPException(status_code=400, detail="business_profile_id required")
    return await _accountingcli_post(
        f"/internal/sync/{provider}",
        json_body={
            "business_profile_id": business_profile_id,
            "user_id": current_user["id"],
            "sync_types": sync_types,
        },
    )


@router.get("/bank-transactions")
async def list_bank_transactions(
    business_profile_id: UUID,
    provider: str,
    since: str | None = None,
    current_user: dict = Depends(deps.get_current_user),
):
    params: dict[str, Any] = {
        "business_profile_id": str(business_profile_id),
        "provider": provider,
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
    current_user: dict = Depends(deps.get_current_user),
):
    params: dict[str, Any] = {
        "business_profile_id": str(business_profile_id),
        "provider": provider,
    }
    if since:
        params["since"] = since
    return await _accountingcli_get(
        "/internal/data/invoices",
        params=params,
    )
