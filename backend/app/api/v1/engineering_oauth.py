from __future__ import annotations

import base64
import logging
import secrets
from datetime import datetime
from typing import Any, Dict, Literal, Optional
from urllib.parse import urlencode
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps, rbac
from app.core.config import settings
from app.core.database import get_db
from app.models.engineering_oauth import EngineeringOAuthState
from app.models.engineering_ops import EngineeringIntegrationConfig
from app.models.task import BusinessProfile
from app.services.integration_crypto import encrypt_secret, has_configured_key

logger = logging.getLogger(__name__)
router = APIRouter()

Provider = Literal["github_mcp", "linear_mcp", "notion_mcp"]


class OAuthStartResponse(BaseModel):
    auth_url: str
    state: str


async def _require_business_exists(db: AsyncSession, business_profile_id: UUID) -> BusinessProfile:
    result = await db.execute(select(BusinessProfile).where(BusinessProfile.id == business_profile_id))
    profile = result.scalar_one_or_none()
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Business profile not found")
    return profile


async def _get_or_create_config(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    provider: str,
    created_by: Optional[UUID],
) -> EngineeringIntegrationConfig:
    result = await db.execute(
        select(EngineeringIntegrationConfig).where(
            EngineeringIntegrationConfig.business_profile_id == business_profile_id,
            EngineeringIntegrationConfig.provider == provider,
        )
    )
    row = result.scalar_one_or_none()
    if row:
        return row
    row = EngineeringIntegrationConfig(
        business_profile_id=business_profile_id,
        provider=provider,
        enabled=False,
        auth_type="oauth",
        token_encrypted=None,
        config={},
        created_by=created_by,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


def _callback_url(provider: str) -> str:
    # OAuth providers redirect back to the backend API. In production this is often the same
    # origin as the frontend (reverse proxy). In local dev it's typically localhost:8000.
    origin = (getattr(settings, "BACKEND_PUBLIC_ORIGIN", "") or "http://localhost:8000").rstrip("/")
    return f"{origin}/api/v1/engineering-oauth/callback/{provider}"


def _frontend_callback_redirect(provider: str, ok: bool, error: Optional[str] = None) -> str:
    origin = (getattr(settings, "CONSOLE_PUBLIC_ORIGIN", "") or "http://localhost:5174").rstrip("/")
    params = {"provider": provider, "status": "success" if ok else "error"}
    if error:
        params["error"] = error[:200]
    return f"{origin}/integrations/callback?{urlencode(params)}"


@router.post("/{business_profile_id}/{provider}/start", response_model=OAuthStartResponse)
async def start_oauth(
    business_profile_id: UUID,
    provider: Provider,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
    _: Any = Depends(rbac.superadmin_only),
):
    if not has_configured_key():
        raise HTTPException(status_code=400, detail="INTEGRATION_ENCRYPTION_KEY is not configured")
    await _require_business_exists(db, business_profile_id)

    created_by = UUID(current_user["id"])
    await _get_or_create_config(db, business_profile_id=business_profile_id, provider=provider, created_by=created_by)

    state_token = secrets.token_urlsafe(32)
    row = EngineeringOAuthState(
        state=state_token,
        provider=provider,
        business_profile_id=business_profile_id,
        created_by=created_by,
    )
    db.add(row)
    await db.commit()

    redirect_uri = _callback_url(provider)

    if provider == "github_mcp":
        if not settings.GITHUB_OAUTH_CLIENT_ID or not settings.GITHUB_OAUTH_CLIENT_SECRET:
            raise HTTPException(status_code=400, detail="GitHub OAuth client not configured")
        scopes = (settings.GITHUB_OAUTH_SCOPES or "repo,read:org").strip()
        q = {
            "client_id": settings.GITHUB_OAUTH_CLIENT_ID,
            "redirect_uri": redirect_uri,
            "state": state_token,
            "scope": scopes,
        }
        auth_url = f"https://github.com/login/oauth/authorize?{urlencode(q)}"
    elif provider == "linear_mcp":
        if not settings.LINEAR_OAUTH_CLIENT_ID or not settings.LINEAR_OAUTH_CLIENT_SECRET:
            raise HTTPException(status_code=400, detail="Linear OAuth client not configured")
        scopes = (settings.LINEAR_OAUTH_SCOPES or "read,write").strip()
        q = {
            "client_id": settings.LINEAR_OAUTH_CLIENT_ID,
            "redirect_uri": redirect_uri,
            "state": state_token,
            "response_type": "code",
            "scope": scopes,
        }
        auth_url = f"https://linear.app/oauth/authorize?{urlencode(q)}"
    elif provider == "notion_mcp":
        if not settings.NOTION_OAUTH_CLIENT_ID or not settings.NOTION_OAUTH_CLIENT_SECRET:
            raise HTTPException(status_code=400, detail="Notion OAuth client not configured")
        q = {
            "client_id": settings.NOTION_OAUTH_CLIENT_ID,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "state": state_token,
            "owner": "user",
        }
        auth_url = f"https://api.notion.com/v1/oauth/authorize?{urlencode(q)}"
    else:
        raise HTTPException(status_code=400, detail="Unsupported provider")

    return OAuthStartResponse(auth_url=auth_url, state=state_token)


async def _consume_state(db: AsyncSession, provider: str, state: str) -> EngineeringOAuthState:
    if not state:
        raise HTTPException(status_code=400, detail="Missing state")
    result = await db.execute(select(EngineeringOAuthState).where(EngineeringOAuthState.state == state))
    row = result.scalar_one_or_none()
    if not row or row.provider != provider:
        raise HTTPException(status_code=400, detail="Invalid state")
    if row.expires_at and row.expires_at < datetime.utcnow():
        await db.execute(delete(EngineeringOAuthState).where(EngineeringOAuthState.id == row.id))
        await db.commit()
        raise HTTPException(status_code=400, detail="State expired")
    await db.execute(delete(EngineeringOAuthState).where(EngineeringOAuthState.id == row.id))
    await db.commit()
    return row


@router.get("/callback/{provider}")
async def oauth_callback(
    provider: Provider,
    request: Request,
    code: Optional[str] = Query(default=None),
    state: Optional[str] = Query(default=None),
    error: Optional[str] = Query(default=None),
    error_description: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
):
    # Provider error short-circuit.
    if error:
        return RedirectResponse(_frontend_callback_redirect(provider, ok=False, error=error_description or error))
    if not code:
        return RedirectResponse(_frontend_callback_redirect(provider, ok=False, error="missing_code"))

    try:
        st = await _consume_state(db, provider, state or "")
        business_profile_id = st.business_profile_id
    except Exception as exc:
        return RedirectResponse(_frontend_callback_redirect(provider, ok=False, error=str(exc)))

    if not has_configured_key():
        return RedirectResponse(_frontend_callback_redirect(provider, ok=False, error="missing_encryption_key"))

    redirect_uri = _callback_url(provider)

    access_token = ""
    token_payload: Dict[str, Any] = {}
    try:
        if provider == "github_mcp":
            token_url = "https://github.com/login/oauth/access_token"
            data = {
                "client_id": settings.GITHUB_OAUTH_CLIENT_ID,
                "client_secret": settings.GITHUB_OAUTH_CLIENT_SECRET,
                "code": code,
                "redirect_uri": redirect_uri,
                "state": state,
            }
            headers = {"Accept": "application/json"}
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.post(token_url, data=data, headers=headers)
            resp.raise_for_status()
            token_payload = resp.json()
            access_token = str(token_payload.get("access_token") or "").strip()
        elif provider == "linear_mcp":
            token_url = "https://api.linear.app/oauth/token"
            data = {
                "client_id": settings.LINEAR_OAUTH_CLIENT_ID,
                "client_secret": settings.LINEAR_OAUTH_CLIENT_SECRET,
                "code": code,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            }
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.post(token_url, data=data)  # Linear requires form-encoded, not JSON
            resp.raise_for_status()
            token_payload = resp.json()
            access_token = str(token_payload.get("access_token") or "").strip()
        elif provider == "notion_mcp":
            token_url = "https://api.notion.com/v1/oauth/token"
            basic = base64.b64encode(f"{settings.NOTION_OAUTH_CLIENT_ID}:{settings.NOTION_OAUTH_CLIENT_SECRET}".encode("utf-8")).decode("utf-8")
            headers = {
                "Authorization": f"Basic {basic}",
                "Content-Type": "application/json",
            }
            data = {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
            }
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.post(token_url, json=data, headers=headers)
            resp.raise_for_status()
            token_payload = resp.json()
            access_token = str(token_payload.get("access_token") or "").strip()
        else:
            raise ValueError("Unsupported provider")
    except Exception as exc:
        # Log the full response body so we can diagnose the exact rejection reason
        # (redirect_uri_mismatch, invalid_client, invalid_grant, etc.)
        resp_body = ""
        try:
            resp_body = resp.text  # type: ignore[possibly-undefined]
        except Exception:
            pass
        logger.warning(
            "OAuth token exchange failed provider=%s redirect_uri=%s error=%s body=%s",
            provider,
            redirect_uri,
            exc,
            resp_body,
        )
        return RedirectResponse(_frontend_callback_redirect(provider, ok=False, error="token_exchange_failed"))

    if not access_token:
        return RedirectResponse(_frontend_callback_redirect(provider, ok=False, error="missing_access_token"))

    # Persist onto EngineeringIntegrationConfig
    result = await db.execute(
        select(EngineeringIntegrationConfig).where(
            EngineeringIntegrationConfig.business_profile_id == business_profile_id,
            EngineeringIntegrationConfig.provider == provider,
        )
    )
    cfg = result.scalar_one_or_none()
    if not cfg:
        cfg = EngineeringIntegrationConfig(
            business_profile_id=business_profile_id,
            provider=provider,
            enabled=True,
            auth_type="oauth",
            token_encrypted=None,
            config={},
        )
        db.add(cfg)

    cfg.enabled = True
    cfg.auth_type = "oauth"
    cfg.token_encrypted = encrypt_secret(access_token).value
    # Keep a small audit trail without leaking the token.
    config = cfg.config if isinstance(cfg.config, dict) else {}
    config["oauth"] = {
        "provider": provider,
        "connected_at": datetime.utcnow().isoformat(),
        "raw": {k: token_payload.get(k) for k in ["token_type", "scope", "expires_in"] if k in token_payload},
    }
    cfg.config = config
    cfg.last_error = None
    cfg.updated_at = datetime.utcnow()
    await db.commit()

    return RedirectResponse(_frontend_callback_redirect(provider, ok=True))
