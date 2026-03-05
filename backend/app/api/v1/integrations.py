"""
Integrations API Endpoints

Handles connection management for accounting integrations (Xero, QuickBooks, FreeAgent).
Uses Nango as unified API layer.

Endpoints:
- GET    /integrations/providers      - List available providers
- GET    /integrations                - List user's integrations
- POST   /integrations/connect        - Start OAuth flow
- GET    /integrations/{id}           - Get integration details
- DELETE /integrations/{id}           - Disconnect integration
- POST   /integrations/{id}/resync    - Trigger manual sync
- GET    /integrations/{id}/syncs     - Get sync history
- GET    /integrations/{id}/data/bank-transactions - Get bank transactions
"""

from __future__ import annotations

import logging
from fastapi import APIRouter, Depends, HTTPException, status, Query, Request
import httpx
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field
from sqlalchemy import String, cast, desc
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from uuid import UUID

from app.core.database import get_db
from app.core.config import settings
from app.api import deps, rbac
from app.models.integration import (
    NangoConnection,
    PlatformIntegrationSetting,
    SyncTelemetry,
    IntegrationAuditLog,
    IntegrationAlert,
    ConnectionStatus,
    SyncStatus,
    SyncTrigger,
    AlertStatus
)
from app.models.task import BusinessProfile, Task, SourceStatus, TaskStatus, TaskType
from app.models.business_settings import BusinessSettings
from app.models.user import ProfileMember, User, UserRole
from app.services.audit_mode import resolve_audit_mode_for_new_task
from app.services.nango import nango_service, NangoError
from app.services.tool_endpoint_resolver import resolve_tool_base_url
from app.api.v1.webhooks import create_tasks_from_bank_transactions

logger = logging.getLogger(__name__)

router = APIRouter()


DEPRECATED_PROVIDER_KEYS = {"sage", "meta"}

PROVIDER_DEFS: dict[str, dict[str, Any]] = {
    "xero": {
        "display_name": "Xero",
        "logo": "/assets/integrations/xero.svg",
        "scopes": [
            "offline_access",
            "accounting.transactions",
            "accounting.settings",
            "accounting.contacts",
        ],
        "is_preview": False,
    },
    "quickbooks": {
        "display_name": "QuickBooks",
        "logo": "/assets/integrations/quickbooks.svg",
        "scopes": ["com.intuit.quickbooks.accounting"],
        "is_preview": True,
    },
    "free_agent": {
        "display_name": "FreeAgent",
        "logo": "/assets/integrations/free-agent.svg",
        "scopes": [],
        "is_preview": True,
    },
}

PROVIDER_DEFAULTS: dict[str, dict[str, bool]] = {
    "xero": {"enabled": True, "is_preview": False, "superadmin_only": False},
    "quickbooks": {"enabled": True, "is_preview": True, "superadmin_only": False},
    "free_agent": {"enabled": True, "is_preview": True, "superadmin_only": False},
}

OWNERSHIP_SCOPE_USER = "user"
IntegrationListScope = Literal["mine", "business"]

def _normalize_source(raw: str) -> str:
    value = (raw or "").strip().lower()
    if value in {"tool", "tool_accounting", "accountingcli"}:
        return "tool_accounting"
    return "nango"


def _provider_source(provider: str) -> str:
    if provider == "xero":
        return _normalize_source(settings.ACCOUNTING_XERO_SOURCE)
    if provider == "quickbooks":
        return _normalize_source(settings.ACCOUNTING_PROVIDER_QUICKBOOKS_SOURCE)
    if provider == "free_agent":
        return _normalize_source(settings.ACCOUNTING_PROVIDER_FREE_AGENT_SOURCE)
    return "nango"


def _provider_enabled(provider: str) -> bool:
    return provider in PROVIDER_DEFS

def _tool_accounting_available() -> bool:
    return bool(settings.ACCOUNTINGCLI_URL and settings.ACCOUNTINGCLI_INTERNAL_API_KEY)


def _connection_source(connection: NangoConnection) -> str:
    # Source is encoded by connection_id prefix for persisted rows.
    # Do not derive from current provider routing config; routing can change over time.
    if (connection.connection_id or "").startswith("tool_accounting:"):
        return "tool_accounting"
    return "nango"


def _accountingcli_headers() -> dict[str, str]:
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
        resp = await client.post(f"{base}{path}", headers=_accountingcli_headers(), params=params, json=json_body)
        resp.raise_for_status()
        return resp.json()


async def _accountingcli_get(path: str, *, params: dict[str, Any] | None = None) -> Any:
    base = _accountingcli_base_url()
    async with httpx.AsyncClient(timeout=120.0) as client:
        resp = await client.get(f"{base}{path}", headers=_accountingcli_headers(), params=params)
        resp.raise_for_status()
        return resp.json()


def _as_connection_out(connection: NangoConnection, owner_email: Optional[str] = None) -> ConnectionOut:
    return ConnectionOut.model_validate(
        {
            "id": connection.id,
            "business_profile_id": connection.business_profile_id,
            "provider": connection.provider,
            "connection_id": connection.connection_id,
            "tenant_id": connection.tenant_id,
            "tenant_name": connection.tenant_name,
            "status": connection.status,
            "enabled": bool(getattr(connection, "enabled", True)),
            "error_message": connection.error_message,
            "connected_at": connection.connected_at,
            "last_sync_at": connection.last_sync_at,
            "sync_frequency": connection.sync_frequency,
            "enabled_syncs": connection.enabled_syncs or [],
            "source": _connection_source(connection),
            "owner_user_id": connection.connected_by,
            "owner_email": owner_email,
            "ownership_scope": OWNERSHIP_SCOPE_USER,
        }
    )


def _user_uuid_from_current_user(current_user: dict) -> UUID:
    raw = str(current_user.get("id") or "").strip()
    try:
        return UUID(raw)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid authenticated user id") from exc


def _integration_end_user_id(business_profile_id: UUID, user_id: UUID) -> str:
    return f"bp:{business_profile_id}:u:{user_id}"


def _extract_nango_end_user_id(connection_payload: Optional[dict[str, Any]]) -> Optional[str]:
    if not isinstance(connection_payload, dict):
        return None
    raw_end_user = connection_payload.get("end_user")
    if isinstance(raw_end_user, dict):
        nested = raw_end_user.get("id")
        if nested:
            return str(nested)

    for key in ("end_user_id",):
        if connection_payload.get(key):
            return str(connection_payload[key])

    raw_data = connection_payload.get("data")
    if isinstance(raw_data, dict):
        nested_end_user = raw_data.get("end_user")
        if isinstance(nested_end_user, dict) and nested_end_user.get("id"):
            return str(nested_end_user["id"])
        if raw_data.get("end_user_id"):
            return str(raw_data["end_user_id"])

    return None


def _is_allowed_business_scope_role(role: Optional[str]) -> bool:
    normalized = str(role or "").strip().lower()
    return normalized in {UserRole.OWNER.value, UserRole.ACCOUNTANT.value}


def _build_bank_tx_summary(provider: str, tx: dict[str, Any]) -> str:
    amount = tx.get("amount")
    currency = tx.get("currency") or ""
    description = str(tx.get("description") or "bank transaction")
    try:
        amount_val = float(amount) if amount is not None else None
    except Exception:
        amount_val = None

    if amount_val is None:
        return f"Review {provider} transaction: {description}"

    direction = "payment" if amount_val < 0 else "receipt"
    return f"Review {provider} {direction} {currency} {abs(amount_val):.2f} - {description}"


async def _create_tasks_from_tool_bank_transactions(
    db: AsyncSession,
    connection: NangoConnection,
    transactions: list[dict[str, Any]],
) -> int:
    tasks_created = 0
    audit_mode_preference = await resolve_audit_mode_for_new_task(
        db,
        connection.business_profile_id,
        "finance",
    )
    for tx in transactions:
        provider_tx_id = (
            tx.get("provider_transaction_id")
            or tx.get("id")
            or tx.get("url")
            or (tx.get("raw") or {}).get("id")
            or (tx.get("raw") or {}).get("Id")
        )
        if not provider_tx_id:
            continue

        provider_tx_id = str(provider_tx_id)
        existing = await db.execute(
            select(Task.id).where(
                Task.business_profile_id == connection.business_profile_id,
                Task.deleted_at.is_(None),
                cast(Task.extracted_data["provider"], String) == connection.provider,
                cast(Task.extracted_data["provider_transaction_id"], String) == provider_tx_id,
            )
        )
        if existing.scalar_one_or_none():
            continue

        task = Task(
            task_type=TaskType.BANK_TRANSACTION.value,
            summary=_build_bank_tx_summary(connection.provider, tx),
            status=TaskStatus.LEASED.value,
            confidence_score=0.1,
            business_profile_id=connection.business_profile_id,
            source_connection_id=connection.id,
            source_status=SourceStatus.ACTIVE.value,
            audit_mode_preference=audit_mode_preference,
            extracted_data={
                "provider": connection.provider,
                "provider_transaction_id": provider_tx_id,
                "amount": tx.get("amount"),
                "currency": tx.get("currency"),
                "date": tx.get("transaction_date") or tx.get("date"),
                "description": tx.get("description"),
                "source": "tool_accounting_sync",
                "needs_context": True,
                "raw_transaction": tx.get("raw") or tx,
            },
        )
        db.add(task)
        tasks_created += 1
    return tasks_created


# =============================================================================
# PYDANTIC SCHEMAS
# =============================================================================

class ProviderInfo(BaseModel):
    key: str
    display_name: str
    logo: str
    available: bool
    platform_enabled: bool
    is_preview: bool = False
    superadmin_only: bool = False
    scopes: List[str]
    source: str

class ConnectRequest(BaseModel):
    provider: str = Field(..., description="Provider key (xero, quickbooks, free_agent)")
    business_profile_id: UUID = Field(..., description="Business profile to connect")
    redirect_uri: Optional[str] = Field(None, description="Custom redirect URI after OAuth")

class ConnectResponse(BaseModel):
    auth_url: str
    connection_id: str

class ConnectionOut(BaseModel):
    id: UUID
    business_profile_id: UUID
    provider: str
    connection_id: str
    tenant_id: Optional[str]
    tenant_name: Optional[str]
    status: str
    enabled: bool = True
    error_message: Optional[str]
    connected_at: Optional[datetime]
    last_sync_at: Optional[datetime]
    sync_frequency: str
    enabled_syncs: List[str]
    source: str = "nango"
    owner_user_id: UUID
    owner_email: Optional[str] = None
    ownership_scope: Literal["user"] = "user"

    class Config:
        from_attributes = True

class SyncTelemetryOut(BaseModel):
    id: UUID
    sync_type: str
    status: str
    started_at: datetime
    completed_at: Optional[datetime]
    duration_ms: Optional[int]
    records_added: int
    records_updated: int
    records_deleted: int
    triggered_by: str
    error_message: Optional[str]

    class Config:
        from_attributes = True

class AlertOut(BaseModel):
    id: UUID
    alert_type: str
    severity: str
    title: str
    message: str
    status: str
    created_at: datetime
    acknowledged_at: Optional[datetime]
    resolved_at: Optional[datetime]

    class Config:
        from_attributes = True

class ResyncRequest(BaseModel):
    sync_types: Optional[List[str]] = Field(None, description="Specific sync types to trigger")


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

async def get_user_business_profile(
    db: AsyncSession,
    user_id: str,
    business_profile_id: UUID
) -> BusinessProfile:
    """Get business profile and verify user has access."""
    try:
        user_uuid = UUID(str(user_id))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authenticated user id",
        ) from exc

    result = await db.execute(
        select(BusinessProfile)
        .join(ProfileMember, ProfileMember.profile_id == BusinessProfile.id)
        .where(
            BusinessProfile.id == business_profile_id,
            ProfileMember.user_id == user_uuid,
        )
    )
    profile = result.scalar_one_or_none()

    if profile:
        return profile

    exists = await db.execute(
        select(BusinessProfile.id).where(BusinessProfile.id == business_profile_id)
    )
    if exists.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Business profile not found"
        )

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Not authorized for this business profile",
    )


async def get_user_role_for_business(
    db: AsyncSession,
    user_id: str,
    business_profile_id: UUID,
) -> Optional[str]:
    try:
        user_uuid = UUID(str(user_id))
    except Exception:
        return None
    result = await db.execute(
        select(ProfileMember.role).where(
            ProfileMember.profile_id == business_profile_id,
            ProfileMember.user_id == user_uuid,
        )
    )
    role = result.scalar_one_or_none()
    return str(role) if role is not None else None


async def get_connection_for_user(
    db: AsyncSession,
    user_id: str,
    connection_id: UUID,
    *,
    require_owner: bool = True,
) -> NangoConnection:
    """Get connection and verify user has access."""
    try:
        user_uuid = UUID(str(user_id))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authenticated user id",
        ) from exc

    conditions = [
        NangoConnection.id == connection_id,
        ProfileMember.user_id == user_uuid,
    ]
    if require_owner:
        conditions.append(NangoConnection.connected_by == user_uuid)

    result = await db.execute(
        select(NangoConnection)
        .join(ProfileMember, ProfileMember.profile_id == NangoConnection.business_profile_id)
        .where(*conditions)
    )
    row = result.scalar_one_or_none()
    if row:
        return row

    exists = await db.execute(
        select(NangoConnection.id).where(NangoConnection.id == connection_id)
    )
    if exists.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Connection not found"
        )

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Not authorized for this integration connection",
    )

async def log_audit(
    db: AsyncSession,
    business_profile_id: UUID,
    user_id: str,
    action: str,
    provider: Optional[str] = None,
    connection_id: Optional[UUID] = None,
    details: Optional[Dict] = None,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
    is_admin: bool = False
):
    """Create an audit log entry."""
    audit_log = IntegrationAuditLog(
        business_profile_id=business_profile_id,
        user_id=UUID(user_id),
        action=action,
        provider=provider,
        connection_id=connection_id,
        details=details or {},
        ip_address=ip_address,
        user_agent=user_agent,
        is_admin_action=is_admin
    )
    db.add(audit_log)
    # Don't commit here - let caller handle transaction


def _normalize_provider_overrides(raw_value: Any) -> dict[str, bool]:
    if not isinstance(raw_value, dict):
        return {}
    cleaned: dict[str, bool] = {}
    for key, value in raw_value.items():
        provider = str(key).strip()
        if not provider or provider in DEPRECATED_PROVIDER_KEYS:
            continue
        cleaned[provider] = bool(value)
    return cleaned


def _default_platform_enabled(provider: str) -> bool:
    return bool(PROVIDER_DEFAULTS.get(provider, {}).get("enabled", False))


def _default_platform_preview(provider: str) -> bool:
    return bool(PROVIDER_DEFAULTS.get(provider, {}).get("is_preview", False))


def _default_platform_superadmin_only(provider: str) -> bool:
    return bool(PROVIDER_DEFAULTS.get(provider, {}).get("superadmin_only", False))


async def _is_platform_provider_enabled(db: AsyncSession, provider: str) -> bool:
    if provider not in PROVIDER_DEFS:
        return False
    if not _provider_enabled(provider):
        return False
    result = await db.execute(
        select(PlatformIntegrationSetting.enabled).where(PlatformIntegrationSetting.provider == provider)
    )
    enabled_value = result.scalar_one_or_none()
    return _default_platform_enabled(provider) if enabled_value is None else bool(enabled_value)


async def _is_platform_provider_preview(db: AsyncSession, provider: str) -> bool:
    if provider not in PROVIDER_DEFS:
        return False
    result = await db.execute(
        select(PlatformIntegrationSetting.is_preview).where(PlatformIntegrationSetting.provider == provider)
    )
    preview_value = result.scalar_one_or_none()
    return _default_platform_preview(provider) if preview_value is None else bool(preview_value)


async def _is_platform_provider_superadmin_only(db: AsyncSession, provider: str) -> bool:
    if provider not in PROVIDER_DEFS:
        return False
    result = await db.execute(
        select(PlatformIntegrationSetting.superadmin_only).where(PlatformIntegrationSetting.provider == provider)
    )
    value = result.scalar_one_or_none()
    return _default_platform_superadmin_only(provider) if value is None else bool(value)


async def _is_user_superadmin(db: AsyncSession, user_id: str) -> bool:
    try:
        user_uuid = UUID(user_id)
    except Exception:
        return False
    result = await db.execute(select(User.is_superadmin).where(User.id == user_uuid))
    value = result.scalar_one_or_none()
    return bool(value)


async def _assert_provider_access(
    db: AsyncSession,
    provider: str,
    current_user: dict,
) -> None:
    if not _provider_enabled(provider):
        raise HTTPException(status_code=400, detail=f"Provider {provider} is disabled")
    if not await _is_platform_provider_enabled(db, provider):
        raise HTTPException(status_code=400, detail=f"Provider {provider} is disabled at platform level")
    if await _is_platform_provider_superadmin_only(db, provider):
        if not await _is_user_superadmin(db, str(current_user.get("id") or "")):
            raise HTTPException(status_code=403, detail=f"Provider {provider} is restricted to superadmins")


async def _business_integration_state(
    db: AsyncSession,
    business_profile_id: UUID,
    provider: str,
) -> tuple[bool, bool]:
    result = await db.execute(
        select(
            BusinessSettings.integrations_enabled,
            BusinessSettings.integration_provider_overrides,
        ).where(
            BusinessSettings.business_profile_id == business_profile_id
        )
    )
    row = result.first()
    if row is None:
        return True, _default_platform_enabled(provider)
    provider_overrides = _normalize_provider_overrides(row[1])
    return bool(row[0]), provider_overrides.get(provider, _default_platform_enabled(provider))


async def _assert_business_provider_access(
    db: AsyncSession,
    business_profile_id: UUID,
    provider: str,
) -> None:
    business_enabled, provider_enabled_for_business = await _business_integration_state(
        db, business_profile_id, provider
    )
    if not business_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Integrations are disabled for this business",
        )
    if not provider_enabled_for_business:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Provider {provider} is disabled for this business",
        )


async def _assert_integration_enabled(
    db: AsyncSession,
    connection: NangoConnection,
    current_user: Optional[dict] = None,
) -> None:
    if not bool(getattr(connection, "enabled", True)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Integration is disabled by admin",
        )
    business_enabled, provider_enabled_for_business = await _business_integration_state(
        db, connection.business_profile_id, connection.provider
    )
    if not business_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Integrations are disabled for this business",
        )
    if not provider_enabled_for_business:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Provider {connection.provider} is disabled for this business",
        )
    if not await _is_platform_provider_enabled(db, connection.provider):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Provider {connection.provider} is disabled at platform level",
        )
    if await _is_platform_provider_superadmin_only(db, connection.provider):
        if not current_user or not await _is_user_superadmin(db, str(current_user.get("id") or "")):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Provider {connection.provider} is restricted to superadmins",
            )


# =============================================================================
# ENDPOINTS
# =============================================================================

@router.get("/providers", response_model=List[ProviderInfo])
async def list_providers(
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """
    List all available integration providers.

    Returns provider info including availability status and required scopes.
    """
    is_superadmin = await _is_user_superadmin(db, str(current_user.get("id") or ""))
    rows: list[ProviderInfo] = []
    for key, base in PROVIDER_DEFS.items():
        source = _provider_source(key)
        platform_enabled = await _is_platform_provider_enabled(db, key)
        is_preview = await _is_platform_provider_preview(db, key)
        superadmin_only = await _is_platform_provider_superadmin_only(db, key)
        if source == "tool_accounting":
            available = _tool_accounting_available() and _provider_enabled(key)
        else:
            nango_cfg = nango_service.SUPPORTED_PROVIDERS.get(key) or {}
            available = bool(nango_cfg.get("available")) and _provider_enabled(key)
        available = available and platform_enabled and (is_superadmin or not superadmin_only)

        rows.append(
            ProviderInfo(
                key=key,
                display_name=base["display_name"],
                logo=base["logo"],
                available=available,
                platform_enabled=platform_enabled,
                is_preview=is_preview,
                superadmin_only=superadmin_only,
                scopes=list(base.get("scopes") or []),
                source=source,
            )
        )
    return rows


@router.get("", response_model=List[ConnectionOut])
async def list_integrations(
    business_profile_id: Optional[UUID] = Query(None, description="Filter by business profile"),
    scope: IntegrationListScope = Query("mine", description="mine|business"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    List all integrations for the current user's business profiles.

    Optionally filter by a specific business profile.
    """
    user_uuid = _user_uuid_from_current_user(current_user)
    query = select(NangoConnection)
    is_superadmin = await _is_user_superadmin(db, str(current_user.get("id") or ""))

    if business_profile_id:
        if scope == "business" and is_superadmin:
            exists = await db.execute(
                select(BusinessProfile.id).where(BusinessProfile.id == business_profile_id)
            )
            if exists.scalar_one_or_none() is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Business profile not found",
                )
        else:
            # Verify user has access
            await get_user_business_profile(db, current_user["id"], business_profile_id)
        if scope == "business" and not is_superadmin:
            role = await get_user_role_for_business(db, current_user["id"], business_profile_id)
            if not _is_allowed_business_scope_role(role):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="scope=business requires owner or accountant role",
                )
        query = query.where(NangoConnection.business_profile_id == business_profile_id)
    else:
        if not (scope == "business" and is_superadmin):
            member_profile_ids = (
                select(ProfileMember.profile_id)
                .where(ProfileMember.user_id == user_uuid)
            )
            query = query.where(NangoConnection.business_profile_id.in_(member_profile_ids))
        if scope == "business" and not is_superadmin:
            role_eligible_profiles = (
                select(ProfileMember.profile_id).where(
                    ProfileMember.user_id == user_uuid,
                    ProfileMember.role.in_([UserRole.OWNER.value, UserRole.ACCOUNTANT.value]),
                )
            )
            eligible_count = await db.execute(
                select(ProfileMember.id).where(
                    ProfileMember.user_id == user_uuid,
                    ProfileMember.role.in_([UserRole.OWNER.value, UserRole.ACCOUNTANT.value]),
                )
            )
            if eligible_count.first() is None:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="scope=business requires owner or accountant role",
                )
            query = query.where(NangoConnection.business_profile_id.in_(role_eligible_profiles))

    if scope == "mine":
        query = query.where(NangoConnection.connected_by == user_uuid)

    query = query.order_by(desc(NangoConnection.created_at))
    result = await db.execute(query)
    connections = result.scalars().all()
    owner_ids = {c.connected_by for c in connections if c.connected_by}
    owner_emails: dict[UUID, str] = {}
    if owner_ids:
        email_rows = await db.execute(select(User.id, User.email).where(User.id.in_(owner_ids)))
        owner_emails = {row[0]: row[1] for row in email_rows.all() if row[0]}

    return [_as_connection_out(c, owner_email=owner_emails.get(c.connected_by)) for c in connections]


@router.post("/connect", response_model=ConnectResponse, status_code=status.HTTP_200_OK)
async def initiate_connection(
    request: ConnectRequest,
    req: Request,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Start OAuth flow to connect a new integration.

    Returns the OAuth authorization URL. Redirect the user to this URL
    to complete the authorization. After completion, Nango will redirect
    back and the connection will be established.
    """
    await _assert_provider_access(db, request.provider, current_user)

    source = _provider_source(request.provider)
    user_uuid = _user_uuid_from_current_user(current_user)

    # Verify user has access to business profile
    await get_user_business_profile(db, current_user["id"], request.business_profile_id)
    await _assert_business_provider_access(db, request.business_profile_id, request.provider)

    end_user_id = _integration_end_user_id(request.business_profile_id, user_uuid)

    if source == "tool_accounting":
        if not _tool_accounting_available():
            raise HTTPException(status_code=503, detail="tool-accounting service is unavailable")
        try:
            auth = await _accountingcli_post(
                f"/internal/oauth/{request.provider}/authorize-url",
                json_body={
                    "business_profile_id": str(request.business_profile_id),
                    "user_id": current_user["id"],
                    "end_user_id": end_user_id,
                    "referrer_url": request.redirect_uri,
                },
            )
            auth_url = auth.get("authorization_url")
            if not auth_url:
                raise HTTPException(status_code=502, detail="tool-accounting authorize response missing authorization_url")
        except httpx.HTTPError as e:
            raise HTTPException(status_code=502, detail=f"tool-accounting authorize failed: {e}") from e
    else:
        try:
            auth_url = await nango_service.get_auth_url(
                provider=request.provider,
                end_user_id=end_user_id,
                redirect_uri=request.redirect_uri
            )
        except NangoError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=e.message
            )

    # Log the connection attempt
    await log_audit(
        db=db,
        business_profile_id=request.business_profile_id,
        user_id=current_user["id"],
        action="connection_initiated",
        provider=request.provider,
        details={
            "redirect_uri": request.redirect_uri,
            "source": source,
            "owner_user_id": str(user_uuid),
            "end_user_id": end_user_id,
        },
        ip_address=req.client.host if req.client else None,
        user_agent=req.headers.get("user-agent")
    )
    await db.commit()

    return ConnectResponse(
        auth_url=auth_url,
        connection_id=end_user_id  # This is the end_user_id used for Nango Connect Sessions
    )


@router.post("/callback", status_code=status.HTTP_200_OK)
async def handle_oauth_callback(
    provider: str,
    connection_id: str,
    business_profile_id: UUID,
    req: Request,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Handle OAuth callback and finalize connection for the current user.

    Connection resolution is user-scoped by expected end_user_id:
    bp:<business_profile_id>:u:<current_user_id>
    """
    user_uuid = _user_uuid_from_current_user(current_user)

    # Verify user has access to business profile and provider gates.
    await get_user_business_profile(db, current_user["id"], business_profile_id)
    await _assert_provider_access(db, provider, current_user)
    await _assert_business_provider_access(db, business_profile_id, provider)

    expected_end_user_id = _integration_end_user_id(business_profile_id, user_uuid)
    source = _provider_source(provider)

    # Keep compatibility for clients that still pass a Nango connection ID directly.
    provided_nango_connection_id: Optional[str] = None
    if connection_id and connection_id != expected_end_user_id:
        provided_nango_connection_id = connection_id

    existing_active_result = await db.execute(
        select(NangoConnection).where(
            NangoConnection.business_profile_id == business_profile_id,
            NangoConnection.provider == provider,
            NangoConnection.connected_by == user_uuid,
            NangoConnection.status != ConnectionStatus.DISCONNECTED.value,
        )
    )
    existing_active = existing_active_result.scalar_one_or_none()
    if existing_active:
        existing_source = _connection_source(existing_active)
        if existing_source == source:
            return {
                "message": "Connection already active",
                "connection_id": str(existing_active.id),
                "source": existing_source,
            }

        # Source switch migration: retire stale active row from the previous source
        # so the user can reconnect on the newly selected source in one pass.
        existing_active.status = ConnectionStatus.DISCONNECTED.value
        existing_active.disconnected_at = datetime.utcnow()
        existing_active.disconnected_by = user_uuid
        existing_active.error_message = (
            f"disconnected_due_to_source_switch:{existing_source}->{source}"
        )
        db.add(existing_active)

    if source == "tool_accounting":
        if not _tool_accounting_available():
            raise HTTPException(status_code=503, detail="tool-accounting service is unavailable")
        try:
            oauth_status = await _accountingcli_get(
                f"/internal/oauth/{provider}/status",
                params={
                    "business_profile_id": str(business_profile_id),
                    "user_id": str(user_uuid),
                },
            )
        except httpx.HTTPError as e:
            raise HTTPException(status_code=502, detail=f"tool-accounting status lookup failed: {e}") from e

        if oauth_status.get("status") != "connected":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"No {provider} tool-accounting connection found for this user. Complete OAuth first.",
            )

        found_connection_id = f"tool_accounting:{provider}:{expected_end_user_id}"
        existing_row_result = await db.execute(
            select(NangoConnection).where(NangoConnection.connection_id == found_connection_id)
        )
        existing_row = existing_row_result.scalar_one_or_none()
        if existing_row:
            if existing_row.provider != provider or existing_row.business_profile_id != business_profile_id:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Connection identifier is already linked to a different provider/business context.",
                )
            db_connection = existing_row
            db_connection.tenant_id = oauth_status.get("tenant_id")
            db_connection.tenant_name = oauth_status.get("tenant_name")
            db_connection.status = ConnectionStatus.ACTIVE.value
            db_connection.enabled = True
            db_connection.connected_by = user_uuid
            db_connection.connected_at = datetime.utcnow()
            db_connection.disconnected_at = None
            db_connection.disconnected_by = None
            db_connection.error_message = None
            db_connection.error_code = None
            db_connection.sync_frequency = "manual"
            db_connection.enabled_syncs = ["bank-transactions", "invoices"]
            db_connection.updated_at = datetime.utcnow()
            db.add(db_connection)
        else:
            db_connection = NangoConnection(
                business_profile_id=business_profile_id,
                provider=provider,
                connection_id=found_connection_id,
                tenant_id=oauth_status.get("tenant_id"),
                tenant_name=oauth_status.get("tenant_name"),
                status=ConnectionStatus.ACTIVE.value,
                enabled=True,
                connected_by=user_uuid,
                connected_at=datetime.utcnow(),
                sync_frequency="manual",
                enabled_syncs=["bank-transactions", "invoices"],
            )
            db.add(db_connection)

        await log_audit(
            db=db,
            business_profile_id=business_profile_id,
            user_id=current_user["id"],
            action="connected",
            provider=provider,
            connection_id=db_connection.id,
            details={
                "tenant_id": oauth_status.get("tenant_id"),
                "tenant_name": oauth_status.get("tenant_name"),
                "source": "tool_accounting",
                "owner_user_id": str(user_uuid),
                "end_user_id": expected_end_user_id,
            },
            ip_address=req.client.host if req.client else None,
            user_agent=req.headers.get("user-agent"),
        )

        await db.commit()
        await db.refresh(db_connection)

        return {
            "message": "Connection successful",
            "connection_id": str(db_connection.id),
            "source": "tool_accounting",
        }

    try:
        nango_connection: Optional[dict[str, Any]] = None
        if provided_nango_connection_id:
            nango_connection = await nango_service.get_connection(provider, provided_nango_connection_id)
            if not nango_connection:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Connection {provided_nango_connection_id} not found in Nango.",
                )
        if not nango_connection:
            nango_connection = await nango_service.find_connection_by_end_user(provider, expected_end_user_id)

        if not nango_connection:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No {provider} connection found for this user in Nango. Complete OAuth first.",
            )

        resolved_end_user_id = _extract_nango_end_user_id(nango_connection)
        if resolved_end_user_id != expected_end_user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Nango connection does not belong to the authenticated user context.",
            )

        found_connection_id = str(
            nango_connection.get("connection_id") or provided_nango_connection_id or ""
        ).strip()
        if not found_connection_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Nango connection payload is missing connection_id.",
            )

        tenant_id = None
        tenant_name = None

        if provider == "xero":
            try:
                org_data = await nango_service.get_xero_organisation(found_connection_id)
                if org_data.get("Organisations"):
                    org = org_data["Organisations"][0]
                    tenant_id = org.get("OrganisationID")
                    tenant_name = org.get("Name")
            except NangoError:
                # Non-fatal.
                pass

        existing_row_result = await db.execute(
            select(NangoConnection).where(NangoConnection.connection_id == found_connection_id)
        )
        existing_row = existing_row_result.scalar_one_or_none()
        if existing_row:
            if existing_row.provider != provider or existing_row.business_profile_id != business_profile_id:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Connection identifier is already linked to a different provider/business context.",
                )
            db_connection = existing_row
            db_connection.tenant_id = tenant_id
            db_connection.tenant_name = tenant_name
            db_connection.status = ConnectionStatus.ACTIVE.value
            db_connection.enabled = True
            db_connection.connected_by = user_uuid
            db_connection.connected_at = datetime.utcnow()
            db_connection.disconnected_at = None
            db_connection.disconnected_by = None
            db_connection.error_message = None
            db_connection.error_code = None
            db_connection.sync_frequency = "realtime"
            db_connection.enabled_syncs = ["bank-transactions"]
            db_connection.updated_at = datetime.utcnow()
            db.add(db_connection)
        else:
            db_connection = NangoConnection(
                business_profile_id=business_profile_id,
                provider=provider,
                connection_id=found_connection_id,
                tenant_id=tenant_id,
                tenant_name=tenant_name,
                status=ConnectionStatus.ACTIVE.value,
                enabled=True,
                connected_by=user_uuid,
                connected_at=datetime.utcnow(),
                sync_frequency="realtime",
                enabled_syncs=["bank-transactions"],
            )
            db.add(db_connection)

        await log_audit(
            db=db,
            business_profile_id=business_profile_id,
            user_id=current_user["id"],
            action="connected",
            provider=provider,
            connection_id=db_connection.id,
            details={
                "tenant_id": tenant_id,
                "tenant_name": tenant_name,
                "source": "nango",
                "owner_user_id": str(user_uuid),
                "end_user_id": expected_end_user_id,
                "nango_connection_id": found_connection_id,
            },
            ip_address=req.client.host if req.client else None,
            user_agent=req.headers.get("user-agent"),
        )

        await db.commit()
        await db.refresh(db_connection)

        return {"message": "Connection successful", "connection_id": str(db_connection.id)}

    except NangoError as e:
        await log_audit(
            db=db,
            business_profile_id=business_profile_id,
            user_id=current_user["id"],
            action="connection_failed",
            provider=provider,
            details={
                "error": e.message,
                "owner_user_id": str(user_uuid),
                "end_user_id": expected_end_user_id,
            },
        )
        await db.commit()

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to verify connection: {e.message}"
        )


@router.get("/nango-connections", status_code=status.HTTP_200_OK)
async def list_nango_connections(
    provider: str = Query(None, description="Filter by provider (xero, quickbooks, free_agent)"),
    current_user: dict = Depends(deps.get_current_user),
    __: Any = Depends(rbac.superadmin_only),
):
    """
    List all connections in Nango account.

    Useful for debugging and finding existing connections to link.
    """
    try:
        integration_id = None
        if provider:
            provider_config = nango_service.SUPPORTED_PROVIDERS.get(provider)
            if provider_config:
                integration_id = provider_config["integration_id"]

        connections = await nango_service.list_connections(integration_id)

        return {
            "connections": [
                {
                    "connection_id": c.get("connection_id"),
                    "provider": c.get("provider_config_key"),
                    "created_at": c.get("created_at"),
                    "end_user_id": c.get("end_user", {}).get("id") if isinstance(c.get("end_user"), dict) else c.get("end_user_id"),
                }
                for c in connections
            ],
            "count": len(connections)
        }
    except NangoError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to list Nango connections: {e.message}"
        )


@router.post("/verify-nango", status_code=status.HTTP_200_OK)
async def verify_nango_connection(
    provider: str = Query(..., description="Provider key (xero, quickbooks, free_agent)"),
    business_profile_id: UUID = Query(..., description="Business profile ID"),
    nango_connection_id: Optional[str] = Query(None, description="Specific Nango connection ID to link (if known)"),
    req: Request = None,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Verify if a user-scoped connection exists in Nango and sync it locally.
    """
    if _provider_source(provider) != "nango":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Provider {provider} is not routed through Nango",
        )
    await _assert_provider_access(db, provider, current_user)
    user_uuid = _user_uuid_from_current_user(current_user)
    expected_end_user_id = _integration_end_user_id(business_profile_id, user_uuid)

    # Verify user has access to business profile
    await get_user_business_profile(db, current_user["id"], business_profile_id)
    await _assert_business_provider_access(db, business_profile_id, provider)

    # Check if this user already has an active provider connection in this business.
    existing = await db.execute(
        select(NangoConnection).where(
            NangoConnection.business_profile_id == business_profile_id,
            NangoConnection.provider == provider,
            NangoConnection.connected_by == user_uuid,
            NangoConnection.status != ConnectionStatus.DISCONNECTED.value
        )
    )
    existing_connection = existing.scalar_one_or_none()
    if existing_connection:
        return {
            "message": "Connection already exists in database",
            "connection_id": str(existing_connection.id),
            "status": existing_connection.status,
        }

    try:
        nango_connection: Optional[dict[str, Any]] = None
        found_connection_id = (nango_connection_id or "").strip() or None
        if found_connection_id:
            nango_connection = await nango_service.get_connection(provider, found_connection_id)
        else:
            nango_connection = await nango_service.find_connection_by_end_user(provider, expected_end_user_id)
            if nango_connection:
                found_connection_id = str(nango_connection.get("connection_id") or "").strip() or None

        if not nango_connection:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No {provider} connection found for this user in Nango. "
                       f"Please complete the OAuth flow first."
            )

        resolved_end_user_id = _extract_nango_end_user_id(nango_connection)
        if resolved_end_user_id != expected_end_user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Nango connection does not belong to the authenticated user context.",
            )

        if not found_connection_id:
            found_connection_id = str(nango_connection.get("connection_id") or "").strip() or None
        if not found_connection_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Nango connection payload is missing connection_id.",
            )

        # Get organization info for tenant details
        tenant_id = None
        tenant_name = None

        if provider == "xero":
            try:
                org_data = await nango_service.get_xero_organisation(found_connection_id)
                if org_data.get("Organisations"):
                    org = org_data["Organisations"][0]
                    tenant_id = org.get("OrganisationID")
                    tenant_name = org.get("Name")
            except NangoError as e:
                logger.warning(f"Failed to get Xero org info: {e.message}")

        # Create local connection record
        db_connection = NangoConnection(
            business_profile_id=business_profile_id,
            provider=provider,
            connection_id=found_connection_id,
            tenant_id=tenant_id,
            tenant_name=tenant_name,
            status=ConnectionStatus.ACTIVE.value,
            enabled=True,
            connected_by=user_uuid,
            connected_at=datetime.utcnow(),
            sync_frequency="realtime",
            enabled_syncs=["bank-transactions", "invoices", "contacts"]
        )
        db.add(db_connection)

        # Log successful sync
        await log_audit(
            db=db,
            business_profile_id=business_profile_id,
            user_id=current_user["id"],
            action="connection_synced_from_nango",
            provider=provider,
            connection_id=db_connection.id,
            details={
                "tenant_id": tenant_id,
                "tenant_name": tenant_name,
                "nango_connection_id": found_connection_id,
                "source": "nango",
                "owner_user_id": str(user_uuid),
                "end_user_id": expected_end_user_id,
            },
            ip_address=req.client.host if req and req.client else None,
            user_agent=req.headers.get("user-agent") if req else None
        )

        await db.commit()
        await db.refresh(db_connection)

        return {
            "message": f"Successfully synced {provider} connection from Nango",
            "connection_id": str(db_connection.id),
            "nango_connection_id": found_connection_id,
            "tenant_name": tenant_name,
            "status": "active"
        }

    except NangoError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to verify connection with Nango: {e.message}"
        )


@router.get("/{connection_id}", response_model=ConnectionOut)
async def get_integration(
    connection_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Get details for a specific integration.
    """
    connection = await get_connection_for_user(db, current_user["id"], connection_id)
    owner_email_result = await db.execute(select(User.email).where(User.id == connection.connected_by))
    owner_email = owner_email_result.scalar_one_or_none()
    return _as_connection_out(connection, owner_email=owner_email)


@router.delete("/{connection_id}", status_code=status.HTTP_200_OK)
async def disconnect_integration(
    connection_id: UUID,
    req: Request,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Disconnect an integration.

    This revokes access and removes the connection from both Nango and locally.
    """
    user_uuid = _user_uuid_from_current_user(current_user)
    connection = await get_connection_for_user(db, current_user["id"], connection_id)
    source = _connection_source(connection)

    if source == "tool_accounting":
        try:
            await _accountingcli_post(
                f"/internal/oauth/{connection.provider}/disconnect",
                json_body={
                    "business_profile_id": str(connection.business_profile_id),
                    "user_id": current_user["id"],
                },
            )
        except httpx.HTTPError:
            # Continue local disconnect even if external revoke fails.
            logger.warning("tool-accounting disconnect call failed for connection %s", connection_id)
    else:
        try:
            # Delete from Nango
            await nango_service.delete_connection(
                provider=connection.provider,
                connection_id=connection.connection_id
            )
        except NangoError:
            # Connection may already be gone in Nango.
            pass

    # Update local status
    connection.status = ConnectionStatus.DISCONNECTED.value
    connection.disconnected_at = datetime.utcnow()
    connection.disconnected_by = user_uuid

    # Mark all tasks from this connection as source_disconnected
    tasks_result = await db.execute(
        select(Task).where(Task.source_connection_id == connection.id)
    )
    tasks_to_update = tasks_result.scalars().all()
    for task in tasks_to_update:
        task.source_status = SourceStatus.DISCONNECTED.value
    logger.info(f"Marked {len(tasks_to_update)} tasks as source_disconnected for connection {connection_id}")

    # Log disconnection
    await log_audit(
        db=db,
        business_profile_id=connection.business_profile_id,
        user_id=current_user["id"],
        action="disconnected",
        provider=connection.provider,
        connection_id=connection.id,
        details={"source": source},
        ip_address=req.client.host if req.client else None,
        user_agent=req.headers.get("user-agent")
    )

    await db.commit()

    return {"message": "Integration disconnected"}


@router.post("/{connection_id}/resync", status_code=status.HTTP_200_OK)
async def trigger_resync(
    connection_id: UUID,
    req: Request,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
    request: Optional[ResyncRequest] = None,
):
    """
    Trigger a manual data sync for an integration.
    """
    user_uuid = _user_uuid_from_current_user(current_user)
    # Handle case where no body is sent
    if request is None:
        request = ResyncRequest()

    connection = await get_connection_for_user(db, current_user["id"], connection_id)

    if connection.status != ConnectionStatus.ACTIVE.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot sync - connection status is {connection.status}"
        )
    await _assert_integration_enabled(db, connection, current_user)

    # Create telemetry record
    telemetry = SyncTelemetry(
        connection_id=connection.id,
        sync_type=",".join(request.sync_types) if request.sync_types else "all",
        status=SyncStatus.RUNNING.value,
        started_at=datetime.utcnow(),
        triggered_by=SyncTrigger.MANUAL.value,
        triggered_by_user_id=user_uuid,
    )
    db.add(telemetry)
    source = _connection_source(connection)

    try:
        if source == "tool_accounting":
            result = await _accountingcli_post(
                f"/internal/sync/{connection.provider}",
                json_body={
                    "business_profile_id": str(connection.business_profile_id),
                    "user_id": current_user["id"],
                    "sync_types": request.sync_types or ["bank-transactions"],
                },
            )
        else:
            result = await nango_service.trigger_sync(
                provider=connection.provider,
                connection_id=connection.connection_id,
                sync_types=request.sync_types
            )

        telemetry.status = SyncStatus.SUCCESS.value
        telemetry.completed_at = datetime.utcnow()
        telemetry.duration_ms = int((telemetry.completed_at - telemetry.started_at).total_seconds() * 1000)

        tasks_created = 0
        sync_types = request.sync_types or []
        if not sync_types or any("bank" in st.lower() for st in sync_types):
            try:
                if source == "tool_accounting":
                    tx_rows = await _accountingcli_get(
                        "/internal/data/bank-transactions",
                        params={
                            "business_profile_id": str(connection.business_profile_id),
                            "provider": connection.provider,
                            "user_id": str(current_user["id"]),
                        },
                    )
                    if isinstance(tx_rows, list):
                        tasks_created = await _create_tasks_from_tool_bank_transactions(db, connection, tx_rows)
                else:
                    tasks_created = await create_tasks_from_bank_transactions(db, connection)
                logger.info(f"Created {tasks_created} tasks from bank transactions for connection {connection_id}")
            except Exception as e:
                logger.warning(f"Failed to create tasks from bank transactions: {e}")

        # Update connection last sync time
        connection.last_sync_at = datetime.utcnow()

        # Log successful sync
        await log_audit(
            db=db,
            business_profile_id=connection.business_profile_id,
            user_id=current_user["id"],
            action="sync_triggered",
            provider=connection.provider,
            connection_id=connection.id,
            details={"sync_types": request.sync_types, "result": result, "source": source},
            ip_address=req.client.host if req.client else None
        )

        await db.commit()

        return {
            "message": "Sync triggered successfully",
            "sync_id": str(telemetry.id),
            "tasks_created": tasks_created
        }

    except (NangoError, httpx.HTTPError) as e:
        telemetry.status = SyncStatus.FAILED.value
        telemetry.completed_at = datetime.utcnow()
        msg = e.message if isinstance(e, NangoError) else str(e)
        telemetry.error_message = msg

        await db.commit()

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Sync failed: {msg}"
        )


@router.get("/{connection_id}/syncs", response_model=List[SyncTelemetryOut])
async def get_sync_history(
    connection_id: UUID,
    limit: int = Query(20, le=100),
    offset: int = Query(0),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Get sync history for an integration.
    """
    connection = await get_connection_for_user(db, current_user["id"], connection_id)

    result = await db.execute(
        select(SyncTelemetry)
        .where(SyncTelemetry.connection_id == connection.id)
        .order_by(desc(SyncTelemetry.started_at))
        .offset(offset)
        .limit(limit)
    )

    return result.scalars().all()


@router.get("/{connection_id}/alerts", response_model=List[AlertOut])
async def get_integration_alerts(
    connection_id: UUID,
    status_filter: Optional[str] = Query(None, alias="status"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Get alerts for an integration.
    """
    connection = await get_connection_for_user(db, current_user["id"], connection_id)

    query = select(IntegrationAlert).where(IntegrationAlert.connection_id == connection.id)

    if status_filter:
        query = query.where(IntegrationAlert.status == status_filter)

    result = await db.execute(query.order_by(desc(IntegrationAlert.created_at)))

    return result.scalars().all()


@router.post("/{connection_id}/alerts/{alert_id}/acknowledge", response_model=AlertOut)
async def acknowledge_alert(
    connection_id: UUID,
    alert_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Acknowledge an alert.
    """
    user_uuid = _user_uuid_from_current_user(current_user)
    connection = await get_connection_for_user(db, current_user["id"], connection_id)

    result = await db.execute(
        select(IntegrationAlert).where(
            IntegrationAlert.id == alert_id,
            IntegrationAlert.connection_id == connection.id
        )
    )
    alert = result.scalar_one_or_none()

    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")

    alert.status = AlertStatus.ACKNOWLEDGED.value
    alert.acknowledged_by = user_uuid
    alert.acknowledged_at = datetime.utcnow()

    await db.commit()
    await db.refresh(alert)

    return alert


# =============================================================================
# DATA ENDPOINTS
# =============================================================================

@router.get("/{connection_id}/data/bank-transactions")
async def get_bank_transactions(
    connection_id: UUID,
    page: int = Query(1, ge=1),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Get bank transactions from the connected accounting system.

    This is a passthrough to the provider's API via Nango proxy.
    """
    connection = await get_connection_for_user(db, current_user["id"], connection_id)

    if connection.status != ConnectionStatus.ACTIVE.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Connection is not active"
        )
    await _assert_integration_enabled(db, connection, current_user)

    try:
        source = _connection_source(connection)
        if source == "tool_accounting":
            rows = await _accountingcli_get(
                "/internal/data/bank-transactions",
                params={
                    "business_profile_id": str(connection.business_profile_id),
                    "provider": connection.provider,
                    "user_id": str(current_user["id"]),
                },
            )
            data = {"bank_transactions": rows}
        elif connection.provider == "xero":
            data = await nango_service.get_xero_bank_transactions(
                connection_id=connection.connection_id,
                page=page
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_501_NOT_IMPLEMENTED,
                detail=f"Provider {connection.provider} not supported yet"
            )

        # Log data access
        await log_audit(
            db=db,
            business_profile_id=connection.business_profile_id,
            user_id=current_user["id"],
            action="data_accessed",
            provider=connection.provider,
            connection_id=connection.id,
            details={"data_type": "bank-transactions", "page": page}
        )
        await db.commit()

        return data

    except (NangoError, httpx.HTTPError) as e:
        msg = e.message if isinstance(e, NangoError) else str(e)
        raise HTTPException(
            status_code=(e.status_code if isinstance(e, NangoError) else 500) or 500,
            detail=f"Failed to fetch data: {msg}"
        )


@router.get("/{connection_id}/data/invoices")
async def get_invoices(
    connection_id: UUID,
    page: int = Query(1, ge=1),
    status_filter: Optional[str] = Query(None, alias="status"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Get invoices from the connected accounting system.
    """
    connection = await get_connection_for_user(db, current_user["id"], connection_id)

    if connection.status != ConnectionStatus.ACTIVE.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Connection is not active"
        )
    await _assert_integration_enabled(db, connection, current_user)

    try:
        source = _connection_source(connection)
        if source == "tool_accounting":
            rows = await _accountingcli_get(
                "/internal/data/invoices",
                params={
                    "business_profile_id": str(connection.business_profile_id),
                    "provider": connection.provider,
                    "user_id": str(current_user["id"]),
                },
            )
            data = {"invoices": rows}
        elif connection.provider == "xero":
            data = await nango_service.get_xero_invoices(
                connection_id=connection.connection_id,
                page=page,
                status=status_filter
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_501_NOT_IMPLEMENTED,
                detail=f"Provider {connection.provider} not supported yet"
            )

        return data

    except (NangoError, httpx.HTTPError) as e:
        msg = e.message if isinstance(e, NangoError) else str(e)
        raise HTTPException(
            status_code=(e.status_code if isinstance(e, NangoError) else 500) or 500,
            detail=f"Failed to fetch data: {msg}"
        )


@router.get("/{connection_id}/data/contacts")
async def get_contacts(
    connection_id: UUID,
    page: int = Query(1, ge=1),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Get contacts (customers/suppliers) from the connected accounting system.
    """
    connection = await get_connection_for_user(db, current_user["id"], connection_id)

    if connection.status != ConnectionStatus.ACTIVE.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Connection is not active"
        )
    await _assert_integration_enabled(db, connection, current_user)

    try:
        source = _connection_source(connection)
        if source == "tool_accounting":
            raise HTTPException(
                status_code=status.HTTP_501_NOT_IMPLEMENTED,
                detail=f"Contacts endpoint not implemented for {connection.provider} tool source yet",
            )
        if connection.provider == "xero":
            data = await nango_service.get_xero_contacts(
                connection_id=connection.connection_id,
                page=page
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_501_NOT_IMPLEMENTED,
                detail=f"Provider {connection.provider} not supported yet"
            )

        return data

    except (NangoError, httpx.HTTPError) as e:
        msg = e.message if isinstance(e, NangoError) else str(e)
        raise HTTPException(
            status_code=(e.status_code if isinstance(e, NangoError) else 500) or 500,
            detail=f"Failed to fetch data: {msg}"
        )


@router.get("/{connection_id}/data/organisation")
async def get_organisation(
    connection_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Get organisation details from the connected accounting system.

    Useful for verifying the connection and displaying account info.
    """
    connection = await get_connection_for_user(db, current_user["id"], connection_id)

    if connection.status != ConnectionStatus.ACTIVE.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Connection is not active"
        )
    await _assert_integration_enabled(db, connection, current_user)

    try:
        source = _connection_source(connection)
        if source == "tool_accounting":
            if connection.tenant_id or connection.tenant_name:
                return {
                    "source": "tool_accounting",
                    "provider": connection.provider,
                    "tenant_id": connection.tenant_id,
                    "tenant_name": connection.tenant_name,
                }
            raise HTTPException(
                status_code=status.HTTP_501_NOT_IMPLEMENTED,
                detail=f"Organisation endpoint not implemented for {connection.provider} tool source yet",
            )
        if connection.provider == "xero":
            data = await nango_service.get_xero_organisation(
                connection_id=connection.connection_id
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_501_NOT_IMPLEMENTED,
                detail=f"Provider {connection.provider} not supported yet"
            )

        return data

    except (NangoError, httpx.HTTPError) as e:
        msg = e.message if isinstance(e, NangoError) else str(e)
        raise HTTPException(
            status_code=(e.status_code if isinstance(e, NangoError) else 500) or 500,
            detail=f"Failed to fetch data: {msg}"
        )
