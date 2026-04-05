from __future__ import annotations

import base64
import logging
import secrets
from datetime import datetime
from typing import Any, Dict, Literal, Optional
from urllib.parse import urlencode
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.business_scope import resolve_authorized_business_scope
from app.core.config import settings
from app.core.database import get_db
from app.models.capability_invocation import CapabilityInvocation
from app.models.engineering_oauth import EngineeringOAuthState
from app.models.engineering_ops import EngineeringIntegrationConfig
from app.services.integration_crypto import encrypt_secret, has_configured_key

logger = logging.getLogger(__name__)
router = APIRouter()

Provider = Literal["github_mcp", "linear_mcp", "notion_mcp", "anthropic", "openai_codex"]


class OAuthStartResponse(BaseModel):
    auth_url: str
    state: str


async def _get_or_create_config(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    provider: str,
    owner_user_id: UUID,
    created_by: Optional[UUID],
) -> EngineeringIntegrationConfig:
    result = await db.execute(
        select(EngineeringIntegrationConfig).where(
            EngineeringIntegrationConfig.business_profile_id == business_profile_id,
            EngineeringIntegrationConfig.provider == provider,
            EngineeringIntegrationConfig.owner_user_id == owner_user_id,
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
        owner_user_id=owner_user_id,
        created_by=created_by,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


def _current_user_uuid(current_user: dict) -> UUID:
    raw = str(current_user.get("id") or "").strip()
    try:
        return UUID(raw)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid authenticated user id") from exc


async def _resolve_required_business_profile_id(
    *,
    request: Request,
    x_business_profile_id: str | None,
    business_profile_id: UUID | str | None,
    db: AsyncSession,
    current_user: dict,
    context: str,
) -> UUID:
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        required=True,
        context=context,
    )
    if scope is None:
        raise HTTPException(status_code=400, detail=f"business_profile_id is required for {context}")
    return scope.business_profile_id


def _callback_url(provider: str) -> str:
    # OAuth providers redirect back to the backend API. In production this is often the same
    # origin as the frontend (reverse proxy). In local dev it's typically localhost:8000.
    origin = (getattr(settings, "BACKEND_PUBLIC_ORIGIN", "") or "http://localhost:8000").rstrip("/")
    return f"{origin}/api/v1/engineering-oauth/callback/{provider}"


def _provider_redirect_uri(provider: str) -> str:
    provider = str(provider or "").strip().lower()
    explicit_redirect_uri = ""
    if provider == "github_mcp":
        explicit_redirect_uri = str(settings.GITHUB_OAUTH_REDIRECT_URI or "").strip()
    elif provider == "linear_mcp":
        explicit_redirect_uri = str(settings.LINEAR_OAUTH_REDIRECT_URI or "").strip()
    elif provider == "notion_mcp":
        explicit_redirect_uri = str(settings.NOTION_OAUTH_REDIRECT_URI or "").strip()

    return explicit_redirect_uri or _callback_url(provider)


def _frontend_callback_redirect(
    provider: str,
    ok: bool,
    error: Optional[str] = None,
    *,
    source: str | None = None,
    business_profile_id: UUID | str | None = None,
    connection_id: UUID | str | None = None,
) -> str:
    origin = (getattr(settings, "CONSOLE_PUBLIC_ORIGIN", "") or "http://localhost:5174").rstrip("/")
    params = {"provider": provider, "status": "success" if ok else "error"}
    if error:
        params["error"] = error[:200]
    if source:
        params["source"] = str(source).strip()
    if business_profile_id:
        params["business_profile_id"] = str(business_profile_id).strip()
    if connection_id:
        params["connection_id"] = str(connection_id).strip()
    return f"{origin}/integrations/callback?{urlencode(params)}"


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


def _update_invocation_cards(
    cards: Any,
    *,
    provider: str,
    next_status: str,
    business_profile_id: str | None = None,
    connection_id: str | None = None,
) -> list[dict[str, Any]]:
    updated_cards: list[dict[str, Any]] = []
    matched = False
    normalized_provider = str(provider or "").strip().lower()
    for item in cards or []:
        if not isinstance(item, dict):
            continue
        next_card = dict(item)
        payload_obj = next_card.get("payload")
        payload = dict(payload_obj) if isinstance(payload_obj, dict) else {}
        card_provider = str(payload.get("provider") or "").strip().lower()
        if next_card.get("type") == "integration_connect" and (
            not normalized_provider or not card_provider or card_provider == normalized_provider
        ):
            next_card["status"] = next_status
            if business_profile_id:
                payload["businessProfileId"] = business_profile_id
            if connection_id:
                payload["connectionId"] = connection_id
            next_card["payload"] = payload
            next_card["sections"] = []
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
            CapabilityInvocation.status.in_(("pending", "running", "pending_confirmation")),
            CapabilityInvocation.ui_state["oauthState"].astext == normalized_state,
        )
        .order_by(CapabilityInvocation.created_at.desc())
    )

    for invocation in result.scalars().all():
        args = invocation.args if isinstance(invocation.args, dict) else {}
        arg_provider = str(args.get("provider") or "").strip().lower()
        if arg_provider == normalized_provider:
            return invocation
        result_payload = invocation.result if isinstance(invocation.result, dict) else {}
        for card in result_payload.get("cards") or []:
            if not isinstance(card, dict):
                continue
            if str(card.get("type") or "").strip() != "integration_connect":
                continue
            payload = dict(card.get("payload") or {})
            card_provider = str(payload.get("provider") or "").strip().lower()
            if not card_provider or card_provider == normalized_provider:
                return invocation
    return None


async def _finalize_invocation_from_oauth_callback(
    db: AsyncSession,
    *,
    invocation: CapabilityInvocation,
    provider: str,
    success: bool,
    source: str,
    business_profile_id: str | None = None,
    connection_id: str | None = None,
    error: str | None = None,
) -> None:
    result_payload = invocation.result if isinstance(invocation.result, dict) else {}
    effective_business_profile_id = str(
        business_profile_id or _business_profile_id_from_invocation(invocation) or ""
    ).strip()
    invocation.status = "completed" if success else "failed"
    invocation.completed_at = datetime.utcnow()
    invocation.error = None if success else (str(error or "OAuth failed").strip() or "OAuth failed")
    invocation.result = {
        **result_payload,
        "success": success,
        "data": {
            **dict(result_payload.get("data") or {}),
            "oauth": {
                key: value
                for key, value in {
                    "provider": provider,
                    "source": source,
                    "businessProfileId": effective_business_profile_id or None,
                    "connectionId": str(connection_id or "").strip() or None,
                }.items()
                if value not in (None, "")
            },
        },
        "error": None if success else invocation.error,
        "cards": _update_invocation_cards(
            result_payload.get("cards"),
            provider=provider,
            next_status="complete" if success else "failed",
            business_profile_id=effective_business_profile_id or None,
            connection_id=str(connection_id or "").strip() or None,
        ),
        "uiActions": [
            {"type": "refresh", "targets": ["integrations", "setup"]},
            {
                "type": "toast",
                "tone": "success" if success else "error",
                "message": "OAuth flow completed." if success else invocation.error,
            },
        ],
    }
    await db.flush()


@router.post("/{business_profile_id}/{provider}/start", response_model=OAuthStartResponse)
async def start_oauth(
    business_profile_id: UUID,
    provider: Provider,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    if not has_configured_key():
        raise HTTPException(status_code=400, detail="INTEGRATION_ENCRYPTION_KEY is not configured")
    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        business_profile_id=business_profile_id,
        db=db,
        current_user=current_user,
        context=f"engineering oauth start for {provider}",
    )

    created_by = _current_user_uuid(current_user)
    await _get_or_create_config(
        db,
        business_profile_id=resolved_business_profile_id,
        provider=provider,
        owner_user_id=created_by,
        created_by=created_by,
    )

    state_token = secrets.token_urlsafe(32)
    row = EngineeringOAuthState(
        state=state_token,
        provider=provider,
        business_profile_id=resolved_business_profile_id,
        created_by=created_by,
    )
    db.add(row)
    await db.commit()

    redirect_uri = _provider_redirect_uri(provider)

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
            "prompt": "consent",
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
    elif provider == "anthropic":
        if not settings.ANTHROPIC_OAUTH_CLIENT_ID or not settings.ANTHROPIC_OAUTH_CLIENT_SECRET:
            raise HTTPException(status_code=400, detail="Anthropic OAuth client not configured")
        scopes = (settings.ANTHROPIC_OAUTH_SCOPES or "").strip()
        q = {
            "client_id": settings.ANTHROPIC_OAUTH_CLIENT_ID,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "state": state_token,
        }
        if scopes:
            q["scope"] = scopes
        auth_url = f"https://console.anthropic.com/oauth/authorize?{urlencode(q)}"
    elif provider == "openai_codex":
        if not settings.OPENAI_OAUTH_CLIENT_ID or not settings.OPENAI_OAUTH_CLIENT_SECRET:
            raise HTTPException(status_code=400, detail="OpenAI OAuth client not configured")
        scopes = (settings.OPENAI_OAUTH_SCOPES or "").strip()
        q = {
            "client_id": settings.OPENAI_OAUTH_CLIENT_ID,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "state": state_token,
        }
        if scopes:
            q["scope"] = scopes
        auth_url = f"https://auth.openai.com/authorize?{urlencode(q)}"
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
        return RedirectResponse(
            _frontend_callback_redirect(
                provider,
                ok=False,
                error=error_description or error,
                source="engineering_oauth",
            )
        )
    if not code:
        return RedirectResponse(
            _frontend_callback_redirect(
                provider,
                ok=False,
                error="missing_code",
                source="engineering_oauth",
            )
        )

    pending_invocation: CapabilityInvocation | None = None

    try:
        st = await _consume_state(db, provider, state or "")
        business_profile_id = st.business_profile_id
        owner_user_id = st.created_by
        if not owner_user_id:
            return RedirectResponse(
                _frontend_callback_redirect(
                    provider,
                    ok=False,
                    error="invalid_state_owner",
                    source="engineering_oauth",
                )
            )
        pending_invocation = await _find_pending_invocation_by_oauth_state(
            db,
            provider=provider,
            oauth_state=state or "",
        )
    except Exception as exc:
        return RedirectResponse(
            _frontend_callback_redirect(
                provider,
                ok=False,
                error=str(exc),
                source="engineering_oauth",
            )
        )

    if not has_configured_key():
        return RedirectResponse(
            _frontend_callback_redirect(
                provider,
                ok=False,
                error="missing_encryption_key",
                source="engineering_oauth",
                business_profile_id=business_profile_id,
            )
        )

    redirect_uri = _provider_redirect_uri(provider)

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
        elif provider == "anthropic":
            token_url = "https://console.anthropic.com/v1/oauth/token"
            data = {
                "client_id": settings.ANTHROPIC_OAUTH_CLIENT_ID,
                "client_secret": settings.ANTHROPIC_OAUTH_CLIENT_SECRET,
                "code": code,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            }
            headers = {"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"}
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.post(token_url, data=data, headers=headers)
            resp.raise_for_status()
            token_payload = resp.json()
            access_token = str(token_payload.get("access_token") or "").strip()
        elif provider == "openai_codex":
            token_url = "https://auth.openai.com/oauth/token"
            data = {
                "client_id": settings.OPENAI_OAUTH_CLIENT_ID,
                "client_secret": settings.OPENAI_OAUTH_CLIENT_SECRET,
                "code": code,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            }
            headers = {"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"}
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.post(token_url, data=data, headers=headers)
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
        if pending_invocation is not None:
            try:
                await _finalize_invocation_from_oauth_callback(
                    db,
                    invocation=pending_invocation,
                    provider=provider,
                    success=False,
                    source="engineering_oauth",
                    business_profile_id=str(business_profile_id),
                    error="token_exchange_failed",
                )
                await db.commit()
            except Exception:
                await db.rollback()
        return RedirectResponse(
            _frontend_callback_redirect(
                provider,
                ok=False,
                error="token_exchange_failed",
                source="engineering_oauth",
                business_profile_id=business_profile_id,
            )
        )

    if not access_token:
        if pending_invocation is not None:
            try:
                await _finalize_invocation_from_oauth_callback(
                    db,
                    invocation=pending_invocation,
                    provider=provider,
                    success=False,
                    source="engineering_oauth",
                    business_profile_id=str(business_profile_id),
                    error="missing_access_token",
                )
                await db.commit()
            except Exception:
                await db.rollback()
        return RedirectResponse(
            _frontend_callback_redirect(
                provider,
                ok=False,
                error="missing_access_token",
                source="engineering_oauth",
                business_profile_id=business_profile_id,
            )
        )

    # Persist onto EngineeringIntegrationConfig
    result = await db.execute(
        select(EngineeringIntegrationConfig).where(
            EngineeringIntegrationConfig.business_profile_id == business_profile_id,
            EngineeringIntegrationConfig.provider == provider,
            EngineeringIntegrationConfig.owner_user_id == owner_user_id,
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
            owner_user_id=owner_user_id,
            created_by=owner_user_id,
        )
        db.add(cfg)

    cfg.owner_user_id = owner_user_id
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
    if pending_invocation is not None:
        await _finalize_invocation_from_oauth_callback(
            db,
            invocation=pending_invocation,
            provider=provider,
            success=True,
            source="engineering_oauth",
            business_profile_id=str(business_profile_id),
            connection_id=str(cfg.id),
        )
    await db.commit()

    return RedirectResponse(
        _frontend_callback_redirect(
            provider,
            ok=True,
            source="engineering_oauth",
            business_profile_id=business_profile_id,
            connection_id=cfg.id,
        )
    )
