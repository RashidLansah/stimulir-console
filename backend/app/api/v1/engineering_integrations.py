from __future__ import annotations

import base64
import logging
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.business_scope import resolve_authorized_business_scope
from app.core.config import settings
from app.core.database import get_db
from app.models.engineering_ops import EngineeringIntegrationConfig, LinearIssue, LinearSyncState
from app.services.google_workspace import (
    GOOGLE_WORKSPACE_PROVIDER,
    ensure_google_workspace_access_token,
    google_workspace_status_payload,
    revoke_google_token,
)
from app.services.integration_crypto import decrypt_secret, encrypt_secret, has_configured_key
from app.services.linear_api import validate_linear_token
from app.services.linear_ingestion_worker import sync_linear_for_business
from app.services.notion_mcp import NotionMCPClient

logger = logging.getLogger(__name__)
router = APIRouter()

Provider = Literal["github_mcp", "linear_mcp", "notion_mcp", "google_workspace"]
ALLOWED_PROVIDERS: set[str] = {"github_mcp", "linear_mcp", "notion_mcp", GOOGLE_WORKSPACE_PROVIDER}


class EngineeringIntegrationOut(BaseModel):
    provider: str
    enabled: bool
    auth_type: str
    has_token: bool
    config: Dict[str, Any]
    last_validated_at: Optional[datetime] = None
    last_error: Optional[str] = None
    updated_at: datetime

    class Config:
        from_attributes = True


class EngineeringIntegrationUpsertIn(BaseModel):
    enabled: Optional[bool] = None
    token: Optional[str] = Field(default=None, description="Plaintext token. Set null to clear token.")
    config: Optional[Dict[str, Any]] = None
    auth_type: Optional[str] = Field(default=None, description="token | oauth (informational)")


class EngineeringIntegrationValidateOut(BaseModel):
    ok: bool
    provider: str
    validated_at: datetime
    details: Optional[Dict[str, Any]] = None
    error: Optional[str] = None


async def _revoke_github_oauth_token(token: str) -> None:
    client_id = str(settings.GITHUB_OAUTH_CLIENT_ID or "").strip()
    client_secret = str(settings.GITHUB_OAUTH_CLIENT_SECRET or "").strip()
    if not client_id or not client_secret:
        raise ValueError("GitHub OAuth client not configured")

    basic = base64.b64encode(f"{client_id}:{client_secret}".encode("utf-8")).decode("utf-8")
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Basic {basic}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "stimulir-console",
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.request(
            "DELETE",
            f"https://api.github.com/applications/{client_id}/grant",
            headers=headers,
            json={"access_token": token},
        )
    if resp.status_code not in {204, 404}:
        raise ValueError(f"GitHub revoke failed: HTTP {resp.status_code}: {resp.text[:300]}")


async def _revoke_linear_oauth_token(token: str) -> None:
    client_id = str(settings.LINEAR_OAUTH_CLIENT_ID or "").strip()
    client_secret = str(settings.LINEAR_OAUTH_CLIENT_SECRET or "").strip()
    if not client_id or not client_secret:
        raise ValueError("Linear OAuth client not configured")

    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(
            "https://api.linear.app/oauth/revoke",
            data={
                "token": token,
                "token_type_hint": "access_token",
                "client_id": client_id,
                "client_secret": client_secret,
            },
            headers={"Accept": "application/json"},
        )
    if resp.status_code not in {200, 400}:
        raise ValueError(f"Linear revoke failed: HTTP {resp.status_code}: {resp.text[:300]}")


async def _revoke_notion_oauth_token(token: str) -> None:
    client_id = str(settings.NOTION_OAUTH_CLIENT_ID or "").strip()
    client_secret = str(settings.NOTION_OAUTH_CLIENT_SECRET or "").strip()
    if not client_id or not client_secret:
        raise ValueError("Notion OAuth client not configured")

    basic = base64.b64encode(f"{client_id}:{client_secret}".encode("utf-8")).decode("utf-8")
    headers = {
        "Authorization": f"Basic {basic}",
        "Content-Type": "application/json",
        "Notion-Version": "2026-03-11",
    }
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(
            "https://api.notion.com/v1/oauth/revoke",
            headers=headers,
            json={"token": token},
        )
    if resp.status_code not in {200, 400}:
        raise ValueError(f"Notion revoke failed: HTTP {resp.status_code}: {resp.text[:300]}")


async def _revoke_provider_token(provider: str, token: str) -> None:
    provider = str(provider or "").strip().lower()
    if provider == "github_mcp":
        await _revoke_github_oauth_token(token)
        return
    if provider == "linear_mcp":
        await _revoke_linear_oauth_token(token)
        return
    if provider == "notion_mcp":
        await _revoke_notion_oauth_token(token)
        return
    if provider == GOOGLE_WORKSPACE_PROVIDER:
        await revoke_google_token(token)
        return
    raise ValueError(f"Unsupported provider for revoke: {provider}")


async def _cleanup_provider_state(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    provider: str,
) -> None:
    if provider == "linear_mcp":
        await db.execute(
            delete(LinearIssue).where(LinearIssue.business_profile_id == business_profile_id)
        )
        await db.execute(
            delete(LinearSyncState).where(
                LinearSyncState.business_profile_id == business_profile_id,
                LinearSyncState.provider == "linear_mcp",
            )
        )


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
        auth_type="token",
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


@router.get("/{business_profile_id}", response_model=List[EngineeringIntegrationOut])
async def list_engineering_integrations(
    business_profile_id: UUID,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    owner_user_id = _current_user_uuid(current_user)
    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        business_profile_id=business_profile_id,
        db=db,
        current_user=current_user,
        context="engineering integrations list",
    )
    result = await db.execute(
        select(EngineeringIntegrationConfig).where(
            EngineeringIntegrationConfig.business_profile_id == resolved_business_profile_id,
            EngineeringIntegrationConfig.owner_user_id == owner_user_id,
        )
    )
    rows = result.scalars().all()

    # Ensure we always return all supported providers (even if not yet configured).
    by_provider = {r.provider: r for r in rows}
    out: List[EngineeringIntegrationOut] = []
    for provider in sorted(ALLOWED_PROVIDERS):
        row = by_provider.get(provider)
        if not row:
            out.append(
                EngineeringIntegrationOut(
                    provider=provider,
                    enabled=False,
                    auth_type="token",
                    has_token=False,
                    config={},
                    last_validated_at=None,
                    last_error=None,
                    updated_at=datetime.utcnow(),
                )
            )
            continue
        out.append(
            EngineeringIntegrationOut(
                provider=row.provider,
                enabled=bool(row.enabled),
                auth_type=row.auth_type,
                has_token=bool(row.token_encrypted),
                config=row.config or {},
                last_validated_at=row.last_validated_at,
                last_error=row.last_error,
                updated_at=row.updated_at,
            )
        )
    return out


@router.put("/{business_profile_id}/{provider}", response_model=EngineeringIntegrationOut)
async def upsert_engineering_integration(
    business_profile_id: UUID,
    provider: Provider,
    payload: EngineeringIntegrationUpsertIn,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    if provider not in ALLOWED_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Unsupported provider: {provider}")
    if payload.token is not None and not has_configured_key():
        raise HTTPException(status_code=400, detail="INTEGRATION_ENCRYPTION_KEY is not configured")

    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        business_profile_id=business_profile_id,
        db=db,
        current_user=current_user,
        context=f"engineering integration upsert for {provider}",
    )
    created_by = _current_user_uuid(current_user)
    row = await _get_or_create_config(
        db,
        business_profile_id=resolved_business_profile_id,
        provider=provider,
        owner_user_id=created_by,
        created_by=created_by,
    )

    if payload.enabled is not None:
        row.enabled = bool(payload.enabled)
    if payload.config is not None:
        row.config = payload.config or {}
    if payload.auth_type is not None:
        row.auth_type = str(payload.auth_type or "token").strip() or "token"

    # token semantics:
    # - omitted: keep existing
    # - token == "": treat as clear
    # - token == None explicitly: clear (the client can send null)
    if payload.token is not None:
        token = (payload.token or "").strip()
        if not token:
            row.token_encrypted = None
        else:
            row.token_encrypted = encrypt_secret(token).value

    row.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(row)

    return EngineeringIntegrationOut(
        provider=row.provider,
        enabled=bool(row.enabled),
        auth_type=row.auth_type,
        has_token=bool(row.token_encrypted),
        config=row.config or {},
        last_validated_at=row.last_validated_at,
        last_error=row.last_error,
        updated_at=row.updated_at,
    )


@router.delete("/{business_profile_id}/{provider}", response_model=EngineeringIntegrationOut)
async def disconnect_engineering_integration(
    business_profile_id: UUID,
    provider: Provider,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    if provider not in ALLOWED_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Unsupported provider: {provider}")

    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        business_profile_id=business_profile_id,
        db=db,
        current_user=current_user,
        context=f"engineering integration disconnect for {provider}",
    )
    owner_user_id = _current_user_uuid(current_user)
    result = await db.execute(
        select(EngineeringIntegrationConfig).where(
            EngineeringIntegrationConfig.business_profile_id == resolved_business_profile_id,
            EngineeringIntegrationConfig.provider == provider,
            EngineeringIntegrationConfig.owner_user_id == owner_user_id,
        )
    )
    row = result.scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Integration not configured")

    token = decrypt_secret(row.token_encrypted) if row.token_encrypted else ""
    if row.auth_type == "oauth" and token:
        try:
            await _revoke_provider_token(provider, token)
        except Exception as exc:
            logger.warning("Engineering integration revoke failed for %s/%s: %s", resolved_business_profile_id, provider, exc)
            raise HTTPException(status_code=502, detail=f"Failed to revoke {provider} access upstream: {exc}") from exc

    row.enabled = False
    row.token_encrypted = None
    row.last_error = None
    row.last_validated_at = None
    config = row.config if isinstance(row.config, dict) else {}
    oauth_config = dict(config.get("oauth") or {}) if isinstance(config.get("oauth"), dict) else {}
    oauth_config["disconnected_at"] = datetime.utcnow().isoformat()
    oauth_config.pop("raw", None)
    config["oauth"] = oauth_config
    row.config = config
    row.updated_at = datetime.utcnow()
    await _cleanup_provider_state(
        db,
        business_profile_id=resolved_business_profile_id,
        provider=provider,
    )
    await db.commit()
    await db.refresh(row)

    return EngineeringIntegrationOut(
        provider=row.provider,
        enabled=bool(row.enabled),
        auth_type=row.auth_type,
        has_token=False,
        config=row.config or {},
        last_validated_at=row.last_validated_at,
        last_error=row.last_error,
        updated_at=row.updated_at,
    )


async def _validate_github_pat(token: str) -> Dict[str, Any]:
    headers = {
        "Authorization": token if token.lower().startswith("bearer ") else f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "stimulir-console",
    }
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get("https://api.github.com/user", headers=headers)
    if resp.status_code >= 400:
        raise ValueError(f"GitHub token invalid: HTTP {resp.status_code}: {resp.text[:300]}")
    user = resp.json()
    return {"login": user.get("login"), "id": user.get("id")}


async def _validate_github_installation_token(token: str) -> Dict[str, Any]:
    headers = {
        "Authorization": token if token.lower().startswith("bearer ") else f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "stimulir-console",
    }
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get("https://api.github.com/installation/repositories", headers=headers)
    if resp.status_code >= 400:
        raise ValueError(f"GitHub installation token invalid: HTTP {resp.status_code}: {resp.text[:300]}")
    data = resp.json()
    repos = data.get("repositories") if isinstance(data, dict) else None
    return {"repository_count": len(repos) if isinstance(repos, list) else None}


@router.post("/{business_profile_id}/{provider}/validate", response_model=EngineeringIntegrationValidateOut)
async def validate_engineering_integration(
    business_profile_id: UUID,
    provider: Provider,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    if provider not in ALLOWED_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Unsupported provider: {provider}")

    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        business_profile_id=business_profile_id,
        db=db,
        current_user=current_user,
        context=f"engineering integration validation for {provider}",
    )
    owner_user_id = _current_user_uuid(current_user)
    result = await db.execute(
        select(EngineeringIntegrationConfig).where(
            EngineeringIntegrationConfig.business_profile_id == resolved_business_profile_id,
            EngineeringIntegrationConfig.provider == provider,
            EngineeringIntegrationConfig.owner_user_id == owner_user_id,
        )
    )
    row = result.scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=400, detail="Integration not configured")
    if not has_configured_key():
        raise HTTPException(status_code=400, detail="INTEGRATION_ENCRYPTION_KEY is not configured")

    token = decrypt_secret(row.token_encrypted) if row.token_encrypted else ""
    ok = False
    details: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    now = datetime.utcnow()

    try:
        if provider == "linear_mcp":
            if not token:
                raise ValueError("Linear token not configured")
            details = await validate_linear_token(token)
            ok = bool(details.get("ok"))
        elif provider == "github_mcp":
            github_token = token
            if not github_token:
                raise ValueError("GitHub token not configured")
            details = {"ok": True, "user": await _validate_github_pat(github_token)}
            ok = True
        elif provider == "notion_mcp":
            if not token:
                raise ValueError("Notion token not configured")
            client = NotionMCPClient(integration_token=token)
            me = await client.get_me()
            details = {"ok": True, "user": {k: me.get(k) for k in ["id", "type", "name"] if isinstance(me, dict)}}
            ok = True
        elif provider == GOOGLE_WORKSPACE_PROVIDER:
            access_token, row = await ensure_google_workspace_access_token(
                db,
                business_profile_id=resolved_business_profile_id,
                owner_user_id=owner_user_id,
            )
            details = {
                "ok": True,
                "status": google_workspace_status_payload(row),
                "access_token_present": bool(access_token),
            }
            ok = True
        else:
            raise ValueError("Unsupported provider")
    except Exception as exc:
        error = str(exc)
        ok = False
        logger.warning("Integration validation failed for %s/%s: %s", business_profile_id, provider, error)

    # Persist validation outcome
    if not row:
        # Shouldn't happen, but keep behavior consistent.
        row = EngineeringIntegrationConfig(
            business_profile_id=resolved_business_profile_id,
            provider=provider,
            owner_user_id=owner_user_id,
            created_by=owner_user_id,
            enabled=False,
            auth_type="token",
            config={},
        )
        db.add(row)
    row.last_validated_at = now if ok else row.last_validated_at
    row.last_error = None if ok else error
    row.updated_at = now
    await db.commit()

    return EngineeringIntegrationValidateOut(
        ok=ok,
        provider=provider,
        validated_at=now,
        details=details if ok else None,
        error=error if not ok else None,
    )


class LinearSyncOut(BaseModel):
    synced: int
    business_profile_id: str


@router.post("/{business_profile_id}/linear_mcp/sync", response_model=LinearSyncOut)
async def sync_linear_issues(
    business_profile_id: UUID,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """Manually trigger a Linear issue sync for this business profile."""
    if not has_configured_key():
        raise HTTPException(status_code=400, detail="INTEGRATION_ENCRYPTION_KEY is not configured")

    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        business_profile_id=business_profile_id,
        db=db,
        current_user=current_user,
        context="engineering linear sync",
    )
    owner_user_id = _current_user_uuid(current_user)
    result = await db.execute(
        select(EngineeringIntegrationConfig).where(
            EngineeringIntegrationConfig.business_profile_id == resolved_business_profile_id,
            EngineeringIntegrationConfig.provider == "linear_mcp",
            EngineeringIntegrationConfig.owner_user_id == owner_user_id,
            EngineeringIntegrationConfig.enabled.is_(True),
            EngineeringIntegrationConfig.token_encrypted.is_not(None),
        )
    )
    row = result.scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=400, detail="Linear integration not configured or not enabled")

    token = decrypt_secret(row.token_encrypted)
    team_ids: Optional[List[str]] = None
    raw_team_ids = (row.config or {}).get("team_ids")
    if isinstance(raw_team_ids, list):
        team_ids = [str(x) for x in raw_team_ids if str(x).strip()]

    try:
        synced = await sync_linear_for_business(
            db,
            business_profile_id=resolved_business_profile_id,
            token=token,
            team_ids=team_ids,
        )
    except Exception as exc:
        logger.error("Linear manual sync failed for business %s: %s", resolved_business_profile_id, exc, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Linear sync failed: {exc}")
    return LinearSyncOut(synced=synced, business_profile_id=str(resolved_business_profile_id))
