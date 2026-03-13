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
import re
import secrets
from fastapi import APIRouter, Depends, HTTPException, status, Query, Request
from fastapi.responses import RedirectResponse
import httpx
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field
from sqlalchemy import String, cast, delete, desc
from sqlalchemy.exc import ProgrammingError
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
    AlertType,
    ConnectionSource,
    ConnectionStatus,
    SyncStatus,
    SyncTrigger,
    AlertStatus
)
from app.models.open_banking import OpenBankingConnection, OpenBankingOAuthState
from app.models.task import BusinessProfile, Task, SourceStatus, TaskStatus, TaskType
from app.models.business_settings import BusinessSettings
from app.models.user import ProfileMember, User, UserRole
from app.services.audit_mode import resolve_audit_mode_for_new_task
from app.services.integration_crypto import decrypt_secret, encrypt_secret, has_configured_key
from app.services.nango import nango_service, NangoError
from app.services.tool_endpoint_resolver import resolve_tool_base_url
from app.services.tool_connection_state import ToolConnectionStatus, sync_accounting_projection_from_tool_truth
from app.services.truelayer import truelayer_service, TrueLayerError
from app.api.v1.webhooks import create_tasks_from_bank_transactions
from app.services.posthog_client import get_posthog_client
from posthog import new_context, identify_context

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
    "truelayer": {
        "display_name": "TrueLayer",
        "logo": "/assets/integrations/truelayer.png",
        "scopes": ["info", "accounts", "balance", "transactions", "offline_access"],
        "is_preview": False,
    },
}

PROVIDER_DEFAULTS: dict[str, dict[str, bool]] = {
    "xero": {"enabled": True, "is_preview": False, "superadmin_only": False},
    "quickbooks": {"enabled": True, "is_preview": True, "superadmin_only": False},
    "free_agent": {"enabled": True, "is_preview": True, "superadmin_only": False},
    "truelayer": {"enabled": True, "is_preview": False, "superadmin_only": False},
}

OWNERSHIP_SCOPE_USER = "user"
OWNERSHIP_SCOPE_BUSINESS = "business"
IntegrationListScope = Literal["mine", "business"]
TRUELAYER_MAX_REQUEST_WINDOW_DAYS = 7
TRUELAYER_INITIAL_BACKFILL_DAYS = 30
TRUELAYER_INCREMENTAL_LOOKBACK_DAYS = 2
TRUELAYER_SYNC_FREQUENCIES = {"manual", "weekly", "twice_weekly"}
SUPPORTED_ACCOUNTING_PROVIDERS = {"xero", "quickbooks", "free_agent"}
TRUELAYER_OAUTH_FLOW_CONNECT = "connect"
TRUELAYER_OAUTH_FLOW_EXTEND = "extend"


def _is_missing_relation_error(exc: BaseException, relation_name: str) -> bool:
    detail = str(getattr(exc, "orig", exc)).lower()
    relation = str(relation_name or "").strip().lower()
    return bool(relation and relation in detail and ("does not exist" in detail or "undefined table" in detail))

def _normalize_source(raw: str) -> str:
    value = (raw or "").strip().lower()
    if value in {"tool", "tool_accounting", "accountingcli"}:
        return ConnectionSource.TOOL_ACCOUNTING.value
    if value in {"truelayer", "open_banking", "open-banking"}:
        return ConnectionSource.TRUELAYER.value
    return ConnectionSource.NANGO.value


def _provider_source(provider: str) -> str:
    if provider == "truelayer":
        return ConnectionSource.TRUELAYER.value
    if provider == "xero":
        return _normalize_source(settings.ACCOUNTING_XERO_SOURCE)
    if provider == "quickbooks":
        return _normalize_source(settings.ACCOUNTING_PROVIDER_QUICKBOOKS_SOURCE)
    if provider == "free_agent":
        return _normalize_source(settings.ACCOUNTING_PROVIDER_FREE_AGENT_SOURCE)
    return ConnectionSource.NANGO.value


def _provider_enabled(provider: str) -> bool:
    return provider in PROVIDER_DEFS

def _tool_accounting_available() -> bool:
    return bool(settings.ACCOUNTINGCLI_URL and settings.ACCOUNTINGCLI_INTERNAL_API_KEY)


def _truelayer_provider_available() -> bool:
    """
    Provider visibility gate for UI listing.

    Keep this focused on TrueLayer OAuth app credentials so the provider card can
    surface as connectable once platform/provider toggles are enabled.
    """
    return bool(truelayer_service.available())


def _truelayer_runtime_ready() -> bool:
    """
    Runtime gate for connect/extend/sync operations.

    In addition to OAuth credentials, we require an encryption key so access and
    refresh tokens can be persisted safely.
    """
    return bool(_truelayer_provider_available() and has_configured_key())


def _truelayer_runtime_unavailable_detail() -> str:
    if not truelayer_service.available():
        return "TrueLayer is unavailable. Missing TRUELAYER_CLIENT_ID/TRUELAYER_CLIENT_SECRET."
    if not has_configured_key():
        return (
            "TrueLayer is unavailable. INTEGRATION_ENCRYPTION_KEY is missing or invalid "
            "(must decode to 32 bytes)."
        )
    return "TrueLayer is unavailable."


def _connection_source(connection: NangoConnection) -> str:
    return str(connection.source or ConnectionSource.NANGO.value)


def _connection_ownership_scope(connection: NangoConnection) -> Literal["user", "business"]:
    if _connection_source(connection) == ConnectionSource.TRUELAYER.value:
        return OWNERSHIP_SCOPE_BUSINESS
    return OWNERSHIP_SCOPE_USER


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


def _as_connection_out(
    connection: NangoConnection,
    owner_email: Optional[str] = None,
    open_banking: Optional[OpenBankingConnection] = None,
    tool_status: ToolConnectionStatus | None = None,
) -> ConnectionOut:
    effective_status = connection.status
    effective_error_message = connection.error_message
    consent_expires_at = open_banking.consent_expires_at if open_banking else None
    if consent_expires_at and consent_expires_at <= datetime.utcnow():
        effective_status = ConnectionStatus.EXPIRED.value
        effective_error_message = effective_error_message or "Bank consent expired. Reconnect required."
    if tool_status is not None and tool_status.status != "connected":
        effective_error_message = effective_error_message or tool_status.last_error

    return ConnectionOut.model_validate(
        {
            "id": connection.id,
            "business_profile_id": connection.business_profile_id,
            "provider": connection.provider,
            "connection_id": connection.connection_id,
            "tenant_id": connection.tenant_id,
            "tenant_name": connection.tenant_name,
            "status": effective_status,
            "enabled": bool(getattr(connection, "enabled", True)),
            "error_message": effective_error_message,
            "connected_at": connection.connected_at,
            "last_sync_at": connection.last_sync_at,
            "sync_frequency": connection.sync_frequency,
            "enabled_syncs": connection.enabled_syncs or [],
            "source": _connection_source(connection),
            "owner_user_id": connection.connected_by,
            "owner_email": owner_email,
            "ownership_scope": _connection_ownership_scope(connection),
            "consent_expires_at": consent_expires_at,
            "credentials_status": open_banking.credentials_status if open_banking else None,
            "connected_account_count": open_banking.connected_account_count if open_banking else None,
            "scopes": tool_status.scopes if tool_status else None,
            "access_token_expires_at": tool_status.access_token_expires_at if tool_status else None,
            "refresh_token_expires_at": tool_status.refresh_token_expires_at if tool_status else None,
            "last_refresh_attempt_at": tool_status.last_refresh_attempt_at if tool_status else None,
            "last_refresh_succeeded_at": tool_status.last_refresh_succeeded_at if tool_status else None,
            "last_error": tool_status.last_error if tool_status else None,
        }
    )


async def _sync_tool_accounting_connections(
    db: AsyncSession,
    connections: list[NangoConnection],
) -> dict[UUID, ToolConnectionStatus]:
    tool_status_by_connection_id: dict[UUID, ToolConnectionStatus] = {}
    for connection in connections:
        if _connection_source(connection) != ConnectionSource.TOOL_ACCOUNTING.value:
            continue
        if not connection.connected_by:
            continue
        tool_status = await sync_accounting_projection_from_tool_truth(
            db,
            business_profile_id=connection.business_profile_id,
            provider=connection.provider,
            owner_user_id=connection.connected_by,
        )
        tool_status_by_connection_id[connection.id] = tool_status
    return tool_status_by_connection_id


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


async def _resolve_default_accounting_connection(
    db: AsyncSession,
    business_profile_id: UUID,
) -> Optional[NangoConnection]:
    result = await db.execute(
        select(NangoConnection)
        .where(
            NangoConnection.business_profile_id == business_profile_id,
            NangoConnection.status == ConnectionStatus.ACTIVE.value,
            NangoConnection.enabled.is_(True),
            NangoConnection.provider.in_(tuple(SUPPORTED_ACCOUNTING_PROVIDERS)),
        )
        .order_by(desc(NangoConnection.updated_at), desc(NangoConnection.connected_at))
    )
    rows = list(result.scalars().all())
    if len(rows) == 1:
        return rows[0]
    return None


def _open_banking_metadata(open_banking: OpenBankingConnection) -> dict[str, Any]:
    if isinstance(open_banking.metadata_json, dict):
        return dict(open_banking.metadata_json)
    return {}


def _replace_open_banking_metadata(open_banking: OpenBankingConnection, metadata: dict[str, Any]) -> None:
    open_banking.metadata_json = metadata


def _truelayer_sync_state(open_banking: OpenBankingConnection) -> dict[str, Any]:
    metadata = _open_banking_metadata(open_banking)
    raw = metadata.get("transaction_sync")
    if isinstance(raw, dict):
        return dict(raw)
    return {}


def _set_truelayer_sync_state(open_banking: OpenBankingConnection, sync_state: dict[str, Any]) -> None:
    metadata = _open_banking_metadata(open_banking)
    metadata["transaction_sync"] = sync_state
    _replace_open_banking_metadata(open_banking, metadata)


def _truelayer_consent_reminder_state(open_banking: OpenBankingConnection) -> dict[str, Any]:
    metadata = _open_banking_metadata(open_banking)
    raw = metadata.get("consent_reminders")
    if isinstance(raw, dict):
        return {
            "consent_expires_at": raw.get("consent_expires_at"),
            "sent": dict(raw.get("sent") or {}),
        }
    return {"consent_expires_at": None, "sent": {}}


def _set_truelayer_consent_reminder_state(
    open_banking: OpenBankingConnection,
    *,
    consent_expires_at: Optional[datetime],
    sent: dict[str, str],
) -> None:
    metadata = _open_banking_metadata(open_banking)
    metadata["consent_reminders"] = {
        "consent_expires_at": consent_expires_at.isoformat() if consent_expires_at else None,
        "sent": sent,
    }
    _replace_open_banking_metadata(open_banking, metadata)


def _reset_truelayer_consent_reminders(
    open_banking: OpenBankingConnection,
    *,
    consent_expires_at: Optional[datetime],
) -> None:
    _set_truelayer_consent_reminder_state(
        open_banking,
        consent_expires_at=consent_expires_at,
        sent={},
    )


def _mark_truelayer_consent_reminder_sent(
    open_banking: OpenBankingConnection,
    *,
    consent_expires_at: Optional[datetime],
    reminder_key: str,
    sent_at: datetime,
) -> None:
    state = _truelayer_consent_reminder_state(open_banking)
    state_expiry = _parse_optional_datetime(state.get("consent_expires_at"))
    if state_expiry != consent_expires_at:
        state = {"consent_expires_at": None, "sent": {}}
    sent = dict(state.get("sent") or {})
    sent[reminder_key] = sent_at.isoformat()
    _set_truelayer_consent_reminder_state(
        open_banking,
        consent_expires_at=consent_expires_at,
        sent=sent,
    )


async def _resolve_integration_alerts(
    db: AsyncSession,
    *,
    connection: NangoConnection,
    alert_type: str,
    resolution_note: str,
) -> None:
    result = await db.execute(
        select(IntegrationAlert).where(
            IntegrationAlert.connection_id == connection.id,
            IntegrationAlert.alert_type == alert_type,
            IntegrationAlert.status == AlertStatus.ACTIVE.value,
        )
    )
    resolved_at = datetime.utcnow()
    for alert in result.scalars().all():
        alert.status = AlertStatus.RESOLVED.value
        alert.resolved_at = resolved_at
        alert.resolution_note = resolution_note


async def _ensure_integration_alert(
    db: AsyncSession,
    *,
    connection: NangoConnection,
    alert_type: str,
    severity: str,
    title: str,
    message: str,
    auto_resolve_on_success: bool,
) -> IntegrationAlert:
    existing = await db.execute(
        select(IntegrationAlert).where(
            IntegrationAlert.connection_id == connection.id,
            IntegrationAlert.alert_type == alert_type,
            IntegrationAlert.status == AlertStatus.ACTIVE.value,
        )
    )
    alert = existing.scalar_one_or_none()
    if alert is not None:
        alert.severity = severity
        alert.title = title
        alert.message = message
        alert.auto_resolve_on_success = auto_resolve_on_success
        return alert

    alert = IntegrationAlert(
        business_profile_id=connection.business_profile_id,
        connection_id=connection.id,
        alert_type=alert_type,
        severity=severity,
        title=title,
        message=message,
        auto_resolve_on_success=auto_resolve_on_success,
    )
    db.add(alert)
    return alert


def _extract_truelayer_extend_summary(payload: Dict[str, Any]) -> dict[str, Any]:
    raw = _extract_truelayer_results(payload)
    if isinstance(raw, list):
        raw = raw[0] if raw else {}
    if not isinstance(raw, dict):
        raw = {}
    return {
        "status": str(raw.get("status") or raw.get("action") or "").strip().lower() or None,
        "user_input_link": str(raw.get("user_input_link") or raw.get("userInputLink") or "").strip() or None,
        "access_token": str(raw.get("access_token") or "").strip() or None,
        "refresh_token": str(raw.get("refresh_token") or "").strip() or None,
        "expires_in": raw.get("expires_in"),
        "raw": raw,
    }


def _coerce_truelayer_date(value: Any) -> Optional[date]:
    parsed = _parse_optional_datetime(value)
    if parsed is not None:
        return parsed.date()
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def _coerce_truelayer_month_range(value: Any) -> Optional[tuple[date, date]]:
    raw = str(value or "").strip()
    if not raw:
        return None
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", raw):
        return None
    year, month = raw.split("-")
    parsed = datetime(int(year), int(month), 1)
    month_start = date(parsed.year, parsed.month, 1)
    if parsed.month == 12:
        next_month_start = date(parsed.year + 1, 1, 1)
    else:
        next_month_start = date(parsed.year, parsed.month + 1, 1)
    month_end = next_month_start - timedelta(days=1)
    return month_start, month_end


def _compute_truelayer_sync_windows(
    open_banking: OpenBankingConnection,
    *,
    now: datetime,
    since: Optional[date] = None,
    until: Optional[date] = None,
) -> list[tuple[date, date]]:
    today = now.date()
    end_date = min(until, today) if until is not None else today
    start_date = since
    if start_date is None:
        sync_state = _truelayer_sync_state(open_banking)
        last_successful_sync_at = _parse_optional_datetime(sync_state.get("last_successful_sync_at"))
        if last_successful_sync_at is not None:
            start_date = (last_successful_sync_at - timedelta(days=TRUELAYER_INCREMENTAL_LOOKBACK_DAYS)).date()
        else:
            start_date = (now - timedelta(days=TRUELAYER_INITIAL_BACKFILL_DAYS)).date()

    if start_date > end_date:
        return []

    windows: list[tuple[date, date]] = []
    cursor = start_date
    while cursor <= end_date:
        window_end = min(end_date, cursor + timedelta(days=TRUELAYER_MAX_REQUEST_WINDOW_DAYS - 1))
        windows.append((cursor, window_end))
        cursor = window_end + timedelta(days=1)
    return windows


def _extract_truelayer_transactions(payload: Dict[str, Any]) -> list[dict[str, Any]]:
    raw = _extract_truelayer_results(payload)
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def _truelayer_account_name(account: dict[str, Any]) -> str:
    for key in ("display_name", "account_name", "name", "account_number"):
        value = str(account.get(key) or "").strip()
        if value:
            return value
    return "Bank account"


def _normalize_amount(value: Any) -> Any:
    try:
        return float(value)
    except (TypeError, ValueError):
        return value


def _normalize_truelayer_transaction_row(
    account: dict[str, Any],
    tx: dict[str, Any],
    *,
    accounting_connection: Optional[NangoConnection],
) -> Optional[dict[str, Any]]:
    transaction_id = (
        tx.get("transaction_id")
        or tx.get("transactionId")
        or tx.get("id")
        or tx.get("normalised_provider_transaction_id")
    )
    if not transaction_id:
        return None

    amount = _normalize_amount(tx.get("amount"))
    currency = tx.get("currency") or account.get("currency")
    timestamp = (
        tx.get("timestamp")
        or tx.get("booking_date")
        or tx.get("bookingDate")
        or tx.get("value_date")
        or tx.get("valueDate")
        or tx.get("update_timestamp")
    )
    merchant_name = str(tx.get("merchant_name") or tx.get("merchantName") or "").strip()
    reference = str(
        tx.get("reference")
        or tx.get("provider_reference")
        or tx.get("providerReference")
        or tx.get("normalised_provider_transaction_id")
        or ""
    ).strip() or None
    description = str(
        tx.get("description")
        or merchant_name
        or reference
        or tx.get("transaction_type")
        or "bank transaction"
    ).strip()
    transaction_type = str(tx.get("transaction_type") or tx.get("transactionType") or "").strip().upper()
    if not transaction_type and isinstance(amount, float):
        transaction_type = "SPEND" if amount < 0 else "RECEIVE"

    account_name = _truelayer_account_name(account)
    normalized: dict[str, Any] = {
        "provider": accounting_connection.provider if accounting_connection else None,
        "accounting_provider": accounting_connection.provider if accounting_connection else None,
        "bank_feed_provider": "truelayer",
        "source_provider": "truelayer",
        "provider_transaction_id": str(transaction_id),
        "bank_transaction_id": str(transaction_id),
        "transaction_id": str(transaction_id),
        "amount": amount,
        "currency": currency,
        "date": timestamp,
        "transaction_date": timestamp,
        "description": description,
        "reference": reference,
        "transaction_type": transaction_type or None,
        "contact_name": merchant_name or description,
        "bank_account": account_name,
        "bank_account_id": account.get("account_id") or account.get("accountId") or account.get("id"),
        "needs_context": True,
        "source": "truelayer_sync",
        "raw_transaction": tx,
        "raw_account": account,
    }
    if accounting_connection and accounting_connection.connected_by:
        normalized["source_connection_owner_user_id"] = str(accounting_connection.connected_by)
        normalized["accounting_connection_owner_user_id"] = str(accounting_connection.connected_by)
        normalized["accounting_connection_id"] = str(accounting_connection.id)
    if isinstance(amount, float):
        normalized["line_items"] = [
            {
                "description": description,
                "amount": abs(amount),
                "account_code": None,
                "tax_type": None,
            }
        ]
    return normalized


async def _fetch_truelayer_bank_transactions(
    db: AsyncSession,
    connection: NangoConnection,
    open_banking: OpenBankingConnection,
    *,
    access_token: str,
    since: Optional[date] = None,
    until: Optional[date] = None,
    now: Optional[datetime] = None,
) -> tuple[list[dict[str, Any]], list[tuple[date, date]], int]:
    current_time = now or datetime.utcnow()
    metadata = _open_banking_metadata(open_banking)
    accounts = metadata.get("accounts")
    if not isinstance(accounts, list) or not accounts:
        accounts_payload = await truelayer_service.get_accounts(access_token=access_token)
        accounts = _extract_truelayer_accounts(accounts_payload)
        metadata["accounts"] = accounts
        _replace_open_banking_metadata(open_banking, metadata)

    windows = _compute_truelayer_sync_windows(open_banking, now=current_time, since=since, until=until)
    accounting_connection = await _resolve_default_accounting_connection(db, connection.business_profile_id)
    rows: list[dict[str, Any]] = []

    for account in accounts:
        account_id = str(account.get("account_id") or account.get("accountId") or account.get("id") or "").strip()
        if not account_id:
            continue
        for from_date, to_date in windows:
            payload = await truelayer_service.get_account_transactions(
                access_token=access_token,
                account_id=account_id,
                from_date=from_date,
                to_date=to_date,
            )
            for tx in _extract_truelayer_transactions(payload):
                normalized = _normalize_truelayer_transaction_row(
                    account,
                    tx,
                    accounting_connection=accounting_connection,
                )
                if normalized is not None:
                    rows.append(normalized)

    rows.sort(key=lambda row: str(row.get("date") or ""), reverse=True)
    return rows, windows, len(accounts)


async def _create_tasks_from_truelayer_bank_transactions(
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
        provider_tx_id = str(tx.get("provider_transaction_id") or "").strip()
        if not provider_tx_id:
            continue

        existing = await db.execute(
            select(Task.id).where(
                Task.business_profile_id == connection.business_profile_id,
                Task.deleted_at.is_(None),
                cast(Task.extracted_data["bank_feed_provider"], String) == "truelayer",
                cast(Task.extracted_data["provider_transaction_id"], String) == provider_tx_id,
            )
        )
        if existing.scalar_one_or_none():
            continue

        summary_provider = "bank feed"
        task = Task(
            task_type=TaskType.BANK_TRANSACTION.value,
            summary=_build_bank_tx_summary(summary_provider, tx),
            status=TaskStatus.LEASED.value,
            confidence_score=0.1,
            business_profile_id=connection.business_profile_id,
            source_connection_id=connection.id,
            source_status=SourceStatus.ACTIVE.value,
            audit_mode_preference=audit_mode_preference,
            extracted_data=tx,
        )
        db.add(task)
        tasks_created += 1
    return tasks_created


async def _business_ledger_enabled(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
) -> bool:
    result = await db.execute(
        select(BusinessSettings.ledger_enabled).where(BusinessSettings.business_profile_id == business_profile_id)
    )
    return bool(result.scalar_one_or_none())


async def _ingest_truelayer_bank_transactions_to_ledger(
    db: AsyncSession,
    connection: NangoConnection,
    transactions: list[dict[str, Any]],
) -> int:
    from app.services.ledger.core import append_provider_event, import_liquidity_sources

    await import_liquidity_sources(
        db,
        business_profile_id=connection.business_profile_id,
        providers={"truelayer"},
    )

    if not transactions:
        return 0

    ingested = 0
    for tx in transactions:
        provider_transaction_id = str(tx.get("provider_transaction_id") or tx.get("bank_transaction_id") or "").strip()
        bank_account_id = str(tx.get("bank_account_id") or "").strip()
        if not provider_transaction_id or not bank_account_id:
            continue

        result = await append_provider_event(
            db,
            payload={
                "business_profile_id": str(connection.business_profile_id),
                "provider": "truelayer",
                "provider_account_id": bank_account_id,
                "idempotency_key": f"truelayer:{bank_account_id}:{provider_transaction_id}",
                "source": f"connector.truelayer.account/{bank_account_id}",
                "type": "truelayer.bank_transaction.upsert.v1",
                "subject": f"bank_transaction/{provider_transaction_id}",
                "time": tx.get("transaction_date") or tx.get("date") or datetime.utcnow().isoformat(),
                "headers": {},
                "data": tx,
                "signature_verified": True,
                "object_type": "bank_transaction",
                "external_id": provider_transaction_id,
                "provider_updated_at": tx.get("transaction_date") or tx.get("date"),
                "auto_create_proposal": True,
                "stream_kind": "bank_account",
            },
        )
        if not bool(result.get("deduplicated")):
            ingested += 1

    return ingested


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
    ownership_scope: Literal["user", "business"] = OWNERSHIP_SCOPE_USER

class ConnectRequest(BaseModel):
    provider: str = Field(..., description="Provider key (xero, quickbooks, free_agent, truelayer)")
    business_profile_id: UUID = Field(..., description="Business profile to connect")
    redirect_uri: Optional[str] = Field(None, description="Custom redirect URI after OAuth")

class ConnectResponse(BaseModel):
    auth_url: str
    connection_id: str


class TrueLayerExtendRequest(BaseModel):
    redirect_uri: Optional[str] = Field(None, description="Custom redirect URI after consent renewal")
    consent_confirmed: bool = Field(
        False,
        description="Whether the user has reconfirmed they want to extend consent in the app UI",
    )


class TrueLayerExtendResponse(BaseModel):
    status: Literal["completed", "authentication_required"]
    connection_id: str
    auth_url: Optional[str] = None
    consent_expires_at: Optional[datetime] = None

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
    source: str = ConnectionSource.NANGO.value
    owner_user_id: UUID
    owner_email: Optional[str] = None
    ownership_scope: Literal["user", "business"] = "user"
    consent_expires_at: Optional[datetime] = None
    credentials_status: Optional[str] = None
    connected_account_count: Optional[int] = None
    scopes: Optional[List[str]] = None
    access_token_expires_at: Optional[datetime] = None
    refresh_token_expires_at: Optional[datetime] = None
    last_refresh_attempt_at: Optional[datetime] = None
    last_refresh_succeeded_at: Optional[datetime] = None
    last_error: Optional[str] = None

    class Config:
        from_attributes = True


class UpdateIntegrationRequest(BaseModel):
    sync_frequency: Optional[str] = Field(
        None,
        description="Desired sync cadence (manual, weekly, twice_weekly, daily, realtime)",
    )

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
    month: Optional[str] = Field(
        None,
        description="Optional month key (YYYY-MM). For TrueLayer bank syncs, limits pull to that calendar month.",
    )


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

    result = await db.execute(
        select(NangoConnection, ProfileMember.role)
        .join(ProfileMember, ProfileMember.profile_id == NangoConnection.business_profile_id)
        .where(*conditions)
    )
    row = result.first()
    if row:
        connection, member_role = row
        if not require_owner:
            return connection
        if connection.connected_by == user_uuid:
            return connection
        if _connection_ownership_scope(connection) == OWNERSHIP_SCOPE_BUSINESS and _is_allowed_business_scope_role(member_role):
            return connection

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


async def _create_truelayer_oauth_state(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    created_by: UUID,
    frontend_redirect_uri: Optional[str],
    flow_type: str = TRUELAYER_OAUTH_FLOW_CONNECT,
    integration_connection_id: Optional[UUID] = None,
) -> OpenBankingOAuthState:
    state_value = secrets.token_urlsafe(32)
    row = OpenBankingOAuthState(
        state=state_value,
        business_profile_id=business_profile_id,
        created_by=created_by,
        frontend_redirect_uri=frontend_redirect_uri,
        flow_type=flow_type,
        integration_connection_id=integration_connection_id,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


async def _consume_truelayer_oauth_state(db: AsyncSession, state: str) -> OpenBankingOAuthState:
    if not state:
        raise HTTPException(status_code=400, detail="Missing state")
    result = await db.execute(select(OpenBankingOAuthState).where(OpenBankingOAuthState.state == state))
    row = result.scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=400, detail="Invalid state")
    if row.expires_at and row.expires_at < datetime.utcnow():
        await db.execute(delete(OpenBankingOAuthState).where(OpenBankingOAuthState.id == row.id))
        await db.commit()
        raise HTTPException(status_code=400, detail="State expired")
    await db.execute(delete(OpenBankingOAuthState).where(OpenBankingOAuthState.id == row.id))
    await db.commit()
    return row


async def _delete_truelayer_oauth_state(db: AsyncSession, row_id: UUID) -> None:
    await db.execute(delete(OpenBankingOAuthState).where(OpenBankingOAuthState.id == row_id))
    await db.commit()


def _extract_truelayer_results(payload: Any) -> Any:
    if isinstance(payload, dict) and "results" in payload:
        return payload.get("results")
    return payload


def _extract_truelayer_me_summary(payload: Dict[str, Any]) -> dict[str, Any]:
    raw = _extract_truelayer_results(payload)
    if isinstance(raw, list):
        raw = raw[0] if raw else {}
    if not isinstance(raw, dict):
        raw = {}
    return {
        "credentials_id": raw.get("credentials_id") or raw.get("credentialsId"),
        "credentials_status": raw.get("credentials_status") or raw.get("credentialsStatus"),
        "consent_expires_at": raw.get("consent_expires_at") or raw.get("consentExpiresAt"),
        "provider_id": raw.get("provider_id") or raw.get("providerId"),
        "provider_display_name": raw.get("provider_display_name") or raw.get("providerDisplayName"),
        "raw": raw,
    }


def _extract_truelayer_accounts(payload: Dict[str, Any]) -> list[dict[str, Any]]:
    raw = _extract_truelayer_results(payload)
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def _parse_optional_datetime(value: Any) -> Optional[datetime]:
    if value in (None, ""):
        return None
    text_value = str(value).strip()
    if not text_value:
        return None
    try:
        return datetime.fromisoformat(text_value.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


async def _get_open_banking_connection(db: AsyncSession, integration_connection_id: UUID) -> Optional[OpenBankingConnection]:
    result = await db.execute(
        select(OpenBankingConnection).where(OpenBankingConnection.integration_connection_id == integration_connection_id)
    )
    return result.scalar_one_or_none()


async def _refresh_truelayer_access_token_if_needed(
    db: AsyncSession,
    open_banking: OpenBankingConnection,
) -> str:
    now = datetime.utcnow()
    should_refresh = (
        not open_banking.access_token_expires_at
        or open_banking.access_token_expires_at <= now
        or open_banking.access_token_expires_at <= now.replace(microsecond=0)
    )
    if not should_refresh:
        return decrypt_secret(open_banking.access_token_encrypted)

    refresh_token_encrypted = str(open_banking.refresh_token_encrypted or "").strip()
    if not refresh_token_encrypted:
        return decrypt_secret(open_banking.access_token_encrypted)

    refresh_token = decrypt_secret(refresh_token_encrypted)
    token_payload = await truelayer_service.refresh_access_token(refresh_token=refresh_token)
    access_token = str(token_payload.get("access_token") or "").strip()
    if not access_token:
        raise TrueLayerError("TrueLayer refresh response did not include access_token")

    next_refresh_token = str(token_payload.get("refresh_token") or refresh_token).strip()
    open_banking.access_token_encrypted = encrypt_secret(access_token).value
    open_banking.refresh_token_encrypted = encrypt_secret(next_refresh_token).value if next_refresh_token else None
    open_banking.access_token_expires_at = truelayer_service.token_expiry_from_payload(token_payload, now=now)
    open_banking.updated_at = now
    await db.commit()
    return access_token


async def _sync_truelayer_connection_metadata(
    db: AsyncSession,
    connection: NangoConnection,
    open_banking: OpenBankingConnection,
    *,
    access_token: str,
) -> None:
    previous_consent_expiry = open_banking.consent_expires_at
    me_payload = await truelayer_service.get_me(access_token=access_token)
    accounts_payload = await truelayer_service.get_accounts(access_token=access_token)
    me_summary = _extract_truelayer_me_summary(me_payload)
    accounts = _extract_truelayer_accounts(accounts_payload)

    provider_display_name = me_summary.get("provider_display_name")
    provider_id = me_summary.get("provider_id")
    if not provider_display_name and accounts:
        provider = accounts[0].get("provider")
        if isinstance(provider, dict):
            provider_display_name = provider.get("display_name") or provider.get("name")
            provider_id = provider_id or provider.get("provider_id") or provider.get("id")

    open_banking.credentials_status = str(me_summary.get("credentials_status") or open_banking.credentials_status or "").strip() or None
    open_banking.consent_expires_at = _parse_optional_datetime(me_summary.get("consent_expires_at"))
    open_banking.provider_id = str(provider_id or open_banking.provider_id or "").strip() or None
    open_banking.provider_display_name = str(provider_display_name or open_banking.provider_display_name or "").strip() or None
    open_banking.connected_account_count = len(accounts)
    metadata = _open_banking_metadata(open_banking)
    metadata["me"] = me_summary.get("raw") or {}
    metadata["accounts"] = accounts
    _replace_open_banking_metadata(open_banking, metadata)
    open_banking.updated_at = datetime.utcnow()

    if open_banking.consent_expires_at != previous_consent_expiry:
        _reset_truelayer_consent_reminders(
            open_banking,
            consent_expires_at=open_banking.consent_expires_at,
        )

    connection.tenant_id = open_banking.provider_id
    connection.tenant_name = open_banking.provider_display_name or "TrueLayer Bank Feed"
    connection.status = ConnectionStatus.ACTIVE.value
    connection.error_message = None
    connection.error_code = None

    consent_expires_at = open_banking.consent_expires_at
    if consent_expires_at and consent_expires_at <= datetime.utcnow():
        connection.status = ConnectionStatus.EXPIRED.value
        connection.error_message = "Bank consent expired. Reconnect required."

    await db.flush()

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
        if source == ConnectionSource.TOOL_ACCOUNTING.value:
            available = _tool_accounting_available() and _provider_enabled(key)
        elif source == ConnectionSource.TRUELAYER.value:
            available = _truelayer_provider_available() and _provider_enabled(key)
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
                ownership_scope=(
                    OWNERSHIP_SCOPE_BUSINESS
                    if source == ConnectionSource.TRUELAYER.value
                    else OWNERSHIP_SCOPE_USER
                ),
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
    tool_status_by_connection_id = await _sync_tool_accounting_connections(db, list(connections))
    owner_ids = {c.connected_by for c in connections if c.connected_by}
    owner_emails: dict[UUID, str] = {}
    if owner_ids:
        email_rows = await db.execute(select(User.id, User.email).where(User.id.in_(owner_ids)))
        owner_emails = {row[0]: row[1] for row in email_rows.all() if row[0]}
    connection_ids = [c.id for c in connections if _connection_source(c) == ConnectionSource.TRUELAYER.value]
    open_banking_by_connection_id: dict[UUID, OpenBankingConnection] = {}
    if connection_ids:
        open_banking_rows = await db.execute(
            select(OpenBankingConnection).where(OpenBankingConnection.integration_connection_id.in_(connection_ids))
        )
        open_banking_by_connection_id = {
            row.integration_connection_id: row
            for row in open_banking_rows.scalars().all()
            if row.integration_connection_id
        }

    return [
        _as_connection_out(
            c,
            owner_email=owner_emails.get(c.connected_by),
            open_banking=open_banking_by_connection_id.get(c.id),
            tool_status=tool_status_by_connection_id.get(c.id),
        )
        for c in connections
    ]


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

    connection_id = end_user_id

    if source == ConnectionSource.TOOL_ACCOUNTING.value:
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
    elif source == ConnectionSource.TRUELAYER.value:
        if not _truelayer_runtime_ready():
            raise HTTPException(
                status_code=503,
                detail=_truelayer_runtime_unavailable_detail(),
            )
        try:
            state_row = await _create_truelayer_oauth_state(
                db,
                business_profile_id=request.business_profile_id,
                created_by=user_uuid,
                frontend_redirect_uri=request.redirect_uri,
            )
        except ProgrammingError as exc:
            await db.rollback()
            if _is_missing_relation_error(exc, "open_banking_oauth_states"):
                logger.warning(
                    "TrueLayer connect blocked: open banking schema not migrated yet",
                    exc_info=True,
                )
                raise HTTPException(
                    status_code=503,
                    detail=(
                        "TrueLayer setup is incomplete: backend migrations are pending. "
                        "Please ask an admin to run DB migrations and retry."
                    ),
                ) from exc
            raise
        connection_id = state_row.state
        try:
            auth_url = truelayer_service.authorize_url(state=state_row.state)
        except TrueLayerError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=e.message,
            ) from e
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
        connection_id=connection_id
    )


@router.get("/truelayer/callback")
async def handle_truelayer_browser_callback(
    code: Optional[str] = Query(default=None),
    exchange_code: Optional[str] = Query(default=None),
    state: Optional[str] = Query(default=None),
    error: Optional[str] = Query(default=None),
    error_description: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
):
    frontend_redirect_uri: Optional[str] = None
    auth_code = str(code or exchange_code or "").strip()

    if error:
        if state:
            try:
                oauth_state = await _consume_truelayer_oauth_state(db, state)
                frontend_redirect_uri = oauth_state.frontend_redirect_uri
            except Exception:
                frontend_redirect_uri = None
        return RedirectResponse(
            truelayer_service.build_frontend_redirect(
                frontend_redirect_uri,
                ok=False,
                error=error_description or error,
            )
        )
    if not auth_code:
        return RedirectResponse(
            truelayer_service.build_frontend_redirect(
                frontend_redirect_uri,
                ok=False,
                error="missing_code",
            )
        )

    try:
        oauth_state = await _consume_truelayer_oauth_state(db, state or "")
        frontend_redirect_uri = oauth_state.frontend_redirect_uri
        consent_owner_user_id = oauth_state.created_by
        if not consent_owner_user_id:
            return RedirectResponse(
                truelayer_service.build_frontend_redirect(
                    frontend_redirect_uri,
                    ok=False,
                    error="invalid_state_owner",
                )
            )

        flow_type = str(oauth_state.flow_type or TRUELAYER_OAUTH_FLOW_CONNECT).strip().lower() or TRUELAYER_OAUTH_FLOW_CONNECT
        if flow_type == TRUELAYER_OAUTH_FLOW_EXTEND:
            token_payload = await truelayer_service.exchange_extension_code(
                exchange_code=auth_code,
                redirect_uri=truelayer_service.callback_url_with_state(oauth_state.state),
            )
        else:
            token_payload = await truelayer_service.exchange_code(code=auth_code)
        access_token = str(token_payload.get("access_token") or "").strip()
        refresh_token = str(token_payload.get("refresh_token") or "").strip()
        if not access_token:
            raise TrueLayerError("TrueLayer token exchange did not return an access token")

        me_payload = await truelayer_service.get_me(access_token=access_token)
        accounts_payload = await truelayer_service.get_accounts(access_token=access_token)
        me_summary = _extract_truelayer_me_summary(me_payload)
        credentials_id = str(me_summary.get("credentials_id") or "").strip()
        if not credentials_id:
            raise TrueLayerError("TrueLayer /data/v1/me did not return credentials_id")

        accounts = _extract_truelayer_accounts(accounts_payload)
        provider_display_name = str(me_summary.get("provider_display_name") or "").strip() or None
        provider_id = str(me_summary.get("provider_id") or "").strip() or None
        if not provider_display_name and accounts:
            provider = accounts[0].get("provider")
            if isinstance(provider, dict):
                provider_display_name = str(provider.get("display_name") or provider.get("name") or "").strip() or None
                provider_id = provider_id or str(provider.get("provider_id") or provider.get("id") or "").strip() or None

        db_connection: Optional[NangoConnection] = None
        if oauth_state.integration_connection_id:
            existing_connection_result = await db.execute(
                select(NangoConnection).where(NangoConnection.id == oauth_state.integration_connection_id)
            )
            db_connection = existing_connection_result.scalar_one_or_none()

        if db_connection is None:
            existing_open_banking_result = await db.execute(
                select(OpenBankingConnection)
                .where(
                    OpenBankingConnection.business_profile_id == oauth_state.business_profile_id,
                    OpenBankingConnection.truelayer_credentials_id == credentials_id,
                )
                .order_by(
                    desc(OpenBankingConnection.updated_at),
                    desc(OpenBankingConnection.created_at),
                )
            )
            existing_open_banking = existing_open_banking_result.scalars().first()
            if existing_open_banking and existing_open_banking.integration_connection_id:
                existing_connection_result = await db.execute(
                    select(NangoConnection).where(
                        NangoConnection.id == existing_open_banking.integration_connection_id
                    )
                )
                db_connection = existing_connection_result.scalar_one_or_none()

        if flow_type == TRUELAYER_OAUTH_FLOW_EXTEND and db_connection is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="TrueLayer connection not found for consent renewal.",
            )

        if db_connection is None:
            db_connection = NangoConnection(
                business_profile_id=oauth_state.business_profile_id,
                provider="truelayer",
                connection_id=f"truelayer:{credentials_id}",
                source=ConnectionSource.TRUELAYER.value,
                tenant_id=provider_id,
                tenant_name=provider_display_name or "TrueLayer Bank Feed",
                status=ConnectionStatus.ACTIVE.value,
                enabled=True,
                connected_by=consent_owner_user_id,
                connected_at=datetime.utcnow(),
                sync_frequency="manual",
                enabled_syncs=["bank-transactions"],
            )
            db.add(db_connection)
            await db.flush()
        else:
            db_connection.connection_id = f"truelayer:{credentials_id}"
            db_connection.source = ConnectionSource.TRUELAYER.value
            db_connection.tenant_id = provider_id
            db_connection.tenant_name = provider_display_name or "TrueLayer Bank Feed"
            db_connection.connected_by = consent_owner_user_id
            db_connection.connected_at = datetime.utcnow()
            db_connection.disconnected_at = None
            db_connection.disconnected_by = None
            db_connection.status = ConnectionStatus.ACTIVE.value
            db_connection.enabled = True
            db_connection.error_message = None
            db_connection.error_code = None
            if not str(db_connection.sync_frequency or "").strip():
                db_connection.sync_frequency = "manual"
            if not isinstance(db_connection.enabled_syncs, list) or not db_connection.enabled_syncs:
                db_connection.enabled_syncs = ["bank-transactions"]

        open_banking = await _get_open_banking_connection(db, db_connection.id)
        if open_banking is None:
            open_banking = OpenBankingConnection(
                integration_connection_id=db_connection.id,
                business_profile_id=oauth_state.business_profile_id,
                consent_owner_user_id=consent_owner_user_id,
                environment=str(getattr(settings, "TRUELAYER_ENV", "sandbox") or "sandbox").strip().lower(),
                truelayer_credentials_id=credentials_id,
                credentials_status=str(me_summary.get("credentials_status") or "").strip() or None,
                consent_expires_at=_parse_optional_datetime(me_summary.get("consent_expires_at")),
                access_token_expires_at=truelayer_service.token_expiry_from_payload(token_payload),
                access_token_encrypted=encrypt_secret(access_token).value,
                refresh_token_encrypted=encrypt_secret(refresh_token).value if refresh_token else None,
                provider_id=provider_id,
                provider_display_name=provider_display_name,
                connected_account_count=len(accounts),
                metadata_json={"me": me_summary.get("raw") or {}, "accounts": accounts},
            )
            db.add(open_banking)
        else:
            open_banking.business_profile_id = oauth_state.business_profile_id
            open_banking.consent_owner_user_id = consent_owner_user_id
            open_banking.environment = str(getattr(settings, "TRUELAYER_ENV", "sandbox") or "sandbox").strip().lower()
            open_banking.truelayer_credentials_id = credentials_id
            open_banking.credentials_status = str(me_summary.get("credentials_status") or "").strip() or None
            open_banking.consent_expires_at = _parse_optional_datetime(me_summary.get("consent_expires_at"))
            open_banking.access_token_expires_at = truelayer_service.token_expiry_from_payload(token_payload)
            open_banking.access_token_encrypted = encrypt_secret(access_token).value
            open_banking.refresh_token_encrypted = encrypt_secret(refresh_token).value if refresh_token else None
            open_banking.provider_id = provider_id
            open_banking.provider_display_name = provider_display_name
            open_banking.connected_account_count = len(accounts)
            open_banking.metadata_json = {"me": me_summary.get("raw") or {}, "accounts": accounts}
            open_banking.updated_at = datetime.utcnow()

        await _sync_truelayer_connection_metadata(db, db_connection, open_banking, access_token=access_token)
        initial_tasks_created = 0
        if flow_type == TRUELAYER_OAUTH_FLOW_CONNECT:
            try:
                initial_rows, initial_windows, account_count = await _fetch_truelayer_bank_transactions(
                    db,
                    db_connection,
                    open_banking,
                    access_token=access_token,
                )
                if await _business_ledger_enabled(db, business_profile_id=oauth_state.business_profile_id):
                    initial_tasks_created = await _ingest_truelayer_bank_transactions_to_ledger(db, db_connection, initial_rows)
                else:
                    initial_tasks_created = await _create_tasks_from_truelayer_bank_transactions(db, db_connection, initial_rows)
                synced_at = datetime.utcnow()
                _set_truelayer_sync_state(
                    open_banking,
                    {
                        "last_successful_sync_at": synced_at.isoformat(),
                        "window_start": initial_windows[0][0].isoformat() if initial_windows else None,
                        "window_end": initial_windows[-1][1].isoformat() if initial_windows else None,
                        "transactions_fetched": len(initial_rows),
                        "tasks_created": initial_tasks_created,
                        "accounts_scanned": account_count,
                    },
                )
                open_banking.updated_at = synced_at
                db_connection.last_sync_at = synced_at
            except Exception:
                logger.warning(
                    "TrueLayer initial transaction sync failed for business=%s connection=%s",
                    oauth_state.business_profile_id,
                    db_connection.id,
                    exc_info=True,
                )

        _reset_truelayer_consent_reminders(
            open_banking,
            consent_expires_at=open_banking.consent_expires_at,
        )
        await _resolve_integration_alerts(
            db,
            connection=db_connection,
            alert_type=AlertType.CONNECTION_EXPIRED.value,
            resolution_note="Resolved on successful TrueLayer consent renewal",
        )

        await log_audit(
            db=db,
            business_profile_id=oauth_state.business_profile_id,
            user_id=str(consent_owner_user_id),
            action="consent_extended" if flow_type == TRUELAYER_OAUTH_FLOW_EXTEND else "connected",
            provider="truelayer",
            connection_id=db_connection.id,
            details={
                "source": ConnectionSource.TRUELAYER.value,
                "flow_type": flow_type,
                "credentials_id": credentials_id,
                "connected_account_count": len(accounts),
                "provider_id": provider_id,
                "provider_display_name": provider_display_name,
                "initial_tasks_created": initial_tasks_created,
            },
        )
        await db.commit()
        await db.refresh(db_connection)

        try:
            posthog = get_posthog_client()
            with new_context():
                identify_context(str(consent_owner_user_id))
                posthog.capture(
                    "integration_connected",
                    properties={
                        "provider": "truelayer",
                        "profile_id": str(oauth_state.business_profile_id),
                        "source": ConnectionSource.TRUELAYER.value,
                    },
                )
        except Exception:
            logger.debug("PostHog capture failed in handle_truelayer_browser_callback", exc_info=True)

        return RedirectResponse(
            truelayer_service.build_frontend_redirect(
                frontend_redirect_uri,
                ok=True,
                connection_id=str(db_connection.id),
            )
        )
    except HTTPException as exc:
        return RedirectResponse(
            truelayer_service.build_frontend_redirect(
                frontend_redirect_uri,
                ok=False,
                error=str(exc.detail),
            )
        )
    except TrueLayerError as exc:
        return RedirectResponse(
            truelayer_service.build_frontend_redirect(
                frontend_redirect_uri,
                ok=False,
                error=exc.message,
            )
        )
    except Exception:
        logger.exception("Unexpected TrueLayer callback failure")
        return RedirectResponse(
            truelayer_service.build_frontend_redirect(
                frontend_redirect_uri,
                ok=False,
                error="internal_error",
            )
        )


@router.post("/{connection_id}/extend", response_model=TrueLayerExtendResponse)
async def extend_truelayer_connection(
    connection_id: UUID,
    request: TrueLayerExtendRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    user_uuid = _user_uuid_from_current_user(current_user)
    connection = await get_connection_for_user(db, current_user["id"], connection_id)
    if _connection_source(connection) != ConnectionSource.TRUELAYER.value:
        raise HTTPException(status_code=400, detail="Only TrueLayer connections support consent renewal")
    if not request.consent_confirmed:
        raise HTTPException(status_code=400, detail="Consent reconfirmation is required before extending")
    if not _truelayer_runtime_ready():
        raise HTTPException(
            status_code=503,
            detail=_truelayer_runtime_unavailable_detail(),
        )

    open_banking = await _get_open_banking_connection(db, connection.id)
    if open_banking is None:
        raise HTTPException(status_code=404, detail="TrueLayer metadata not found for this connection")

    refresh_token_encrypted = str(open_banking.refresh_token_encrypted or "").strip()
    if not refresh_token_encrypted:
        raise HTTPException(status_code=400, detail="This bank connection cannot be renewed automatically")

    user_result = await db.execute(select(User).where(User.id == user_uuid))
    db_user = user_result.scalar_one_or_none()
    user_email = str(getattr(db_user, "email", None) or current_user.get("email") or "").strip() or None
    full_name = str(getattr(db_user, "full_name", None) or "").strip()
    if not full_name:
        full_name = user_email or "Authorized user"

    oauth_state = await _create_truelayer_oauth_state(
        db,
        business_profile_id=connection.business_profile_id,
        created_by=user_uuid,
        frontend_redirect_uri=request.redirect_uri,
        flow_type=TRUELAYER_OAUTH_FLOW_EXTEND,
        integration_connection_id=connection.id,
    )

    refresh_token = decrypt_secret(refresh_token_encrypted)
    current_access_token: Optional[str] = None
    try:
        access_token_encrypted = str(open_banking.access_token_encrypted or "").strip()
        if access_token_encrypted:
            current_access_token = decrypt_secret(access_token_encrypted)
    except Exception:
        current_access_token = None

    extend_payload = await truelayer_service.extend_connection(
        refresh_token=refresh_token,
        redirect_uri=truelayer_service.callback_url_with_state(oauth_state.state),
        user_full_name=full_name,
        user_email=user_email,
        user_has_reconfirmed_consent=True,
        access_token=current_access_token,
    )
    extend_summary = _extract_truelayer_extend_summary(extend_payload)

    await log_audit(
        db=db,
        business_profile_id=connection.business_profile_id,
        user_id=str(user_uuid),
        action="consent_extension_requested",
        provider=connection.provider,
        connection_id=connection.id,
        details={
            "source": ConnectionSource.TRUELAYER.value,
            "status": extend_summary.get("status"),
            "authentication_required": bool(extend_summary.get("user_input_link")),
        },
    )

    if extend_summary.get("user_input_link"):
        await db.commit()
        return TrueLayerExtendResponse(
            status="authentication_required",
            connection_id=str(connection.id),
            auth_url=str(extend_summary["user_input_link"]),
            consent_expires_at=open_banking.consent_expires_at,
        )

    await _delete_truelayer_oauth_state(db, oauth_state.id)

    next_access_token = extend_summary.get("access_token") or current_access_token
    if not next_access_token:
        raise HTTPException(status_code=502, detail="TrueLayer renewal response did not include an access token")

    next_refresh_token = extend_summary.get("refresh_token") or refresh_token
    open_banking.access_token_encrypted = encrypt_secret(str(next_access_token)).value
    open_banking.refresh_token_encrypted = encrypt_secret(str(next_refresh_token)).value if next_refresh_token else None
    open_banking.access_token_expires_at = truelayer_service.token_expiry_from_payload(
        {
            "expires_in": extend_summary.get("expires_in"),
        }
    ) or open_banking.access_token_expires_at
    open_banking.consent_owner_user_id = user_uuid
    open_banking.updated_at = datetime.utcnow()
    connection.connected_by = user_uuid
    connection.connected_at = datetime.utcnow()
    connection.status = ConnectionStatus.ACTIVE.value
    connection.error_message = None
    connection.error_code = None

    await _sync_truelayer_connection_metadata(db, connection, open_banking, access_token=str(next_access_token))
    _reset_truelayer_consent_reminders(
        open_banking,
        consent_expires_at=open_banking.consent_expires_at,
    )
    await _resolve_integration_alerts(
        db,
        connection=connection,
        alert_type=AlertType.CONNECTION_EXPIRED.value,
        resolution_note="Resolved on direct TrueLayer consent renewal",
    )

    await log_audit(
        db=db,
        business_profile_id=connection.business_profile_id,
        user_id=str(user_uuid),
        action="consent_extended",
        provider=connection.provider,
        connection_id=connection.id,
        details={
            "source": ConnectionSource.TRUELAYER.value,
            "status": extend_summary.get("status") or "no_action_needed",
            "consent_expires_at": open_banking.consent_expires_at.isoformat() if open_banking.consent_expires_at else None,
        },
    )
    await db.commit()

    return TrueLayerExtendResponse(
        status="completed",
        connection_id=str(connection.id),
        consent_expires_at=open_banking.consent_expires_at,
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

    source = _provider_source(provider)
    if source == ConnectionSource.TRUELAYER.value:
        existing_connection = await db.execute(
            select(NangoConnection).where(
                NangoConnection.business_profile_id == business_profile_id,
                NangoConnection.provider == provider,
                NangoConnection.status != ConnectionStatus.DISCONNECTED.value,
            )
        )
        row = existing_connection.scalar_one_or_none()
        if not row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="TrueLayer connection not found. Complete the bank consent flow first.",
            )
        return {
            "message": "Connection successful",
            "connection_id": str(row.id),
            "source": source,
        }

    expected_end_user_id = _integration_end_user_id(business_profile_id, user_uuid)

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

    if source == ConnectionSource.TOOL_ACCOUNTING.value:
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
            db_connection.source = ConnectionSource.TOOL_ACCOUNTING.value
            db_connection.sync_frequency = "manual"
            db_connection.enabled_syncs = ["bank-transactions", "invoices"]
            db_connection.updated_at = datetime.utcnow()
            db.add(db_connection)
        else:
            db_connection = NangoConnection(
                business_profile_id=business_profile_id,
                provider=provider,
                connection_id=found_connection_id,
                source=ConnectionSource.TOOL_ACCOUNTING.value,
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
                "source": ConnectionSource.TOOL_ACCOUNTING.value,
                "owner_user_id": str(user_uuid),
                "end_user_id": expected_end_user_id,
            },
            ip_address=req.client.host if req.client else None,
            user_agent=req.headers.get("user-agent"),
        )

        await db.commit()
        await db.refresh(db_connection)

        try:
            posthog = get_posthog_client()
            with new_context():
                identify_context(str(user_uuid))
                posthog.capture(
                    "integration_connected",
                    properties={
                        "provider": provider,
                        "profile_id": str(business_profile_id),
                        "source": ConnectionSource.TOOL_ACCOUNTING.value,
                    },
                )
        except Exception:
            logger.debug("PostHog capture failed in handle_oauth_callback (tool_accounting)", exc_info=True)

        return {
            "message": "Connection successful",
            "connection_id": str(db_connection.id),
            "source": ConnectionSource.TOOL_ACCOUNTING.value,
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
            db_connection.source = ConnectionSource.NANGO.value
            db_connection.sync_frequency = "realtime"
            db_connection.enabled_syncs = ["bank-transactions"]
            db_connection.updated_at = datetime.utcnow()
            db.add(db_connection)
        else:
            db_connection = NangoConnection(
                business_profile_id=business_profile_id,
                provider=provider,
                connection_id=found_connection_id,
                source=ConnectionSource.NANGO.value,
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
                "source": ConnectionSource.NANGO.value,
                "owner_user_id": str(user_uuid),
                "end_user_id": expected_end_user_id,
                "nango_connection_id": found_connection_id,
            },
            ip_address=req.client.host if req.client else None,
            user_agent=req.headers.get("user-agent"),
        )

        await db.commit()
        await db.refresh(db_connection)

        # PostHog analytics
        try:
            posthog = get_posthog_client()
            with new_context():
                identify_context(str(user_uuid))
                posthog.capture(
                    "integration_connected",
                    properties={
                        "provider": provider,
                        "profile_id": str(business_profile_id),
                        "source": ConnectionSource.NANGO.value,
                    },
                )
        except Exception:
            logger.debug("PostHog capture failed in handle_oauth_callback", exc_info=True)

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
    provider: str = Query(None, description="Filter by provider (xero, quickbooks, free_agent, truelayer)"),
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
    provider: str = Query(..., description="Provider key (xero, quickbooks, free_agent, truelayer)"),
    business_profile_id: UUID = Query(..., description="Business profile ID"),
    nango_connection_id: Optional[str] = Query(None, description="Specific Nango connection ID to link (if known)"),
    req: Request = None,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Verify if a user-scoped connection exists in Nango and sync it locally.
    """
    if _provider_source(provider) != ConnectionSource.NANGO.value:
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
            source=ConnectionSource.NANGO.value,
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
                "source": ConnectionSource.NANGO.value,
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
    tool_status = None
    if _connection_source(connection) == ConnectionSource.TOOL_ACCOUNTING.value and connection.connected_by:
        tool_status = await sync_accounting_projection_from_tool_truth(
            db,
            business_profile_id=connection.business_profile_id,
            provider=connection.provider,
            owner_user_id=connection.connected_by,
        )
    owner_email_result = await db.execute(select(User.email).where(User.id == connection.connected_by))
    owner_email = owner_email_result.scalar_one_or_none()
    open_banking = await _get_open_banking_connection(db, connection.id)
    return _as_connection_out(connection, owner_email=owner_email, open_banking=open_banking, tool_status=tool_status)


@router.patch("/{connection_id}", response_model=ConnectionOut)
async def update_integration(
    connection_id: UUID,
    payload: UpdateIntegrationRequest,
    req: Request,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """
    Update mutable integration settings.
    """
    connection = await get_connection_for_user(db, current_user["id"], connection_id)
    source = _connection_source(connection)

    if payload.sync_frequency is not None:
        normalized_frequency = str(payload.sync_frequency or "").strip().lower()
        if source == ConnectionSource.TRUELAYER.value:
            if normalized_frequency not in TRUELAYER_SYNC_FREQUENCIES:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="TrueLayer sync frequency must be one of: manual, weekly, twice_weekly",
                )
        elif not normalized_frequency:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="sync_frequency cannot be blank")
        connection.sync_frequency = normalized_frequency

    await log_audit(
        db=db,
        business_profile_id=connection.business_profile_id,
        user_id=current_user["id"],
        action="settings_changed",
        provider=connection.provider,
        connection_id=connection.id,
        details={"sync_frequency": connection.sync_frequency, "source": source},
        ip_address=req.client.host if req.client else None,
        user_agent=req.headers.get("user-agent"),
    )

    await db.commit()
    await db.refresh(connection)
    tool_status = None
    if _connection_source(connection) == ConnectionSource.TOOL_ACCOUNTING.value and connection.connected_by:
        tool_status = await sync_accounting_projection_from_tool_truth(
            db,
            business_profile_id=connection.business_profile_id,
            provider=connection.provider,
            owner_user_id=connection.connected_by,
        )
    owner_email_result = await db.execute(select(User.email).where(User.id == connection.connected_by))
    owner_email = owner_email_result.scalar_one_or_none()
    open_banking = await _get_open_banking_connection(db, connection.id)
    return _as_connection_out(connection, owner_email=owner_email, open_banking=open_banking, tool_status=tool_status)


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

    if source == ConnectionSource.TOOL_ACCOUNTING.value:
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
    elif source == ConnectionSource.TRUELAYER.value:
        open_banking = await _get_open_banking_connection(db, connection.id)
        if open_banking:
            open_banking.access_token_encrypted = ""
            open_banking.refresh_token_encrypted = None
            open_banking.access_token_expires_at = None
            open_banking.credentials_status = "disconnected"
            open_banking.updated_at = datetime.utcnow()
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

    try:
        posthog = get_posthog_client()
        with new_context():
            identify_context(str(user_uuid))
            posthog.capture(
                "integration_disconnected",
                properties={
                    "provider": connection.provider,
                    "profile_id": str(connection.business_profile_id),
                    "source": source,
                },
            )
    except Exception:
        logger.debug("PostHog capture failed in disconnect_integration", exc_info=True)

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
    truelayer_rows: list[dict[str, Any]] = []
    truelayer_windows: list[tuple[date, date]] = []
    truelayer_account_count = 0
    truelayer_since: Optional[date] = None
    truelayer_until: Optional[date] = None
    truelayer_month: Optional[str] = None

    try:
        if source == ConnectionSource.TOOL_ACCOUNTING.value:
            result = await _accountingcli_post(
                f"/internal/sync/{connection.provider}",
                json_body={
                    "business_profile_id": str(connection.business_profile_id),
                    "user_id": current_user["id"],
                    "sync_types": request.sync_types or ["bank-transactions"],
                },
            )
        elif source == ConnectionSource.TRUELAYER.value:
            open_banking = await _get_open_banking_connection(db, connection.id)
            if open_banking is None:
                raise HTTPException(status_code=404, detail="TrueLayer metadata not found for this connection")
            access_token = await _refresh_truelayer_access_token_if_needed(db, open_banking)
            await _sync_truelayer_connection_metadata(db, connection, open_banking, access_token=access_token)
            truelayer_month = str(request.month or "").strip() or None
            if truelayer_month:
                month_range = _coerce_truelayer_month_range(truelayer_month)
                if month_range is None:
                    raise HTTPException(
                        status_code=400,
                        detail="Invalid month. Use YYYY-MM.",
                    )
                truelayer_since, truelayer_until = month_range
            sync_types = request.sync_types or []
            if not sync_types or any("bank" in st.lower() for st in sync_types):
                truelayer_rows, truelayer_windows, truelayer_account_count = await _fetch_truelayer_bank_transactions(
                    db,
                    connection,
                    open_banking,
                    access_token=access_token,
                    since=truelayer_since,
                    until=truelayer_until,
                )
            result = {
                "provider_display_name": open_banking.provider_display_name,
                "credentials_status": open_banking.credentials_status,
                "connected_account_count": open_banking.connected_account_count,
                "transaction_rows_fetched": len(truelayer_rows),
                "requested_month": truelayer_month,
                "sync_windows": [
                    {"from": window_start.isoformat(), "to": window_end.isoformat()}
                    for window_start, window_end in truelayer_windows
                ],
            }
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
                if source == ConnectionSource.TOOL_ACCOUNTING.value:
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
                elif source == ConnectionSource.TRUELAYER.value:
                    if await _business_ledger_enabled(db, business_profile_id=connection.business_profile_id):
                        tasks_created = await _ingest_truelayer_bank_transactions_to_ledger(db, connection, truelayer_rows)
                    else:
                        tasks_created = await _create_tasks_from_truelayer_bank_transactions(db, connection, truelayer_rows)
                    open_banking = await _get_open_banking_connection(db, connection.id)
                    if open_banking is not None:
                        synced_at = datetime.utcnow()
                        sync_state = {
                            "last_successful_sync_at": synced_at.isoformat(),
                            "window_start": truelayer_windows[0][0].isoformat() if truelayer_windows else None,
                            "window_end": truelayer_windows[-1][1].isoformat() if truelayer_windows else None,
                            "transactions_fetched": len(truelayer_rows),
                            "tasks_created": tasks_created,
                            "accounts_scanned": truelayer_account_count,
                        }
                        _set_truelayer_sync_state(open_banking, sync_state)
                        open_banking.updated_at = synced_at
                else:
                    tasks_created = await create_tasks_from_bank_transactions(db, connection)
                logger.info(f"Created {tasks_created} tasks from bank transactions for connection {connection_id}")
            except Exception as e:
                logger.warning(f"Failed to create tasks from bank transactions: {e}")

        # Update connection last sync time
        connection.last_sync_at = datetime.utcnow()
        telemetry.records_added = tasks_created

        # Log successful sync
        await log_audit(
            db=db,
            business_profile_id=connection.business_profile_id,
            user_id=current_user["id"],
            action="sync_triggered",
            provider=connection.provider,
            connection_id=connection.id,
            details={
                "sync_types": request.sync_types,
                "month": request.month,
                "result": result,
                "source": source,
            },
            ip_address=req.client.host if req.client else None
        )

        await db.commit()

        try:
            posthog = get_posthog_client()
            with new_context():
                identify_context(str(user_uuid))
                posthog.capture(
                    "integration_resync_triggered",
                    properties={
                        "provider": connection.provider,
                        "profile_id": str(connection.business_profile_id),
                        "source": source,
                        "tasks_created": tasks_created,
                    },
                )
        except Exception:
            logger.debug("PostHog capture failed in trigger_resync", exc_info=True)

        return {
            "message": "Sync triggered successfully",
            "sync_id": str(telemetry.id),
            "tasks_created": tasks_created
        }

    except (NangoError, TrueLayerError, httpx.HTTPError, ValueError) as e:
        telemetry.status = SyncStatus.FAILED.value
        telemetry.completed_at = datetime.utcnow()
        msg = e.message if isinstance(e, (NangoError, TrueLayerError)) else str(e)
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
    since: Optional[str] = Query(None, description="Optional ISO date lower bound for recent transactions"),
    month: Optional[str] = Query(None, description="Optional month key (YYYY-MM). Use instead of since."),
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
        if source == ConnectionSource.TOOL_ACCOUNTING.value:
            rows = await _accountingcli_get(
                "/internal/data/bank-transactions",
                params={
                    "business_profile_id": str(connection.business_profile_id),
                    "provider": connection.provider,
                    "user_id": str(current_user["id"]),
                },
            )
            data = {"bank_transactions": rows}
        elif source == ConnectionSource.TRUELAYER.value:
            open_banking = await _get_open_banking_connection(db, connection.id)
            if open_banking is None:
                raise HTTPException(status_code=404, detail="TrueLayer metadata not found for this connection")
            access_token = await _refresh_truelayer_access_token_if_needed(db, open_banking)
            await _sync_truelayer_connection_metadata(db, connection, open_banking, access_token=access_token)
            if month and since:
                raise HTTPException(status_code=400, detail="Use either month or since, not both.")
            month_range = _coerce_truelayer_month_range(month)
            if month and month_range is None:
                raise HTTPException(status_code=400, detail="Invalid month. Use YYYY-MM.")
            since_date = _coerce_truelayer_date(since)
            if since and since_date is None:
                raise HTTPException(status_code=400, detail="Invalid since date. Use YYYY-MM-DD or ISO-8601.")
            until_date: Optional[date] = None
            if month_range is not None:
                since_date, until_date = month_range
            if since_date is None:
                since_date = (datetime.utcnow() - timedelta(days=TRUELAYER_MAX_REQUEST_WINDOW_DAYS - 1)).date()
            rows, windows, account_count = await _fetch_truelayer_bank_transactions(
                db,
                connection,
                open_banking,
                access_token=access_token,
                since=since_date,
                until=until_date,
            )
            data = {
                "bank_transactions": rows,
                "accounts_scanned": account_count,
                "requested_month": month,
                "sync_windows": [
                    {"from": window_start.isoformat(), "to": window_end.isoformat()}
                    for window_start, window_end in windows
                ],
            }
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
            details={
                "data_type": "bank-transactions",
                "page": page,
                "source": source,
                "since": since,
                "month": month,
            }
        )
        await db.commit()

        return data

    except (NangoError, TrueLayerError, httpx.HTTPError, ValueError) as e:
        msg = e.message if isinstance(e, (NangoError, TrueLayerError)) else str(e)
        raise HTTPException(
            status_code=(e.status_code if isinstance(e, (NangoError, TrueLayerError)) else 500) or 500,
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
        if source == ConnectionSource.TOOL_ACCOUNTING.value:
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
        if source == ConnectionSource.TOOL_ACCOUNTING.value:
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
        if source == ConnectionSource.TOOL_ACCOUNTING.value:
            if connection.tenant_id or connection.tenant_name:
                return {
                    "source": ConnectionSource.TOOL_ACCOUNTING.value,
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
