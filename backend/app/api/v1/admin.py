import asyncio
import inspect
import os

from fastapi import APIRouter, Depends, HTTPException, status, Query, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func, desc, and_, or_, delete, cast, String
from sqlalchemy.exc import IntegrityError
from typing import List, Optional, Dict, Any, Literal
import uuid
from datetime import datetime, timedelta

from app.core.database import get_db
from app.models.user import User, ProfileMember, UserRole, SignupStatus
from app.models.signup_action_token import SignupActionType
from app.models.task import BusinessProfile, Task, TaskStatus, TaskType, SourceStatus
from app.models.browser_context import BrowserContextRequest, BrowserContextRequestStatus
from app.models.business_settings import BusinessSettings, get_default_settings
from app.models.notification import NotificationType
from app.models.notification_delivery import (
    NotificationChannel,
    NotificationOutbox,
    NotificationOutboxStatus,
)
from app.models.communication import CommunicationRouteLink
from app.core.config import settings
from app.api.v1.worker import LOW_CONFIDENCE_THRESHOLD, _probe_http_health, _role_includes
import httpx
from app.models.integration import (
    IntegrationConnection,
    PlatformIntegrationSetting,
    SyncTelemetry,
    IntegrationAuditLog,
    IntegrationAlert,
    ConnectionSource,
    ConnectionStatus,
    SyncStatus,
    SyncTrigger,
    AlertStatus,
    AlertSeverity
)
from app.models.finance_oauth import FinanceOAuthConnection
from app.models.adaptive_execution import (
    AdapterGenerationJob,
    AdapterManifest,
    AdapterValidation,
    InternalizationPack,
    RuntimeActivation,
    RuntimeActivationPolicy,
)
from app.models.daily_memory import BusinessPattern, PatternObservation
from app.models.platform_access import PlatformAIAccessSetting
from app.models.engineering_ops import EngineeringIntegrationConfig
from app.models.skill_execution import SkillExecution
from app.api import deps
from app.services.audit_mode import resolve_audit_mode_for_new_task
from app.api.v1.webhooks import create_tasks_from_bank_transactions
from app.models.agent_trace import AgentChat
from app.models.durable_session import DurableSessionFork, DurableSessionEvent
from app.services.supabase_storage import supabase_storage_service
from app.services.plaid_sync_scheduler import sync_connection_now as sync_plaid_connection_now
from app.api.v1.notifications import create_notification
from app.services.signup_onboarding import (
    consume_signup_action_token,
    has_required_signup_details,
    queue_admin_signup_review_notifications,
    queue_signup_details_reminder,
    signup_action_error_message,
)
from app.services.communication_channels import upsert_channel_state_payload
from app.services.notification_dispatcher import process_outbox_item
from app.services.tool_endpoint_resolver import resolve_tool_base_url
from app.services.autumn import AutumnError
from app.services.autumn_customer_provisioning import (
    ensure_business_customer,
    is_autumn_not_configured_error,
)
from app.services.posthog_client import get_posthog_client, identify_context, new_context
from app.api.v1.business_profiles import _get_profile_integrations
from pydantic import BaseModel, Field
import logging

logger = logging.getLogger(__name__)

router = APIRouter()

ACCOUNTING_PROVIDER_KEYS = ("xero", "quickbooks", "free_agent", "truelayer")
BUSINESS_OPS_PROVIDER_KEYS = ("attio", "stripe")
MAIL_PROVIDER_KEYS = ("gmail", "outlook")
COMMUNICATION_PROVIDER_KEYS = ("slack", "teams", "telegram", "whatsapp")
MCP_PROVIDER_KEYS = ("github_mcp", "linear_mcp", "notion_mcp")
DEPRECATED_PROVIDER_KEYS = {"sage", "meta"}
PLATFORM_PROVIDER_DEFAULTS: Dict[str, Dict[str, bool]] = {
    "xero": {"enabled": True, "is_preview": False, "superadmin_only": False},
    "quickbooks": {"enabled": True, "is_preview": True, "superadmin_only": False},
    "free_agent": {"enabled": True, "is_preview": True, "superadmin_only": False},
    "truelayer": {"enabled": True, "is_preview": False, "superadmin_only": False},
    "plaid": {"enabled": True, "is_preview": False, "superadmin_only": False},
    "attio": {"enabled": True, "is_preview": False, "superadmin_only": False},
    "stripe": {"enabled": True, "is_preview": True, "superadmin_only": False},
    "gmail": {"enabled": True, "is_preview": False, "superadmin_only": False},
    "outlook": {"enabled": False, "is_preview": True, "superadmin_only": False},
    "slack": {"enabled": True, "is_preview": True, "superadmin_only": False},
    "teams": {"enabled": True, "is_preview": True, "superadmin_only": False},
    "telegram": {"enabled": True, "is_preview": True, "superadmin_only": False},
    "whatsapp": {"enabled": True, "is_preview": True, "superadmin_only": False},
    "github_mcp": {"enabled": True, "is_preview": False, "superadmin_only": True},
    "linear_mcp": {"enabled": True, "is_preview": False, "superadmin_only": True},
    "notion_mcp": {"enabled": True, "is_preview": False, "superadmin_only": True},
    "anthropic": {"enabled": True, "is_preview": False, "superadmin_only": False},
    "openai": {"enabled": True, "is_preview": False, "superadmin_only": False},
}
ALL_PROVIDER_KEYS = tuple(PLATFORM_PROVIDER_DEFAULTS.keys())
LEGACY_CONNECTION_SOURCE = "legacy"


def _normalize_connection_source(raw: str) -> str:
    value = str(raw or "").strip().lower()
    if value in {"tool", "tool_accounting", "accountingcli"}:
        return ConnectionSource.ACCOUNTINGCLI.value
    if value in {"truelayer", "open_banking", "open-banking"}:
        return ConnectionSource.TRUELAYER.value
    if value in {"plaid", "plaid_link"}:
        return ConnectionSource.PLAID.value
    return value


def _provider_source(provider: str) -> str:
    if provider == "truelayer":
        return ConnectionSource.TRUELAYER.value
    if provider == "xero":
        configured = _normalize_connection_source(settings.ACCOUNTING_XERO_SOURCE)
        return ConnectionSource.ACCOUNTINGCLI.value if configured == LEGACY_CONNECTION_SOURCE else (configured or ConnectionSource.ACCOUNTINGCLI.value)
    if provider == "quickbooks":
        configured = _normalize_connection_source(settings.ACCOUNTING_PROVIDER_QUICKBOOKS_SOURCE)
        return ConnectionSource.ACCOUNTINGCLI.value if configured == LEGACY_CONNECTION_SOURCE else (configured or ConnectionSource.ACCOUNTINGCLI.value)
    if provider == "free_agent":
        configured = _normalize_connection_source(settings.ACCOUNTING_PROVIDER_FREE_AGENT_SOURCE)
        return ConnectionSource.ACCOUNTINGCLI.value if configured == LEGACY_CONNECTION_SOURCE else (configured or ConnectionSource.ACCOUNTINGCLI.value)
    return ""


def _connection_source(connection: IntegrationConnection) -> str:
    raw = _normalize_connection_source(getattr(connection, "source", ""))
    if raw in {
        ConnectionSource.ACCOUNTINGCLI.value,
        ConnectionSource.TRUELAYER.value,
        "finance_oauth",
        "mailcli",
        "mcp",
        "stimulir",
        LEGACY_CONNECTION_SOURCE,
    }:
        return raw
    connection_id = str(getattr(connection, "connection_id", "") or "").strip()
    if connection_id.startswith(("accountingcli:", "tool_accounting:")):
        return ConnectionSource.ACCOUNTINGCLI.value
    if connection.provider == "truelayer":
        return ConnectionSource.TRUELAYER.value
    return LEGACY_CONNECTION_SOURCE


def _connection_matches_selected_provider_source(connection: IntegrationConnection) -> bool:
    source = _connection_source(connection)
    if source == LEGACY_CONNECTION_SOURCE:
        return False
    expected = _provider_source(connection.provider)
    if not expected:
        return True
    return source == expected


def _accountingcli_base_url() -> str:
    base = resolve_tool_base_url(str(settings.ACCOUNTINGCLI_URL or "").strip())
    if not base:
        raise HTTPException(status_code=500, detail="ACCOUNTINGCLI_URL not configured")
    return base.rstrip("/")


def _accountingcli_headers() -> dict[str, str]:
    if not settings.ACCOUNTINGCLI_INTERNAL_API_KEY:
        raise HTTPException(status_code=500, detail="ACCOUNTINGCLI_INTERNAL_API_KEY not configured")
    return {"X-Internal-API-Key": settings.ACCOUNTINGCLI_INTERNAL_API_KEY}


async def _accountingcli_post(path: str, *, json_body: dict[str, Any], params: dict[str, Any] | None = None) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=120.0) as client:
        response = await client.post(
            f"{_accountingcli_base_url()}{path}",
            headers=_accountingcli_headers(),
            params=params,
            json=json_body,
        )
        response.raise_for_status()
        return response.json()

AI_TOGGLE_SCOPE = Literal["workspace", "worker", "feature"]

AI_WORKSPACE_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "finance": {
        "label": "Finance Ops",
        "enabled": True,
        "is_preview": False,
        "superadmin_only": False,
        "business_admin_toggleable": False,
    },
    "engineering": {
        "label": "Engineering Ops",
        "enabled": True,
        "is_preview": False,
        "superadmin_only": False,
        "business_admin_toggleable": True,
    },
    "growth": {
        "label": "Growth Ops",
        "enabled": True,
        "is_preview": False,
        "superadmin_only": False,
        "business_admin_toggleable": False,
    },
}

AI_WORKER_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "research_worker": {"label": "Research Worker", "workspace": "finance", "enabled": True, "is_preview": False, "superadmin_only": False},
    "bookkeeper_worker": {"label": "Bookkeeper Worker", "workspace": "finance", "enabled": True, "is_preview": False, "superadmin_only": False},
    "developer_worker": {"label": "Developer Worker", "workspace": "engineering", "enabled": True, "is_preview": False, "superadmin_only": False},
    "anthropic_claude": {"label": "Anthropic (Claude Code)", "workspace": "engineering", "enabled": True, "is_preview": False, "superadmin_only": False, "business_admin_toggleable": True},
    "openai_codex": {"label": "OpenAI (Codex)", "workspace": "engineering", "enabled": True, "is_preview": False, "superadmin_only": False, "business_admin_toggleable": True},
    "growth_worker": {"label": "Growth Worker", "workspace": "growth", "enabled": True, "is_preview": False, "superadmin_only": False},
    "growth_radar": {"label": "Growth Radar", "workspace": "growth", "enabled": True, "is_preview": False, "superadmin_only": False},
    "market_simulation": {"label": "Market Simulation", "workspace": "growth", "enabled": False, "is_preview": True, "superadmin_only": False},
}

AI_FEATURE_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "workspace_audit": {"label": "Workspace Audit", "enabled": True, "is_preview": False, "superadmin_only": False},
    "quick_validation": {
        "label": "Quick Validation",
        "enabled": False,
        "is_preview": False,
        "superadmin_only": False,
        "business_admin_toggleable": True,
    },
    "voice_mode": {
        "label": "Voice Mode",
        "workspace": "finance",
        "enabled": False,
        "is_preview": True,
        "superadmin_only": False,
        "business_admin_toggleable": True,
    },
    "context_studio": {"label": "Context Studio", "workspace": "finance", "enabled": True, "is_preview": False, "superadmin_only": False},
    "artifact_generation": {"label": "Artifact Generation", "workspace": "finance", "enabled": True, "is_preview": False, "superadmin_only": False},
    "artifact_download_csv": {"label": "Artifact Download .csv", "workspace": "finance", "enabled": True, "is_preview": False, "superadmin_only": False, "business_admin_toggleable": True},
    "artifact_download_xlsx": {"label": "Artifact Download .xlsx", "workspace": "finance", "enabled": True, "is_preview": False, "superadmin_only": False, "business_admin_toggleable": True},
    "artifact_download_json": {"label": "Artifact Download .json", "workspace": "finance", "enabled": True, "is_preview": False, "superadmin_only": False, "business_admin_toggleable": True},
    "artifact_download_docx": {"label": "Artifact Download .docx", "workspace": "finance", "enabled": True, "is_preview": True, "superadmin_only": False, "business_admin_toggleable": True},
    "artifact_download_pdf": {"label": "Artifact Download .pdf", "workspace": "finance", "enabled": True, "is_preview": True, "superadmin_only": False, "business_admin_toggleable": True},
    "artifact_publish_enabled": {"label": "Artifact Publish", "workspace": "finance", "enabled": True, "is_preview": False, "superadmin_only": False, "business_admin_toggleable": True},
    "artifact_publish_notion": {"label": "Artifact Publish Notion", "workspace": "finance", "enabled": True, "is_preview": True, "superadmin_only": False, "business_admin_toggleable": True},
    "artifact_publish_email": {"label": "Artifact Publish Email", "enabled": True, "is_preview": True, "superadmin_only": False, "business_admin_toggleable": True},
    "agent_chat": {"label": "Agent Chat", "workspace": "engineering", "enabled": True, "is_preview": False, "superadmin_only": False},
    "auto_chase_slack": {
        "label": "Auto Chase via Slack",
        "workspace": "finance",
        "enabled": True,
        "is_preview": True,
        "superadmin_only": False,
        "business_admin_toggleable": True,
    },
    "receipt_ingestion_slack": {
        "label": "Receipt Ingestion via Slack",
        "workspace": "finance",
        "enabled": True,
        "is_preview": True,
        "superadmin_only": False,
        "business_admin_toggleable": True,
    },
    "scheduled_chat": {
        "label": "Scheduled Chat",
        "enabled": True,
        "is_preview": True,
        "superadmin_only": False,
        "business_admin_toggleable": True,
    },
}

# Legacy: growth_radar and market_simulation were initially shipped as feature-scope toggles.
# They are worker-scope controls now, so we merge old persisted values at read-time.
LEGACY_GROWTH_WORKER_FEATURE_KEYS = ("growth_radar", "market_simulation")

_ADMIN_SYNTHETIC_TX_SOURCES = {"admin_test_injection", "admin_manual_injection"}
_ADMIN_SYNTHETIC_TX_PREFIXES = ("TEST-", "CUSTOM-")


def _is_deprecated_provider(provider: Optional[str]) -> bool:
    return bool(provider) and str(provider).strip().lower() in DEPRECATED_PROVIDER_KEYS


def _default_platform_provider_enabled(provider: str) -> bool:
    return bool(PLATFORM_PROVIDER_DEFAULTS.get(provider, {}).get("enabled", False))


def _default_platform_provider_preview(provider: str) -> bool:
    return bool(PLATFORM_PROVIDER_DEFAULTS.get(provider, {}).get("is_preview", False))


def _default_platform_provider_superadmin_only(provider: str) -> bool:
    return bool(PLATFORM_PROVIDER_DEFAULTS.get(provider, {}).get("superadmin_only", False))


def _default_business_provider_enabled(provider: str) -> bool:
    return _default_platform_provider_enabled(provider)


def _empty_provider_counts() -> Dict[str, int]:
    return {provider: 0 for provider in ALL_PROVIDER_KEYS}


def _mailcli_internal_headers() -> Dict[str, str]:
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


def _map_mailcli_status_to_connection_status(raw_status: Any) -> str:
    status_value = str(raw_status or "").strip().lower()
    if status_value in {"connected", "active"}:
        return ConnectionStatus.ACTIVE.value
    if status_value in {"expired", "token_expired", "reauth_required"}:
        return ConnectionStatus.EXPIRED.value
    if status_value in {"error", "failed", "invalid"}:
        return ConnectionStatus.ERROR.value
    return ConnectionStatus.DISCONNECTED.value


def _parse_optional_datetime(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    try:
        if raw.endswith("Z"):
            raw = f"{raw[:-1]}+00:00"
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def _accountingcli_internal_headers() -> Dict[str, str]:
    api_key = str(settings.ACCOUNTINGCLI_INTERNAL_API_KEY or "").strip()
    if not api_key:
        return {}
    return {"X-Internal-API-Key": api_key}


def _normalize_admin_match_text(value: Any) -> str:
    raw = str(value or "").strip().lower()
    if not raw:
        return ""
    return "".join(ch for ch in raw if ch.isalnum())


def _coerce_admin_amount(value: Any) -> Optional[float]:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _extract_provider_bank_transaction_id(row: Dict[str, Any]) -> Optional[str]:
    candidates = (
        row.get("provider_transaction_id"),
        row.get("xero_transaction_id"),
        row.get("bank_transaction_id"),
        row.get("transaction_id"),
        row.get("id"),
        row.get("bankTransactionId"),
        row.get("BankTransactionID"),
    )
    raw = row.get("raw")
    raw = raw if isinstance(raw, dict) else {}
    raw_candidates = (
        raw.get("provider_transaction_id"),
        raw.get("xero_transaction_id"),
        raw.get("bank_transaction_id"),
        raw.get("transaction_id"),
        raw.get("id"),
        raw.get("Id"),
        raw.get("bankTransactionId"),
        raw.get("BankTransactionID"),
    )
    for candidate in (*candidates, *raw_candidates):
        text = str(candidate or "").strip()
        if text:
            return text
    return None


async def _match_real_bank_transaction_id(
    *,
    business_profile_id: uuid.UUID,
    provider: str,
    owner_user_id: Optional[uuid.UUID],
    contact_name: str,
    amount: float,
    txn_date: str,
) -> Optional[str]:
    if provider.strip().lower() != "xero" or not owner_user_id:
        return None

    base = resolve_tool_base_url(settings.ACCOUNTINGCLI_URL)
    headers = _accountingcli_internal_headers()
    if not base or not headers:
        return None

    since = txn_date[:10] if txn_date else ""
    if since:
        try:
            since_dt = datetime.fromisoformat(since)
            since = (since_dt - timedelta(days=7)).date().isoformat()
        except ValueError:
            since = ""

    params: Dict[str, Any] = {
        "business_profile_id": str(business_profile_id),
        "provider": provider,
        "user_id": str(owner_user_id),
    }
    if since:
        params["since"] = since

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(
                f"{base}/internal/data/bank-transactions",
                headers=headers,
                params=params,
            )
        resp.raise_for_status()
        rows = resp.json()
    except Exception as exc:
        logger.warning(
            "Failed resolving real bank transaction id for admin injection business=%s provider=%s error=%s",
            business_profile_id,
            provider,
            exc,
        )
        return None

    if not isinstance(rows, list):
        return None

    target_date = (txn_date or "")[:10]
    target_amount = _coerce_admin_amount(amount)
    target_vendor = _normalize_admin_match_text(contact_name)
    if target_amount is None or not target_date:
        return None

    for row in rows:
        if not isinstance(row, dict):
            continue
        row_id = _extract_provider_bank_transaction_id(row)
        if not row_id:
            continue
        row_amount = _coerce_admin_amount(row.get("amount"))
        row_date = str(row.get("transaction_date") or row.get("date") or "")[:10]
        if row_amount is None or row_date != target_date or abs(row_amount - target_amount) > 0.01:
            continue

        vendor_candidates = [
            row.get("contact_name"),
            row.get("vendor"),
            row.get("description"),
        ]
        raw = row.get("raw")
        if isinstance(raw, dict):
            vendor_candidates.extend(
                [
                    raw.get("ContactName"),
                    raw.get("Contact", {}).get("Name") if isinstance(raw.get("Contact"), dict) else None,
                    raw.get("Reference"),
                    raw.get("Description"),
                ]
            )

        if target_vendor:
            matched = False
            for candidate in vendor_candidates:
                norm = _normalize_admin_match_text(candidate)
                if norm and (target_vendor in norm or norm in target_vendor):
                    matched = True
                    break
            if not matched:
                continue

        return row_id

    return None


async def _fetch_mailcli_connection_snapshots(
    business_ids: List[uuid.UUID],
    providers: List[str],
) -> List[Dict[str, Any]]:
    if not business_ids or not providers:
        return []

    base = resolve_tool_base_url(settings.MAILCLI_URL)
    if not base:
        return []

    headers = _mailcli_internal_headers()
    # Keep this fast for admin dashboards; skip mail snapshots if mailcli is slow/unavailable.
    timeout = httpx.Timeout(4.0, connect=2.0)

    async with httpx.AsyncClient(timeout=timeout) as client:
        async def _fetch_one(provider: str, business_profile_id: uuid.UUID) -> Optional[Dict[str, Any]]:
            try:
                response = await client.get(
                    f"{base}/internal/oauth/{provider}/status",
                    headers=headers,
                    params={"business_profile_id": str(business_profile_id)},
                )
                response.raise_for_status()
                payload = response.json()
            except Exception as exc:
                logger.debug(
                    "Skipping mailcli status provider=%s business=%s error=%s",
                    provider,
                    business_profile_id,
                    exc,
                )
                return None

            if not isinstance(payload, dict):
                return None
            mapped_status = _map_mailcli_status_to_connection_status(payload.get("status"))
            if mapped_status not in {
                ConnectionStatus.ACTIVE.value,
                ConnectionStatus.ERROR.value,
                ConnectionStatus.EXPIRED.value,
            }:
                return None

            return {
                "provider": provider,
                "business_profile_id": business_profile_id,
                "status": mapped_status,
                "connected_email": payload.get("connected_email"),
                "connected_at": _parse_optional_datetime(payload.get("connected_at")),
                "last_sync_at": _parse_optional_datetime(payload.get("last_sync_at")),
                "error_message": str(payload.get("error") or "").strip() or None,
            }

        tasks = [
            _fetch_one(provider, business_profile_id)
            for business_profile_id in business_ids
            for provider in providers
            if provider in MAIL_PROVIDER_KEYS
        ]
        results = await asyncio.gather(*tasks, return_exceptions=False)

    return [item for item in results if isinstance(item, dict)]


def _ai_scope_defaults(scope: AI_TOGGLE_SCOPE) -> Dict[str, Dict[str, Any]]:
    if scope == "workspace":
        return AI_WORKSPACE_DEFAULTS
    if scope == "worker":
        return AI_WORKER_DEFAULTS
    return AI_FEATURE_DEFAULTS


def _ai_scope_business_attr(scope: AI_TOGGLE_SCOPE) -> str:
    if scope == "workspace":
        return "ai_workspace_overrides"
    if scope == "worker":
        return "ai_worker_overrides"
    return "ai_feature_overrides"


def _normalize_ai_overrides(raw_value: Any, scope: AI_TOGGLE_SCOPE) -> Dict[str, bool]:
    if not isinstance(raw_value, dict):
        return {}
    allowed_keys = set(_ai_scope_defaults(scope).keys())
    cleaned: Dict[str, bool] = {}
    for key, value in raw_value.items():
        toggle_key = str(key).strip()
        if not toggle_key or toggle_key not in allowed_keys:
            continue
        cleaned[toggle_key] = bool(value)
    return cleaned


def _extract_legacy_growth_worker_feature_overrides(raw_value: Any) -> Dict[str, bool]:
    if not isinstance(raw_value, dict):
        return {}
    cleaned: Dict[str, bool] = {}
    for key in LEGACY_GROWTH_WORKER_FEATURE_KEYS:
        if key in raw_value:
            cleaned[key] = bool(raw_value.get(key))
    return cleaned


def _resolve_business_ai_overrides_from_raw(
    scope: AI_TOGGLE_SCOPE,
    raw_scope_overrides: Any,
    raw_feature_overrides: Any = None,
) -> Dict[str, bool]:
    overrides = _normalize_ai_overrides(raw_scope_overrides, scope)
    if scope != "worker":
        return overrides
    legacy_feature_overrides = _extract_legacy_growth_worker_feature_overrides(raw_feature_overrides)
    for key, value in legacy_feature_overrides.items():
        overrides.setdefault(key, value)
    return overrides


def _resolve_business_ai_overrides(
    settings: Optional[BusinessSettings],
    scope: AI_TOGGLE_SCOPE,
) -> Dict[str, bool]:
    if not settings:
        return {}
    raw_scope_overrides = getattr(settings, _ai_scope_business_attr(scope), {})
    raw_feature_overrides = getattr(settings, "ai_feature_overrides", {})
    return _resolve_business_ai_overrides_from_raw(scope, raw_scope_overrides, raw_feature_overrides)


def _default_ai_enabled(scope: AI_TOGGLE_SCOPE, key: str) -> bool:
    return bool(_ai_scope_defaults(scope).get(key, {}).get("enabled", False))


def _default_business_ai_enabled(scope: AI_TOGGLE_SCOPE, key: str) -> bool:
    # Market Simulation is globally platform-gated by default; businesses should
    # inherit "on" once the platform worker is enabled unless explicitly overridden.
    if scope == "worker" and key == "market_simulation":
        return True
    return _default_ai_enabled(scope, key)


def _default_business_ai_enabled_for_platform(
    scope: AI_TOGGLE_SCOPE,
    key: str,
    platform_settings: Optional[Dict[str, Dict[str, Any]]] = None,
) -> bool:
    # Delegated workspace controls are explicit opt-in at the business layer.
    # Once Overlord marks a workspace as owner-toggleable, businesses should
    # start disabled until an owner enables that workspace for the profile.
    if scope == "workspace":
        business_admin_toggleable = bool(
            (platform_settings or {}).get(key, {}).get(
                "business_admin_toggleable",
                _default_ai_business_admin_toggleable(scope, key),
            )
        )
        if business_admin_toggleable:
            return False
    return _default_business_ai_enabled(scope, key)


def _resolve_business_ai_enabled(
    scope: AI_TOGGLE_SCOPE,
    key: str,
    overrides: Dict[str, bool],
    platform_settings: Optional[Dict[str, Dict[str, Any]]] = None,
) -> bool:
    if key in overrides:
        return bool(overrides.get(key))
    return _default_business_ai_enabled_for_platform(scope, key, platform_settings)


def _default_ai_preview(scope: AI_TOGGLE_SCOPE, key: str) -> bool:
    return bool(_ai_scope_defaults(scope).get(key, {}).get("is_preview", False))


def _default_ai_superadmin_only(scope: AI_TOGGLE_SCOPE, key: str) -> bool:
    return bool(_ai_scope_defaults(scope).get(key, {}).get("superadmin_only", False))


def _default_ai_business_admin_toggleable(scope: AI_TOGGLE_SCOPE, key: str) -> bool:
    return bool(_ai_scope_defaults(scope).get(key, {}).get("business_admin_toggleable", False))


def _mcp_has_credentials(token_encrypted: Optional[str], config: Any) -> bool:
    return bool(token_encrypted)


def _normalize_provider_overrides(raw_value: Any) -> Dict[str, bool]:
    if not isinstance(raw_value, dict):
        return {}
    cleaned: Dict[str, bool] = {}
    for key, value in raw_value.items():
        provider = str(key).strip()
        if not provider or _is_deprecated_provider(provider):
            continue
        cleaned[provider] = bool(value)
    return cleaned


async def _providers_with_explicit_platform_enable_audit(
    db: AsyncSession,
    providers: List[str],
) -> set[str]:
    if not providers:
        return set()
    rows = (
        await db.execute(
            select(IntegrationAuditLog.provider, IntegrationAuditLog.details).where(
                IntegrationAuditLog.action == "admin_platform_provider_toggled",
                IntegrationAuditLog.provider.in_(providers),
            )
        )
    ).all()
    explicit_enabled: set[str] = set()
    for provider, details in rows:
        if not provider:
            continue
        # Prefer explicit enabled=true actions; if payload is malformed, still treat as explicit.
        if isinstance(details, dict):
            enabled_value = details.get("enabled")
            if enabled_value is True:
                explicit_enabled.add(provider)
            continue
        explicit_enabled.add(provider)
    return explicit_enabled


async def _providers_with_explicit_business_enable_audit(
    db: AsyncSession,
    business_id: uuid.UUID,
    providers: List[str],
) -> set[str]:
    if not providers:
        return set()
    rows = (
        await db.execute(
            select(IntegrationAuditLog.provider, IntegrationAuditLog.details).where(
                IntegrationAuditLog.business_profile_id == business_id,
                IntegrationAuditLog.action == "admin_business_provider_toggled",
                IntegrationAuditLog.provider.in_(providers),
            )
        )
    ).all()
    explicit_enabled: set[str] = set()
    for provider, details in rows:
        if not provider:
            continue
        if isinstance(details, dict):
            enabled_value = details.get("enabled")
            if enabled_value is True:
                explicit_enabled.add(provider)
            continue
        explicit_enabled.add(provider)
    return explicit_enabled


async def _sanitize_legacy_business_provider_overrides(
    db: AsyncSession,
    business_id: uuid.UUID,
    overrides: Dict[str, bool],
) -> Dict[str, bool]:
    cleaned = dict(overrides)
    legacy_enabled_candidates = [
        provider
        for provider, enabled in cleaned.items()
        if enabled
        and provider in PLATFORM_PROVIDER_DEFAULTS
        and not _default_business_provider_enabled(provider)
    ]
    if not legacy_enabled_candidates:
        return cleaned

    explicit_enabled = await _providers_with_explicit_business_enable_audit(
        db, business_id, legacy_enabled_candidates
    )
    for provider in legacy_enabled_candidates:
        if provider not in explicit_enabled:
            cleaned[provider] = _default_business_provider_enabled(provider)
    return cleaned


async def _get_platform_provider_settings_map(db: AsyncSession) -> Dict[str, Dict[str, bool]]:
    rows = (
        await db.execute(
            select(
                PlatformIntegrationSetting.provider,
                PlatformIntegrationSetting.enabled,
                PlatformIntegrationSetting.is_preview,
                PlatformIntegrationSetting.superadmin_only,
            )
        )
    ).all()
    settings_map: Dict[str, Dict[str, bool]] = {
        provider: {
            "enabled": bool(config["enabled"]),
            "is_preview": bool(config["is_preview"]),
            "superadmin_only": bool(config.get("superadmin_only", False)),
        }
        for provider, config in PLATFORM_PROVIDER_DEFAULTS.items()
    }
    for provider, enabled, is_preview, superadmin_only in rows:
        if not provider or _is_deprecated_provider(provider):
            continue
        settings_map[provider] = {
            "enabled": bool(enabled),
            "is_preview": bool(is_preview),
            "superadmin_only": bool(superadmin_only),
        }

    # Legacy correction: rows created by old preview-toggle behavior could inherit enabled=true
    # for providers that should default to disabled (e.g. outlook) without an explicit enable action.
    legacy_enabled_candidates = [
        provider
        for provider, values in settings_map.items()
        if provider in PLATFORM_PROVIDER_DEFAULTS
        and values.get("enabled") is True
        and not _default_platform_provider_enabled(provider)
    ]
    if legacy_enabled_candidates:
        explicitly_enabled = await _providers_with_explicit_platform_enable_audit(
            db, legacy_enabled_candidates
        )
        for provider in legacy_enabled_candidates:
            if provider not in explicitly_enabled:
                settings_map[provider]["enabled"] = _default_platform_provider_enabled(provider)
    return settings_map


async def _get_platform_provider_enabled_map(db: AsyncSession) -> Dict[str, bool]:
    settings_map = await _get_platform_provider_settings_map(db)
    return {provider: settings["enabled"] for provider, settings in settings_map.items()}


async def _get_platform_ai_settings_map(
    db: AsyncSession,
    scope: AI_TOGGLE_SCOPE,
) -> Dict[str, Dict[str, Any]]:
    defaults = _ai_scope_defaults(scope)
    settings_map: Dict[str, Dict[str, Any]] = {
        key: {
            "enabled": bool(cfg.get("enabled", False)),
            "is_preview": bool(cfg.get("is_preview", False)),
            "superadmin_only": bool(cfg.get("superadmin_only", False)),
            "business_admin_toggleable": bool(cfg.get("business_admin_toggleable", False)),
        }
        for key, cfg in defaults.items()
    }
    try:
        result = await db.execute(
            select(
                PlatformAIAccessSetting.key,
                PlatformAIAccessSetting.enabled,
                PlatformAIAccessSetting.is_preview,
                PlatformAIAccessSetting.superadmin_only,
                PlatformAIAccessSetting.business_admin_toggleable,
            ).where(PlatformAIAccessSetting.scope == scope)
        )
        rows = result.all()
    except Exception as exc:
        message = str(exc).lower()
        # Backward compatibility for environments where migration wrkspctgl001
        # has not been applied yet.
        if "business_admin_toggleable" not in message:
            raise
        legacy_result = await db.execute(
            select(
                PlatformAIAccessSetting.key,
                PlatformAIAccessSetting.enabled,
                PlatformAIAccessSetting.is_preview,
                PlatformAIAccessSetting.superadmin_only,
            ).where(PlatformAIAccessSetting.scope == scope)
        )
        legacy_rows = legacy_result.all()
        if inspect.isawaitable(legacy_rows):
            legacy_rows = await legacy_rows
        rows = [
            (
                key,
                enabled,
                is_preview,
                superadmin_only,
                bool(_default_ai_business_admin_toggleable(scope, str(key or ""))),
            )
            for key, enabled, is_preview, superadmin_only in legacy_rows
        ]
    if inspect.isawaitable(rows):
        rows = await rows
    scope_keys_with_explicit_row: set[str] = set()
    for key, enabled, is_preview, superadmin_only, business_admin_toggleable in rows:
        if not key or key not in defaults:
            continue
        scope_keys_with_explicit_row.add(str(key))
        settings_map[key] = {
            "enabled": bool(enabled),
            "is_preview": bool(is_preview),
            "superadmin_only": bool(superadmin_only),
            "business_admin_toggleable": bool(business_admin_toggleable),
        }

    # Backward compatibility: these keys were previously persisted under feature scope.
    if scope == "worker":
        try:
            legacy_result = await db.execute(
                select(
                    PlatformAIAccessSetting.key,
                    PlatformAIAccessSetting.enabled,
                    PlatformAIAccessSetting.is_preview,
                    PlatformAIAccessSetting.superadmin_only,
                    PlatformAIAccessSetting.business_admin_toggleable,
                ).where(
                    PlatformAIAccessSetting.scope == "feature",
                    PlatformAIAccessSetting.key.in_(list(LEGACY_GROWTH_WORKER_FEATURE_KEYS)),
                )
            )
            legacy_rows = legacy_result.all()
        except Exception as exc:
            message = str(exc).lower()
            if "business_admin_toggleable" not in message:
                raise
            legacy_result = await db.execute(
                select(
                    PlatformAIAccessSetting.key,
                    PlatformAIAccessSetting.enabled,
                    PlatformAIAccessSetting.is_preview,
                    PlatformAIAccessSetting.superadmin_only,
                ).where(
                    PlatformAIAccessSetting.scope == "feature",
                    PlatformAIAccessSetting.key.in_(list(LEGACY_GROWTH_WORKER_FEATURE_KEYS)),
                )
            )
            legacy_rows_raw = legacy_result.all()
            if inspect.isawaitable(legacy_rows_raw):
                legacy_rows_raw = await legacy_rows_raw
            legacy_rows = [
                (
                    key,
                    enabled,
                    is_preview,
                    superadmin_only,
                    bool(_default_ai_business_admin_toggleable("worker", str(key or ""))),
                )
                for key, enabled, is_preview, superadmin_only in legacy_rows_raw
            ]
        if inspect.isawaitable(legacy_rows):
            legacy_rows = await legacy_rows
        for key, enabled, is_preview, superadmin_only, business_admin_toggleable in legacy_rows:
            if not key or key not in defaults:
                continue
            if key in scope_keys_with_explicit_row:
                continue
            settings_map[key] = {
                "enabled": bool(enabled),
                "is_preview": bool(is_preview),
                "superadmin_only": bool(superadmin_only),
                "business_admin_toggleable": bool(business_admin_toggleable),
            }
    return settings_map


def _compute_business_ai_scope_rows(
    scope: AI_TOGGLE_SCOPE,
    overrides: Dict[str, bool],
    platform_settings: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for key, cfg in _ai_scope_defaults(scope).items():
        business_enabled = _resolve_business_ai_enabled(scope, key, overrides, platform_settings)
        platform_enabled = bool(platform_settings.get(key, {}).get("enabled", _default_ai_enabled(scope, key)))
        superadmin_only = bool(
            platform_settings.get(key, {}).get(
                "superadmin_only",
                _default_ai_superadmin_only(scope, key),
            )
        )
        is_preview = bool(platform_settings.get(key, {}).get("is_preview", _default_ai_preview(scope, key)))
        business_admin_toggleable = bool(
            platform_settings.get(key, {}).get(
                "business_admin_toggleable",
                _default_ai_business_admin_toggleable(scope, key),
            )
        )
        # When a superadmin has set an explicit per-business override, honour
        # it directly — this lets superadmin selectively enable a workspace
        # for specific businesses even when the platform default is off.
        has_explicit_override = key in overrides
        if has_explicit_override and scope == "workspace":
            effective_enabled = business_enabled
        else:
            effective_enabled = business_enabled and platform_enabled

        rows.append(
            {
                "key": key,
                "label": str(cfg.get("label") or key.replace("_", " ").title()),
                "workspace": cfg.get("workspace"),
                "business_enabled": business_enabled,
                "platform_enabled": platform_enabled,
                "effective_enabled": effective_enabled,
                "is_preview": is_preview,
                "superadmin_only": superadmin_only,
                "business_admin_toggleable": business_admin_toggleable,
                "has_explicit_override": has_explicit_override,
            }
        )
    return rows


async def _collect_provider_keys(db: AsyncSession) -> List[str]:
    ordered: List[str] = list(ALL_PROVIDER_KEYS)
    seen = set(ordered)

    for provider in (await db.execute(select(PlatformIntegrationSetting.provider))).scalars().all():
        if provider and not _is_deprecated_provider(provider) and provider not in seen:
            ordered.append(provider)
            seen.add(provider)

    for provider in (await db.execute(select(IntegrationConnection.provider).distinct())).scalars().all():
        if provider and not _is_deprecated_provider(provider) and provider not in seen:
            ordered.append(provider)
            seen.add(provider)

    for provider in (await db.execute(select(FinanceOAuthConnection.provider).distinct())).scalars().all():
        if provider and not _is_deprecated_provider(provider) and provider not in seen:
            ordered.append(provider)
            seen.add(provider)

    for provider in (await db.execute(select(EngineeringIntegrationConfig.provider).distinct())).scalars().all():
        if provider and not _is_deprecated_provider(provider) and provider not in seen:
            ordered.append(provider)
            seen.add(provider)

    return ordered

# Pydantic models for admin
class AdminStats(BaseModel):
    total_users: int
    total_businesses: int
    total_tasks: int
    active_users_24h: int
    task_growth_7d: float

class BusinessIntegrationSummary(BaseModel):
    provider: str
    status: str
    enabled: bool = True
    tenant_name: Optional[str]
    last_sync_at: Optional[datetime]

class BusinessSummary(BaseModel):
    id: uuid.UUID
    name: str
    owner_user_id: Optional[uuid.UUID] = None
    owner_email: Optional[str]
    member_count: int
    task_count: int
    created_at: datetime
    integrations_enabled: bool = True
    integration: Optional[BusinessIntegrationSummary] = None
    integrations: List[BusinessIntegrationSummary] = Field(default_factory=list)
    active_workspace_count: int = 0
    active_worker_count: int = 0
    active_feature_count: int = 0


class WorkerBusinessStatus(BaseModel):
    business_id: uuid.UUID
    business_name: str
    owner_email: Optional[str]
    queue_paused: bool
    tasks_runnable: int
    tasks_queued: int
    tasks_executing: int
    tasks_failed: int
    tasks_researched: int
    context_pending: int
    context_needs_reauth: int
    last_context_request_at: Optional[datetime]


class WorkerServiceStatus(BaseModel):
    name: str
    running: bool
    last_tick: Optional[datetime]
    last_error: Optional[str]


class WorkerOverviewResponse(BaseModel):
    worker_running: bool
    worker_last_tick: Optional[datetime]
    worker_last_error: Optional[str]
    worker_services: List[WorkerServiceStatus]
    browser_service_url: Optional[str]
    browser_service_ok: Optional[bool]
    live_view_enabled: bool
    novnc_url: Optional[str]
    businesses: List[WorkerBusinessStatus]


class WorkerQueuePauseRequest(BaseModel):
    paused: bool


class WorkerQueuePauseResponse(BaseModel):
    business_id: uuid.UUID
    queue_paused: bool


async def _get_or_create_business_settings(
    db: AsyncSession,
    business_id: uuid.UUID,
) -> BusinessSettings:
    settings_result = await db.execute(
        select(BusinessSettings).where(BusinessSettings.business_profile_id == business_id)
    )
    business_settings = settings_result.scalar_one_or_none()

    if business_settings:
        return business_settings

    defaults = get_default_settings()
    business_settings = BusinessSettings(
        business_profile_id=business_id,
        firewall_enabled=defaults["firewall_enabled"],
        firewall_allow_list=defaults["firewall_allow_list"],
        firewall_deny_list=defaults["firewall_deny_list"],
        agent_max_steps=defaults["agent_max_steps"],
        agent_max_actions_per_step=defaults["agent_max_actions_per_step"],
        agent_max_failures=defaults["agent_max_failures"],
        agent_use_vision=defaults["agent_use_vision"],
        agent_use_vision_for_planner=defaults["agent_use_vision_for_planner"],
        agent_planning_interval=defaults["agent_planning_interval"],
        agent_display_highlights=defaults["agent_display_highlights"],
        agent_min_wait_page_load=defaults["agent_min_wait_page_load"],
        agent_replay_historical_tasks=defaults["agent_replay_historical_tasks"],
        llm_providers=defaults["llm_providers"],
        agent_models=defaults["agent_models"],
        auto_approve_threshold=defaults["auto_approve_threshold"],
        auto_reject_threshold=defaults["auto_reject_threshold"],
        require_human_review=defaults["require_human_review"],
        audit_mode_finance=defaults.get("audit_mode_finance", "timeline"),
        audit_mode_growth=defaults.get("audit_mode_growth", "timeline"),
        worker_queue_paused=defaults["worker_queue_paused"],
        integrations_enabled=defaults.get("integrations_enabled", True),
        integration_provider_overrides=defaults.get("integration_provider_overrides", {}),
        ai_workspace_overrides=defaults.get("ai_workspace_overrides", {}),
        ai_worker_overrides=defaults.get("ai_worker_overrides", {}),
        ai_feature_overrides=defaults.get("ai_feature_overrides", {}),
    )
    db.add(business_settings)
    return business_settings

# Dependency to check if user is superadmin
async def superadmin_only(
    current_user: dict = Depends(deps.get_current_user),
    db: AsyncSession = Depends(get_db)
):
    user_id = uuid.UUID(current_user["id"])
    result = await db.execute(select(User).where(User.id == user_id))
    db_user = result.scalar_one_or_none()
    if not db_user:
        email = str(current_user.get("email") or "").strip().lower()
        if email:
            by_email = await db.execute(select(User).where(func.lower(User.email) == email))
            db_user = by_email.scalar_one_or_none()

    if not db_user or not db_user.is_superadmin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requires Superadmin privileges"
        )
    return db_user


class SignupRequestOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str | None
    is_superadmin: bool
    signup_status: str
    signup_business_name: str | None
    signup_industry: str | None
    signup_job_role: str | None
    signup_requested_at: datetime | None
    approval_requested_at: datetime | None
    details_reminder_count: int
    details_last_reminder_at: datetime | None
    admin_nudge_count: int
    admin_last_nudged_at: datetime | None
    approved_by: uuid.UUID | None
    approved_at: datetime | None
    approval_notes: str | None
    created_at: datetime
    updated_at: datetime | None


class SignupRequestReviewRequest(BaseModel):
    approval_notes: str | None = None


class SignupRequestNudgeResponse(BaseModel):
    status: str
    user_id: uuid.UUID
    nudge_target: str
    notifications_queued: int
    details_reminder_count: int
    details_last_reminder_at: datetime | None
    admin_nudge_count: int
    admin_last_nudged_at: datetime | None


class ConsoleUserMembership(BaseModel):
    profile_id: uuid.UUID
    profile_name: str
    role: str
    joined_at: datetime | None


class ConsoleUserOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str | None
    is_superadmin: bool
    signup_status: str
    signup_business_name: str | None
    signup_industry: str | None
    signup_job_role: str | None
    signup_requested_at: datetime | None
    approval_requested_at: datetime | None
    details_reminder_count: int
    details_last_reminder_at: datetime | None
    admin_nudge_count: int
    admin_last_nudged_at: datetime | None
    approved_by: uuid.UUID | None
    approved_by_email: str | None
    approved_at: datetime | None
    approval_notes: str | None
    last_sign_in_at: datetime | None
    auth_created_at: datetime | None
    created_at: datetime
    updated_at: datetime | None
    memberships: list[ConsoleUserMembership]


class ConsoleUserSuperadminUpdateRequest(BaseModel):
    is_superadmin: bool


class ConsoleUserSuperadminUpdateResponse(BaseModel):
    status: str
    user_id: uuid.UUID
    is_superadmin: bool
    signup_status: str


@router.get("/console-users", response_model=List[ConsoleUserOut])
async def list_console_users(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    result = await db.execute(
        select(User).order_by(func.coalesce(User.auth_created_at, User.created_at).desc())
    )
    users = result.scalars().all()

    if not users:
        return []

    user_ids = [u.id for u in users]

    memberships_result = await db.execute(
        select(
            ProfileMember.user_id,
            ProfileMember.profile_id,
            ProfileMember.role,
            ProfileMember.joined_at,
            BusinessProfile.name,
        )
        .join(BusinessProfile, ProfileMember.profile_id == BusinessProfile.id)
        .where(ProfileMember.user_id.in_(user_ids))
        .order_by(ProfileMember.joined_at.desc())
    )
    memberships_by_user: dict[uuid.UUID, list[ConsoleUserMembership]] = {}
    for user_id, profile_id, role, joined_at, profile_name in memberships_result.all():
        memberships_by_user.setdefault(user_id, []).append(
            ConsoleUserMembership(
                profile_id=profile_id,
                profile_name=profile_name,
                role=role,
                joined_at=joined_at,
            )
        )

    approver_ids = [u.approved_by for u in users if u.approved_by is not None]
    approver_emails: dict[uuid.UUID, str] = {}
    if approver_ids:
        approver_result = await db.execute(
            select(User.id, User.email).where(User.id.in_(approver_ids))
        )
        approver_emails = {row[0]: row[1] for row in approver_result.all()}

    return [
        {
            "id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "is_superadmin": user.is_superadmin,
            "signup_status": user.signup_status,
            "signup_business_name": user.signup_business_name,
            "signup_industry": user.signup_industry,
            "signup_job_role": user.signup_job_role,
            "signup_requested_at": user.signup_requested_at,
            "approval_requested_at": user.approval_requested_at,
            "details_reminder_count": int(user.details_reminder_count or 0),
            "details_last_reminder_at": user.details_last_reminder_at,
            "admin_nudge_count": int(user.admin_nudge_count or 0),
            "admin_last_nudged_at": user.admin_last_nudged_at,
            "approved_by": user.approved_by,
            "approved_by_email": approver_emails.get(user.approved_by) if user.approved_by else None,
            "approved_at": user.approved_at,
            "approval_notes": user.approval_notes,
            "last_sign_in_at": user.last_sign_in_at,
            "auth_created_at": user.auth_created_at,
            "created_at": user.created_at,
            "updated_at": user.updated_at,
            "memberships": memberships_by_user.get(user.id, []),
        }
        for user in users
    ]


@router.patch("/console-users/{user_id}/superadmin", response_model=ConsoleUserSuperadminUpdateResponse)
async def update_console_user_superadmin(
    user_id: uuid.UUID,
    request: ConsoleUserSuperadminUpdateRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    if user_id == admin.id and not request.is_superadmin:
        raise HTTPException(status_code=400, detail="You cannot remove your own superadmin access")

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if user.is_superadmin == request.is_superadmin:
        return ConsoleUserSuperadminUpdateResponse(
            status="unchanged",
            user_id=user.id,
            is_superadmin=bool(user.is_superadmin),
            signup_status=str(user.signup_status or SignupStatus.PENDING_APPROVAL.value),
        )

    if not request.is_superadmin:
        remaining_superadmins = (
            await db.execute(
                select(func.count(User.id)).where(
                    User.is_superadmin.is_(True),
                    User.id != user.id,
                )
            )
        ).scalar() or 0
        if remaining_superadmins <= 0:
            raise HTTPException(
                status_code=400,
                detail="At least one superadmin must remain",
            )

    user.is_superadmin = bool(request.is_superadmin)

    if user.is_superadmin and user.signup_status != SignupStatus.APPROVED.value:
        user.signup_status = SignupStatus.APPROVED.value
        user.approved_by = admin.id
        user.approved_at = user.approved_at or datetime.utcnow()
        if not user.approval_notes:
            user.approval_notes = "Promoted to superadmin from Console Users."

    await db.commit()

    return ConsoleUserSuperadminUpdateResponse(
        status="updated",
        user_id=user.id,
        is_superadmin=bool(user.is_superadmin),
        signup_status=str(user.signup_status or SignupStatus.PENDING_APPROVAL.value),
    )


@router.get("/signup-requests", response_model=List[SignupRequestOut])
async def list_signup_requests(
    status_filter: Optional[str] = Query(None, alias="status"),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    if status_filter is None:
        status_filter = SignupStatus.PENDING_APPROVAL.value

    if status_filter not in {
        SignupStatus.PENDING_APPROVAL.value,
        SignupStatus.APPROVED.value,
        SignupStatus.REJECTED.value,
    }:
        raise HTTPException(
            status_code=400,
            detail="status must be one of: pending_approval, approved, rejected",
        )

    query = (
        select(User)
        .where(User.signup_status == status_filter)
        .order_by(desc(User.signup_requested_at), desc(User.created_at))
    )
    result = await db.execute(query)
    users = result.scalars().all()

    return [
        SignupRequestOut(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            is_superadmin=user.is_superadmin,
            signup_status=user.signup_status,
            signup_business_name=user.signup_business_name,
            signup_industry=user.signup_industry,
            signup_job_role=user.signup_job_role,
            signup_requested_at=user.signup_requested_at,
            approval_requested_at=user.approval_requested_at,
            details_reminder_count=int(user.details_reminder_count or 0),
            details_last_reminder_at=user.details_last_reminder_at,
            admin_nudge_count=int(user.admin_nudge_count or 0),
            admin_last_nudged_at=user.admin_last_nudged_at,
            approved_by=user.approved_by,
            approved_at=user.approved_at,
            approval_notes=user.approval_notes,
            created_at=user.created_at,
            updated_at=user.updated_at,
        )
        for user in users
    ]


def _signup_action_html(title: str, message: str, cta_label: str = "Open Stimulir", cta_url: str | None = None) -> str:
    safe_url = (cta_url or str(settings.APP_BASE_URL).rstrip("/") or "/").replace('"', "&quot;")
    return f"""
    <!doctype html>
    <html>
      <head>
        <meta charset="utf-8" />
        <meta name="viewport" content="width=device-width, initial-scale=1" />
        <title>{title}</title>
      </head>
      <body style="margin:0;background:#0f172a;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;">
        <div style="min-height:100vh;display:flex;align-items:center;justify-content:center;padding:24px;">
          <div style="max-width:560px;width:100%;background:#fff;border-radius:14px;overflow:hidden;box-shadow:0 18px 44px rgba(0,0,0,0.2);">
            <div style="height:8px;background:linear-gradient(90deg,#c9a07a 0%,#FFC800 50%,#f97316 100%);"></div>
            <div style="padding:26px 24px 20px;">
              <p style="margin:0 0 8px;font-size:12px;color:#64748b;">Stimulir Console</p>
              <h1 style="margin:0 0 10px;font-size:24px;color:#111827;">{title}</h1>
              <p style="margin:0;color:#334155;font-size:14px;line-height:1.6;">{message}</p>
            </div>
            <div style="padding:0 24px 24px;">
              <a href="{safe_url}" style="display:inline-block;padding:12px 18px;border-radius:10px;background:linear-gradient(135deg,#c9a07a 0%,#FFC800 45%,#f97316 100%);color:#1d1d1d;font-weight:700;text-decoration:none;">
                {cta_label}
              </a>
            </div>
          </div>
        </div>
      </body>
    </html>
    """


async def _dispatch_signup_email_outbox_now(
    db: AsyncSession,
    *,
    notification_id: uuid.UUID | None,
) -> None:
    if not notification_id:
        return

    outbox_result = await db.execute(
        select(NotificationOutbox.id).where(
            NotificationOutbox.notification_id == notification_id,
            NotificationOutbox.channel == NotificationChannel.EMAIL.value,
            NotificationOutbox.status.in_(
                [
                    NotificationOutboxStatus.PENDING.value,
                    NotificationOutboxStatus.FAILED.value,
                ]
            ),
        )
    )
    outbox_ids = list(outbox_result.scalars().all())
    for outbox_id in outbox_ids:
        try:
            await process_outbox_item(outbox_id)
        except Exception as exc:
            logger.warning(
                "Failed to process signup email outbox id=%s notification_id=%s error=%s",
                outbox_id,
                notification_id,
                exc,
            )


async def _apply_signup_approval(
    db: AsyncSession,
    *,
    user: User,
    actor: User | None,
    approval_notes: str | None,
    source: str,
) -> dict[str, str]:
    if user.signup_status == SignupStatus.APPROVED.value:
        await db.commit()
        return {
            "status": "already_approved",
            "user_id": str(user.id),
            "signup_status": user.signup_status,
        }

    if user.signup_status == SignupStatus.REJECTED.value:
        raise HTTPException(status_code=400, detail="Cannot approve a rejected signup request")

    if not has_required_signup_details(user):
        raise HTTPException(
            status_code=400,
            detail="User must complete business name, industry, and role before approval",
        )

    profile_name = (user.signup_business_name or user.full_name or "New Business").strip() or "New Business"
    profile = BusinessProfile(name=profile_name, industry=user.signup_industry, metadata_={})
    db.add(profile)
    await db.flush()

    db.add(
        ProfileMember(
            profile_id=profile.id,
            user_id=user.id,
            role=UserRole.OWNER.value,
        )
    )

    # Ensure org-scoped Autumn customer exists before finishing approval.
    try:
        await ensure_business_customer(
            business_profile_id=profile.id,
            business_name=profile_name,
            owner_email=getattr(user, "email", None),
        )
    except AutumnError as exc:
        if is_autumn_not_configured_error(exc):
            if str(getattr(settings, "ENVIRONMENT", "development")).strip().lower() == "production":
                raise HTTPException(status_code=503, detail="Billing is not configured in production")
            logger.warning(
                "Skipping Autumn provisioning for approved signup profile %s: %s",
                profile.id,
                exc.message,
            )
        else:
            detail: dict[str, object] = {"message": "Failed to provision billing customer for approved signup"}
            if exc.details is not None:
                detail["provider_error"] = exc.details
            raise HTTPException(status_code=502, detail=detail)

    user.signup_status = SignupStatus.APPROVED.value
    user.approved_by = actor.id if actor else None
    user.approved_at = datetime.utcnow()
    user.approval_notes = approval_notes
    if user.signup_requested_at is None:
        user.signup_requested_at = datetime.utcnow()

    try:
        approval_notification = await create_notification(
            db=db,
            user_id=user.id,
            notification_type=NotificationType.USER_SIGNUP_APPROVED.value,
            title="Your Stimulir account has been approved",
            message="Welcome to Stimulir. Your account is now approved and ready to use.",
            data={
                "signup_status": SignupStatus.APPROVED.value,
                "business_profile_id": str(profile.id),
                "app_url": str(settings.APP_BASE_URL).rstrip("/"),
                "approval_source": source,
            },
        )
        await _dispatch_signup_email_outbox_now(
            db,
            notification_id=getattr(approval_notification, "id", None),
        )
    except Exception as exc:
        logger.warning("Failed to queue signup approved notification for user=%s: %s", user.id, exc)

    await db.commit()

    try:
        posthog = get_posthog_client()
        with new_context():
            identify_context(str(user.id))
            posthog.capture(
                "user_approved",
                properties={
                    "$set": {"signup_status": SignupStatus.APPROVED.value},
                    "profile_id": str(profile.id),
                    "source": source,
                },
            )
    except Exception:
        logger.debug("PostHog capture failed in _apply_signup_approval", exc_info=True)

    return {
        "status": "approved",
        "user_id": str(user.id),
        "business_profile_id": str(profile.id),
    }


async def _apply_signup_rejection(
    db: AsyncSession,
    *,
    user: User,
    actor: User | None,
    approval_notes: str | None,
    source: str,
) -> dict[str, str]:
    if user.signup_status == SignupStatus.REJECTED.value:
        await db.commit()
        return {
            "status": "already_rejected",
            "user_id": str(user.id),
            "signup_status": user.signup_status,
        }

    if user.signup_status == SignupStatus.APPROVED.value:
        raise HTTPException(status_code=400, detail="Cannot reject an approved signup request")

    user.signup_status = SignupStatus.REJECTED.value
    user.approved_by = actor.id if actor else None
    user.approved_at = datetime.utcnow()
    user.approval_notes = approval_notes

    try:
        rejection_notification = await create_notification(
            db=db,
            user_id=user.id,
            notification_type=NotificationType.USER_SIGNUP_REJECTED.value,
            title="Your Stimulir signup request was rejected",
            message="Your signup request has been reviewed and rejected.",
            data={
                "signup_status": SignupStatus.REJECTED.value,
                "app_url": str(settings.APP_BASE_URL).rstrip("/"),
                "approval_notes": approval_notes,
                "approval_source": source,
            },
        )
        await _dispatch_signup_email_outbox_now(
            db,
            notification_id=getattr(rejection_notification, "id", None),
        )
    except Exception as exc:
        logger.warning("Failed to queue signup rejected notification for user=%s: %s", user.id, exc)

    await db.commit()
    return {
        "status": "rejected",
        "user_id": str(user.id),
    }


@router.post("/signup-requests/{user_id}/approve")
async def approve_signup_request(
    user_id: uuid.UUID,
    request: SignupRequestReviewRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    return await _apply_signup_approval(
        db,
        user=user,
        actor=admin,
        approval_notes=request.approval_notes,
        source="admin_console",
    )


@router.post("/signup-requests/{user_id}/reject")
async def reject_signup_request(
    user_id: uuid.UUID,
    request: SignupRequestReviewRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    return await _apply_signup_rejection(
        db,
        user=user,
        actor=admin,
        approval_notes=request.approval_notes,
        source="admin_console",
    )


@router.post("/signup-requests/{user_id}/nudge", response_model=SignupRequestNudgeResponse)
async def nudge_signup_request(
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _admin: User = Depends(superadmin_only),
):
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if user.signup_status != SignupStatus.PENDING_APPROVAL.value:
        raise HTTPException(
            status_code=400,
            detail="Nudges are only available for pending signup requests",
        )

    if has_required_signup_details(user):
        queued = await queue_admin_signup_review_notifications(db, user, reminder=True)
        if queued <= 0:
            raise HTTPException(
                status_code=409,
                detail="No admin review reminder could be sent for this request",
            )
        await db.commit()
        return SignupRequestNudgeResponse(
            status="nudge_sent",
            user_id=user.id,
            nudge_target="admin_review",
            notifications_queued=int(queued),
            details_reminder_count=int(user.details_reminder_count or 0),
            details_last_reminder_at=user.details_last_reminder_at,
            admin_nudge_count=int(user.admin_nudge_count or 0),
            admin_last_nudged_at=user.admin_last_nudged_at,
        )

    sent = await queue_signup_details_reminder(db, user)
    if not sent:
        raise HTTPException(
            status_code=409,
            detail="No user reminder could be sent for this request",
        )
    await db.commit()
    return SignupRequestNudgeResponse(
        status="nudge_sent",
        user_id=user.id,
        nudge_target="missing_details",
        notifications_queued=1,
        details_reminder_count=int(user.details_reminder_count or 0),
        details_last_reminder_at=user.details_last_reminder_at,
        admin_nudge_count=int(user.admin_nudge_count or 0),
        admin_last_nudged_at=user.admin_last_nudged_at,
    )


@router.get("/signup-actions/{token}/{action}", response_class=HTMLResponse)
async def perform_signup_action_link(
    token: str,
    action: str,
    db: AsyncSession = Depends(get_db),
):
    if action not in {SignupActionType.APPROVE.value, SignupActionType.REJECT.value}:
        return HTMLResponse(
            _signup_action_html(
                "Invalid action",
                "The requested signup action is not supported.",
                cta_url=f"{str(settings.APP_BASE_URL).rstrip('/')}/admin/users",
            ),
            status_code=400,
        )

    action_enum = SignupActionType(action)
    token_record, token_error = await consume_signup_action_token(
        db,
        raw_token=token,
        action=action_enum,
        actor_user_id=None,
    )
    if token_error or token_record is None:
        return HTMLResponse(
            _signup_action_html(
                "Link unavailable",
                signup_action_error_message(token_error),
                cta_url=f"{str(settings.APP_BASE_URL).rstrip('/')}/admin/users",
            ),
            status_code=400,
        )

    user_result = await db.execute(select(User).where(User.id == token_record.signup_user_id))
    user = user_result.scalar_one_or_none()
    if not user:
        return HTMLResponse(
            _signup_action_html(
                "User not found",
                "The signup request for this link no longer exists.",
                cta_url=f"{str(settings.APP_BASE_URL).rstrip('/')}/admin/users",
            ),
            status_code=404,
        )

    actor = None
    if token_record.admin_user_id:
        actor_result = await db.execute(select(User).where(User.id == token_record.admin_user_id))
        candidate = actor_result.scalar_one_or_none()
        if candidate and candidate.is_superadmin:
            actor = candidate

    try:
        if action_enum == SignupActionType.APPROVE:
            result = await _apply_signup_approval(
                db,
                user=user,
                actor=actor,
                approval_notes="Approved via email action link.",
                source="email_link",
            )
            if result.get("status") in {"approved", "already_approved"}:
                return HTMLResponse(
                    _signup_action_html(
                        "Signup approved",
                        f"{user.email} is now approved.",
                        cta_url=f"{str(settings.APP_BASE_URL).rstrip('/')}/admin/users",
                    )
                )
        else:
            result = await _apply_signup_rejection(
                db,
                user=user,
                actor=actor,
                approval_notes="Rejected via email action link.",
                source="email_link",
            )
            if result.get("status") in {"rejected", "already_rejected"}:
                return HTMLResponse(
                    _signup_action_html(
                        "Signup rejected",
                        f"{user.email} was rejected.",
                        cta_url=f"{str(settings.APP_BASE_URL).rstrip('/')}/admin/users",
                    )
                )
    except HTTPException as exc:
        await db.rollback()
        return HTMLResponse(
            _signup_action_html(
                "Action failed",
                str(exc.detail),
                cta_url=f"{str(settings.APP_BASE_URL).rstrip('/')}/admin/users",
            ),
            status_code=exc.status_code,
        )

    return HTMLResponse(
        _signup_action_html(
            "Action completed",
            "The signup action has been processed.",
            cta_url=f"{str(settings.APP_BASE_URL).rstrip('/')}/admin/users",
        )
    )


@router.delete("/console-users/{user_id}")
async def delete_console_user(
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    """
    Delete a console user request record.

    This is intentionally scoped to non-approved users only (pending/rejected),
    so approved business owners continue to be managed via business membership flows.
    """
    if user_id == admin.id:
        raise HTTPException(status_code=400, detail="You cannot delete your own user account")

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if user.signup_status == SignupStatus.APPROVED.value:
        raise HTTPException(
            status_code=400,
            detail="Approved users must be managed via business profile membership flows",
        )

    membership_count = (
        await db.execute(
            select(func.count(ProfileMember.id)).where(ProfileMember.user_id == user.id)
        )
    ).scalar() or 0
    if membership_count > 0:
        raise HTTPException(
            status_code=400,
            detail="User still has business memberships. Remove memberships before deleting user.",
        )

    integration_ref_count = (
        await db.execute(
            select(func.count(IntegrationConnection.id)).where(
                or_(
                    IntegrationConnection.connected_by == user.id,
                    IntegrationConnection.disconnected_by == user.id,
                )
            )
        )
    ).scalar() or 0
    if integration_ref_count > 0:
        raise HTTPException(
            status_code=400,
            detail="User has integration history and cannot be deleted safely",
        )

    # Local imports keep this endpoint decoupled from notification modules when unused.
    from app.models.notification import Notification
    from app.models.notification_delivery import (
        NotificationDeliveryAttempt,
        NotificationEndpoint,
        NotificationOutbox,
        NotificationPreference,
    )

    # Remove references where this user is recorded as approver.
    await db.execute(
        User.__table__.update()
        .where(User.approved_by == user.id)
        .values(approved_by=None)
    )

    # Remove delivery endpoints/preferences first (they directly reference users.id).
    await db.execute(
        NotificationPreference.__table__.delete()
        .where(NotificationPreference.user_id == user.id)
    )
    await db.execute(
        NotificationEndpoint.__table__.delete()
        .where(NotificationEndpoint.user_id == user.id)
    )

    notification_ids_result = await db.execute(
        select(Notification.id).where(Notification.user_id == user.id)
    )
    notification_ids = [row[0] for row in notification_ids_result.all()]
    if notification_ids:
        await db.execute(
            NotificationDeliveryAttempt.__table__.delete()
            .where(NotificationDeliveryAttempt.notification_id.in_(notification_ids))
        )
        await db.execute(
            NotificationOutbox.__table__.delete()
            .where(NotificationOutbox.notification_id.in_(notification_ids))
        )

    user_outbox_ids_result = await db.execute(
        select(NotificationOutbox.id).where(NotificationOutbox.user_id == user.id)
    )
    user_outbox_ids = [row[0] for row in user_outbox_ids_result.all()]
    if user_outbox_ids:
        await db.execute(
            NotificationDeliveryAttempt.__table__.delete()
            .where(NotificationDeliveryAttempt.outbox_id.in_(user_outbox_ids))
        )

    await db.execute(
        NotificationOutbox.__table__.delete()
        .where(NotificationOutbox.user_id == user.id)
    )
    await db.execute(
        Notification.__table__.delete().where(Notification.user_id == user.id)
    )

    await db.execute(User.__table__.delete().where(User.id == user.id))

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=400,
            detail="User could not be deleted due to related records",
        )

    return {
        "status": "deleted",
        "user_id": str(user.id),
    }


@router.get("/stats", response_model=AdminStats)
async def get_global_stats(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Get platform-wide statistics for the Overlord Dashboard"""
    # Total Users
    users_count = (await db.execute(select(func.count(User.id)))).scalar()

    # Total Businesses
    biz_count = (await db.execute(select(func.count(BusinessProfile.id)))).scalar()

    # Total Tasks - exclude graduated bank_transactions to avoid double-counting
    tasks_count = (await db.execute(
        select(func.count(Task.id)).where(
            Task.deleted_at.is_(None),
            # Exclude completed bank_transactions (they've graduated to reconciliation)
            ~and_(
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.status == TaskStatus.COMPLETED.value
            )
        )
    )).scalar()

    # Active Users (last 24h - placeholder logic using updated_at)
    yesterday = datetime.utcnow() - timedelta(days=1)
    active_count = (await db.execute(
        select(func.count(User.id)).where(User.updated_at >= yesterday)
    )).scalar()

    return {
        "total_users": users_count or 0,
        "total_businesses": biz_count or 0,
        "total_tasks": tasks_count or 0,
        "active_users_24h": active_count or 0,
        "task_growth_7d": 12.5 # Mock data for now
    }

@router.get("/businesses", response_model=List[BusinessSummary])
async def list_all_businesses(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """List all businesses globally with summaries"""
    result = await db.execute(select(BusinessProfile).order_by(BusinessProfile.created_at.desc()))
    profiles = result.scalars().all()

    if not profiles:
        return []

    profile_ids = [p.id for p in profiles]

    member_counts_result = await db.execute(
        select(ProfileMember.profile_id, func.count(ProfileMember.id))
        .where(ProfileMember.profile_id.in_(profile_ids))
        .group_by(ProfileMember.profile_id)
    )
    member_counts = {row[0]: row[1] for row in member_counts_result.all()}

    task_counts_result = await db.execute(
        select(Task.business_profile_id, func.count(Task.id))
        .where(
            Task.business_profile_id.in_(profile_ids),
            Task.deleted_at.is_(None),
            ~and_(
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.status == TaskStatus.COMPLETED.value
            )
        )
        .group_by(Task.business_profile_id)
    )
    task_counts = {row[0]: row[1] for row in task_counts_result.all()}

    settings_result = await db.execute(
        select(
            BusinessSettings.business_profile_id,
            BusinessSettings.integrations_enabled,
            BusinessSettings.ai_workspace_overrides,
            BusinessSettings.ai_worker_overrides,
            BusinessSettings.ai_feature_overrides,
        ).where(
            BusinessSettings.business_profile_id.in_(profile_ids)
        )
    )
    settings_rows = settings_result.all()
    integrations_enabled_by_profile = {row[0]: bool(row[1]) for row in settings_rows}
    ai_workspace_overrides_by_profile = {
        row[0]: _resolve_business_ai_overrides_from_raw("workspace", row[2], row[4]) for row in settings_rows
    }
    ai_worker_overrides_by_profile = {
        row[0]: _resolve_business_ai_overrides_from_raw("worker", row[3], row[4]) for row in settings_rows
    }
    ai_feature_overrides_by_profile = {
        row[0]: _resolve_business_ai_overrides_from_raw("feature", row[4], row[4]) for row in settings_rows
    }

    workspace_platform = await _get_platform_ai_settings_map(db, "workspace")
    worker_platform = await _get_platform_ai_settings_map(db, "worker")
    feature_platform = await _get_platform_ai_settings_map(db, "feature")

    owners_result = await db.execute(
        select(ProfileMember.profile_id, User.id, User.email)
        .join(User, ProfileMember.user_id == User.id)
        .where(
            ProfileMember.profile_id.in_(profile_ids),
            ProfileMember.role == UserRole.OWNER.value
        )
    )
    owner_ids_by_profile: dict[uuid.UUID, uuid.UUID] = {}
    owners_by_profile: dict[uuid.UUID, str] = {}
    for profile_id, owner_user_id, email in owners_result.all():
        if profile_id in owners_by_profile:
            continue
        owner_ids_by_profile[profile_id] = owner_user_id
        owners_by_profile[profile_id] = email

    profile_integrations = await _get_profile_integrations(db, profile_ids)

    summaries = []
    for p in profiles:
        integrations_data = [
            {
                "provider": str(item.get("provider") or ""),
                "status": str(item.get("status") or ConnectionStatus.DISCONNECTED.value),
                "enabled": True,
                "tenant_name": item.get("tenant_name"),
                "last_sync_at": item.get("last_sync_at"),
            }
            for item in profile_integrations.get(p.id, [])
            if str(item.get("provider") or "").strip()
        ]
        integration_data = integrations_data[0] if integrations_data else None

        summaries.append({
            "id": p.id,
            "name": p.name,
            "owner_user_id": owner_ids_by_profile.get(p.id),
            "owner_email": owners_by_profile.get(p.id),
            "member_count": member_counts.get(p.id, 0),
            "task_count": task_counts.get(p.id, 0),
            "created_at": p.created_at,
            "integrations_enabled": integrations_enabled_by_profile.get(p.id, True),
            "integration": integration_data,
            "integrations": integrations_data,
            "active_workspace_count": sum(
                1
                for key in AI_WORKSPACE_DEFAULTS.keys()
                if _resolve_business_ai_enabled(
                    "workspace",
                    key,
                    ai_workspace_overrides_by_profile.get(p.id, {}),
                    workspace_platform,
                )
                and workspace_platform.get(key, {}).get("enabled", _default_ai_enabled("workspace", key))
            ),
            "active_worker_count": sum(
                1
                for key in AI_WORKER_DEFAULTS.keys()
                if _resolve_business_ai_enabled(
                    "worker",
                    key,
                    ai_worker_overrides_by_profile.get(p.id, {}),
                    worker_platform,
                )
                and worker_platform.get(key, {}).get("enabled", _default_ai_enabled("worker", key))
            ),
            "active_feature_count": sum(
                1
                for key in AI_FEATURE_DEFAULTS.keys()
                if _resolve_business_ai_enabled(
                    "feature",
                    key,
                    ai_feature_overrides_by_profile.get(p.id, {}),
                    feature_platform,
                )
                and feature_platform.get(key, {}).get("enabled", _default_ai_enabled("feature", key))
            ),
        })

    return summaries


@router.post("/impersonate/{user_id}")
async def impersonate_user(
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """
    Generate a signal/token for the frontend to switch to this user's context.
    Note: Real impersonation usually requires a specialized JWT.
    For now, we return user metadata to allow the frontend to 'view as'.
    """
    result = await db.execute(select(User).where(User.id == user_id))
    target_user = result.scalar_one_or_none()

    if not target_user:
        raise HTTPException(status_code=404, detail="User not found")

    return {
        "status": "success",
        "impersonated_user": {
            "id": str(target_user.id),
            "email": target_user.email,
            "full_name": target_user.full_name
        }
    }


# =============================================================================
# ADMIN INTEGRATION MANAGEMENT
# =============================================================================

class IntegrationHealthSummary(BaseModel):
    total: int
    by_status: Dict[str, int]
    by_provider: Dict[str, int]
    recent_failures: int
    stale_connections: int

class AdminConnectionOut(BaseModel):
    id: uuid.UUID
    business_profile_id: uuid.UUID
    business_name: Optional[str]
    provider: str
    source: str
    connection_id: str
    tenant_name: Optional[str]
    status: str
    enabled: bool = True
    business_integrations_enabled: bool = True
    business_provider_enabled: bool = True
    platform_provider_enabled: bool = True
    platform_provider_superadmin_only: bool = False
    effective_enabled: bool = True
    error_message: Optional[str]
    connected_at: Optional[datetime]
    last_sync_at: Optional[datetime]
    connected_by_email: Optional[str]

    class Config:
        from_attributes = True

class AdminTelemetrySummary(BaseModel):
    total_syncs: int
    success_rate: float
    avg_duration_ms: float
    records_synced: int
    by_provider: Dict[str, int]
    by_status: Dict[str, int]

class AdminAlertOut(BaseModel):
    id: uuid.UUID
    business_profile_id: uuid.UUID
    business_name: Optional[str]
    connection_id: Optional[uuid.UUID]
    provider: Optional[str]
    alert_type: str
    severity: str
    title: str
    message: str
    status: str
    created_at: datetime

    class Config:
        from_attributes = True

class AdminAuditLogOut(BaseModel):
    id: uuid.UUID
    business_profile_id: uuid.UUID
    business_name: Optional[str]
    user_email: Optional[str]
    action: str
    provider: Optional[str]
    is_admin_action: bool
    details: Dict[str, Any]
    ip_address: Optional[str]
    created_at: datetime

    class Config:
        from_attributes = True

class AdminResyncRequest(BaseModel):
    reason: Optional[str] = Field(None, description="Reason for admin-triggered resync")


class AdminIntegrationEnabledRequest(BaseModel):
    enabled: bool


class AdminIntegrationEnabledResponse(BaseModel):
    id: uuid.UUID
    source: str
    enabled: bool
    business_profile_id: uuid.UUID


class AdminBusinessIntegrationsEnabledResponse(BaseModel):
    business_id: uuid.UUID
    integrations_enabled: bool


class PlatformProviderToggleOut(BaseModel):
    provider: str
    enabled: bool
    is_preview: bool = False
    superadmin_only: bool = False


class BusinessProviderToggleOut(BaseModel):
    provider: str
    business_enabled: bool
    platform_enabled: bool
    effective_enabled: bool
    is_preview: bool = False
    superadmin_only: bool = False


class AdminPlatformProviderPreviewRequest(BaseModel):
    is_preview: bool


class AdminPlatformProviderSuperadminRequest(BaseModel):
    superadmin_only: bool


class PlatformAIToggleOut(BaseModel):
    scope: AI_TOGGLE_SCOPE
    key: str
    label: str
    workspace: Optional[str] = None
    enabled: bool
    is_preview: bool = False
    superadmin_only: bool = False
    business_admin_toggleable: bool = False
    enabled_business_count: int = 0
    total_business_count: int = 0


class BusinessAIToggleOut(BaseModel):
    scope: AI_TOGGLE_SCOPE
    key: str
    label: str
    workspace: Optional[str] = None
    business_enabled: bool
    platform_enabled: bool
    effective_enabled: bool
    is_preview: bool = False
    superadmin_only: bool = False
    business_admin_toggleable: bool = False


class AdminAiToggleEnabledRequest(BaseModel):
    enabled: bool


class AdminAiTogglePreviewRequest(BaseModel):
    is_preview: bool


class AdminAiToggleSuperadminRequest(BaseModel):
    superadmin_only: bool


class AdminAiToggleBusinessAdminRequest(BaseModel):
    business_admin_toggleable: bool


class BusinessAiControlsSummary(BaseModel):
    business_id: uuid.UUID
    workspaces: List[BusinessAIToggleOut]
    workers: List[BusinessAIToggleOut]
    features: List[BusinessAIToggleOut]
    active_workspace_count: int
    active_worker_count: int
    active_feature_count: int


class AiWorkspaceOverviewResponse(BaseModel):
    workspaces: List[PlatformAIToggleOut]
    workers: List[PlatformAIToggleOut]
    features: List[PlatformAIToggleOut]
    business_count: int
    platform_enabled_workspaces: int
    platform_enabled_workers: int
    platform_enabled_features: int


class AdaptiveExecutionLineageSummaryOut(BaseModel):
    active_patterns: int
    internalization_packs: int
    active_manifests: int
    active_policies: int
    runtime_activations: int
    failed_activations: int


class AdaptiveExecutionLineageNodeOut(BaseModel):
    id: str
    column: str
    kind: str
    label: str
    status: str | None = None
    timestamp: datetime | None = None
    meta: Dict[str, Any] = Field(default_factory=dict)


class AdaptiveExecutionLineageEdgeOut(BaseModel):
    source: str
    target: str
    label: str | None = None


class AdaptiveExecutionLineageEventOut(BaseModel):
    id: str
    kind: str
    title: str
    status: str | None = None
    timestamp: datetime | None = None
    detail: str | None = None


class BusinessAdaptiveExecutionLineageOut(BaseModel):
    business_id: uuid.UUID
    summary: AdaptiveExecutionLineageSummaryOut
    nodes: List[AdaptiveExecutionLineageNodeOut]
    edges: List[AdaptiveExecutionLineageEdgeOut]
    events: List[AdaptiveExecutionLineageEventOut]


async def _load_business_settings_by_id(
    db: AsyncSession,
    profile_ids: List[uuid.UUID],
) -> Dict[uuid.UUID, BusinessSettings]:
    if not profile_ids:
        return {}
    rows = (
        await db.execute(
            select(BusinessSettings).where(BusinessSettings.business_profile_id.in_(profile_ids))
        )
    ).scalars().all()
    return {row.business_profile_id: row for row in rows}


def _scope_rows_to_business_toggle_out(
    scope: AI_TOGGLE_SCOPE,
    rows: List[Dict[str, Any]],
) -> List[BusinessAIToggleOut]:
    return [
        BusinessAIToggleOut(
            scope=scope,
            key=str(row["key"]),
            label=str(row["label"]),
            workspace=row.get("workspace"),
            business_enabled=bool(row["business_enabled"]),
            platform_enabled=bool(row["platform_enabled"]),
            effective_enabled=bool(row["effective_enabled"]),
            is_preview=bool(row.get("is_preview", False)),
            superadmin_only=bool(row.get("superadmin_only", False)),
            business_admin_toggleable=bool(row.get("business_admin_toggleable", False)),
        )
        for row in rows
    ]


def _scope_rows_to_platform_toggle_out(
    scope: AI_TOGGLE_SCOPE,
    rows: List[Dict[str, Any]],
    business_count: int,
) -> List[PlatformAIToggleOut]:
    output: List[PlatformAIToggleOut] = []
    for row in rows:
        output.append(
            PlatformAIToggleOut(
                scope=scope,
                key=str(row["key"]),
                label=str(row["label"]),
                workspace=row.get("workspace"),
                enabled=bool(row["enabled"]),
                is_preview=bool(row["is_preview"]),
                superadmin_only=bool(row["superadmin_only"]),
                business_admin_toggleable=bool(row.get("business_admin_toggleable", False)),
                enabled_business_count=int(row.get("enabled_business_count", 0)),
                total_business_count=business_count,
            )
        )
    return output


async def _build_business_ai_summary(
    db: AsyncSession,
    business_id: uuid.UUID,
) -> BusinessAiControlsSummary:
    settings = await _get_or_create_business_settings(db, business_id)
    workspace_platform = await _get_platform_ai_settings_map(db, "workspace")
    worker_platform = await _get_platform_ai_settings_map(db, "worker")
    feature_platform = await _get_platform_ai_settings_map(db, "feature")

    workspace_rows = _compute_business_ai_scope_rows(
        "workspace",
        _resolve_business_ai_overrides(settings, "workspace"),
        workspace_platform,
    )
    worker_rows = _compute_business_ai_scope_rows(
        "worker",
        _resolve_business_ai_overrides(settings, "worker"),
        worker_platform,
    )
    feature_rows = _compute_business_ai_scope_rows(
        "feature",
        _resolve_business_ai_overrides(settings, "feature"),
        feature_platform,
    )

    return BusinessAiControlsSummary(
        business_id=business_id,
        workspaces=_scope_rows_to_business_toggle_out("workspace", workspace_rows),
        workers=_scope_rows_to_business_toggle_out("worker", worker_rows),
        features=_scope_rows_to_business_toggle_out("feature", feature_rows),
        active_workspace_count=sum(1 for row in workspace_rows if row["effective_enabled"]),
        active_worker_count=sum(1 for row in worker_rows if row["effective_enabled"]),
        active_feature_count=sum(1 for row in feature_rows if row["effective_enabled"]),
    )


def _uuid_or_none(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except Exception:
        return None


def _stable_lineage_node_id(kind: str, value: Any) -> str:
    return f"{kind}:{value}"


def _coerce_source_refs(value: Any) -> List[Dict[str, Any]]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    return []


async def _count_model_rows(db: AsyncSession, model: Any, *conditions: Any) -> int:
    result = await db.execute(select(func.count()).select_from(model).where(*conditions))
    return int(result.scalar() or 0)


async def _build_business_adaptive_execution_lineage(
    db: AsyncSession,
    business_id: uuid.UUID,
) -> BusinessAdaptiveExecutionLineageOut:
    packs = (
        await db.execute(
            select(InternalizationPack)
            .where(InternalizationPack.business_profile_id == business_id)
            .order_by(InternalizationPack.created_at.desc())
            .limit(6)
        )
    ).scalars().all()

    manifests = (
        await db.execute(
            select(AdapterManifest)
            .where(AdapterManifest.business_profile_id == business_id)
            .order_by(AdapterManifest.created_at.desc())
            .limit(6)
        )
    ).scalars().all()

    jobs = (
        await db.execute(
            select(AdapterGenerationJob)
            .where(AdapterGenerationJob.business_profile_id == business_id)
            .order_by(AdapterGenerationJob.created_at.desc())
            .limit(6)
        )
    ).scalars().all()

    policies = (
        await db.execute(
            select(RuntimeActivationPolicy)
            .where(RuntimeActivationPolicy.business_profile_id == business_id)
            .order_by(RuntimeActivationPolicy.updated_at.desc(), RuntimeActivationPolicy.created_at.desc())
            .limit(6)
        )
    ).scalars().all()

    activations = (
        await db.execute(
            select(RuntimeActivation)
            .where(RuntimeActivation.business_profile_id == business_id)
            .order_by(RuntimeActivation.created_at.desc())
            .limit(8)
        )
    ).scalars().all()

    pack_source_refs = [ref for pack in packs for ref in _coerce_source_refs(pack.source_refs)]
    referenced_pattern_ids = {
        pattern_id
        for ref in pack_source_refs
        if ref.get("source_type") == "business_pattern"
        for pattern_id in [_uuid_or_none(ref.get("source_id"))]
        if pattern_id
    }
    referenced_execution_ids = {
        execution_id
        for ref in pack_source_refs
        if ref.get("source_type") == "skill_execution"
        for execution_id in [_uuid_or_none(ref.get("source_id"))]
        if execution_id
    }
    activation_execution_ids = {
        activation.skill_execution_id for activation in activations if activation.skill_execution_id is not None
    }
    execution_ids = referenced_execution_ids | activation_execution_ids

    patterns: List[BusinessPattern] = []
    if referenced_pattern_ids:
        patterns = list(
            (
                await db.execute(
                    select(BusinessPattern)
                    .where(BusinessPattern.business_profile_id == business_id, BusinessPattern.id.in_(referenced_pattern_ids))
                    .order_by(BusinessPattern.confidence.desc(), BusinessPattern.updated_at.desc())
                )
            ).scalars().all()
        )
    if len(patterns) < 6:
        recent_patterns = list(
            (
                await db.execute(
                    select(BusinessPattern)
                    .where(BusinessPattern.business_profile_id == business_id, BusinessPattern.active.is_(True))
                    .order_by(BusinessPattern.confidence.desc(), BusinessPattern.last_observed_at.desc().nullslast())
                    .limit(6)
                )
            ).scalars().all()
        )
        known_pattern_ids = {pattern.id for pattern in patterns}
        patterns.extend([pattern for pattern in recent_patterns if pattern.id not in known_pattern_ids])
        patterns = patterns[:6]

    pattern_ids = [pattern.id for pattern in patterns]
    observations: List[PatternObservation] = []
    if pattern_ids:
        observations = list(
            (
                await db.execute(
                    select(PatternObservation)
                    .where(PatternObservation.pattern_id.in_(pattern_ids))
                    .order_by(PatternObservation.observed_at.desc())
                    .limit(8)
                )
            ).scalars().all()
        )

    executions: List[SkillExecution] = []
    if execution_ids:
        executions = list(
            (
                await db.execute(
                    select(SkillExecution)
                    .where(
                        SkillExecution.business_profile_id == business_id,
                        SkillExecution.id.in_(execution_ids),
                    )
                    .order_by(SkillExecution.created_at.desc())
                )
            ).scalars().all()
        )

    manifest_ids = [manifest.id for manifest in manifests]
    validations: List[AdapterValidation] = []
    if manifest_ids:
        validations = list(
            (
                await db.execute(
                    select(AdapterValidation)
                    .where(AdapterValidation.adapter_manifest_id.in_(manifest_ids))
                    .order_by(AdapterValidation.created_at.desc())
                    .limit(8)
                )
            ).scalars().all()
        )

    nodes: List[AdaptiveExecutionLineageNodeOut] = []
    edges: List[AdaptiveExecutionLineageEdgeOut] = []
    events: List[AdaptiveExecutionLineageEventOut] = []

    pattern_by_id = {pattern.id: pattern for pattern in patterns}
    execution_by_id = {execution.id: execution for execution in executions}
    pack_by_id = {pack.id: pack for pack in packs}
    manifest_by_id = {manifest.id: manifest for manifest in manifests}
    policy_by_id = {policy.id: policy for policy in policies}

    for pattern in patterns:
        nodes.append(
            AdaptiveExecutionLineageNodeOut(
                id=_stable_lineage_node_id("pattern", pattern.id),
                column="sources",
                kind="business_pattern",
                label=pattern.pattern_key,
                status="active" if pattern.active else "inactive",
                timestamp=pattern.last_observed_at or pattern.updated_at,
                meta={
                    "pattern_type": pattern.pattern_type,
                    "confidence": float(pattern.confidence or 0.0),
                    "evidence_count": int(pattern.evidence_count or 0),
                    "summary": pattern.summary,
                },
            )
        )

    for execution in executions[:6]:
        nodes.append(
            AdaptiveExecutionLineageNodeOut(
                id=_stable_lineage_node_id("execution", execution.id),
                column="sources",
                kind="skill_execution",
                label=execution.skill_id,
                status=execution.outcome,
                timestamp=execution.created_at,
                meta={
                    "skill_version": execution.skill_version,
                    "match_tier": execution.match_tier,
                    "outcome": execution.outcome,
                    "ops_domain": execution.ops_domain,
                },
            )
        )

    for pack in packs:
        nodes.append(
            AdaptiveExecutionLineageNodeOut(
                id=_stable_lineage_node_id("pack", pack.id),
                column="packs",
                kind="internalization_pack",
                label=pack.title,
                status=pack.status,
                timestamp=pack.created_at,
                meta={
                    "scope_type": pack.scope_type,
                    "scope_key": pack.scope_key,
                    "source_kind": pack.source_kind,
                    "quality_score": pack.quality_score,
                },
            )
        )
        if pack.supersedes_pack_id and pack.supersedes_pack_id in pack_by_id:
            edges.append(
                AdaptiveExecutionLineageEdgeOut(
                    source=_stable_lineage_node_id("pack", pack.supersedes_pack_id),
                    target=_stable_lineage_node_id("pack", pack.id),
                    label="supersedes",
                )
            )

        for ref in _coerce_source_refs(pack.source_refs):
            source_type = ref.get("source_type")
            source_id = _uuid_or_none(ref.get("source_id"))
            if source_type == "business_pattern" and source_id in pattern_by_id:
                edges.append(
                    AdaptiveExecutionLineageEdgeOut(
                        source=_stable_lineage_node_id("pattern", source_id),
                        target=_stable_lineage_node_id("pack", pack.id),
                        label="compiled",
                    )
                )
            if source_type == "skill_execution" and source_id in execution_by_id:
                edges.append(
                    AdaptiveExecutionLineageEdgeOut(
                        source=_stable_lineage_node_id("execution", source_id),
                        target=_stable_lineage_node_id("pack", pack.id),
                        label="compiled",
                    )
                )

    for job in jobs:
        nodes.append(
            AdaptiveExecutionLineageNodeOut(
                id=_stable_lineage_node_id("job", job.id),
                column="packs",
                kind="generation_job",
                label=job.scope_key or job.scope_type,
                status=job.status,
                timestamp=job.created_at,
                meta={
                    "trigger_kind": job.trigger_kind,
                    "scope_type": job.scope_type,
                    "scope_key": job.scope_key,
                },
            )
        )
        if job.internalization_pack_id in pack_by_id:
            edges.append(
                AdaptiveExecutionLineageEdgeOut(
                    source=_stable_lineage_node_id("pack", job.internalization_pack_id),
                    target=_stable_lineage_node_id("job", job.id),
                    label="queued",
                )
            )
        if job.result_manifest_id and job.result_manifest_id in manifest_by_id:
            edges.append(
                AdaptiveExecutionLineageEdgeOut(
                    source=_stable_lineage_node_id("job", job.id),
                    target=_stable_lineage_node_id("manifest", job.result_manifest_id),
                    label="produced",
                )
            )

    for manifest in manifests:
        nodes.append(
            AdaptiveExecutionLineageNodeOut(
                id=_stable_lineage_node_id("manifest", manifest.id),
                column="manifests",
                kind="adapter_manifest",
                label=manifest.adapter_id,
                status=manifest.status,
                timestamp=manifest.activated_at or manifest.validated_at or manifest.created_at,
                meta={
                    "scope_type": manifest.scope_type,
                    "scope_key": manifest.scope_key,
                    "artifact_uri": manifest.artifact_uri,
                    "adapter_version": manifest.adapter_version,
                },
            )
        )
        if manifest.internalization_pack_id in pack_by_id:
            edges.append(
                AdaptiveExecutionLineageEdgeOut(
                    source=_stable_lineage_node_id("pack", manifest.internalization_pack_id),
                    target=_stable_lineage_node_id("manifest", manifest.id),
                    label="registered",
                )
            )
        if manifest.supersedes_manifest_id and manifest.supersedes_manifest_id in manifest_by_id:
            edges.append(
                AdaptiveExecutionLineageEdgeOut(
                    source=_stable_lineage_node_id("manifest", manifest.supersedes_manifest_id),
                    target=_stable_lineage_node_id("manifest", manifest.id),
                    label="supersedes",
                )
            )

    for policy in policies:
        nodes.append(
            AdaptiveExecutionLineageNodeOut(
                id=_stable_lineage_node_id("policy", policy.id),
                column="policies",
                kind="activation_policy",
                label=policy.scope_key or policy.scope_type,
                status=policy.status,
                timestamp=policy.updated_at or policy.created_at,
                meta={
                    "selection_mode": policy.selection_mode,
                    "requires_adapter": policy.requires_adapter,
                    "priority": policy.priority,
                },
            )
        )
        if policy.manifest_id in manifest_by_id:
            edges.append(
                AdaptiveExecutionLineageEdgeOut(
                    source=_stable_lineage_node_id("manifest", policy.manifest_id),
                    target=_stable_lineage_node_id("policy", policy.id),
                    label="activates",
                )
            )

    for activation in activations:
        nodes.append(
            AdaptiveExecutionLineageNodeOut(
                id=_stable_lineage_node_id("activation", activation.id),
                column="activations",
                kind="runtime_activation",
                label=activation.runtime_mode,
                status=activation.status,
                timestamp=activation.created_at,
                meta={
                    "failure_code": activation.failure_code,
                    "skill_execution_id": str(activation.skill_execution_id) if activation.skill_execution_id else None,
                },
            )
        )
        if activation.activation_policy_id in policy_by_id:
            edges.append(
                AdaptiveExecutionLineageEdgeOut(
                    source=_stable_lineage_node_id("policy", activation.activation_policy_id),
                    target=_stable_lineage_node_id("activation", activation.id),
                    label="selected",
                )
            )

    for observation in observations:
        pattern = pattern_by_id.get(observation.pattern_id)
        title = pattern.pattern_key if pattern else str(observation.pattern_id)
        events.append(
            AdaptiveExecutionLineageEventOut(
                id=_stable_lineage_node_id("observation", observation.id),
                kind="pattern_observation",
                title=title,
                status="observed",
                timestamp=observation.observed_at,
                detail=observation.source_kind,
            )
        )

    for job in jobs:
        events.append(
            AdaptiveExecutionLineageEventOut(
                id=_stable_lineage_node_id("job", job.id),
                kind="generation_job",
                title=job.scope_key or job.scope_type,
                status=job.status,
                timestamp=job.completed_at or job.started_at or job.created_at,
                detail=job.error_message or job.trigger_kind,
            )
        )

    for validation in validations:
        events.append(
            AdaptiveExecutionLineageEventOut(
                id=_stable_lineage_node_id("validation", validation.id),
                kind="adapter_validation",
                title=validation.validator_kind,
                status=validation.status,
                timestamp=validation.completed_at or validation.created_at,
                detail=f"score={validation.score}" if validation.score is not None else None,
            )
        )

    for activation in activations:
        events.append(
            AdaptiveExecutionLineageEventOut(
                id=_stable_lineage_node_id("activation", activation.id),
                kind="runtime_activation",
                title=activation.runtime_mode,
                status=activation.status,
                timestamp=activation.completed_at or activation.created_at,
                detail=activation.failure_detail or activation.failure_code,
            )
        )

    events.sort(key=lambda item: item.timestamp or datetime.min, reverse=True)

    summary = AdaptiveExecutionLineageSummaryOut(
        active_patterns=await _count_model_rows(
            db,
            BusinessPattern,
            BusinessPattern.business_profile_id == business_id,
            BusinessPattern.active.is_(True),
        ),
        internalization_packs=await _count_model_rows(
            db,
            InternalizationPack,
            InternalizationPack.business_profile_id == business_id,
        ),
        active_manifests=await _count_model_rows(
            db,
            AdapterManifest,
            AdapterManifest.business_profile_id == business_id,
            AdapterManifest.status == "active",
        ),
        active_policies=await _count_model_rows(
            db,
            RuntimeActivationPolicy,
            RuntimeActivationPolicy.business_profile_id == business_id,
            RuntimeActivationPolicy.status == "active",
        ),
        runtime_activations=await _count_model_rows(
            db,
            RuntimeActivation,
            RuntimeActivation.business_profile_id == business_id,
        ),
        failed_activations=await _count_model_rows(
            db,
            RuntimeActivation,
            RuntimeActivation.business_profile_id == business_id,
            RuntimeActivation.status == "failed",
        ),
    )

    return BusinessAdaptiveExecutionLineageOut(
        business_id=business_id,
        summary=summary,
        nodes=nodes,
        edges=edges,
        events=events[:12],
    )

@router.get("/integrations/providers", response_model=List[PlatformProviderToggleOut])
async def admin_list_platform_provider_toggles(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    """List platform-level provider toggles."""
    provider_keys = await _collect_provider_keys(db)
    settings_map = await _get_platform_provider_settings_map(db)
    return [
        PlatformProviderToggleOut(
            provider=provider,
            enabled=settings_map.get(provider, {}).get(
                "enabled",
                _default_platform_provider_enabled(provider),
            ),
            is_preview=settings_map.get(provider, {}).get(
                "is_preview",
                _default_platform_provider_preview(provider),
            ),
            superadmin_only=settings_map.get(provider, {}).get(
                "superadmin_only",
                _default_platform_provider_superadmin_only(provider),
            ),
        )
        for provider in provider_keys
    ]


@router.put("/integrations/providers/{provider}/enabled", response_model=PlatformProviderToggleOut)
async def admin_set_platform_provider_enabled(
    provider: str,
    request: AdminIntegrationEnabledRequest,
    req: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    """Enable/disable a provider globally across all businesses."""
    provider_keys = await _collect_provider_keys(db)
    if provider not in provider_keys:
        raise HTTPException(status_code=404, detail="Unknown integration provider")

    result = await db.execute(select(PlatformIntegrationSetting).where(PlatformIntegrationSetting.provider == provider))
    setting = result.scalar_one_or_none()
    if not setting:
        setting = PlatformIntegrationSetting(
            provider=provider,
            enabled=bool(request.enabled),
            is_preview=_default_platform_provider_preview(provider),
            superadmin_only=_default_platform_provider_superadmin_only(provider),
        )
        db.add(setting)
    else:
        setting.enabled = bool(request.enabled)
        setting.updated_at = datetime.utcnow()

    await db.flush()

    profile_ids = (await db.execute(select(BusinessProfile.id))).scalars().all()
    for business_id in profile_ids:
        db.add(
            IntegrationAuditLog(
                business_profile_id=business_id,
                user_id=admin.id,
                action="admin_platform_provider_toggled",
                provider=provider,
                connection_id=None,
                details={"enabled": bool(request.enabled), "scope": "platform"},
                ip_address=req.client.host if req.client else None,
                is_admin_action=True,
            )
        )

    await db.commit()
    return PlatformProviderToggleOut(
        provider=provider,
        enabled=bool(setting.enabled),
        is_preview=bool(getattr(setting, "is_preview", False)),
        superadmin_only=bool(getattr(setting, "superadmin_only", False)),
    )


@router.put("/integrations/providers/{provider}/preview", response_model=PlatformProviderToggleOut)
async def admin_set_platform_provider_preview(
    provider: str,
    request: AdminPlatformProviderPreviewRequest,
    req: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    """Set preview label state for a provider globally."""
    provider_keys = await _collect_provider_keys(db)
    if provider not in provider_keys:
        raise HTTPException(status_code=404, detail="Unknown integration provider")

    result = await db.execute(
        select(PlatformIntegrationSetting).where(PlatformIntegrationSetting.provider == provider)
    )
    setting = result.scalar_one_or_none()
    if not setting:
        setting = PlatformIntegrationSetting(
            provider=provider,
            enabled=_default_platform_provider_enabled(provider),
            is_preview=bool(request.is_preview),
            superadmin_only=_default_platform_provider_superadmin_only(provider),
        )
        db.add(setting)
    else:
        setting.is_preview = bool(request.is_preview)
        setting.updated_at = datetime.utcnow()

    await db.flush()

    profile_ids = (await db.execute(select(BusinessProfile.id))).scalars().all()
    for business_id in profile_ids:
        db.add(
            IntegrationAuditLog(
                business_profile_id=business_id,
                user_id=admin.id,
                action="admin_platform_provider_preview_toggled",
                provider=provider,
                connection_id=None,
                details={"is_preview": bool(request.is_preview), "scope": "platform"},
                ip_address=req.client.host if req.client else None,
                is_admin_action=True,
            )
        )

    await db.commit()
    return PlatformProviderToggleOut(
        provider=provider,
        enabled=bool(setting.enabled),
        is_preview=bool(setting.is_preview),
        superadmin_only=bool(getattr(setting, "superadmin_only", False)),
    )


@router.put("/integrations/providers/{provider}/superadmin-only", response_model=PlatformProviderToggleOut)
async def admin_set_platform_provider_superadmin_only(
    provider: str,
    request: AdminPlatformProviderSuperadminRequest,
    req: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    """Restrict one provider to superadmin users only."""
    provider_keys = await _collect_provider_keys(db)
    if provider not in provider_keys:
        raise HTTPException(status_code=404, detail="Unknown integration provider")

    result = await db.execute(
        select(PlatformIntegrationSetting).where(PlatformIntegrationSetting.provider == provider)
    )
    setting = result.scalar_one_or_none()
    if not setting:
        setting = PlatformIntegrationSetting(
            provider=provider,
            enabled=_default_platform_provider_enabled(provider),
            is_preview=_default_platform_provider_preview(provider),
            superadmin_only=bool(request.superadmin_only),
        )
        db.add(setting)
    else:
        setting.superadmin_only = bool(request.superadmin_only)
        setting.updated_at = datetime.utcnow()

    await db.flush()

    profile_ids = (await db.execute(select(BusinessProfile.id))).scalars().all()
    for business_id in profile_ids:
        db.add(
            IntegrationAuditLog(
                business_profile_id=business_id,
                user_id=admin.id,
                action="admin_platform_provider_superadmin_toggled",
                provider=provider,
                connection_id=None,
                details={"superadmin_only": bool(request.superadmin_only), "scope": "platform"},
                ip_address=req.client.host if req.client else None,
                is_admin_action=True,
            )
        )

    await db.commit()
    return PlatformProviderToggleOut(
        provider=provider,
        enabled=bool(setting.enabled),
        is_preview=bool(setting.is_preview),
        superadmin_only=bool(setting.superadmin_only),
    )


def _parse_ai_scope(scope: str) -> AI_TOGGLE_SCOPE:
    normalized = str(scope or "").strip().lower()
    if normalized not in {"workspace", "worker", "feature"}:
        raise HTTPException(status_code=404, detail="Unknown AI toggle scope")
    return normalized  # type: ignore[return-value]


def _validate_ai_key(scope: AI_TOGGLE_SCOPE, key: str) -> str:
    normalized = str(key or "").strip()
    if not normalized or normalized not in _ai_scope_defaults(scope):
        raise HTTPException(status_code=404, detail="Unknown AI toggle key")
    return normalized


async def _count_effective_enabled_businesses(
    db: AsyncSession,
    scope: AI_TOGGLE_SCOPE,
    key: str,
    platform_enabled: bool,
) -> tuple[int, int]:
    profile_ids = (await db.execute(select(BusinessProfile.id))).scalars().all()
    if not profile_ids:
        return (0, 0)
    settings_by_profile = await _load_business_settings_by_id(db, profile_ids)
    platform_settings = await _get_platform_ai_settings_map(db, scope)
    enabled_count = 0
    for profile_id in profile_ids:
        settings = settings_by_profile.get(profile_id)
        overrides = _resolve_business_ai_overrides(settings, scope)
        business_enabled = _resolve_business_ai_enabled(scope, key, overrides, platform_settings)
        if platform_enabled and business_enabled:
            enabled_count += 1
    return (enabled_count, len(profile_ids))


@router.get("/ai-workspaces/overview", response_model=AiWorkspaceOverviewResponse)
async def admin_ai_workspaces_overview(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    _ = admin
    profile_ids = (await db.execute(select(BusinessProfile.id))).scalars().all()
    business_count = len(profile_ids)
    settings_by_profile = await _load_business_settings_by_id(db, profile_ids)

    workspace_platform = await _get_platform_ai_settings_map(db, "workspace")
    worker_platform = await _get_platform_ai_settings_map(db, "worker")
    feature_platform = await _get_platform_ai_settings_map(db, "feature")

    def build_scope_rows(scope: AI_TOGGLE_SCOPE, platform_settings: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        for key, cfg in _ai_scope_defaults(scope).items():
            platform_enabled = bool(platform_settings.get(key, {}).get("enabled", _default_ai_enabled(scope, key)))
            enabled_business_count = 0
            for profile_id in profile_ids:
                settings = settings_by_profile.get(profile_id)
                overrides = _resolve_business_ai_overrides(settings, scope)
                business_enabled = _resolve_business_ai_enabled(scope, key, overrides, platform_settings)
                if platform_enabled and business_enabled:
                    enabled_business_count += 1

            rows.append(
                {
                    "key": key,
                    "label": str(cfg.get("label") or key.replace("_", " ").title()),
                    "workspace": cfg.get("workspace"),
                    "enabled": platform_enabled,
                    "is_preview": bool(
                        platform_settings.get(key, {}).get("is_preview", _default_ai_preview(scope, key))
                    ),
                    "superadmin_only": bool(
                        platform_settings.get(key, {}).get(
                            "superadmin_only",
                            _default_ai_superadmin_only(scope, key),
                        )
                    ),
                    "business_admin_toggleable": bool(
                        platform_settings.get(key, {}).get(
                            "business_admin_toggleable",
                            _default_ai_business_admin_toggleable(scope, key),
                        )
                    ),
                    "enabled_business_count": enabled_business_count,
                }
            )
        return rows

    workspace_rows = build_scope_rows("workspace", workspace_platform)
    worker_rows = build_scope_rows("worker", worker_platform)
    feature_rows = build_scope_rows("feature", feature_platform)

    return AiWorkspaceOverviewResponse(
        workspaces=_scope_rows_to_platform_toggle_out("workspace", workspace_rows, business_count),
        workers=_scope_rows_to_platform_toggle_out("worker", worker_rows, business_count),
        features=_scope_rows_to_platform_toggle_out("feature", feature_rows, business_count),
        business_count=business_count,
        platform_enabled_workspaces=sum(1 for row in workspace_rows if row["enabled"]),
        platform_enabled_workers=sum(1 for row in worker_rows if row["enabled"]),
        platform_enabled_features=sum(1 for row in feature_rows if row["enabled"]),
    )


@router.put(
    "/ai-controls/platform/{scope}/{key}/enabled",
    response_model=PlatformAIToggleOut,
)
async def admin_set_platform_ai_enabled(
    scope: str,
    key: str,
    request: AdminAiToggleEnabledRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    _ = admin
    parsed_scope = _parse_ai_scope(scope)
    parsed_key = _validate_ai_key(parsed_scope, key)

    row_result = await db.execute(
        select(PlatformAIAccessSetting).where(
            PlatformAIAccessSetting.scope == parsed_scope,
            PlatformAIAccessSetting.key == parsed_key,
        )
    )
    row = row_result.scalar_one_or_none()
    if not row:
        default_preview = _default_ai_preview(parsed_scope, parsed_key)
        if parsed_scope == "worker" and parsed_key == "market_simulation" and bool(request.enabled):
            default_preview = False
        row = PlatformAIAccessSetting(
            scope=parsed_scope,
            key=parsed_key,
            enabled=bool(request.enabled),
            is_preview=default_preview,
            superadmin_only=_default_ai_superadmin_only(parsed_scope, parsed_key),
            business_admin_toggleable=_default_ai_business_admin_toggleable(parsed_scope, parsed_key),
        )
        db.add(row)
    else:
        row.enabled = bool(request.enabled)
        if parsed_scope == "worker" and parsed_key == "market_simulation" and bool(request.enabled):
            row.is_preview = False
        row.updated_at = datetime.utcnow()
    if parsed_scope == "worker" and parsed_key in LEGACY_GROWTH_WORKER_FEATURE_KEYS:
        await db.execute(
            delete(PlatformAIAccessSetting).where(
                PlatformAIAccessSetting.scope == "feature",
                PlatformAIAccessSetting.key == parsed_key,
            )
        )
    await db.commit()

    enabled_business_count, business_count = await _count_effective_enabled_businesses(
        db, parsed_scope, parsed_key, bool(row.enabled)
    )
    cfg = _ai_scope_defaults(parsed_scope).get(parsed_key, {})
    return PlatformAIToggleOut(
        scope=parsed_scope,
        key=parsed_key,
        label=str(cfg.get("label") or parsed_key.replace("_", " ").title()),
        workspace=cfg.get("workspace"),
        enabled=bool(row.enabled),
        is_preview=bool(row.is_preview),
        superadmin_only=bool(row.superadmin_only),
        business_admin_toggleable=bool(row.business_admin_toggleable),
        enabled_business_count=enabled_business_count,
        total_business_count=business_count,
    )


@router.put(
    "/ai-controls/platform/{scope}/{key}/preview",
    response_model=PlatformAIToggleOut,
)
async def admin_set_platform_ai_preview(
    scope: str,
    key: str,
    request: AdminAiTogglePreviewRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    _ = admin
    parsed_scope = _parse_ai_scope(scope)
    parsed_key = _validate_ai_key(parsed_scope, key)
    row_result = await db.execute(
        select(PlatformAIAccessSetting).where(
            PlatformAIAccessSetting.scope == parsed_scope,
            PlatformAIAccessSetting.key == parsed_key,
        )
    )
    row = row_result.scalar_one_or_none()
    if not row:
        row = PlatformAIAccessSetting(
            scope=parsed_scope,
            key=parsed_key,
            enabled=_default_ai_enabled(parsed_scope, parsed_key),
            is_preview=bool(request.is_preview),
            superadmin_only=_default_ai_superadmin_only(parsed_scope, parsed_key),
            business_admin_toggleable=_default_ai_business_admin_toggleable(parsed_scope, parsed_key),
        )
        db.add(row)
    else:
        row.is_preview = bool(request.is_preview)
        row.updated_at = datetime.utcnow()
    if parsed_scope == "worker" and parsed_key in LEGACY_GROWTH_WORKER_FEATURE_KEYS:
        await db.execute(
            delete(PlatformAIAccessSetting).where(
                PlatformAIAccessSetting.scope == "feature",
                PlatformAIAccessSetting.key == parsed_key,
            )
        )
    await db.commit()

    enabled_business_count, business_count = await _count_effective_enabled_businesses(
        db, parsed_scope, parsed_key, bool(row.enabled)
    )
    cfg = _ai_scope_defaults(parsed_scope).get(parsed_key, {})
    return PlatformAIToggleOut(
        scope=parsed_scope,
        key=parsed_key,
        label=str(cfg.get("label") or parsed_key.replace("_", " ").title()),
        workspace=cfg.get("workspace"),
        enabled=bool(row.enabled),
        is_preview=bool(row.is_preview),
        superadmin_only=bool(row.superadmin_only),
        business_admin_toggleable=bool(row.business_admin_toggleable),
        enabled_business_count=enabled_business_count,
        total_business_count=business_count,
    )


@router.put(
    "/ai-controls/platform/{scope}/{key}/superadmin-only",
    response_model=PlatformAIToggleOut,
)
async def admin_set_platform_ai_superadmin_only(
    scope: str,
    key: str,
    request: AdminAiToggleSuperadminRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    _ = admin
    parsed_scope = _parse_ai_scope(scope)
    parsed_key = _validate_ai_key(parsed_scope, key)
    row_result = await db.execute(
        select(PlatformAIAccessSetting).where(
            PlatformAIAccessSetting.scope == parsed_scope,
            PlatformAIAccessSetting.key == parsed_key,
        )
    )
    row = row_result.scalar_one_or_none()
    if not row:
        row = PlatformAIAccessSetting(
            scope=parsed_scope,
            key=parsed_key,
            enabled=_default_ai_enabled(parsed_scope, parsed_key),
            is_preview=_default_ai_preview(parsed_scope, parsed_key),
            superadmin_only=bool(request.superadmin_only),
            business_admin_toggleable=_default_ai_business_admin_toggleable(parsed_scope, parsed_key),
        )
        db.add(row)
    else:
        row.superadmin_only = bool(request.superadmin_only)
        row.updated_at = datetime.utcnow()
    if parsed_scope == "worker" and parsed_key in LEGACY_GROWTH_WORKER_FEATURE_KEYS:
        await db.execute(
            delete(PlatformAIAccessSetting).where(
                PlatformAIAccessSetting.scope == "feature",
                PlatformAIAccessSetting.key == parsed_key,
            )
        )
    await db.commit()

    enabled_business_count, business_count = await _count_effective_enabled_businesses(
        db, parsed_scope, parsed_key, bool(row.enabled)
    )
    cfg = _ai_scope_defaults(parsed_scope).get(parsed_key, {})
    return PlatformAIToggleOut(
        scope=parsed_scope,
        key=parsed_key,
        label=str(cfg.get("label") or parsed_key.replace("_", " ").title()),
        workspace=cfg.get("workspace"),
        enabled=bool(row.enabled),
        is_preview=bool(row.is_preview),
        superadmin_only=bool(row.superadmin_only),
        business_admin_toggleable=bool(row.business_admin_toggleable),
        enabled_business_count=enabled_business_count,
        total_business_count=business_count,
    )


@router.put(
    "/ai-controls/platform/{scope}/{key}/business-admin-toggleable",
    response_model=PlatformAIToggleOut,
)
async def admin_set_platform_ai_business_admin_toggleable(
    scope: str,
    key: str,
    request: AdminAiToggleBusinessAdminRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    _ = admin
    parsed_scope = _parse_ai_scope(scope)
    parsed_key = _validate_ai_key(parsed_scope, key)
    if parsed_scope not in {"workspace", "feature"}:
        raise HTTPException(
            status_code=400,
            detail="Business owner control is supported for workspaces and features only",
        )

    row_result = await db.execute(
        select(PlatformAIAccessSetting).where(
            PlatformAIAccessSetting.scope == parsed_scope,
            PlatformAIAccessSetting.key == parsed_key,
        )
    )
    row = row_result.scalar_one_or_none()
    if not row:
        row = PlatformAIAccessSetting(
            scope=parsed_scope,
            key=parsed_key,
            enabled=_default_ai_enabled(parsed_scope, parsed_key),
            is_preview=_default_ai_preview(parsed_scope, parsed_key),
            superadmin_only=_default_ai_superadmin_only(parsed_scope, parsed_key),
            business_admin_toggleable=bool(request.business_admin_toggleable),
        )
        db.add(row)
    else:
        row.business_admin_toggleable = bool(request.business_admin_toggleable)
        row.updated_at = datetime.utcnow()

    await db.commit()

    enabled_business_count, business_count = await _count_effective_enabled_businesses(
        db, parsed_scope, parsed_key, bool(row.enabled)
    )
    cfg = _ai_scope_defaults(parsed_scope).get(parsed_key, {})
    return PlatformAIToggleOut(
        scope=parsed_scope,
        key=parsed_key,
        label=str(cfg.get("label") or parsed_key.replace("_", " ").title()),
        workspace=cfg.get("workspace"),
        enabled=bool(row.enabled),
        is_preview=bool(row.is_preview),
        superadmin_only=bool(row.superadmin_only),
        business_admin_toggleable=bool(row.business_admin_toggleable),
        enabled_business_count=enabled_business_count,
        total_business_count=business_count,
    )


@router.get(
    "/businesses/{business_id}/ai-controls/summary",
    response_model=BusinessAiControlsSummary,
)
async def admin_business_ai_controls_summary(
    business_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    _ = admin
    profile_result = await db.execute(select(BusinessProfile).where(BusinessProfile.id == business_id))
    profile = profile_result.scalar_one_or_none()
    if not profile:
        raise HTTPException(status_code=404, detail="Business profile not found")
    return await _build_business_ai_summary(db, business_id)


@router.get(
    "/businesses/{business_id}/adaptive-execution/lineage",
    response_model=BusinessAdaptiveExecutionLineageOut,
)
async def admin_business_adaptive_execution_lineage(
    business_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    _ = admin
    profile_result = await db.execute(select(BusinessProfile).where(BusinessProfile.id == business_id))
    profile = profile_result.scalar_one_or_none()
    if not profile:
        raise HTTPException(status_code=404, detail="Business profile not found")
    return await _build_business_adaptive_execution_lineage(db, business_id)


@router.put(
    "/businesses/{business_id}/ai-controls/{scope}/{key}/enabled",
    response_model=BusinessAIToggleOut,
)
async def admin_set_business_ai_toggle_enabled(
    business_id: uuid.UUID,
    scope: str,
    key: str,
    request: AdminAiToggleEnabledRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    _ = admin
    parsed_scope = _parse_ai_scope(scope)
    parsed_key = _validate_ai_key(parsed_scope, key)

    profile_result = await db.execute(select(BusinessProfile).where(BusinessProfile.id == business_id))
    profile = profile_result.scalar_one_or_none()
    if not profile:
        raise HTTPException(status_code=404, detail="Business profile not found")

    settings = await _get_or_create_business_settings(db, business_id)
    attr = _ai_scope_business_attr(parsed_scope)
    overrides = _normalize_ai_overrides(getattr(settings, attr, {}), parsed_scope)
    overrides[parsed_key] = bool(request.enabled)
    setattr(settings, attr, overrides)
    if parsed_scope == "worker" and parsed_key in LEGACY_GROWTH_WORKER_FEATURE_KEYS:
        legacy_feature_overrides = getattr(settings, "ai_feature_overrides", {})
        if isinstance(legacy_feature_overrides, dict) and parsed_key in legacy_feature_overrides:
            cleaned_feature_overrides = dict(legacy_feature_overrides)
            cleaned_feature_overrides.pop(parsed_key, None)
            settings.ai_feature_overrides = cleaned_feature_overrides
    settings.updated_at = datetime.utcnow()
    await db.commit()

    platform_settings = await _get_platform_ai_settings_map(db, parsed_scope)
    scope_rows = _compute_business_ai_scope_rows(parsed_scope, overrides, platform_settings)
    row = next((r for r in scope_rows if r["key"] == parsed_key), None)
    if not row:
        raise HTTPException(status_code=500, detail="Failed to resolve AI toggle state")

    return BusinessAIToggleOut(
        scope=parsed_scope,
        key=parsed_key,
        label=str(row["label"]),
        workspace=row.get("workspace"),
        business_enabled=bool(row["business_enabled"]),
        platform_enabled=bool(row["platform_enabled"]),
        effective_enabled=bool(row["effective_enabled"]),
        is_preview=bool(row.get("is_preview", False)),
        superadmin_only=bool(row.get("superadmin_only", False)),
        business_admin_toggleable=bool(row.get("business_admin_toggleable", False)),
    )


@router.post("/businesses/{business_id}/channels/slack/revoke")
async def admin_revoke_slack_workspace(
    business_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    """Superadmin-only: fully revoke a Slack workspace for a business.

    Disables all route links AND marks the channel state as disconnected.
    This is the nuclear option — the business loses all Slack routing.
    """
    _ = admin
    from sqlalchemy import and_

    # Disable all Slack route links for this business
    result = await db.execute(
        select(CommunicationRouteLink).where(
            and_(
                CommunicationRouteLink.provider == "slack",
                CommunicationRouteLink.business_profile_id == business_id,
            )
        )
    )
    links = result.scalars().all()
    team_ids = set()
    for link in links:
        link.enabled = False
        if link.account_id:
            team_ids.add(link.account_id)

    # Mark channel states as disconnected
    for team_id in team_ids:
        await upsert_channel_state_payload(
            db,
            provider="slack",
            account_key=team_id,
            status="disconnected",
            disconnected_at=datetime.utcnow(),
            last_error=None,
        )

    await db.commit()
    return {
        "status": "revoked",
        "business_id": str(business_id),
        "workspaces_revoked": len(team_ids),
        "routes_disabled": len(links),
    }


@router.get("/integrations", response_model=List[AdminConnectionOut])
async def admin_list_integrations(
    status_filter: Optional[str] = Query(None, alias="status"),
    provider: Optional[str] = Query(None),
    business_id: Optional[uuid.UUID] = Query(None),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """List all integrations across all businesses"""
    if provider and _is_deprecated_provider(provider):
        return []

    platform_provider_enabled = await _get_platform_provider_enabled_map(db)
    platform_provider_settings_map = await _get_platform_provider_settings_map(db)

    settings_rows = (
        await db.execute(
            select(
                BusinessSettings.business_profile_id,
                BusinessSettings.integrations_enabled,
                BusinessSettings.integration_provider_overrides,
            )
        )
    ).all()
    business_integrations_enabled = {row[0]: bool(row[1]) for row in settings_rows}
    business_provider_overrides: Dict[uuid.UUID, Dict[str, bool]] = {}
    for row in settings_rows:
        normalized = _normalize_provider_overrides(row[2])
        business_provider_overrides[row[0]] = await _sanitize_legacy_business_provider_overrides(
            db,
            row[0],
            normalized,
        )

    query = select(IntegrationConnection, BusinessProfile.name.label("business_name"), User.email.label("connected_by_email"))\
        .join(BusinessProfile, IntegrationConnection.business_profile_id == BusinessProfile.id)\
        .outerjoin(User, IntegrationConnection.connected_by == User.id)

    if status_filter:
        query = query.where(IntegrationConnection.status == status_filter)
    if provider:
        query = query.where(IntegrationConnection.provider == provider)
    if business_id:
        query = query.where(IntegrationConnection.business_profile_id == business_id)

    query = query.order_by(desc(IntegrationConnection.created_at))

    result = await db.execute(query)
    rows = result.all()

    connection_rows = [
        AdminConnectionOut(
            id=row.IntegrationConnection.id,
            business_profile_id=row.IntegrationConnection.business_profile_id,
            business_name=row.business_name,
            provider=row.IntegrationConnection.provider,
            source=_connection_source(row.IntegrationConnection),
            connection_id=row.IntegrationConnection.connection_id,
            tenant_name=row.IntegrationConnection.tenant_name,
            status=row.IntegrationConnection.status,
            enabled=bool(getattr(row.IntegrationConnection, "enabled", True)),
            business_integrations_enabled=business_integrations_enabled.get(
                row.IntegrationConnection.business_profile_id, True
            ),
            business_provider_enabled=business_provider_overrides.get(
                row.IntegrationConnection.business_profile_id, {}
            ).get(
                row.IntegrationConnection.provider,
                _default_business_provider_enabled(row.IntegrationConnection.provider),
            ),
            platform_provider_enabled=platform_provider_enabled.get(
                row.IntegrationConnection.provider,
                _default_platform_provider_enabled(row.IntegrationConnection.provider),
            ),
            platform_provider_superadmin_only=bool(
                platform_provider_settings_map.get(
                    row.IntegrationConnection.provider,
                    {},
                ).get(
                    "superadmin_only",
                    _default_platform_provider_superadmin_only(row.IntegrationConnection.provider),
                )
            ),
            effective_enabled=(
                bool(getattr(row.IntegrationConnection, "enabled", True))
                and business_integrations_enabled.get(row.IntegrationConnection.business_profile_id, True)
                and business_provider_overrides.get(row.IntegrationConnection.business_profile_id, {}).get(
                    row.IntegrationConnection.provider,
                    _default_business_provider_enabled(row.IntegrationConnection.provider),
                )
                and platform_provider_enabled.get(
                    row.IntegrationConnection.provider,
                    _default_platform_provider_enabled(row.IntegrationConnection.provider),
                )
            ),
            error_message=row.IntegrationConnection.error_message,
            connected_at=row.IntegrationConnection.connected_at,
            last_sync_at=row.IntegrationConnection.last_sync_at,
            connected_by_email=row.connected_by_email
        )
        for row in rows
        if not _is_deprecated_provider(row.IntegrationConnection.provider)
        and _connection_matches_selected_provider_source(row.IntegrationConnection)
    ]

    mcp_query = (
        select(
            EngineeringIntegrationConfig,
            BusinessProfile.name.label("business_name"),
            User.email.label("connected_by_email"),
        )
        .join(BusinessProfile, EngineeringIntegrationConfig.business_profile_id == BusinessProfile.id)
        .outerjoin(User, EngineeringIntegrationConfig.created_by == User.id)
    )
    if provider:
        mcp_query = mcp_query.where(EngineeringIntegrationConfig.provider == provider)
    if business_id:
        mcp_query = mcp_query.where(EngineeringIntegrationConfig.business_profile_id == business_id)
    mcp_query = mcp_query.order_by(desc(EngineeringIntegrationConfig.updated_at))
    mcp_rows = (await db.execute(mcp_query)).all()

    mcp_connections: List[AdminConnectionOut] = []
    for row in mcp_rows:
        cfg = row.EngineeringIntegrationConfig
        if cfg.provider not in MCP_PROVIDER_KEYS:
            continue

        has_credentials = _mcp_has_credentials(cfg.token_encrypted, cfg.config)
        if cfg.last_error:
            status_value = ConnectionStatus.ERROR.value
        elif cfg.enabled and has_credentials:
            status_value = ConnectionStatus.ACTIVE.value
        elif cfg.enabled and not has_credentials:
            status_value = ConnectionStatus.ERROR.value
        else:
            status_value = ConnectionStatus.DISCONNECTED.value

        if status_filter and status_filter != status_value:
            continue

        config = cfg.config if isinstance(cfg.config, dict) else {}
        tenant_name = (
            config.get("tenant_name")
            or config.get("workspace_name")
            or config.get("org_name")
            or config.get("team_name")
        )
        mcp_connections.append(
            AdminConnectionOut(
                id=cfg.id,
                business_profile_id=cfg.business_profile_id,
                business_name=row.business_name,
                provider=cfg.provider,
                source="mcp",
                connection_id=f"mcp:{cfg.provider}:{cfg.business_profile_id}",
                tenant_name=tenant_name,
                status=status_value,
                enabled=bool(cfg.enabled),
                business_integrations_enabled=business_integrations_enabled.get(cfg.business_profile_id, True),
                business_provider_enabled=business_provider_overrides.get(cfg.business_profile_id, {}).get(
                    cfg.provider, _default_business_provider_enabled(cfg.provider)
                ),
                platform_provider_enabled=platform_provider_enabled.get(
                    cfg.provider,
                    _default_platform_provider_enabled(cfg.provider),
                ),
                platform_provider_superadmin_only=bool(
                    platform_provider_settings_map.get(
                        cfg.provider,
                        {},
                    ).get(
                        "superadmin_only",
                        _default_platform_provider_superadmin_only(cfg.provider),
                    )
                ),
                effective_enabled=(
                    bool(cfg.enabled)
                    and business_integrations_enabled.get(cfg.business_profile_id, True)
                    and business_provider_overrides.get(
                        cfg.business_profile_id, {}
                    ).get(cfg.provider, _default_business_provider_enabled(cfg.provider))
                    and platform_provider_enabled.get(
                        cfg.provider,
                        _default_platform_provider_enabled(cfg.provider),
                    )
                ),
                error_message=cfg.last_error,
                connected_at=cfg.created_at,
                last_sync_at=None,
                connected_by_email=row.connected_by_email,
            )
        )

    business_rows_query = select(BusinessProfile.id, BusinessProfile.name)
    if business_id:
        business_rows_query = business_rows_query.where(BusinessProfile.id == business_id)
    business_rows = (await db.execute(business_rows_query)).all()
    business_name_by_id: Dict[uuid.UUID, str] = {row[0]: row[1] for row in business_rows}
    mail_providers_to_check = (
        [provider]
        if provider in MAIL_PROVIDER_KEYS
        else list(MAIL_PROVIDER_KEYS) if provider is None else []
    )
    mail_snapshots = await _fetch_mailcli_connection_snapshots(
        list(business_name_by_id.keys()),
        mail_providers_to_check,
    )

    mail_connections: List[AdminConnectionOut] = []
    for snapshot in mail_snapshots:
        provider_key = str(snapshot.get("provider") or "").strip().lower()
        if provider_key not in MAIL_PROVIDER_KEYS:
            continue
        status_value = str(snapshot.get("status") or "").strip().lower()
        if status_filter and status_filter != status_value:
            continue

        business_profile_id = snapshot.get("business_profile_id")
        if not isinstance(business_profile_id, uuid.UUID):
            continue

        business_enabled = business_integrations_enabled.get(business_profile_id, True)
        provider_enabled_for_business = business_provider_overrides.get(business_profile_id, {}).get(
            provider_key,
            _default_business_provider_enabled(provider_key),
        )
        platform_enabled = platform_provider_enabled.get(
            provider_key,
            _default_platform_provider_enabled(provider_key),
        )
        platform_superadmin_only = bool(
            platform_provider_settings_map.get(
                provider_key,
                {},
            ).get(
                "superadmin_only",
                _default_platform_provider_superadmin_only(provider_key),
            )
        )
        connection_id = f"mail:{provider_key}:{business_profile_id}"
        connected_email = snapshot.get("connected_email")
        mail_connections.append(
            AdminConnectionOut(
                id=uuid.uuid5(uuid.NAMESPACE_URL, connection_id),
                business_profile_id=business_profile_id,
                business_name=business_name_by_id.get(business_profile_id),
                provider=provider_key,
                source="mailcli",
                connection_id=connection_id,
                tenant_name=str(connected_email).strip() if connected_email else None,
                status=status_value,
                enabled=True,
                business_integrations_enabled=business_enabled,
                business_provider_enabled=provider_enabled_for_business,
                platform_provider_enabled=platform_enabled,
                platform_provider_superadmin_only=platform_superadmin_only,
                effective_enabled=(
                    business_enabled
                    and provider_enabled_for_business
                    and platform_enabled
                ),
                error_message=snapshot.get("error_message"),
                connected_at=snapshot.get("connected_at"),
                last_sync_at=snapshot.get("last_sync_at"),
                connected_by_email=str(connected_email).strip() if connected_email else None,
            )
        )

    merged = connection_rows + mcp_connections + mail_connections
    merged.sort(key=lambda c: c.connected_at or datetime.min, reverse=True)
    return merged


@router.get("/integrations/health", response_model=IntegrationHealthSummary)
async def admin_integration_health(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Get health summary of all integrations"""
    by_status: Dict[str, int] = {}
    by_provider = _empty_provider_counts()
    total = 0

    yesterday = datetime.utcnow() - timedelta(days=1)
    stale_connections = 0

    platform_provider_enabled = await _get_platform_provider_enabled_map(db)

    settings_rows = (
        await db.execute(
            select(
                BusinessSettings.business_profile_id,
                BusinessSettings.integrations_enabled,
                BusinessSettings.integration_provider_overrides,
            )
        )
    ).all()
    business_integrations_enabled = {row[0]: bool(row[1]) for row in settings_rows}
    business_provider_overrides: Dict[uuid.UUID, Dict[str, bool]] = {}
    for row in settings_rows:
        normalized = _normalize_provider_overrides(row[2])
        business_provider_overrides[row[0]] = await _sanitize_legacy_business_provider_overrides(
            db,
            row[0],
            normalized,
        )

    nango_rows = (
        await db.execute(
            select(
                IntegrationConnection.provider,
                IntegrationConnection.status,
                IntegrationConnection.enabled,
                IntegrationConnection.business_profile_id,
                IntegrationConnection.last_sync_at,
            )
        )
    ).all()

    for provider, status_value, enabled, business_profile_id, last_sync_at in nango_rows:
        if _is_deprecated_provider(provider):
            continue
        total += 1
        by_provider[provider] = by_provider.get(provider, 0) + 1
        business_enabled = business_integrations_enabled.get(business_profile_id, True)
        provider_enabled_for_business = business_provider_overrides.get(business_profile_id, {}).get(
            provider,
            _default_business_provider_enabled(provider),
        )
        platform_enabled = platform_provider_enabled.get(provider, _default_platform_provider_enabled(provider))
        effective_status = "disabled" if (not enabled or not business_enabled or not provider_enabled_for_business or not platform_enabled) else status_value
        by_status[effective_status] = by_status.get(effective_status, 0) + 1
        if effective_status == ConnectionStatus.ACTIVE.value and last_sync_at and last_sync_at < yesterday:
            stale_connections += 1

    # Include MCP integration providers in overall integration health.
    mcp_rows = (
        await db.execute(
            select(
                EngineeringIntegrationConfig.provider,
                EngineeringIntegrationConfig.enabled,
                EngineeringIntegrationConfig.token_encrypted,
                EngineeringIntegrationConfig.last_error,
                EngineeringIntegrationConfig.config,
                EngineeringIntegrationConfig.updated_at,
                EngineeringIntegrationConfig.business_profile_id,
            )
        )
    ).all()
    mcp_recent_failures = 0
    for provider, enabled, token_encrypted, last_error, config, updated_at, business_profile_id in mcp_rows:
        if _is_deprecated_provider(provider):
            continue
        has_credentials = _mcp_has_credentials(token_encrypted, config)
        is_configured = bool(enabled or has_credentials or last_error)
        if not is_configured:
            continue

        by_provider[provider] = by_provider.get(provider, 0) + 1
        total += 1
        business_enabled = business_integrations_enabled.get(business_profile_id, True)
        provider_enabled_for_business = business_provider_overrides.get(business_profile_id, {}).get(
            provider,
            _default_business_provider_enabled(provider),
        )
        platform_enabled = platform_provider_enabled.get(provider, _default_platform_provider_enabled(provider))
        if not business_enabled:
            by_status["disabled"] = by_status.get("disabled", 0) + 1
        elif not provider_enabled_for_business:
            by_status["disabled"] = by_status.get("disabled", 0) + 1
        elif not platform_enabled:
            by_status["disabled"] = by_status.get("disabled", 0) + 1
        elif not enabled:
            by_status["disabled"] = by_status.get("disabled", 0) + 1
        elif last_error:
            by_status[ConnectionStatus.ERROR.value] = by_status.get(ConnectionStatus.ERROR.value, 0) + 1
            if updated_at and updated_at >= yesterday:
                mcp_recent_failures += 1
        elif has_credentials:
            by_status[ConnectionStatus.ACTIVE.value] = by_status.get(ConnectionStatus.ACTIVE.value, 0) + 1
        elif enabled and not has_credentials:
            by_status[ConnectionStatus.ERROR.value] = by_status.get(ConnectionStatus.ERROR.value, 0) + 1
        else:
            by_status[ConnectionStatus.DISCONNECTED.value] = by_status.get(ConnectionStatus.DISCONNECTED.value, 0) + 1

    business_profile_ids = (await db.execute(select(BusinessProfile.id))).scalars().all()
    mail_snapshots = await _fetch_mailcli_connection_snapshots(
        business_profile_ids,
        list(MAIL_PROVIDER_KEYS),
    )
    for snapshot in mail_snapshots:
        provider = str(snapshot.get("provider") or "").strip().lower()
        if provider not in MAIL_PROVIDER_KEYS or _is_deprecated_provider(provider):
            continue
        status_value = str(snapshot.get("status") or ConnectionStatus.DISCONNECTED.value).strip().lower()
        business_profile_id = snapshot.get("business_profile_id")
        if not isinstance(business_profile_id, uuid.UUID):
            continue

        by_provider[provider] = by_provider.get(provider, 0) + 1
        total += 1
        business_enabled = business_integrations_enabled.get(business_profile_id, True)
        provider_enabled_for_business = business_provider_overrides.get(business_profile_id, {}).get(
            provider,
            _default_business_provider_enabled(provider),
        )
        platform_enabled = platform_provider_enabled.get(provider, _default_platform_provider_enabled(provider))
        effective_status = (
            "disabled"
            if (not business_enabled or not provider_enabled_for_business or not platform_enabled)
            else status_value
        )
        by_status[effective_status] = by_status.get(effective_status, 0) + 1

        last_sync_at = snapshot.get("last_sync_at")
        if (
            effective_status == ConnectionStatus.ACTIVE.value
            and isinstance(last_sync_at, datetime)
            and last_sync_at < yesterday
        ):
            stale_connections += 1

    # Recent failures (last 24h)
    recent_failures = (await db.execute(
        select(func.count(SyncTelemetry.id))
        .join(IntegrationConnection, SyncTelemetry.connection_id == IntegrationConnection.id)
        .where(
            SyncTelemetry.status == SyncStatus.FAILED.value,
            SyncTelemetry.created_at >= yesterday
        )
    )).scalar() or 0
    recent_failures += mcp_recent_failures

    return IntegrationHealthSummary(
        total=total,
        by_status=by_status,
        by_provider=by_provider,
        recent_failures=recent_failures,
        stale_connections=stale_connections
    )


@router.get("/telemetry", response_model=AdminTelemetrySummary)
async def admin_telemetry_dashboard(
    from_date: Optional[datetime] = Query(None),
    to_date: Optional[datetime] = Query(None),
    provider: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Get global sync telemetry dashboard data"""

    # Default to last 7 days
    if not from_date:
        from_date = datetime.utcnow() - timedelta(days=7)
    if not to_date:
        to_date = datetime.utcnow()

    base_query = select(SyncTelemetry).join(
        IntegrationConnection,
        SyncTelemetry.connection_id == IntegrationConnection.id,
    ).where(
        SyncTelemetry.created_at >= from_date,
        SyncTelemetry.created_at <= to_date,
    )

    if provider:
        base_query = base_query.where(IntegrationConnection.provider == provider)

    result = await db.execute(base_query)
    syncs = result.scalars().all()

    total_syncs = len(syncs)
    successful = sum(1 for s in syncs if s.status == SyncStatus.SUCCESS.value)
    success_rate = (successful / total_syncs * 100) if total_syncs > 0 else 0.0

    durations = [s.duration_ms for s in syncs if s.duration_ms]
    avg_duration = sum(durations) / len(durations) if durations else 0.0

    records_synced = sum((s.records_added or 0) + (s.records_updated or 0) for s in syncs)

    # By status
    by_status: Dict[str, int] = {}
    for s in syncs:
        by_status[s.status] = by_status.get(s.status, 0) + 1

    # By provider - need to join with connections
    provider_counts: Dict[str, int] = _empty_provider_counts()
    for s in syncs:
        # Get provider from connection
        conn_result = await db.execute(
            select(IntegrationConnection.provider).where(
                IntegrationConnection.id == s.connection_id,
            )
        )
        prov = conn_result.scalar_one_or_none()
        if prov:
            provider_counts[prov] = provider_counts.get(prov, 0) + 1

    return AdminTelemetrySummary(
        total_syncs=total_syncs,
        success_rate=round(success_rate, 2),
        avg_duration_ms=round(avg_duration, 2),
        records_synced=records_synced,
        by_provider=provider_counts,
        by_status=by_status
    )


@router.get("/telemetry/failures")
async def admin_recent_failures(
    limit: int = Query(20, le=100),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Get recent failed syncs across all businesses"""

    nango_result = await db.execute(
        select(SyncTelemetry, IntegrationConnection.provider, BusinessProfile.name.label("business_name"))
        .join(IntegrationConnection, SyncTelemetry.connection_id == IntegrationConnection.id)
        .join(BusinessProfile, IntegrationConnection.business_profile_id == BusinessProfile.id)
        .where(
            SyncTelemetry.status == SyncStatus.FAILED.value,
        )
        .order_by(desc(SyncTelemetry.created_at))
        .limit(limit)
    )

    nango_failures = [
        {
            "id": str(row.SyncTelemetry.id),
            "business_name": row.business_name,
            "provider": row.provider,
            "sync_type": row.SyncTelemetry.sync_type,
            "error_message": row.SyncTelemetry.error_message,
            "started_at": row.SyncTelemetry.started_at,
            "duration_ms": row.SyncTelemetry.duration_ms
        }
        for row in nango_result.all()
    ]

    mcp_rows = (
        await db.execute(
            select(
                EngineeringIntegrationConfig.id,
                EngineeringIntegrationConfig.provider,
                EngineeringIntegrationConfig.last_error,
                EngineeringIntegrationConfig.updated_at,
                BusinessProfile.name.label("business_name"),
            )
            .join(BusinessProfile, EngineeringIntegrationConfig.business_profile_id == BusinessProfile.id)
            .where(EngineeringIntegrationConfig.last_error.isnot(None))
            .order_by(desc(EngineeringIntegrationConfig.updated_at))
            .limit(limit)
        )
    ).all()

    mcp_failures = [
        {
            "id": str(
                uuid.uuid5(
                    uuid.NAMESPACE_URL,
                    f"mcp-failure:{row.id}:{row.updated_at.isoformat() if row.updated_at else ''}",
                )
            ),
            "business_name": row.business_name,
            "provider": row.provider,
            "sync_type": "mcp-validation",
            "error_message": row.last_error,
            "started_at": row.updated_at,
            "duration_ms": None,
        }
        for row in mcp_rows
    ]

    failures = nango_failures + mcp_failures
    failures.sort(key=lambda f: f.get("started_at") or datetime.min, reverse=True)
    return failures[:limit]


@router.get("/alerts", response_model=List[AdminAlertOut])
async def admin_list_alerts(
    status_filter: Optional[str] = Query(None, alias="status"),
    severity: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Get all alerts across all businesses"""

    query = select(
        IntegrationAlert,
        BusinessProfile.name.label("business_name"),
        IntegrationConnection.provider.label("provider")
    )\
        .join(BusinessProfile, IntegrationAlert.business_profile_id == BusinessProfile.id)\
        .outerjoin(IntegrationConnection, IntegrationAlert.connection_id == IntegrationConnection.id)

    if status_filter:
        query = query.where(IntegrationAlert.status == status_filter)
    if severity:
        query = query.where(IntegrationAlert.severity == severity)

    query = query.order_by(desc(IntegrationAlert.created_at))

    result = await db.execute(query)
    rows = result.all()

    nango_alerts = [
        AdminAlertOut(
            id=row.IntegrationAlert.id,
            business_profile_id=row.IntegrationAlert.business_profile_id,
            business_name=row.business_name,
            connection_id=row.IntegrationAlert.connection_id,
            provider=row.provider,
            alert_type=row.IntegrationAlert.alert_type,
            severity=row.IntegrationAlert.severity,
            title=row.IntegrationAlert.title,
            message=row.IntegrationAlert.message,
            status=row.IntegrationAlert.status,
            created_at=row.IntegrationAlert.created_at
        )
        for row in rows
    ]

    include_mcp_alerts = status_filter in (None, "", AlertStatus.ACTIVE.value)
    mcp_alerts: List[AdminAlertOut] = []
    if include_mcp_alerts:
        mcp_rows = (
            await db.execute(
                select(
                    EngineeringIntegrationConfig.id,
                    EngineeringIntegrationConfig.business_profile_id,
                    EngineeringIntegrationConfig.provider,
                    EngineeringIntegrationConfig.enabled,
                    EngineeringIntegrationConfig.token_encrypted,
                    EngineeringIntegrationConfig.config,
                    EngineeringIntegrationConfig.last_error,
                    EngineeringIntegrationConfig.updated_at,
                    BusinessProfile.name.label("business_name"),
                )
                .join(BusinessProfile, EngineeringIntegrationConfig.business_profile_id == BusinessProfile.id)
                .where(EngineeringIntegrationConfig.last_error.isnot(None))
                .order_by(desc(EngineeringIntegrationConfig.updated_at))
            )
        ).all()

        for row in mcp_rows:
            has_credentials = _mcp_has_credentials(row.token_encrypted, row.config)
            severity_value = (
                AlertSeverity.WARNING.value if (row.enabled and has_credentials) else AlertSeverity.CRITICAL.value
            )
            if severity and severity_value != severity:
                continue

            mcp_alerts.append(
                AdminAlertOut(
                    id=uuid.uuid5(
                        uuid.NAMESPACE_URL,
                        f"mcp-alert:{row.id}:{row.updated_at.isoformat() if row.updated_at else ''}",
                    ),
                    business_profile_id=row.business_profile_id,
                    business_name=row.business_name,
                    connection_id=None,
                    provider=row.provider,
                    alert_type="mcp_validation_failed",
                    severity=severity_value,
                    title=f"{row.provider} integration error",
                    message=row.last_error or "Unknown integration error",
                    status=AlertStatus.ACTIVE.value,
                    created_at=row.updated_at or datetime.utcnow(),
                )
            )

    alerts = nango_alerts + mcp_alerts
    alerts.sort(key=lambda a: a.created_at or datetime.min, reverse=True)
    return alerts


@router.post("/alerts/{alert_id}/resolve")
async def admin_resolve_alert(
    alert_id: uuid.UUID,
    resolution_note: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Resolve an alert as admin"""

    result = await db.execute(select(IntegrationAlert).where(IntegrationAlert.id == alert_id))
    alert = result.scalar_one_or_none()

    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")

    alert.status = AlertStatus.RESOLVED.value
    alert.resolved_at = datetime.utcnow()
    alert.resolved_by = admin.id
    alert.resolution_note = resolution_note

    await db.commit()

    return {"message": "Alert resolved", "alert_id": str(alert_id)}


@router.get("/audit-logs", response_model=List[AdminAuditLogOut])
async def admin_audit_logs(
    business_id: Optional[uuid.UUID] = Query(None),
    user_id: Optional[uuid.UUID] = Query(None),
    action: Optional[str] = Query(None),
    from_date: Optional[datetime] = Query(None),
    to_date: Optional[datetime] = Query(None),
    limit: int = Query(50, le=200),
    offset: int = Query(0),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Get integration audit logs"""

    query = select(
        IntegrationAuditLog,
        BusinessProfile.name.label("business_name"),
        User.email.label("user_email")
    )\
        .join(BusinessProfile, IntegrationAuditLog.business_profile_id == BusinessProfile.id)\
        .outerjoin(User, IntegrationAuditLog.user_id == User.id)

    if business_id:
        query = query.where(IntegrationAuditLog.business_profile_id == business_id)
    if user_id:
        query = query.where(IntegrationAuditLog.user_id == user_id)
    if action:
        query = query.where(IntegrationAuditLog.action == action)
    if from_date:
        query = query.where(IntegrationAuditLog.created_at >= from_date)
    if to_date:
        query = query.where(IntegrationAuditLog.created_at <= to_date)

    query = query.order_by(desc(IntegrationAuditLog.created_at)).offset(offset).limit(limit)

    result = await db.execute(query)
    rows = result.all()

    return [
        AdminAuditLogOut(
            id=row.IntegrationAuditLog.id,
            business_profile_id=row.IntegrationAuditLog.business_profile_id,
            business_name=row.business_name,
            user_email=row.user_email,
            action=row.IntegrationAuditLog.action,
            provider=row.IntegrationAuditLog.provider,
            is_admin_action=row.IntegrationAuditLog.is_admin_action,
            details=row.IntegrationAuditLog.details or {},
            ip_address=row.IntegrationAuditLog.ip_address,
            created_at=row.IntegrationAuditLog.created_at
        )
        for row in rows
    ]


@router.put("/integrations/{connection_id}/enabled", response_model=AdminIntegrationEnabledResponse)
async def admin_set_integration_enabled(
    connection_id: uuid.UUID,
    request: AdminIntegrationEnabledRequest,
    req: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    """Enable/disable a specific integration connection (Nango or MCP)."""
    nango_result = await db.execute(select(IntegrationConnection).where(IntegrationConnection.id == connection_id))
    nango_connection = nango_result.scalar_one_or_none()
    if nango_connection:
        nango_connection.enabled = bool(request.enabled)
        nango_connection.updated_at = datetime.utcnow()
        db.add(
            IntegrationAuditLog(
                business_profile_id=nango_connection.business_profile_id,
                user_id=admin.id,
                action="admin_integration_enabled_toggled",
                provider=nango_connection.provider,
                connection_id=nango_connection.id,
                details={"enabled": bool(request.enabled), "source": _connection_source(nango_connection)},
                ip_address=req.client.host if req.client else None,
                is_admin_action=True,
            )
        )
        await db.commit()
        return AdminIntegrationEnabledResponse(
            id=nango_connection.id,
            source=_connection_source(nango_connection),
            enabled=bool(nango_connection.enabled),
            business_profile_id=nango_connection.business_profile_id,
        )

    mcp_result = await db.execute(
        select(EngineeringIntegrationConfig).where(EngineeringIntegrationConfig.id == connection_id)
    )
    mcp_connection = mcp_result.scalar_one_or_none()
    if mcp_connection:
        mcp_connection.enabled = bool(request.enabled)
        mcp_connection.updated_at = datetime.utcnow()
        db.add(
            IntegrationAuditLog(
                business_profile_id=mcp_connection.business_profile_id,
                user_id=admin.id,
                action="admin_integration_enabled_toggled",
                provider=mcp_connection.provider,
                connection_id=None,
                details={"enabled": bool(request.enabled), "source": "mcp", "config_id": str(mcp_connection.id)},
                ip_address=req.client.host if req.client else None,
                is_admin_action=True,
            )
        )
        await db.commit()
        return AdminIntegrationEnabledResponse(
            id=mcp_connection.id,
            source="mcp",
            enabled=bool(mcp_connection.enabled),
            business_profile_id=mcp_connection.business_profile_id,
        )

    raise HTTPException(status_code=404, detail="Integration connection not found")


@router.put(
    "/businesses/{business_id}/integrations-enabled",
    response_model=AdminBusinessIntegrationsEnabledResponse,
)
async def admin_set_business_integrations_enabled(
    business_id: uuid.UUID,
    request: AdminIntegrationEnabledRequest,
    req: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    """Enable/disable all integrations for a business profile."""
    profile_result = await db.execute(select(BusinessProfile).where(BusinessProfile.id == business_id))
    profile = profile_result.scalar_one_or_none()
    if not profile:
        raise HTTPException(status_code=404, detail="Business profile not found")

    business_settings = await _get_or_create_business_settings(db, business_id)
    business_settings.integrations_enabled = bool(request.enabled)
    business_settings.updated_at = datetime.utcnow()
    db.add(
        IntegrationAuditLog(
            business_profile_id=business_id,
            user_id=admin.id,
            action="admin_business_integrations_toggled",
            provider=None,
            connection_id=None,
            details={"integrations_enabled": bool(request.enabled)},
            ip_address=req.client.host if req.client else None,
            is_admin_action=True,
        )
    )
    await db.commit()
    return AdminBusinessIntegrationsEnabledResponse(
        business_id=business_id,
        integrations_enabled=bool(business_settings.integrations_enabled),
    )


@router.get(
    "/businesses/{business_id}/integrations/providers",
    response_model=List[BusinessProviderToggleOut],
)
async def admin_list_business_provider_toggles(
    business_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    """List per-provider business toggles combined with platform state."""
    profile_result = await db.execute(select(BusinessProfile).where(BusinessProfile.id == business_id))
    profile = profile_result.scalar_one_or_none()
    if not profile:
        raise HTTPException(status_code=404, detail="Business profile not found")

    business_settings = await _get_or_create_business_settings(db, business_id)
    overrides = _normalize_provider_overrides(getattr(business_settings, "integration_provider_overrides", {}))
    overrides = await _sanitize_legacy_business_provider_overrides(db, business_id, overrides)
    platform_enabled = await _get_platform_provider_enabled_map(db)
    platform_settings_map = await _get_platform_provider_settings_map(db)
    provider_keys = await _collect_provider_keys(db)

    rows: List[BusinessProviderToggleOut] = []
    for provider in provider_keys:
        business_enabled = overrides.get(provider, _default_business_provider_enabled(provider))
        platform_flag = platform_enabled.get(provider, _default_platform_provider_enabled(provider))
        platform_settings = platform_settings_map.get(provider, {})
        rows.append(
            BusinessProviderToggleOut(
                provider=provider,
                business_enabled=business_enabled,
                platform_enabled=platform_flag,
                effective_enabled=business_enabled and platform_flag,
                is_preview=bool(
                    platform_settings.get(
                        "is_preview",
                        _default_platform_provider_preview(provider),
                    )
                ),
                superadmin_only=bool(
                    platform_settings.get(
                        "superadmin_only",
                        _default_platform_provider_superadmin_only(provider),
                    )
                ),
            )
        )
    return rows


@router.put(
    "/businesses/{business_id}/integrations/providers/{provider}/enabled",
    response_model=BusinessProviderToggleOut,
)
async def admin_set_business_provider_enabled(
    business_id: uuid.UUID,
    provider: str,
    request: AdminIntegrationEnabledRequest,
    req: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    """Enable/disable one provider for a specific business."""
    provider_keys = await _collect_provider_keys(db)
    if provider not in provider_keys:
        raise HTTPException(status_code=404, detail="Unknown integration provider")

    profile_result = await db.execute(select(BusinessProfile).where(BusinessProfile.id == business_id))
    profile = profile_result.scalar_one_or_none()
    if not profile:
        raise HTTPException(status_code=404, detail="Business profile not found")

    business_settings = await _get_or_create_business_settings(db, business_id)
    overrides = _normalize_provider_overrides(getattr(business_settings, "integration_provider_overrides", {}))
    overrides = await _sanitize_legacy_business_provider_overrides(db, business_id, overrides)
    overrides[provider] = bool(request.enabled)
    business_settings.integration_provider_overrides = overrides
    business_settings.updated_at = datetime.utcnow()

    db.add(
        IntegrationAuditLog(
            business_profile_id=business_id,
            user_id=admin.id,
            action="admin_business_provider_toggled",
            provider=provider,
            connection_id=None,
            details={"enabled": bool(request.enabled), "scope": "business_provider"},
            ip_address=req.client.host if req.client else None,
            is_admin_action=True,
        )
    )
    await db.commit()

    platform_enabled = await _get_platform_provider_enabled_map(db)
    platform_settings_map = await _get_platform_provider_settings_map(db)
    platform_flag = platform_enabled.get(provider, _default_platform_provider_enabled(provider))
    platform_settings = platform_settings_map.get(provider, {})
    return BusinessProviderToggleOut(
        provider=provider,
        business_enabled=overrides.get(provider, _default_business_provider_enabled(provider)),
        platform_enabled=platform_flag,
        effective_enabled=overrides.get(provider, _default_business_provider_enabled(provider)) and platform_flag,
        is_preview=bool(
            platform_settings.get(
                "is_preview",
                _default_platform_provider_preview(provider),
            )
        ),
        superadmin_only=bool(
            platform_settings.get(
                "superadmin_only",
                _default_platform_provider_superadmin_only(provider),
            )
        ),
    )


@router.post("/integrations/{connection_id}/resync")
async def admin_force_resync(
    connection_id: uuid.UUID,
    req: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
    request: Optional[AdminResyncRequest] = None,
):
    """Force resync as admin (with audit logging)"""
    # Handle case where no body is sent
    if request is None:
        request = AdminResyncRequest()

    result = await db.execute(select(IntegrationConnection).where(IntegrationConnection.id == connection_id))
    connection = result.scalar_one_or_none()

    if not connection:
        raise HTTPException(status_code=404, detail="Connection not found")

    if connection.status != ConnectionStatus.ACTIVE.value:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot sync - connection status is {connection.status}"
        )
    if not bool(getattr(connection, "enabled", True)):
        raise HTTPException(status_code=400, detail="Integration is disabled")

    settings_result = await db.execute(
        select(
            BusinessSettings.integrations_enabled,
            BusinessSettings.integration_provider_overrides,
        ).where(
            BusinessSettings.business_profile_id == connection.business_profile_id
        )
    )
    settings_row = settings_result.first()
    business_integrations_enabled = True if settings_row is None else bool(settings_row[0])
    business_provider_overrides = {} if settings_row is None else _normalize_provider_overrides(settings_row[1])
    if settings_row is not None:
        business_provider_overrides = await _sanitize_legacy_business_provider_overrides(
            db,
            connection.business_profile_id,
            business_provider_overrides,
        )
    platform_provider_enabled = await _get_platform_provider_enabled_map(db)

    if not business_integrations_enabled:
        raise HTTPException(status_code=400, detail="Integrations are disabled for this business")
    if not business_provider_overrides.get(
        connection.provider,
        _default_business_provider_enabled(connection.provider),
    ):
        raise HTTPException(status_code=400, detail=f"Provider {connection.provider} is disabled for this business")
    if not platform_provider_enabled.get(
        connection.provider,
        _default_platform_provider_enabled(connection.provider),
    ):
        raise HTTPException(status_code=400, detail=f"Provider {connection.provider} is disabled at platform level")
    source = _connection_source(connection)

    if source == ConnectionSource.PLAID.value:
        db.add(
            IntegrationAuditLog(
                business_profile_id=connection.business_profile_id,
                user_id=admin.id,
                action="admin_resync",
                provider=connection.provider,
                connection_id=connection.id,
                details={"reason": request.reason},
                ip_address=req.client.host if req.client else None,
                is_admin_action=True,
            )
        )
        try:
            result = await sync_plaid_connection_now(
                db,
                connection,
                trigger=SyncTrigger.ADMIN,
                triggered_by_user_id=admin.id,
                sync_type="admin-triggered",
            )
            return {
                "message": "Sync triggered successfully",
                "sync_id": None,
                "tasks_created": int(result.get("tasks_created") or 0),
            }
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            detail = exc.message if hasattr(exc, "message") else str(exc)
            raise HTTPException(
                status_code=int(getattr(exc, "status_code", 500) or 500),
                detail=f"Sync failed: {detail}",
            ) from exc

    # Create telemetry record
    telemetry = SyncTelemetry(
        connection_id=connection.id,
        sync_type="admin-triggered",
        status=SyncStatus.RUNNING.value,
        started_at=datetime.utcnow(),
        triggered_by="admin",
        triggered_by_user_id=admin.id
    )
    db.add(telemetry)

    # Log admin action
    audit_log = IntegrationAuditLog(
        business_profile_id=connection.business_profile_id,
        user_id=admin.id,
        action="admin_resync",
        provider=connection.provider,
        connection_id=connection.id,
        details={"reason": request.reason},
        ip_address=req.client.host if req.client else None,
        is_admin_action=True
    )
    db.add(audit_log)

    try:
        if source == ConnectionSource.ACCOUNTINGCLI.value:
            result = await _accountingcli_post(
                f"/internal/sync/{connection.provider}",
                json_body={
                    "business_profile_id": str(connection.business_profile_id),
                    "user_id": str(connection.connected_by or ""),
                    "sync_types": ["bank-transactions"],
                },
            )
        elif source == ConnectionSource.TRUELAYER.value:
            raise HTTPException(status_code=501, detail="Admin TrueLayer resync should use owner-facing flow")
        else:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Legacy {connection.provider} connections are no longer supported. "
                    "Reconnect using the current accountingcli integration."
                ),
            )

        telemetry.status = SyncStatus.SUCCESS.value
        telemetry.completed_at = datetime.utcnow()
        telemetry.duration_ms = int((telemetry.completed_at - telemetry.started_at).total_seconds() * 1000)

        # Create tasks from bank transactions (matching business owner sync flow)
        tasks_created = 0
        try:
            tasks_created = await create_tasks_from_bank_transactions(db, connection)
            logger.info(f"Admin resync created {tasks_created} tasks from bank transactions for connection {connection_id}")
        except Exception as e:
            logger.warning(f"Admin resync failed to create tasks from bank transactions: {e}")

        connection.last_sync_at = datetime.utcnow()

        await db.commit()

        return {
            "message": "Sync triggered successfully",
            "sync_id": str(telemetry.id),
            "tasks_created": tasks_created
        }

    except httpx.HTTPError as e:
        telemetry.status = SyncStatus.FAILED.value
        telemetry.completed_at = datetime.utcnow()
        telemetry.error_message = str(e)

        await db.commit()

        raise HTTPException(status_code=500, detail=f"Sync failed: {str(e)}")


@router.post("/integrations/{connection_id}/disconnect")
async def admin_force_disconnect(
    connection_id: uuid.UUID,
    reason: str,
    req: Request,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Force disconnect as admin (with audit logging)"""

    result = await db.execute(select(IntegrationConnection).where(IntegrationConnection.id == connection_id))
    connection = result.scalar_one_or_none()

    if not connection:
        raise HTTPException(status_code=404, detail="Connection not found")

    source = _connection_source(connection)
    if source == ConnectionSource.ACCOUNTINGCLI.value:
        try:
            await _accountingcli_post(
                f"/internal/oauth/{connection.provider}/disconnect",
                json_body={
                    "business_profile_id": str(connection.business_profile_id),
                    "user_id": str(connection.connected_by or ""),
                },
            )
        except httpx.HTTPError:
            logger.warning("accountingcli admin disconnect call failed for connection %s", connection_id)

    connection.status = ConnectionStatus.DISCONNECTED.value
    connection.disconnected_at = datetime.utcnow()
    connection.disconnected_by = admin.id

    # Log admin action
    audit_log = IntegrationAuditLog(
        business_profile_id=connection.business_profile_id,
        user_id=admin.id,
        action="admin_disconnect",
        provider=connection.provider,
        connection_id=connection.id,
        details={"reason": reason},
        ip_address=req.client.host if req.client else None,
        is_admin_action=True
    )
    db.add(audit_log)

    await db.commit()

    return {"message": "Integration disconnected by admin"}


# =============================================================================
# ADMIN TASK MANAGEMENT
# =============================================================================

class BulkDeleteTasksRequest(BaseModel):
    """Request for bulk task deletion"""
    task_type: Optional[str] = Field(None, description="Filter by task type (e.g., 'bank_transaction')")
    status_filter: Optional[List[str]] = Field(None, description="Filter by statuses (e.g., ['pending', 'approved'])")
    hard_delete: bool = Field(False, description="If true, permanently delete. If false, soft delete.")
    include_researched: bool = Field(True, description="Include tasks that have been researched (attempt_count > 0)")

class BulkDeleteTasksResponse(BaseModel):
    """Response from bulk task deletion"""
    success: bool
    deleted_count: int
    hard_deleted: bool
    message: str
    business_id: str
    business_name: str


class DeleteSelectedTasksRequest(BaseModel):
    """Request for deleting specific task IDs."""
    task_ids: List[uuid.UUID] = Field(default_factory=list, description="Task IDs to delete")
    hard_delete: bool = Field(False, description="If true, permanently delete. If false, soft delete.")
    cascade: bool = Field(True, description="Delete directly related source/child tasks.")


class DeleteSelectedTasksResponse(BaseModel):
    """Response from selected-task deletion."""
    success: bool
    requested_count: int
    deleted_count: int
    hard_deleted: bool
    message: str
    deleted_task_ids: List[str]
    skipped_task_ids: List[str]
    cascade_deleted_ids: List[str]


class PurgeSoftDeletedTasksResponse(BaseModel):
    """Response from purging soft-deleted tasks"""
    success: bool
    deleted_count: int
    recordings_deleted: int
    traces_deleted: int
    notifications_deleted: int
    message: str
    business_id: str
    business_name: str


def _collect_evidence_document_ids(extracted: Any) -> set[str]:
    """Collect finance document ids referenced in task extracted_data."""
    if not isinstance(extracted, dict):
        return set()

    out: set[str] = set()

    def _push(value: Any) -> None:
        if value is None:
            return
        text = str(value).strip()
        if text:
            out.add(text)

    for key in ("input_document_id", "output_csv_document_id", "output_json_document_id"):
        _push(extracted.get(key))

    evidence = extracted.get("evidence_doc_ids")
    if isinstance(evidence, list):
        for value in evidence:
            _push(value)

    for key in ("matched_invoice", "invoice_details"):
        node = extracted.get(key)
        if not isinstance(node, dict):
            continue
        _push(node.get("document_id"))
        _push(node.get("doc_id"))
        _push(node.get("id"))
        nested = node.get("evidence_doc_ids")
        if isinstance(nested, list):
            for value in nested:
                _push(value)

    return out


def _parse_uuid_safe(value: Any) -> Optional[uuid.UUID]:
    try:
        return uuid.UUID(str(value))
    except Exception:
        return None


async def _cleanup_finance_documents_for_tasks(
    db: AsyncSession,
    *,
    task_ids: List[uuid.UUID],
    business_profile_id: Optional[uuid.UUID],
    prune_orphans: bool = True,
) -> Dict[str, int]:
    from app.models.finance_documents import FinanceDocument

    task_id_set = {task_id for task_id in task_ids if task_id}
    if not task_id_set:
        return {
            "documents_deleted": 0,
            "documents_unlinked": 0,
            "orphan_documents_deleted": 0,
        }

    doc_ids_from_tasks: set[uuid.UUID] = set()

    tasks_res = await db.execute(
        select(Task.id, Task.extracted_data).where(Task.id.in_(task_id_set))
    )
    for _task_id, extracted_data in tasks_res.all():
        for raw_doc_id in _collect_evidence_document_ids(extracted_data):
            parsed = _parse_uuid_safe(raw_doc_id)
            if parsed is not None:
                doc_ids_from_tasks.add(parsed)

    linked_docs_res = await db.execute(
        select(FinanceDocument).where(FinanceDocument.task_id.in_(task_id_set))
    )
    linked_docs = linked_docs_res.scalars().all()
    for doc in linked_docs:
        doc_ids_from_tasks.add(doc.id)

    docs_to_consider: List[FinanceDocument] = list(linked_docs)
    linked_doc_ids = {doc.id for doc in linked_docs}
    remaining_doc_ids = [doc_id for doc_id in doc_ids_from_tasks if doc_id not in linked_doc_ids]
    if remaining_doc_ids:
        docs_res = await db.execute(
            select(FinanceDocument).where(FinanceDocument.id.in_(remaining_doc_ids))
        )
        docs_to_consider.extend(docs_res.scalars().all())

    unique_docs: List[FinanceDocument] = []
    seen_doc_ids: set[uuid.UUID] = set()
    for doc in docs_to_consider:
        if doc.id in seen_doc_ids:
            continue
        seen_doc_ids.add(doc.id)
        unique_docs.append(doc)

    docs_deleted = 0
    docs_unlinked = 0

    for doc in unique_docs:
        doc_id_text = str(doc.id)

        linked_to_other_active_task = False
        if doc.task_id is not None and doc.task_id not in task_id_set:
            other_linked_active_res = await db.execute(
                select(Task.id)
                .where(
                    Task.id == doc.task_id,
                    Task.deleted_at.is_(None),
                )
                .limit(1)
            )
            linked_to_other_active_task = other_linked_active_res.scalar_one_or_none() is not None

        other_ref_res = await db.execute(
            select(Task.id)
            .where(
                Task.id.notin_(task_id_set),
                Task.deleted_at.is_(None),
                cast(Task.extracted_data, String).contains(doc_id_text),
            )
            .limit(1)
        )
        referenced_elsewhere = other_ref_res.scalar_one_or_none() is not None

        if linked_to_other_active_task or referenced_elsewhere:
            if doc.task_id in task_id_set:
                doc.task_id = None
                docs_unlinked += 1
            continue

        deleted = await supabase_storage_service.delete_object(bucket=doc.bucket, key=doc.storage_key)
        if deleted:
            await db.delete(doc)
            docs_deleted += 1
        else:
            logger.warning(
                "Failed to delete finance document object for admin task delete: doc_id=%s bucket=%s key=%s",
                doc_id_text,
                doc.bucket,
                doc.storage_key,
            )
            if doc.task_id in task_id_set:
                doc.task_id = None
                docs_unlinked += 1

    orphan_docs_deleted = 0
    if business_profile_id and prune_orphans:
        orphan_docs_res = await db.execute(
            select(FinanceDocument).where(
                FinanceDocument.business_profile_id == business_profile_id,
                FinanceDocument.task_id.is_(None),
            )
        )
        orphan_docs = orphan_docs_res.scalars().all()
        for doc in orphan_docs:
            doc_id_text = str(doc.id)
            active_ref_res = await db.execute(
                select(Task.id)
                .where(
                    Task.deleted_at.is_(None),
                    cast(Task.extracted_data, String).contains(doc_id_text),
                )
                .limit(1)
            )
            if active_ref_res.scalar_one_or_none() is not None:
                continue

            deleted = await supabase_storage_service.delete_object(bucket=doc.bucket, key=doc.storage_key)
            if deleted:
                await db.delete(doc)
                orphan_docs_deleted += 1
            else:
                logger.warning(
                    "Failed to delete orphan finance document object during admin cleanup: doc_id=%s bucket=%s key=%s",
                    doc_id_text,
                    doc.bucket,
                    doc.storage_key,
                )

    return {
        "documents_deleted": docs_deleted,
        "documents_unlinked": docs_unlinked,
        "orphan_documents_deleted": orphan_docs_deleted,
    }


async def _hard_delete_tasks_with_cleanup(
    db: AsyncSession,
    task_ids: List[uuid.UUID],
    *,
    business_profile_id: Optional[uuid.UUID] = None,
    prune_orphans: bool = True,
) -> Dict[str, int]:
    from app.models.notification import Notification
    from app.models.notification_delivery import NotificationDeliveryAttempt, NotificationOutbox
    from app.models.session import BrowserSession
    from app.models.browser_context import BrowserContextRequest, BrowserContextAuditLog
    from app.models.context import ContextRequest, ContextResponse
    from app.models.finance_documents import IngestionRun

    recordings_deleted = 0
    traces_deleted = 0
    notifications_deleted = 0
    documents_deleted = 0
    documents_unlinked = 0
    orphan_documents_deleted = 0

    if not task_ids:
        return {
            "recordings_deleted": 0,
            "traces_deleted": 0,
            "notifications_deleted": 0,
            "documents_deleted": 0,
            "documents_unlinked": 0,
            "orphan_documents_deleted": 0,
        }

    tasks_with_recordings = await db.execute(
        select(Task.id, Task.session_recording_url)
        .where(and_(Task.id.in_(task_ids), Task.session_recording_url.isnot(None)))
    )
    for task_id_val, _recording_url in tasks_with_recordings.all():
        try:
            if await supabase_storage_service.delete_recording(str(task_id_val)):
                recordings_deleted += 1
        except Exception as e:
            logger.warning(f"Failed to delete recording for task {task_id_val}: {e}")

    if recordings_deleted > 0:
        logger.info(f"Deleted {recordings_deleted} session recordings from storage")

    trace_result = await db.execute(
        AgentChat.__table__.delete()
        .where(AgentChat.task_id.in_(task_ids))
    )
    traces_deleted = trace_result.rowcount or 0
    if traces_deleted > 0:
        logger.info(f"Deleted {traces_deleted} agent chat traces")

    await db.execute(
        BrowserContextAuditLog.__table__.delete()
        .where(BrowserContextAuditLog.task_id.in_(task_ids))
    )
    await db.execute(
        BrowserContextRequest.__table__.delete()
        .where(BrowserContextRequest.task_id.in_(task_ids))
    )
    context_req_ids_result = await db.execute(
        select(ContextRequest.id).where(ContextRequest.task_id.in_(task_ids))
    )
    context_req_ids = [row[0] for row in context_req_ids_result.all()]
    if context_req_ids:
        await db.execute(
            ContextResponse.__table__.delete()
            .where(ContextResponse.request_id.in_(context_req_ids))
        )

    # Notifications may have delivery pipeline rows referencing them. Delete those
    # first to avoid FK violations when purging tasks.
    notif_conditions = [Notification.task_id.in_(task_ids)]
    if context_req_ids:
        notif_conditions.append(Notification.context_request_id.in_(context_req_ids))
    notification_ids_result = await db.execute(
        select(Notification.id).where(or_(*notif_conditions))
    )
    notification_ids = [row[0] for row in notification_ids_result.all()]
    if notification_ids:
        await db.execute(
            NotificationDeliveryAttempt.__table__.delete()
            .where(NotificationDeliveryAttempt.notification_id.in_(notification_ids))
        )
        await db.execute(
            NotificationOutbox.__table__.delete()
            .where(NotificationOutbox.notification_id.in_(notification_ids))
        )
        notif_result = await db.execute(
            Notification.__table__.delete().where(Notification.id.in_(notification_ids))
        )
        notifications_deleted += notif_result.rowcount or 0

    await db.execute(
        ContextRequest.__table__.delete()
        .where(ContextRequest.task_id.in_(task_ids))
    )
    if notifications_deleted > 0:
        logger.info(f"Deleted {notifications_deleted} task notifications")

    await db.execute(
        BrowserSession.__table__.update()
        .where(BrowserSession.task_id.in_(task_ids))
        .values(task_id=None)
    )

    if business_profile_id is not None:
        doc_cleanup = await _cleanup_finance_documents_for_tasks(
            db,
            task_ids=task_ids,
            business_profile_id=business_profile_id,
            prune_orphans=prune_orphans,
        )
        documents_deleted = int(doc_cleanup.get("documents_deleted", 0))
        documents_unlinked = int(doc_cleanup.get("documents_unlinked", 0))
        orphan_documents_deleted = int(doc_cleanup.get("orphan_documents_deleted", 0))

    await db.execute(
        IngestionRun.__table__.delete()
        .where(IngestionRun.task_id.in_(task_ids))
    )
    await db.execute(
        Task.__table__.update()
        .where(Task.source_task_id.in_(task_ids))
        .values(source_task_id=None)
    )
    await db.execute(
        Task.__table__.delete().where(Task.id.in_(task_ids))
    )

    return {
        "recordings_deleted": recordings_deleted,
        "traces_deleted": traces_deleted,
        "notifications_deleted": notifications_deleted,
        "documents_deleted": documents_deleted,
        "documents_unlinked": documents_unlinked,
        "orphan_documents_deleted": orphan_documents_deleted,
    }


@router.delete("/businesses/{business_id}/tasks", response_model=BulkDeleteTasksResponse)
async def admin_bulk_delete_tasks(
    business_id: uuid.UUID,
    request: BulkDeleteTasksRequest = BulkDeleteTasksRequest(),
    req: Request = None,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """
    Bulk delete all tasks for a business profile.

    Admin-only endpoint for cleaning up task data during testing or maintenance.
    Supports filtering by task type and status.
    """
    # Verify business exists
    biz_result = await db.execute(select(BusinessProfile).where(BusinessProfile.id == business_id))
    business = biz_result.scalar_one_or_none()

    if not business:
        raise HTTPException(status_code=404, detail="Business profile not found")

    # Build query for tasks to delete (worker scope)
    query_conditions = [
        Task.business_profile_id == business_id,
        Task.deleted_at.is_(None),
        Task.status != TaskStatus.COMPLETED.value,
        ~and_(
            Task.task_type == TaskType.BANK_TRANSACTION.value,
            Task.status == TaskStatus.COMPLETED.value
        )
    ]

    if request.task_type:
        query_conditions.append(Task.task_type == request.task_type)

    if request.status_filter:
        query_conditions.append(Task.status.in_(request.status_filter))

    if not request.include_researched:
        query_conditions.append(Task.attempt_count == 0)

    # Count tasks to be deleted
    count_result = await db.execute(
        select(func.count(Task.id)).where(and_(*query_conditions))
    )
    task_count = count_result.scalar() or 0

    if task_count == 0:
        return BulkDeleteTasksResponse(
            success=True,
            deleted_count=0,
            hard_deleted=request.hard_delete,
            message="No tasks found matching criteria",
            business_id=str(business_id),
            business_name=business.name
        )

    # Perform deletion
    recordings_deleted = 0
    traces_deleted = 0
    notifications_deleted = 0
    documents_deleted = 0
    documents_unlinked = 0
    orphan_documents_deleted = 0

    task_ids_result = await db.execute(
        select(Task.id).where(and_(*query_conditions))
    )
    task_ids = [row[0] for row in task_ids_result.all()]

    if request.hard_delete:
        cleanup_counts = await _hard_delete_tasks_with_cleanup(
            db,
            task_ids,
            business_profile_id=business_id,
            # Bulk operations can involve many rows; keep request latency bounded.
            # Orphan sweeps are handled by dedicated purge/admin maintenance flows.
            prune_orphans=False,
        )
        recordings_deleted = cleanup_counts["recordings_deleted"]
        traces_deleted = cleanup_counts["traces_deleted"]
        notifications_deleted = cleanup_counts["notifications_deleted"]
        documents_deleted = cleanup_counts.get("documents_deleted", 0)
        documents_unlinked = cleanup_counts.get("documents_unlinked", 0)
        orphan_documents_deleted = cleanup_counts.get("orphan_documents_deleted", 0)
    else:
        doc_cleanup = await _cleanup_finance_documents_for_tasks(
            db,
            task_ids=task_ids,
            business_profile_id=business_id,
            # Keep bulk soft-delete responsive; defer global orphan pruning.
            prune_orphans=False,
        )
        documents_deleted = doc_cleanup["documents_deleted"]
        documents_unlinked = doc_cleanup["documents_unlinked"]
        orphan_documents_deleted = doc_cleanup["orphan_documents_deleted"]

        # Soft delete - set deleted_at
        await db.execute(
            Task.__table__.update()
            .where(and_(*query_conditions))
            .values(deleted_at=datetime.utcnow())
        )

    # Log admin action
    audit_log = IntegrationAuditLog(
        business_profile_id=business_id,
        user_id=admin.id,
        action="admin_bulk_delete_tasks",
        provider=None,
        connection_id=None,
        details={
            "task_type": request.task_type,
            "status_filter": request.status_filter,
            "hard_delete": request.hard_delete,
            "include_researched": request.include_researched,
            "deleted_count": task_count,
            "recordings_deleted": recordings_deleted,
            "traces_deleted": traces_deleted,
            "notifications_deleted": notifications_deleted,
            "documents_deleted": documents_deleted,
            "documents_unlinked": documents_unlinked,
            "orphan_documents_deleted": orphan_documents_deleted,
        },
        ip_address=req.client.host if req and req.client else None,
        is_admin_action=True
    )
    db.add(audit_log)

    await db.commit()

    delete_type = "permanently deleted" if request.hard_delete else "soft deleted"
    cleanup_msg = ""
    if recordings_deleted > 0 or traces_deleted > 0 or notifications_deleted > 0:
        cleanup_msg = f" (cleaned up {recordings_deleted} recordings, {traces_deleted} traces, {notifications_deleted} notifications)"

    return BulkDeleteTasksResponse(
        success=True,
        deleted_count=task_count,
        hard_deleted=request.hard_delete,
        message=f"Successfully {delete_type} {task_count} tasks{cleanup_msg}",
        business_id=str(business_id),
        business_name=business.name
    )


@router.delete("/businesses/{business_id}/tasks/purge-soft-deleted", response_model=PurgeSoftDeletedTasksResponse)
async def admin_purge_soft_deleted_tasks(
    business_id: uuid.UUID,
    req: Request = None,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Permanently purge soft-deleted tasks for a business profile."""
    biz_result = await db.execute(select(BusinessProfile).where(BusinessProfile.id == business_id))
    business = biz_result.scalar_one_or_none()

    if not business:
        raise HTTPException(status_code=404, detail="Business profile not found")

    query_conditions = [
        Task.business_profile_id == business_id,
        Task.deleted_at.isnot(None)
    ]

    count_result = await db.execute(
        select(func.count(Task.id)).where(and_(*query_conditions))
    )
    task_count = count_result.scalar() or 0

    if task_count == 0:
        return PurgeSoftDeletedTasksResponse(
            success=True,
            deleted_count=0,
            recordings_deleted=0,
            traces_deleted=0,
            notifications_deleted=0,
            message="No soft-deleted tasks to purge",
            business_id=str(business_id),
            business_name=business.name
        )

    task_ids_result = await db.execute(
        select(Task.id).where(and_(*query_conditions))
    )
    task_ids = [row[0] for row in task_ids_result.all()]
    cleanup_counts = await _hard_delete_tasks_with_cleanup(
        db,
        task_ids,
        business_profile_id=business_id,
    )
    recordings_deleted = cleanup_counts["recordings_deleted"]
    traces_deleted = cleanup_counts["traces_deleted"]
    notifications_deleted = cleanup_counts["notifications_deleted"]

    audit_log = IntegrationAuditLog(
        business_profile_id=business_id,
        user_id=admin.id,
        action="admin_purge_soft_deleted_tasks",
        provider=None,
        connection_id=None,
        details={
            "deleted_count": task_count,
            "recordings_deleted": recordings_deleted,
            "traces_deleted": traces_deleted,
            "notifications_deleted": notifications_deleted,
            "documents_deleted": cleanup_counts.get("documents_deleted", 0),
            "documents_unlinked": cleanup_counts.get("documents_unlinked", 0),
            "orphan_documents_deleted": cleanup_counts.get("orphan_documents_deleted", 0),
        },
        ip_address=req.client.host if req and req.client else None,
        is_admin_action=True
    )
    db.add(audit_log)

    await db.commit()

    cleanup_msg = ""
    if recordings_deleted > 0 or traces_deleted > 0 or notifications_deleted > 0:
        cleanup_msg = f" (cleaned up {recordings_deleted} recordings, {traces_deleted} traces, {notifications_deleted} notifications)"

    return PurgeSoftDeletedTasksResponse(
        success=True,
        deleted_count=task_count,
        recordings_deleted=recordings_deleted,
        traces_deleted=traces_deleted,
        notifications_deleted=notifications_deleted,
        message=f"Successfully purged {task_count} soft-deleted tasks{cleanup_msg}",
        business_id=str(business_id),
        business_name=business.name
    )


class AdminTaskOut(BaseModel):
    """Task output for admin view"""
    id: str
    task_type: str
    summary: str
    status: str
    confidence_score: Optional[float] = None
    attempt_count: int
    created_at: datetime
    source_status: Optional[str] = None
    last_error: Optional[str] = None
    last_error_trace: Optional[str] = None
    last_error_at: Optional[datetime] = None
    last_error_step: Optional[str] = None
    # Step executor fields (Lightpanda/Chrome)
    executor_type: Optional[str] = None
    execution_timeline: Optional[List[Dict[str, Any]]] = None
    screenshot_urls: Optional[List[str]] = None


@router.get("/businesses/{business_id}/tasks", response_model=List[AdminTaskOut])
async def admin_list_business_tasks(
    business_id: uuid.UUID,
    status_filter: Optional[str] = Query(None, alias="status"),
    limit: int = Query(50, le=200),
    offset: int = Query(0),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """
    List tasks for a business profile with optional filtering.

    Admin-only endpoint to view and manage individual tasks.
    """
    # Verify business exists
    biz_result = await db.execute(select(BusinessProfile).where(BusinessProfile.id == business_id))
    business = biz_result.scalar_one_or_none()

    if not business:
        raise HTTPException(status_code=404, detail="Business profile not found")

    # Build query (worker scope)
    query = select(Task).where(
        Task.business_profile_id == business_id,
        Task.deleted_at.is_(None),
        Task.status != TaskStatus.COMPLETED.value,
        ~and_(
            Task.task_type == TaskType.BANK_TRANSACTION.value,
            Task.status == TaskStatus.COMPLETED.value
        )
    )

    if status_filter:
        query = query.where(Task.status == status_filter)

    query = query.order_by(desc(Task.created_at)).offset(offset).limit(limit)

    result = await db.execute(query)
    tasks = result.scalars().all()

    return [
        AdminTaskOut(
            id=str(t.id),
            task_type=t.task_type,
            summary=t.summary,
            status=t.status,
            confidence_score=t.confidence_score,
            attempt_count=t.attempt_count,
            created_at=t.created_at,
            source_status=t.source_status,
            last_error=t.last_error,
            last_error_trace=t.last_error_trace,
            last_error_at=t.last_error_at,
            last_error_step=t.last_error_step,
        )
        for t in tasks
    ]


@router.post("/businesses/{business_id}/tasks/delete-selected", response_model=DeleteSelectedTasksResponse)
async def admin_delete_selected_tasks(
    business_id: uuid.UUID,
    request: DeleteSelectedTasksRequest,
    req: Request = None,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    """
    Delete a selected set of tasks for a business profile in a single request.

    This endpoint is designed for admin UI multi-select deletion so the client
    does not need to issue one HTTP request per task.
    """
    requested_ids = list(dict.fromkeys(request.task_ids))
    if not requested_ids:
        raise HTTPException(status_code=400, detail="No task IDs provided")

    # Verify business exists
    biz_result = await db.execute(select(BusinessProfile).where(BusinessProfile.id == business_id))
    business = biz_result.scalar_one_or_none()
    if not business:
        raise HTTPException(status_code=404, detail="Business profile not found")

    # Load only tasks eligible for admin worker cleanup scope.
    eligible_result = await db.execute(
        select(Task).where(
            Task.id.in_(requested_ids),
            Task.business_profile_id == business_id,
            Task.deleted_at.is_(None),
            Task.status != TaskStatus.COMPLETED.value,
            ~and_(
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.status == TaskStatus.COMPLETED.value,
            ),
        )
    )
    eligible_tasks = eligible_result.scalars().all()
    eligible_ids: set[uuid.UUID] = {task.id for task in eligible_tasks}

    skipped_task_ids = [str(task_id) for task_id in requested_ids if task_id not in eligible_ids]
    if not eligible_ids:
        return DeleteSelectedTasksResponse(
            success=True,
            requested_count=len(requested_ids),
            deleted_count=0,
            hard_deleted=request.hard_delete,
            message="No eligible tasks found for deletion",
            deleted_task_ids=[],
            skipped_task_ids=skipped_task_ids,
            cascade_deleted_ids=[],
        )

    ids_to_delete: set[uuid.UUID] = set(eligible_ids)
    cascade_deleted_ids: set[str] = set()

    if request.cascade:
        # Reconciliation -> source bank transaction
        source_ids = {
            task.source_task_id
            for task in eligible_tasks
            if task.task_type == TaskType.RECONCILIATION.value and task.source_task_id
        }
        if source_ids:
            source_result = await db.execute(
                select(Task.id).where(
                    Task.id.in_(source_ids),
                    Task.business_profile_id == business_id,
                    Task.deleted_at.is_(None),
                )
            )
            for source_id in source_result.scalars().all():
                if source_id not in ids_to_delete:
                    cascade_deleted_ids.add(str(source_id))
                ids_to_delete.add(source_id)

        # Bank transaction -> child reconciliations
        bank_task_ids = {
            task.id
            for task in eligible_tasks
            if task.task_type == TaskType.BANK_TRANSACTION.value
        }
        if bank_task_ids:
            child_result = await db.execute(
                select(Task.id).where(
                    Task.source_task_id.in_(bank_task_ids),
                    Task.business_profile_id == business_id,
                    Task.deleted_at.is_(None),
                )
            )
            for child_id in child_result.scalars().all():
                if child_id not in ids_to_delete:
                    cascade_deleted_ids.add(str(child_id))
                ids_to_delete.add(child_id)

    task_ids_to_delete = list(ids_to_delete)

    recordings_deleted = 0
    traces_deleted = 0
    notifications_deleted = 0
    documents_deleted = 0
    documents_unlinked = 0
    orphan_documents_deleted = 0

    if request.hard_delete:
        cleanup_counts = await _hard_delete_tasks_with_cleanup(
            db,
            task_ids_to_delete,
            business_profile_id=business_id,
            # Keep selected-delete fast in large batches; orphan pruning is deferred.
            prune_orphans=False,
        )
        recordings_deleted = cleanup_counts["recordings_deleted"]
        traces_deleted = cleanup_counts["traces_deleted"]
        notifications_deleted = cleanup_counts["notifications_deleted"]
        documents_deleted = cleanup_counts.get("documents_deleted", 0)
        documents_unlinked = cleanup_counts.get("documents_unlinked", 0)
        orphan_documents_deleted = cleanup_counts.get("orphan_documents_deleted", 0)
    else:
        doc_cleanup = await _cleanup_finance_documents_for_tasks(
            db,
            task_ids=task_ids_to_delete,
            business_profile_id=business_id,
            # Keep selected soft-delete fast in large batches; orphan pruning is deferred.
            prune_orphans=False,
        )
        documents_deleted = doc_cleanup["documents_deleted"]
        documents_unlinked = doc_cleanup["documents_unlinked"]
        orphan_documents_deleted = doc_cleanup["orphan_documents_deleted"]

        await db.execute(
            Task.__table__.update()
            .where(Task.id.in_(task_ids_to_delete))
            .values(deleted_at=datetime.utcnow())
        )

    audit_log = IntegrationAuditLog(
        business_profile_id=business_id,
        user_id=admin.id,
        action="admin_delete_selected_tasks",
        provider=None,
        connection_id=None,
        details={
            "requested_count": len(requested_ids),
            "eligible_count": len(eligible_ids),
            "deleted_count": len(task_ids_to_delete),
            "hard_delete": request.hard_delete,
            "cascade": request.cascade,
            "cascade_deleted_ids": sorted(cascade_deleted_ids),
            "skipped_task_ids": skipped_task_ids,
            "recordings_deleted": recordings_deleted,
            "traces_deleted": traces_deleted,
            "notifications_deleted": notifications_deleted,
            "documents_deleted": documents_deleted,
            "documents_unlinked": documents_unlinked,
            "orphan_documents_deleted": orphan_documents_deleted,
        },
        ip_address=req.client.host if req and req.client else None,
        is_admin_action=True,
    )
    db.add(audit_log)
    await db.commit()

    delete_type = "permanently deleted" if request.hard_delete else "soft deleted"
    return DeleteSelectedTasksResponse(
        success=True,
        requested_count=len(requested_ids),
        deleted_count=len(task_ids_to_delete),
        hard_deleted=request.hard_delete,
        message=f"Successfully {delete_type} {len(task_ids_to_delete)} tasks",
        deleted_task_ids=[str(task_id) for task_id in task_ids_to_delete],
        skipped_task_ids=skipped_task_ids,
        cascade_deleted_ids=sorted(cascade_deleted_ids),
    )


@router.delete("/businesses/{business_id}/tasks/{task_id}")
async def admin_delete_single_task(
    business_id: uuid.UUID,
    task_id: uuid.UUID,
    hard_delete: bool = Query(False),
    cascade: bool = Query(True, description="Delete related tasks (source bank_transaction or child reconciliation)"),
    req: Request = None,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """
    Delete a single task for a business profile.

    Admin-only endpoint for granular task deletion.
    With cascade=True (default), deleting a reconciliation also deletes its source
    bank_transaction, and deleting a bank_transaction also deletes its child reconciliation.
    """
    # Verify business exists
    biz_result = await db.execute(select(BusinessProfile).where(BusinessProfile.id == business_id))
    business = biz_result.scalar_one_or_none()

    if not business:
        raise HTTPException(status_code=404, detail="Business profile not found")

    # Find the task (worker scope)
    task_result = await db.execute(
        select(Task).where(
            Task.id == task_id,
            Task.business_profile_id == business_id,
            Task.status != TaskStatus.COMPLETED.value,
            ~and_(
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.status == TaskStatus.COMPLETED.value
            )
        )
    )
    task = task_result.scalar_one_or_none()

    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    task_summary = task.summary

    # Collect all task IDs to delete (for cascade)
    task_ids_to_delete = [task_id]
    cascade_deleted = []

    if cascade:
        # If this is a reconciliation task, also delete source bank_transaction
        if task.task_type == TaskType.RECONCILIATION.value and task.source_task_id:
            source_result = await db.execute(
                select(Task).where(Task.id == task.source_task_id)
            )
            source_task = source_result.scalar_one_or_none()
            if source_task:
                task_ids_to_delete.append(source_task.id)
                cascade_deleted.append(str(source_task.id))

        # If this is a bank_transaction, also delete child reconciliation tasks
        if task.task_type == TaskType.BANK_TRANSACTION.value:
            children_result = await db.execute(
                select(Task).where(Task.source_task_id == task_id)
            )
            children = children_result.scalars().all()
            for child in children:
                task_ids_to_delete.append(child.id)
                cascade_deleted.append(str(child.id))

    # Perform deletion for all collected task IDs
    recordings_deleted = 0
    traces_deleted = 0
    notifications_deleted = 0
    documents_deleted = 0
    documents_unlinked = 0
    orphan_documents_deleted = 0

    if hard_delete:
        cleanup_counts = await _hard_delete_tasks_with_cleanup(
            db,
            task_ids_to_delete,
            business_profile_id=business_id,
            # Single-item delete endpoint may be called in bursts from older UIs.
            # Skip global orphan sweep here to keep latency bounded per request.
            prune_orphans=False,
        )
        recordings_deleted = cleanup_counts["recordings_deleted"]
        traces_deleted = cleanup_counts["traces_deleted"]
        notifications_deleted = cleanup_counts["notifications_deleted"]
        documents_deleted = cleanup_counts.get("documents_deleted", 0)
        documents_unlinked = cleanup_counts.get("documents_unlinked", 0)
        orphan_documents_deleted = cleanup_counts.get("orphan_documents_deleted", 0)
    else:
        doc_cleanup = await _cleanup_finance_documents_for_tasks(
            db,
            task_ids=task_ids_to_delete,
            business_profile_id=business_id,
            # Keep single soft-delete fast; orphan cleanup is handled by bulk/purge paths.
            prune_orphans=False,
        )
        documents_deleted = doc_cleanup["documents_deleted"]
        documents_unlinked = doc_cleanup["documents_unlinked"]
        orphan_documents_deleted = doc_cleanup["orphan_documents_deleted"]

        # Soft delete all related tasks
        await db.execute(
            Task.__table__.update()
            .where(Task.id.in_(task_ids_to_delete))
            .values(deleted_at=datetime.utcnow())
        )

    # Log admin action
    audit_log = IntegrationAuditLog(
        business_profile_id=business_id,
        user_id=admin.id,
        action="admin_delete_task",
        provider=None,
        connection_id=None,
        details={
            "task_id": str(task_id),
            "task_summary": task_summary,
            "hard_delete": hard_delete,
            "cascade": cascade,
            "cascade_deleted": cascade_deleted,
            "total_deleted": len(task_ids_to_delete),
            "recordings_deleted": recordings_deleted,
            "traces_deleted": traces_deleted,
            "notifications_deleted": notifications_deleted,
            "documents_deleted": documents_deleted,
            "documents_unlinked": documents_unlinked,
            "orphan_documents_deleted": orphan_documents_deleted,
        },
        ip_address=req.client.host if req and req.client else None,
        is_admin_action=True
    )
    db.add(audit_log)

    await db.commit()

    delete_type = "permanently deleted" if hard_delete else "soft deleted"
    cascade_msg = f" (+ {len(cascade_deleted)} related)" if cascade_deleted else ""
    cleanup_msg = ""
    if recordings_deleted > 0 or traces_deleted > 0 or notifications_deleted > 0:
        cleanup_msg = f", cleaned up {recordings_deleted} recordings, {traces_deleted} traces, {notifications_deleted} notifications"
    return {
        "success": True,
        "message": f"Task {delete_type}{cascade_msg}{cleanup_msg}",
        "task_id": str(task_id),
        "cascade_deleted": cascade_deleted,
        "total_deleted": len(task_ids_to_delete),
        "recordings_deleted": recordings_deleted,
        "traces_deleted": traces_deleted,
        "notifications_deleted": notifications_deleted,
        "documents_deleted": documents_deleted,
        "documents_unlinked": documents_unlinked,
        "orphan_documents_deleted": orphan_documents_deleted,
    }


@router.get("/businesses/{business_id}/tasks/stats")
async def admin_get_business_task_stats(
    business_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """
    Get detailed task statistics for a business profile.

    Useful for admin to understand task distribution before bulk operations.
    """
    # Verify business exists
    biz_result = await db.execute(select(BusinessProfile).where(BusinessProfile.id == business_id))
    business = biz_result.scalar_one_or_none()

    if not business:
        raise HTTPException(status_code=404, detail="Business profile not found")

    completed_source_filter = ~and_(
        Task.task_type == TaskType.BANK_TRANSACTION.value,
        Task.status == TaskStatus.COMPLETED.value
    )

    # Total tasks (excluding soft-deleted and completed bank_transaction sources)
    # Note: We keep completed invoices/expenses (approved) but exclude completed
    # bank_transactions which are source tasks that graduated to reconciliation
    total = (await db.execute(
        select(func.count(Task.id)).where(
            Task.business_profile_id == business_id,
            Task.deleted_at.is_(None),
            completed_source_filter
        )
    )).scalar() or 0

    # By status
    status_result = await db.execute(
        select(Task.status, func.count(Task.id))
        .where(
            Task.business_profile_id == business_id,
            Task.deleted_at.is_(None),
            completed_source_filter
        )
        .group_by(Task.status)
    )
    by_status = {row[0]: row[1] for row in status_result.all()}

    # By task type
    type_result = await db.execute(
        select(Task.task_type, func.count(Task.id))
        .where(
            Task.business_profile_id == business_id,
            Task.deleted_at.is_(None),
            completed_source_filter
        )
        .group_by(Task.task_type)
    )
    by_type = {row[0]: row[1] for row in type_result.all()}

    # Researched tasks (attempt_count > 0)
    researched = (await db.execute(
        select(func.count(Task.id)).where(
            Task.business_profile_id == business_id,
            Task.attempt_count > 0,
            Task.deleted_at.is_(None),
            completed_source_filter
        )
    )).scalar() or 0

    # Soft-deleted tasks (can be restored)
    soft_deleted = (await db.execute(
        select(func.count(Task.id)).where(
            Task.business_profile_id == business_id,
            Task.deleted_at.isnot(None),
            completed_source_filter
        )
    )).scalar() or 0

    # Tasks with session recordings
    with_recordings = (await db.execute(
        select(func.count(Task.id)).where(
            Task.business_profile_id == business_id,
            Task.session_recording_url.isnot(None),
            Task.deleted_at.is_(None),
            completed_source_filter
        )
    )).scalar() or 0

    # By execution mode
    exec_mode_result = await db.execute(
        select(Task.execution_mode, func.count(Task.id))
        .where(
            Task.business_profile_id == business_id,
            Task.deleted_at.is_(None),
            completed_source_filter
        )
        .group_by(Task.execution_mode)
    )
    by_execution_mode = {(row[0] or 'none'): row[1] for row in exec_mode_result.all()}

    return {
        "business_id": str(business_id),
        "business_name": business.name,
        "total_tasks": total,
        "by_status": by_status,
        "by_type": by_type,
        "by_execution_mode": by_execution_mode,
        "researched_count": researched,
        "with_recordings_count": with_recordings,
        "soft_deleted_count": soft_deleted
    }


# =============================================================================
# ADMIN WORKER OVERSIGHT
# =============================================================================

@router.get("/workers/overview", response_model=WorkerOverviewResponse)
async def get_worker_overview(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Get worker diagnostics and per-business execution status for superadmins."""
    if settings.CHOREO_ENABLED:
        from app.services import choreo_worker
        worker_running = choreo_worker.CHOREO_WORKER_RUNNING
        worker_last_tick = choreo_worker.CHOREO_WORKER_HEARTBEAT
        worker_last_error = choreo_worker.CHOREO_WORKER_LAST_ERROR
        if not _role_includes(settings.APP_ROLE, "worker-research"):
            choreo_ok, choreo_error = await _probe_http_health(settings.CHOREO_SERVER_URL)
            worker_running = choreo_ok
            if choreo_ok and worker_last_tick is None:
                worker_last_tick = datetime.utcnow()
            if choreo_ok:
                worker_last_error = None
            if not choreo_ok and not worker_last_error:
                worker_last_error = choreo_error
    else:
        from app.services import worker_executor
        worker_running = worker_executor.WORKER_RUNNING
        worker_last_tick = worker_executor.WORKER_HEARTBEAT
        worker_last_error = worker_executor.WORKER_LAST_ERROR
    worker_services = [
        WorkerServiceStatus(
            name="research",
            running=worker_running,
            last_tick=worker_last_tick,
            last_error=worker_last_error,
        )
    ]

    browser_service_url = settings.RESEARCH_BROWSER_SERVICE_URL.strip() if settings.RESEARCH_BROWSER_SERVICE_URL else None
    browser_service_ok = None
    if browser_service_url:
        health_url = f"{browser_service_url.rstrip('/')}/health"
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                response = await client.get(health_url)
            browser_service_ok = response.status_code == 200
        except httpx.RequestError:
            browser_service_ok = False

    # Overlord worker popover live view is intentionally disabled for now.
    # Task-level live/timeline views remain available in worker/task APIs.
    live_view_enabled = False
    novnc_url = None

    result = await db.execute(select(BusinessProfile).order_by(BusinessProfile.created_at.desc()))
    profiles = result.scalars().all()

    now = datetime.utcnow()
    businesses: List[WorkerBusinessStatus] = []
    settings_result = await db.execute(
        select(BusinessSettings.business_profile_id, BusinessSettings.worker_queue_paused)
    )
    settings_map = {row[0]: row[1] for row in settings_result.all()}

    for profile in profiles:
        owner_result = await db.execute(
            select(User.email)
            .join(ProfileMember)
            .where(ProfileMember.profile_id == profile.id, ProfileMember.role == UserRole.OWNER.value)
            .limit(1)
        )
        owner_email = owner_result.scalar_one_or_none()
        queue_paused = settings_map.get(profile.id, False)

        tasks_runnable = (await db.execute(
            select(func.count(Task.id)).where(
                Task.business_profile_id == profile.id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.status == TaskStatus.PENDING.value,
                Task.attempt_count < Task.max_attempts,
                Task.source_status == SourceStatus.ACTIVE.value,
                Task.deleted_at.is_(None)
            )
        )).scalar() or 0

        tasks_queued = (await db.execute(
            select(func.count(Task.id)).where(
                Task.business_profile_id == profile.id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.status == TaskStatus.PENDING.value,
                Task.confidence_score < LOW_CONFIDENCE_THRESHOLD,
                Task.attempt_count < Task.max_attempts,
                Task.source_status == SourceStatus.ACTIVE.value,
                Task.deleted_at.is_(None)
            )
        )).scalar() or 0

        tasks_executing = (await db.execute(
            select(func.count(Task.id)).where(
                Task.business_profile_id == profile.id,
                Task.status == TaskStatus.LEASED.value,
                Task.deleted_at.is_(None)
            )
        )).scalar() or 0

        tasks_failed = (await db.execute(
            select(func.count(Task.id)).where(
                Task.business_profile_id == profile.id,
                Task.status == TaskStatus.FAILED.value,
                Task.deleted_at.is_(None)
            )
        )).scalar() or 0

        # Successfully researched tasks (attempt_count > 0, completed - NOT executing/failed)
        tasks_researched = (await db.execute(
            select(func.count(Task.id)).where(
                Task.business_profile_id == profile.id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.attempt_count > 0,
                Task.status != TaskStatus.LEASED.value,  # Exclude currently executing
                Task.status != TaskStatus.FAILED.value,  # Exclude failed research
                Task.deleted_at.is_(None)
            )
        )).scalar() or 0

        context_pending = (await db.execute(
            select(func.count(BrowserContextRequest.id)).where(
                BrowserContextRequest.business_profile_id == profile.id,
                BrowserContextRequest.status == BrowserContextRequestStatus.PENDING.value,
                BrowserContextRequest.expires_at > now
            )
        )).scalar() or 0

        context_needs_reauth = (await db.execute(
            select(func.count(BrowserContextRequest.id)).where(
                BrowserContextRequest.business_profile_id == profile.id,
                BrowserContextRequest.status == BrowserContextRequestStatus.NEEDS_REAUTH.value,
                BrowserContextRequest.expires_at > now
            )
        )).scalar() or 0

        last_context_request_at = (await db.execute(
            select(func.max(BrowserContextRequest.created_at)).where(
                BrowserContextRequest.business_profile_id == profile.id
            )
        )).scalar()

        businesses.append(WorkerBusinessStatus(
            business_id=profile.id,
            business_name=profile.name,
            owner_email=owner_email,
            queue_paused=queue_paused,
            tasks_runnable=tasks_runnable,
            tasks_queued=tasks_queued,
            tasks_executing=tasks_executing,
            tasks_failed=tasks_failed,
            tasks_researched=tasks_researched,
            context_pending=context_pending,
            context_needs_reauth=context_needs_reauth,
            last_context_request_at=last_context_request_at
        ))

    return WorkerOverviewResponse(
        worker_running=worker_running,
        worker_last_tick=worker_last_tick,
        worker_last_error=worker_last_error,
        worker_services=worker_services,
        browser_service_url=browser_service_url,
        browser_service_ok=browser_service_ok,
        live_view_enabled=live_view_enabled,
        novnc_url=novnc_url,
        businesses=businesses,
    )


@router.put("/workers/{business_id}/queue-pause", response_model=WorkerQueuePauseResponse)
async def set_worker_queue_pause(
    business_id: uuid.UUID,
    request: WorkerQueuePauseRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Pause or resume the worker task queue for a business profile."""
    profile_result = await db.execute(select(BusinessProfile).where(BusinessProfile.id == business_id))
    profile = profile_result.scalar_one_or_none()
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Business profile not found")

    settings = await _get_or_create_business_settings(db, business_id)

    settings.worker_queue_paused = request.paused
    settings.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(settings)

    return WorkerQueuePauseResponse(
        business_id=business_id,
        queue_paused=settings.worker_queue_paused,
    )


# =============================================================================
# TEST DATA INJECTION
# =============================================================================

class InjectTestTasksRequest(BaseModel):
    count: int = Field(default=3, ge=1, le=10, description="Number of test tasks to inject")


class InjectTestTasksResponse(BaseModel):
    success: bool
    tasks_created: int
    task_ids: List[str]
    message: str


@router.post("/workers/{business_id}/inject-test-tasks", response_model=InjectTestTasksResponse)
async def inject_test_bank_transactions(
    business_id: uuid.UUID,
    request: InjectTestTasksRequest = InjectTestTasksRequest(),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """
    Inject test bank transactions for end-to-end worker testing.

    Creates deterministic bank transaction tasks that can be processed
    by the research worker. Useful for testing the worker flow in Overlord.

    Transactions cycle through: Supabase (£18.56), Figma (£21.60), Enterprise Solutions (£2450).
    """
    # Verify business exists
    profile_result = await db.execute(
        select(BusinessProfile).where(BusinessProfile.id == business_id)
    )
    profile = profile_result.scalar_one_or_none()
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Business profile not found")

    # Ensure test vendors exist in vendor_patterns for fuzzy matching
    test_vendors = {
        "Supabase": {
            "category": "Software",
            "default_account_code": "463",
            "notes": "Database & backend services - monthly subscription"
        },
        "Figma": {
            "category": "Software",
            "default_account_code": "463",
            "notes": "Design collaboration tool - monthly subscription"
        },
        "Enterprise Solutions Ltd": {
            "category": "Professional Services",
            "default_account_code": "6010",
            "notes": "Consulting services"
        },
        "Rondo": {
            "category": "Meals & Entertainment",
            "default_account_code": "455",
            "notes": "Restaurant / food"
        }
    }

    # Merge test vendors into existing vendor_patterns (don't overwrite existing)
    current_patterns = profile.vendor_patterns or {}
    updated = False
    for vendor_name, vendor_data in test_vendors.items():
        if vendor_name not in current_patterns:
            current_patterns[vendor_name] = vendor_data
            updated = True

    if updated:
        profile.vendor_patterns = current_patterns
        await db.flush()  # Persist vendor_patterns update

    # Deterministic test transactions - 3 fixed entries that cycle
    # 2 real vendors (low value) + 2 high-value placeholders
    test_transactions = [
        {
            "contact_name": "Supabase",
            "contact_id": "SUPA001",
            "amount": 18.56,
            "currency": "GBP",
            "description": "Database subscription - monthly",
            "txn_type": "SPEND",
            "category": "Software",
            "date": "2025-12-28T10:00:00",  # 28 Dec - matches real invoice date
        },
        {
            "contact_name": "Anthropic, PBC",
            "contact_id": "ANTHROPIC001",
            "amount": 90.00,
            "currency": "GBP",
            "description": "Claude.ai Max plan subscription",
            "txn_type": "SPEND",
            "category": "Software",
            "date": "2025-12-25T10:00:00",  # 25 Dec - matches real invoice date
        },
        {
            "contact_name": "Apple (LinkedIn Premium)",
            "contact_id": "APPLE-LINKEDIN001",
            "amount": 49.99,
            "currency": "GBP",
            "description": "LinkedIn Premium Business subscription",
            "txn_type": "SPEND",
            "category": "Software",
            "date": "2025-12-25T10:00:00",  # 25 Dec - matches real invoice date
        },
        {
            "contact_name": "Rondo",
            "contact_id": "RONDO001",
            "amount": 10.69,
            "currency": "GBP",
            "description": "Rondo - Oluwatosin Aladenola Dairo",
            "txn_type": "SPEND",
            "category": "Meals & Entertainment",
            "date": "2026-01-21T12:30:00",
            "bank_account": "Revolut GBP Main",
            "card_holder": "Oluwatosin Aladenola Dairo",
            "account_code": "455",
        },
        {
            "contact_name": "Enterprise Solutions Ltd",
            "contact_id": "ENT001",
            "amount": 2450.00,
            "currency": "GBP",
            "description": "Consulting services - Q1 retainer",
            "txn_type": "SPEND",
            "category": "Professional Services",
            "date": "2026-01-05T10:00:00",  # Mid-range test date
        },
    ]

    # Link injected tasks to the active Xero connection when available so
    # ingestion can resolve user-scoped accounting catalogs (account/tax codes).
    active_xero_connection_result = await db.execute(
        select(IntegrationConnection).where(
            IntegrationConnection.business_profile_id == business_id,
            IntegrationConnection.provider == "xero",
            IntegrationConnection.status == ConnectionStatus.ACTIVE.value,
            IntegrationConnection.enabled.is_(True),
        ).order_by(desc(IntegrationConnection.updated_at))
    )
    active_xero_connection = active_xero_connection_result.scalars().first()

    created_tasks = []
    audit_mode_preference = await resolve_audit_mode_for_new_task(db, business_id, "finance")

    for i in range(request.count):
        # Cycle through test transactions deterministically
        txn_data = test_transactions[i % len(test_transactions)]
        contact_name = txn_data["contact_name"]
        contact_id = txn_data["contact_id"]
        amount = txn_data["amount"]
        currency = txn_data["currency"]
        description = txn_data["description"]
        txn_type = txn_data["txn_type"]
        category = txn_data["category"]
        txn_date = txn_data.get("date", datetime.utcnow().isoformat())

        # Synthetic ref for test fixtures. Do not store this as a provider transaction id.
        test_txn_id = f"TEST-{uuid.uuid4().hex[:8].upper()}"
        provider_tx_id = await _match_real_bank_transaction_id(
            business_profile_id=business_id,
            provider="xero",
            owner_user_id=active_xero_connection.connected_by if active_xero_connection else None,
            contact_name=contact_name,
            amount=amount,
            txn_date=txn_date,
        )

        summary = f"Review bank transaction: {currency} {amount:.2f} - {contact_name}"
        if txn_type == "RECEIVE":
            summary = f"Review bank receipt: {currency} {amount:.2f} from {contact_name}"

        # Tasks with card_holder start as NEEDS_CONTEXT (receipt chase flow).
        # Others start as LEASED for normal Choreo ingestion.
        initial_status = (
            TaskStatus.NEEDS_CONTEXT.value
            if txn_data.get("card_holder")
            else TaskStatus.LEASED.value
        )
        task = Task(
            task_type=TaskType.BANK_TRANSACTION.value,
            summary=summary,
            status=initial_status,
            confidence_score=0.1,  # LOW - needs browser agent context
            business_profile_id=business_id,
            source_connection_id=active_xero_connection.id if active_xero_connection else None,
            source_status=SourceStatus.ACTIVE.value,
            audit_mode_preference=audit_mode_preference,
            extracted_data={
                "provider": "xero",
                "transaction_type": txn_type,
                "contact_name": contact_name,
                "contact_id": contact_id,
                "amount": amount,
                "currency": currency,
                "category": category,
                "date": txn_date,
                "description": description,
                "reference": f"TEST-REF-{i+1}",
                "bank_account": txn_data.get("bank_account", "Mettle"),
                "card_holder": txn_data.get("card_holder", ""),
                "assignee": txn_data.get("card_holder", ""),
                "line_items": [
                    {
                        "description": description,
                        "amount": amount,
                        "account_code": txn_data.get("account_code", "463"),
                    }
                ],
                # Suggested/default codes should not be treated as hard constraints.
                "enforce_account_code": False,
                "account_code_source": "admin_test_injection",
                "source": "admin_test_injection",
                "needs_context": True,
                "is_test_data": True,  # Flag as test data
                "synthetic_transaction_ref": test_txn_id,
            }
        )
        if provider_tx_id:
            task.extracted_data["provider_transaction_id"] = provider_tx_id
            task.extracted_data["bank_transaction_id"] = provider_tx_id
            task.extracted_data["xero_transaction_id"] = provider_tx_id
        db.add(task)
        created_tasks.append(task)

    await db.commit()

    # Refresh to get IDs
    task_ids = []
    for task in created_tasks:
        await db.refresh(task)
        task_ids.append(str(task.id))

    # Emit Choreo ingestion events for injected tasks (if Choreo is enabled)
    from app.core.config import settings
    if settings.CHOREO_ENABLED:
        try:
            from app.services.choreo_worker import emit_ingestion_event
            for task in created_tasks:
                await emit_ingestion_event(str(task.id), str(business_id), db=db)
            await db.commit()
            logger.info(f"Sent Choreo ingestion events for {len(created_tasks)} injected test tasks")
        except Exception as e:
            logger.warning(f"Failed to send Choreo ingestion events for injected tasks: {e}")

    return InjectTestTasksResponse(
        success=True,
        tasks_created=len(created_tasks),
        task_ids=task_ids,
        message=f"Successfully injected {len(created_tasks)} test bank transaction(s) for {profile.name}"
    )


# =============================================================================
# INJECT CUSTOM TASK (Manual Task Creation)
# =============================================================================

class LineItem(BaseModel):
    description: str
    amount: float
    account_code: str = "463"
    tax_type: str = "OUTPUT"

class InjectCustomTaskRequest(BaseModel):
    vendor_name: str = Field(..., description="Vendor/Payee name")
    amount: float = Field(..., description="Transaction amount")
    currency: str = Field(default="GBP", description="Currency code")
    transaction_date: str = Field(..., description="Transaction date (ISO format)")
    reference: str = Field(default="", description="Reference number")
    category: str = Field(default="Software", description="Category")
    description: str = Field(default="", description="Description")
    account_code: str = Field(default="463", description="Account code")
    provider_transaction_id: str = Field(default="", description="Optional real provider bank transaction ID")
    line_items: list[LineItem] = Field(default=[], description="Line items for the transaction")
    tags: list[str] = Field(default=[], description="Tags for the task")

class InjectCustomTaskResponse(BaseModel):
    success: bool
    task_id: str
    task_summary: str
    message: str

@router.post("/workers/{business_id}/inject-custom-task", response_model=InjectCustomTaskResponse)
async def inject_custom_bank_transaction(
    business_id: uuid.UUID,
    request: InjectCustomTaskRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    """
    Inject a custom bank transaction task for manual testing.

    Creates a single invoice task with the provided details. Useful for
    testing specific vendor reconciliation scenarios.

    Line items are automatically created from the request, or can be
    specified explicitly. If no line items are provided, a single line
    item is created from the main transaction details.
    """
    # Verify business exists
    profile_result = await db.execute(
        select(BusinessProfile).where(BusinessProfile.id == business_id)
    )
    profile = profile_result.scalar_one_or_none()
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Business profile not found")

    # Synthetic ref for manual fixtures. Do not store this as a provider transaction id unless explicitly supplied.
    transaction_id = f"CUSTOM-{uuid.uuid4().hex[:8].upper()}"
    contact_id = request.vendor_name.upper().replace(" ", "")[:10] + f"-{uuid.uuid4().hex[:4].upper()}"

    # Build line items from request
    line_items = []
    if request.line_items:
        for item in request.line_items:
            line_items.append({
                "description": item.description,
                "amount": item.amount,
                "account_code": item.account_code,
                "tax_type": item.tax_type
            })
    elif request.amount > 0:
        # Create single line item from main transaction
        line_items.append({
            "description": request.description or f"{request.vendor_name} transaction",
            "amount": request.amount,
            "account_code": request.account_code,
            "tax_type": "OUTPUT"
        })

    # Build extracted_data
    extracted_data = {
        "transaction_type": "SPEND",
        "contact_name": request.vendor_name,
        "contact_id": contact_id,
        "amount": request.amount,
        "currency": request.currency,
        "category": request.category,
        "date": request.transaction_date,
        "reference": request.reference,
        "bank_account": "Mettle",
        "line_items": line_items,
        "synthetic_transaction_ref": transaction_id,
        "source": "admin_manual_injection",
        "is_manual_test": True,
        "tags": request.tags,
        "research_results": {
            "overall_confidence": 1.0,
            "invoice_found": True,
            "context_found": False,
            "manual_injection": True,
            "source": "manual_admin_injection"
        }
    }
    provider_transaction_id = str(request.provider_transaction_id or "").strip()
    if provider_transaction_id:
        extracted_data["provider_transaction_id"] = provider_transaction_id
        extracted_data["bank_transaction_id"] = provider_transaction_id
        extracted_data["xero_transaction_id"] = provider_transaction_id

    # Create the task (bank transaction type for direct reconciliation testing)
    audit_mode_preference = await resolve_audit_mode_for_new_task(db, business_id, "finance")
    task = Task(
        task_type=TaskType.BANK_TRANSACTION.value,
        status=TaskStatus.VERIFIED.value,  # Auto-verify for testing
        summary=f"{request.vendor_name} - {request.amount} {request.currency}",
        extracted_data=extracted_data,
        business_profile_id=business_id,
        source_task_id=None,
        confidence_score=1.0,
        audit_mode_preference=audit_mode_preference,
    )
    db.add(task)
    await db.commit()
    await db.refresh(task)

    # Emit Choreo event for the new task
    from app.core.config import settings
    if settings.CHOREO_ENABLED:
        try:
            from app.services.choreo_worker import emit_research_event
            await emit_research_event(str(task.id), str(business_id), db=db)
            logger.info(f"Sent Choreo event for manually injected task {task.id}")
        except Exception as e:
            logger.warning(f"Failed to send Choreo event for injected task: {e}")

    return InjectCustomTaskResponse(
        success=True,
        task_id=str(task.id),
        task_summary=task.summary,
        message=f"Successfully created task for {request.vendor_name} ({request.amount} {request.currency})"
    )


# =============================================================================
# REQUEUE PENDING TASKS (Choreo)
# =============================================================================

class RequeuePendingTasksResponse(BaseModel):
    success: bool
    tasks_requeued: int
    task_ids: List[str]
    message: str


@router.post("/workers/{business_id}/requeue-pending-tasks", response_model=RequeuePendingTasksResponse)
async def requeue_pending_bank_transactions(
    business_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    """
    Re-enqueue low-confidence pending bank transactions for Choreo.

    This forces new runs to be created when previous runs failed due to
    missing handlers or worker downtime.
    """
    # Verify business exists
    profile_result = await db.execute(
        select(BusinessProfile).where(BusinessProfile.id == business_id)
    )
    profile = profile_result.scalar_one_or_none()
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Business profile not found")

    from sqlalchemy import or_

    # Fetch low-confidence tasks that are queued for agent work.
    # In Choreo mode, the queue is:
    #   status='leased' AND lease_id IS NULL
    # We also include legacy pending rows to support older data.
    tasks_result = await db.execute(
        select(Task).where(
            and_(
                Task.business_profile_id == business_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.confidence_score < 50,
                Task.attempt_count < Task.max_attempts,
                Task.deleted_at.is_(None),
                or_(
                    Task.status == TaskStatus.PENDING.value,
                    and_(
                        Task.status == TaskStatus.LEASED.value,
                        Task.lease_id.is_(None),
                    ),
                ),
            )
        )
    )
    tasks = tasks_result.scalars().all()
    if not tasks:
        return RequeuePendingTasksResponse(
            success=True,
            tasks_requeued=0,
            task_ids=[],
            message=f"No pending bank transaction tasks to requeue for {profile.name}",
        )

    task_ids: List[str] = []
    from app.services.choreo_worker import emit_ingestion_event
    for task in tasks:
        task_ids.append(str(task.id))
        await emit_ingestion_event(str(task.id), str(task.business_profile_id), db=db)

    await db.commit()

    return RequeuePendingTasksResponse(
        success=True,
        tasks_requeued=len(task_ids),
        task_ids=task_ids,
        message=f"Requeued {len(task_ids)} pending bank transaction task(s) for {profile.name}",
    )


# =============================================================================


# =============================================================================
# PROMPT MANAGEMENT (Admin)
# =============================================================================

class PromptOut(BaseModel):
    """Prompt output model"""
    id: str
    key: str
    name: str
    content: str
    prompt_type: Optional[str] = None
    variables: Dict[str, Any] = {}
    version: int
    label: Optional[str] = None
    active: bool
    change_notes: Optional[str] = None
    seed_file: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class PromptCreateRequest(BaseModel):
    """Request to create/push a new prompt version"""
    key: str = Field(..., min_length=1, max_length=255)
    content: str = Field(..., min_length=1)
    name: Optional[str] = None
    prompt_type: Optional[str] = None
    variables: Dict[str, Any] = {}
    label: Optional[str] = None
    change_notes: Optional[str] = None


class PromptSyncResponse(BaseModel):
    """Response from prompt sync operation"""
    synced: int
    skipped: int
    failed: int
    prompts: List[Dict[str, Any]]
    errors: List[Dict[str, Any]]
    synced_at: str


class PromptLabelRequest(BaseModel):
    """Request to apply a label to a prompt version"""
    label: str = Field(..., min_length=1, max_length=100)


@router.get("/prompts", response_model=List[PromptOut])
async def admin_list_prompts(
    active_only: bool = Query(True),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """List all prompts (latest version of each)"""
    from app.services.prompt_manager import PromptManager

    manager = PromptManager(db)
    prompts = await manager.get_all_prompts(active_only=active_only)

    return [
        PromptOut(
            id=str(p.id),
            key=p.key,
            name=p.name,
            content=p.content,
            prompt_type=p.prompt_type if p.prompt_type else None,
            variables=p.variables or {},
            version=p.version,
            label=p.label,
            active=p.active,
            change_notes=p.change_notes,
            seed_file=p.seed_file,
            created_at=p.created_at,
            updated_at=p.updated_at
        )
        for p in prompts
    ]


@router.get("/prompts/{key}", response_model=PromptOut)
async def admin_get_prompt(
    key: str,
    label: Optional[str] = Query(None),
    version: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Get a specific prompt by key, optionally by label or version"""
    from app.services.prompt_manager import PromptManager

    manager = PromptManager(db)

    if label or version:
        if label and version:
            raise HTTPException(status_code=400, detail="Cannot specify both label and version")
        prompt = await manager.pull_prompt(key, label=label, version=version)
    else:
        prompt = await manager.load_prompt(key)

    if not prompt:
        raise HTTPException(status_code=404, detail=f"Prompt '{key}' not found")

    return PromptOut(
        id=str(prompt.id),
        key=prompt.key,
        name=prompt.name,
        content=prompt.content,
        prompt_type=prompt.prompt_type if prompt.prompt_type else None,
        variables=prompt.variables or {},
        version=prompt.version,
        label=prompt.label,
        active=prompt.active,
        change_notes=prompt.change_notes,
        seed_file=prompt.seed_file,
        created_at=prompt.created_at,
        updated_at=prompt.updated_at
    )


@router.get("/prompts/{key}/versions", response_model=List[PromptOut])
async def admin_get_prompt_versions(
    key: str,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Get all versions of a prompt"""
    from app.services.prompt_manager import PromptManager

    manager = PromptManager(db)
    versions = await manager.get_versions(key)

    if not versions:
        raise HTTPException(status_code=404, detail=f"No versions found for prompt '{key}'")

    return [
        PromptOut(
            id=str(p.id),
            key=p.key,
            name=p.name,
            content=p.content,
            prompt_type=p.prompt_type if p.prompt_type else None,
            variables=p.variables or {},
            version=p.version,
            label=p.label,
            active=p.active,
            change_notes=p.change_notes,
            seed_file=p.seed_file,
            created_at=p.created_at,
            updated_at=p.updated_at
        )
        for p in versions
    ]


@router.post("/prompts", response_model=PromptOut)
async def admin_create_prompt(
    request: PromptCreateRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Create or push a new version of a prompt"""
    from app.services.prompt_manager import PromptManager
    from app.models.prompt import PromptType

    manager = PromptManager(db)

    prompt_type = None
    if request.prompt_type:
        try:
            prompt_type = PromptType(request.prompt_type)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid prompt_type: {request.prompt_type}")

    prompt = await manager.push_prompt(
        key=request.key,
        content=request.content,
        name=request.name,
        prompt_type=prompt_type,
        variables=request.variables,
        label=request.label,
        change_notes=request.change_notes,
        created_by=admin.id
    )

    return PromptOut(
        id=str(prompt.id),
        key=prompt.key,
        name=prompt.name,
        content=prompt.content,
        prompt_type=prompt.prompt_type if prompt.prompt_type else None,
        variables=prompt.variables or {},
        version=prompt.version,
        label=prompt.label,
        active=prompt.active,
        change_notes=prompt.change_notes,
        seed_file=prompt.seed_file,
        created_at=prompt.created_at,
        updated_at=prompt.updated_at
    )


@router.put("/prompts/{key}/{version}/label")
async def admin_apply_prompt_label(
    key: str,
    version: int,
    request: PromptLabelRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Apply a label (e.g., 'production') to a specific prompt version"""
    from app.services.prompt_manager import PromptManager

    manager = PromptManager(db)

    try:
        prompt = await manager.apply_label(key, version, request.label)
        return {
            "success": True,
            "message": f"Applied label '{request.label}' to {key} v{version}",
            "prompt_id": str(prompt.id)
        }
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/prompts/sync", response_model=PromptSyncResponse)
async def admin_sync_prompts(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Sync all prompts from seed files to database"""
    from app.services.prompt_manager import PromptManager

    manager = PromptManager(db)
    results = await manager.sync_all_prompts()

    return PromptSyncResponse(
        synced=results['synced'],
        skipped=results['skipped'],
        failed=results['failed'],
        prompts=results['prompts'],
        errors=results['errors'],
        synced_at=results['synced_at']
    )


@router.delete("/prompts/{key}/{version}")
async def admin_deactivate_prompt(
    key: str,
    version: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Deactivate (soft-delete) a prompt version"""
    from app.services.prompt_manager import PromptManager

    manager = PromptManager(db)

    try:
        prompt = await manager.deactivate_prompt(key, version)
        return {
            "success": True,
            "message": f"Deactivated {key} v{version}",
            "prompt_id": str(prompt.id)
        }
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


# =============================================================================
# CHAT TRACES (Admin)
# =============================================================================

class ChatTraceOut(BaseModel):
    """Chat trace output model"""
    id: str
    task_id: Optional[str] = None
    durable_session_id: Optional[str] = None
    business_profile_id: Optional[str] = None
    model_name: Optional[str] = None
    model_provider: Optional[str] = None
    title: Optional[str] = None
    context_type: Optional[str] = None
    prompt_key: Optional[str] = None
    prompt_version: Optional[int] = None
    status: str
    error_message: Optional[str] = None
    started_at: datetime
    completed_at: Optional[datetime] = None
    duration_ms: Optional[int] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    created_at: datetime

    class Config:
        from_attributes = True


class ChatMessageOut(BaseModel):
    """Chat message output model"""
    id: str
    chat_id: str
    role: str
    content: Optional[str] = None
    json_response: Optional[Dict[str, Any]] = None
    tool_call_id: Optional[str] = None
    sequence_number: int
    created_at: datetime

    class Config:
        from_attributes = True


class ToolCallOut(BaseModel):
    """Tool call output model"""
    id: str
    message_id: str
    tool_call_id: Optional[str] = None
    name: str
    arguments: Optional[Dict[str, Any]] = None
    output_data: Optional[Dict[str, Any]] = None
    status: str
    error_message: Optional[str] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    duration_ms: Optional[int] = None
    created_at: datetime

    class Config:
        from_attributes = True


class DebugLogOut(BaseModel):
    """Debug log output model"""
    id: str
    chat_id: str
    message_id: Optional[str] = None
    event_type: str
    severity: str
    message: Optional[str] = None
    data: Optional[Dict[str, Any]] = None
    created_at: datetime

    class Config:
        from_attributes = True


class ChatTraceDetailOut(BaseModel):
    """Detailed chat trace with messages and tool calls"""
    trace: ChatTraceOut
    messages: List[ChatMessageOut]
    tool_calls: List[ToolCallOut]
    debug_logs: List[DebugLogOut]


@router.get("/traces", response_model=List[ChatTraceOut])
async def admin_list_traces(
    business_id: Optional[uuid.UUID] = Query(None),
    task_id: Optional[uuid.UUID] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    context_type: Optional[str] = Query(None, description="Filter by exact context type (e.g., growth_radar, growth_agent)"),
    context_type_prefix: Optional[str] = Query(None, description="Filter by context type prefix (e.g., growth_ for all growth traces)"),
    exclude_context_types: Optional[str] = Query(None, description="Comma-separated context types to exclude"),
    model_provider_filter: Optional[str] = Query(None, alias="model_provider", description="Filter by model_provider (e.g., research_worker, bookkeeper_worker)"),
    limit: int = Query(50, le=200),
    offset: int = Query(0),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """List chat traces with optional filters.

    This endpoint combines:
    1. AgentChat records (LLM chat traces)
    2. DurableSessionEvent records (research worker execution traces)

    Categories:
    - Worker Tasks: Business task execution (has task_id, no growth_ prefix)
    - Growth Traces: Admin-level Growth Engine operations

    Growth Engine context types:
    - growth_radar: Demand radar signal capture
    - growth_signal: Signal processing & qualification
    - growth_lead: Lead creation & enrichment
    - growth_agent: AI agent proposed actions
    - growth_playbook: Playbook generation
    - growth_experiment: OASIS simulations
    - growth_llm: Kimi K2 API calls
    """
    from app.models.agent_trace import AgentChat

    combined_traces: List[ChatTraceOut] = []

    # 1. Query AgentChat traces
    agent_query = select(AgentChat).order_by(desc(AgentChat.created_at))
    if business_id:
        agent_query = agent_query.where(AgentChat.business_profile_id == business_id)
    if task_id:
        agent_query = agent_query.where(AgentChat.task_id == task_id)
    if status_filter:
        agent_query = agent_query.where(AgentChat.status == status_filter)
    if context_type:
        agent_query = agent_query.where(AgentChat.context_type == context_type)
    if context_type_prefix:
        agent_query = agent_query.where(AgentChat.context_type.like(f"{context_type_prefix}%"))
    if exclude_context_types:
        excluded = [ct.strip() for ct in exclude_context_types.split(',')]
        agent_query = agent_query.where(
            or_(AgentChat.context_type.is_(None), ~AgentChat.context_type.in_(excluded))
        )
    if model_provider_filter:
        agent_query = agent_query.where(AgentChat.model_provider == model_provider_filter)
    agent_query = agent_query.limit(limit)

    result = await db.execute(agent_query)
    agent_traces = result.scalars().all()

    # Resolve durable session root IDs for agent traces
    task_map: dict[str, Task] = {}
    task_ids = [t.task_id for t in agent_traces if t.task_id]
    if task_ids:
        task_res = await db.execute(select(Task).where(Task.id.in_(task_ids)))
        for task in task_res.scalars().all():
            task_map[str(task.id)] = task

    for t in agent_traces:
        task_summary: Optional[str] = None
        if t.task_id:
            task_obj = task_map.get(str(t.task_id))
            if task_obj is not None:
                task_summary = (task_obj.summary or "").strip() or None

        combined_traces.append(ChatTraceOut(
            id=str(t.id),
            task_id=str(t.task_id) if t.task_id else None,
            durable_session_id=(
                (
                    (task_map.get(str(t.task_id)).extracted_data or {}).get("durable_session", {}).get("session_id")
                    if t.task_id and task_map.get(str(t.task_id)) is not None
                    else None
                )
                or (str(task_map.get(str(t.task_id)).source_task_id) if t.task_id and task_map.get(str(t.task_id)) and task_map.get(str(t.task_id)).source_task_id else None)
                or (str(t.task_id) if t.task_id else None)
            ),
            business_profile_id=str(t.business_profile_id) if t.business_profile_id else None,
            model_name=t.model_name,
            model_provider=t.model_provider,
            # Some durable/worker traces never call set_title(); fall back to task summary to avoid "Untitled".
            title=t.title or task_summary or t.prompt_key or t.context_type,
            context_type=t.context_type,
            prompt_key=t.prompt_key or task_summary,
            prompt_version=t.prompt_version,
            status=t.status,
            error_message=t.error_message,
            started_at=t.started_at,
            completed_at=t.completed_at,
            duration_ms=t.duration_ms,
            input_tokens=t.input_tokens,
            output_tokens=t.output_tokens,
            total_tokens=t.total_tokens,
            created_at=t.created_at
        ))

    # 2. Query DurableSessionEvent traces - ONE TRACE PER TASK (grouped by session_id)
    # Skip DurableSessionEvent traces when filtering by growth context types
    # (growth traces are stored in AgentChat, not DurableSessionEvent)
    from sqlalchemy import func

    session_stats = []

    # Only query DurableSessionEvent if NOT filtering by growth context types
    if not context_type and not context_type_prefix:
        # Get distinct session_ids with their event stats
        session_stats_query = (
            select(
                DurableSessionEvent.session_id,
                func.min(DurableSessionEvent.created_at).label("started_at"),
                func.max(DurableSessionEvent.created_at).label("completed_at"),
                func.count(DurableSessionEvent.id).label("event_count"),
            )
            .group_by(DurableSessionEvent.session_id)
            .order_by(desc(func.max(DurableSessionEvent.created_at)))
        )

        if task_id:
            session_stats_query = session_stats_query.where(DurableSessionEvent.session_id == task_id)

        session_stats_query = session_stats_query.limit(limit)
        session_stats_result = await db.execute(session_stats_query)
        session_stats = session_stats_result.all()

    if session_stats:
        session_ids = [s.session_id for s in session_stats]

        # Map session_ids to tasks
        durable_task_map: dict[str, Task] = {}
        task_res = await db.execute(select(Task).where(Task.id.in_(session_ids)))
        for task in task_res.scalars().all():
            durable_task_map[str(task.id)] = task

        # Filter by business_id
        if business_id:
            session_ids = [
                sid for sid in session_ids
                if durable_task_map.get(str(sid))
                and durable_task_map[str(sid)].business_profile_id == business_id
            ]

        if session_ids:
            # Get key events to determine status/summary
            key_events_query = (
                select(DurableSessionEvent)
                .where(
                    DurableSessionEvent.session_id.in_(session_ids),
                    DurableSessionEvent.event_type.in_([
                        "GRADUATION_COMPLETED", "CONFIDENCE_COMPUTED", "STEP_COMPLETED",
                        "STEP_FAILED", "CONTEXT_NEEDS_REAUTH"
                    ])
                )
                .order_by(DurableSessionEvent.session_id, desc(DurableSessionEvent.created_at))
            )
            key_events_result = await db.execute(key_events_query)
            key_events = key_events_result.scalars().all()

            # Group events by session
            events_by_session: dict[str, list] = {}
            for e in key_events:
                sid = str(e.session_id)
                if sid not in events_by_session:
                    events_by_session[sid] = []
                events_by_session[sid].append(e)

            stats_by_session = {str(s.session_id): s for s in session_stats}

            # Map session_id -> latest durable fork created_by (bookkeeper vs research)
            fork_created_by_by_session: dict[str, Optional[str]] = {}
            try:
                fork_rows = await db.execute(
                    select(DurableSessionFork.session_id, DurableSessionFork.created_by)
                    .where(DurableSessionFork.session_id.in_(session_ids))
                    .distinct(DurableSessionFork.session_id)
                    .order_by(DurableSessionFork.session_id, desc(DurableSessionFork.created_at))
                )
                for sid_val, created_by in fork_rows.all():
                    fork_created_by_by_session[str(sid_val)] = created_by
            except Exception:
                fork_created_by_by_session = {}

            for sid in session_ids:
                sid_str = str(sid)
                task = durable_task_map.get(sid_str)
                stats = stats_by_session.get(sid_str)
                events = events_by_session.get(sid_str, [])

                if not stats:
                    continue

                # Determine status and build title
                status = "completed"
                confidence = None
                error_msg = None
                graduated = False
                steps_completed = 0

                fork_created_by = (fork_created_by_by_session.get(sid_str) or "")
                durable_model_provider = "bookkeeper_worker" if "bookkeeper" in fork_created_by.lower() else "research_worker"
                if model_provider_filter and model_provider_filter != durable_model_provider:
                    continue
                worker_label = "Bookkeeper" if durable_model_provider == "bookkeeper_worker" else "Research"

                for e in events:
                    payload = e.payload or {}
                    if e.event_type == "GRADUATION_COMPLETED":
                        graduated = True
                    elif e.event_type == "CONFIDENCE_COMPUTED":
                        confidence = payload.get("confidence", 0)
                    elif e.event_type == "STEP_COMPLETED":
                        steps_completed += 1
                    elif e.event_type == "STEP_FAILED":
                        status = "failed"
                        error_msg = payload.get("reason", "Step failed")
                    elif e.event_type == "CONTEXT_NEEDS_REAUTH":
                        status = "failed"
                        error_msg = "Re-authentication required"

                # Build title
                if graduated:
                    title = f"{worker_label} → Graduated ({confidence:.0%})" if confidence else f"{worker_label} → Graduated"
                elif status == "failed":
                    title = f"{worker_label} Failed: {error_msg or 'Unknown'}"
                elif steps_completed > 0:
                    title = f"{worker_label}: {steps_completed} steps" + (f" ({confidence:.0%})" if confidence else "")
                else:
                    title = f"{worker_label} in progress..."
                    status = "running"

                # Apply status filter
                if status_filter and status_filter != status:
                    continue

                # Duration
                duration_ms = None
                if stats.started_at and stats.completed_at:
                    duration_ms = int((stats.completed_at - stats.started_at).total_seconds() * 1000)

                combined_traces.append(ChatTraceOut(
                    id=f"durable:{sid_str}",  # Prefix to distinguish from AgentChat
                    task_id=sid_str,
                    durable_session_id=sid_str,
                    business_profile_id=str(task.business_profile_id) if task and task.business_profile_id else None,
                    model_name=None,
                    model_provider=durable_model_provider,
                    title=title,
                    context_type=f"{stats.event_count} events",
                    prompt_key=task.summary if task else None,
                    prompt_version=None,
                    status=status,
                    error_message=error_msg,
                    started_at=stats.started_at,
                    completed_at=stats.completed_at,
                    duration_ms=duration_ms,
                    input_tokens=None,
                    output_tokens=None,
                    total_tokens=None,
                    created_at=stats.completed_at or stats.started_at
                ))

    # Sort and paginate
    combined_traces.sort(key=lambda x: x.created_at, reverse=True)
    return combined_traces[offset:offset + limit]


@router.get("/traces/{chat_id}")
async def admin_get_trace_detail(
    chat_id: str,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Get detailed chat trace with messages, tool calls, and debug logs.

    Supports both:
    - AgentChat traces (UUID format)
    - Durable session traces (format: "durable:{session_id}")
    """
    from app.services.trace_logger import (
        get_chat_trace,
        get_chat_messages,
        get_chat_tool_calls,
        get_chat_debug_logs
    )

    # Handle durable session traces
    if chat_id.startswith("durable:"):
        session_id_str = chat_id.replace("durable:", "")
        try:
            session_id = uuid.UUID(session_id_str)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid session ID format")

        # Get all events for this session
        events_query = (
            select(DurableSessionEvent)
            .where(DurableSessionEvent.session_id == session_id)
            .order_by(DurableSessionEvent.seq.asc())
        )
        events_result = await db.execute(events_query)
        events = events_result.scalars().all()

        if not events:
            raise HTTPException(status_code=404, detail="Durable session not found")

        # Get task info
        task = await db.get(Task, session_id)

        # Calculate stats
        started_at = events[0].created_at if events else None
        completed_at = events[-1].created_at if events else None
        duration_ms = int((completed_at - started_at).total_seconds() * 1000) if started_at and completed_at else None

        # Determine final status
        status = "completed"
        error_msg = None
        confidence = None
        for e in events:
            payload = e.payload or {}
            if e.event_type == "CONFIDENCE_COMPUTED":
                confidence = payload.get("confidence")
            elif e.event_type in ["STEP_FAILED", "SUBSTEP_FAILED"]:
                status = "failed"
                error_msg = payload.get("reason")
            elif e.event_type == "CONTEXT_NEEDS_REAUTH":
                status = "failed"
                error_msg = "Re-authentication required"

        # Determine worker label from latest fork (best-effort)
        worker_label = "Research"
        try:
            fork_res = await db.execute(
                select(DurableSessionFork.created_by)
                .where(DurableSessionFork.session_id == session_id)
                .order_by(desc(DurableSessionFork.created_at))
                .limit(1)
            )
            created_by = fork_res.scalar_one_or_none() or ""
            if "bookkeeper" in str(created_by).lower():
                worker_label = "Bookkeeper"
        except Exception:
            worker_label = "Research"

        # Build title
        graduated = any(e.event_type == "GRADUATION_COMPLETED" for e in events)
        if graduated:
            title = f"{worker_label} → Graduated ({confidence:.0%})" if confidence else f"{worker_label} → Graduated"
        elif status == "failed":
            title = f"{worker_label} Failed: {error_msg or 'Unknown'}"
        else:
            title = f"{worker_label} Execution ({len(events)} events)"

        # Convert events to messages format for UI compatibility
        messages = []
        for e in events:
            payload = e.payload or {}

            # Human-readable event titles
            event_titles = {
                "TASK_LEASED": "Task Acquired by Worker",
                "MODE_SELECTED": f"Mode: {payload.get('mode', 'unknown')}",
                "PLAN_CREATED": "Research Plan Created",
                "CONTEXT_REQUESTED": "Browser Context Requested",
                "CONTEXT_PROVIDED": "Browser Context Received",
                "BROWSER_EXECUTION_STARTED": "Browser Research Started",
                "BROWSER_EXECUTION_COMPLETED": "Browser Research Completed",
                "STEP_STARTED": f"Step Started: {payload.get('step_name', '')}",
                "STEP_COMPLETED": f"Step Completed: {payload.get('step_name', '')}",
                "STEP_FAILED": f"Step Failed: {payload.get('step_name', '')} - {payload.get('reason', '')}",
                "SUBSTEP_STARTED": f"Substep: {payload.get('step_name', '')}/{payload.get('substep', '')}",
                "SUBSTEP_COMPLETED": f"Substep Done: {payload.get('step_name', '')}/{payload.get('substep', '')}",
                "RAW_OUTPUT_CAPTURED": "Output Captured",
                "EXTRACTION_COMPUTED": "Research Results Extracted",
                "CHECKPOINT_CREATED": "Checkpoint Created",
                "CONFIDENCE_COMPUTED": f"Confidence: {payload.get('confidence', 0):.0%}",
                "GRADUATION_ATTEMPTED": "Graduation Started",
                "GRADUATION_COMPLETED": f"Graduated → {payload.get('reconciliation_task_id', '')[:8]}...",
            }

            content = event_titles.get(e.event_type, e.event_type.replace("_", " ").title())

            messages.append(ChatMessageOut(
                id=str(e.id),
                chat_id=session_id_str,
                role="assistant" if "COMPLETED" in e.event_type else "system",
                content=content,
                json_response=payload if payload else None,
                tool_call_id=e.idempotency_key,
                sequence_number=e.seq,
                created_at=e.created_at
            ))

        return ChatTraceDetailOut(
            trace=ChatTraceOut(
                id=chat_id,
                task_id=session_id_str,
                durable_session_id=session_id_str,
                business_profile_id=str(task.business_profile_id) if task and task.business_profile_id else None,
                model_name=None,
                model_provider="research_worker",
                title=title,
                context_type=f"{len(events)} events",
                prompt_key=task.summary if task else None,
                prompt_version=None,
                status=status,
                error_message=error_msg,
                started_at=started_at,
                completed_at=completed_at,
                duration_ms=duration_ms,
                input_tokens=None,
                output_tokens=None,
                total_tokens=None,
                created_at=completed_at or started_at
            ),
            messages=messages,
            tool_calls=[],
            debug_logs=[]
        )

    # Regular AgentChat trace handling
    try:
        chat_uuid = uuid.UUID(chat_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid chat ID format")

    trace = await get_chat_trace(db, chat_uuid)
    if not trace:
        raise HTTPException(status_code=404, detail="Chat trace not found")

    messages = await get_chat_messages(db, chat_uuid)
    tool_calls = await get_chat_tool_calls(db, chat_uuid)
    debug_logs = await get_chat_debug_logs(db, chat_uuid)

    durable_session_id: Optional[str] = None
    if trace.task_id:
        task = await db.get(Task, trace.task_id)
        if task:
            ds_meta = (task.extracted_data or {}).get("durable_session", {}) if isinstance(task.extracted_data, dict) else {}
            durable_session_id = (
                (str(ds_meta.get("session_id")) if ds_meta.get("session_id") else None)
                or (str(task.source_task_id) if task.source_task_id else None)
                or str(task.id)
            )

    return ChatTraceDetailOut(
        trace=ChatTraceOut(
            id=str(trace.id),
            task_id=str(trace.task_id) if trace.task_id else None,
            durable_session_id=durable_session_id,
            business_profile_id=str(trace.business_profile_id) if trace.business_profile_id else None,
            model_name=trace.model_name,
            model_provider=trace.model_provider,
            title=trace.title,
            context_type=trace.context_type,
            prompt_key=trace.prompt_key,
            prompt_version=trace.prompt_version,
            status=trace.status,
            error_message=trace.error_message,
            started_at=trace.started_at,
            completed_at=trace.completed_at,
            duration_ms=trace.duration_ms,
            input_tokens=trace.input_tokens,
            output_tokens=trace.output_tokens,
            total_tokens=trace.total_tokens,
            created_at=trace.created_at
        ),
        messages=[
            ChatMessageOut(
                id=str(m.id),
                chat_id=str(m.chat_id),
                role=m.role.value if hasattr(m.role, 'value') else m.role,
                content=m.content,
                json_response=m.json_response,
                tool_call_id=m.tool_call_id,
                sequence_number=m.sequence_number,
                created_at=m.created_at
            )
            for m in messages
        ],
        tool_calls=[
            ToolCallOut(
                id=str(tc.id),
                message_id=str(tc.message_id),
                tool_call_id=tc.tool_call_id,
                name=tc.name,
                arguments=tc.arguments,
                output_data=tc.output_data,
                status=tc.status.value if hasattr(tc.status, 'value') else tc.status,
                error_message=tc.error_message,
                started_at=tc.started_at,
                completed_at=tc.completed_at,
                duration_ms=tc.duration_ms,
                created_at=tc.created_at
            )
            for tc in tool_calls
        ],
        debug_logs=[
            DebugLogOut(
                id=str(dl.id),
                chat_id=str(dl.chat_id),
                message_id=str(dl.message_id) if dl.message_id else None,
                event_type=dl.event_type,
                severity=dl.severity.value if hasattr(dl.severity, 'value') else dl.severity,
                message=dl.message,
                data=dl.data,
                created_at=dl.created_at
            )
            for dl in debug_logs
        ]
    )


@router.get("/traces/{chat_id}/messages", response_model=List[ChatMessageOut])
async def admin_get_trace_messages(
    chat_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Get messages for a chat trace"""
    from app.services.trace_logger import get_chat_messages

    messages = await get_chat_messages(db, chat_id)

    return [
        ChatMessageOut(
            id=str(m.id),
            chat_id=str(m.chat_id),
            role=m.role.value if hasattr(m.role, 'value') else m.role,
            content=m.content,
            json_response=m.json_response,
            tool_call_id=m.tool_call_id,
            sequence_number=m.sequence_number,
            created_at=m.created_at
        )
        for m in messages
    ]


@router.get("/traces/{chat_id}/tool_calls", response_model=List[ToolCallOut])
async def admin_get_trace_tool_calls(
    chat_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Get tool calls for a chat trace"""
    from app.services.trace_logger import get_chat_tool_calls

    tool_calls = await get_chat_tool_calls(db, chat_id)

    return [
        ToolCallOut(
            id=str(tc.id),
            message_id=str(tc.message_id),
            tool_call_id=tc.tool_call_id,
            name=tc.name,
            arguments=tc.arguments,
            output_data=tc.output_data,
            status=tc.status.value if hasattr(tc.status, 'value') else tc.status,
            error_message=tc.error_message,
            started_at=tc.started_at,
            completed_at=tc.completed_at,
            duration_ms=tc.duration_ms,
            created_at=tc.created_at
        )
        for tc in tool_calls
    ]


@router.get("/traces/{chat_id}/debug_logs", response_model=List[DebugLogOut])
async def admin_get_trace_debug_logs(
    chat_id: uuid.UUID,
    event_type: Optional[str] = Query(None),
    severity: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Get debug logs for a chat trace with optional filters"""
    from app.services.trace_logger import get_chat_debug_logs
    from app.models.agent_trace import DebugSeverity

    severity_enum = None
    if severity:
        try:
            severity_enum = DebugSeverity(severity)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid severity: {severity}")

    debug_logs = await get_chat_debug_logs(db, chat_id, event_type=event_type, severity=severity_enum)

    return [
        DebugLogOut(
            id=str(dl.id),
            chat_id=str(dl.chat_id),
            message_id=str(dl.message_id) if dl.message_id else None,
            event_type=dl.event_type,
            severity=dl.severity.value if hasattr(dl.severity, 'value') else dl.severity,
            message=dl.message,
            data=dl.data,
            created_at=dl.created_at
        )
        for dl in debug_logs
    ]


@router.get("/traces/task/{task_id}", response_model=List[ChatTraceOut])
async def admin_get_task_traces(
    task_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only)
):
    """Get all chat traces for a specific task"""
    from app.services.trace_logger import get_task_traces

    traces = await get_task_traces(db, task_id)

    return [
        ChatTraceOut(
            id=str(t.id),
            task_id=str(t.task_id) if t.task_id else None,
            business_profile_id=str(t.business_profile_id) if t.business_profile_id else None,
            model_name=t.model_name,
            model_provider=t.model_provider,
            title=t.title,
            context_type=t.context_type,
            prompt_key=t.prompt_key,
            prompt_version=t.prompt_version,
            status=t.status,
            error_message=t.error_message,
            started_at=t.started_at,
            completed_at=t.completed_at,
            duration_ms=t.duration_ms,
            input_tokens=t.input_tokens,
            output_tokens=t.output_tokens,
            total_tokens=t.total_tokens,
            created_at=t.created_at
        )
        for t in traces
    ]


# =============================================================================
# DURABLE SESSIONS (forks + events)
# =============================================================================


class DurableSessionForkOut(BaseModel):
    id: str
    session_id: str
    parent_fork_id: Optional[str] = None
    created_at: datetime
    created_by: Optional[str] = None
    reason: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None
    last_seq: int


class DurableSessionEventOut(BaseModel):
    id: str
    session_id: str
    fork_id: str
    seq: int
    event_type: str
    actor_type: Optional[str] = None
    actor_id: Optional[str] = None
    idempotency_key: Optional[str] = None
    txid: Optional[str] = None
    payload: Optional[Dict[str, Any]] = None
    created_at: datetime


@router.get("/durable-sessions/{session_id}/forks", response_model=List[DurableSessionForkOut])
async def admin_list_durable_session_forks(
    session_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    query = (
        select(DurableSessionFork)
        .where(DurableSessionFork.session_id == session_id)
        .order_by(desc(DurableSessionFork.created_at))
    )
    res = await db.execute(query)
    forks = res.scalars().all()
    return [
        DurableSessionForkOut(
            id=str(f.id),
            session_id=str(f.session_id),
            parent_fork_id=str(f.parent_fork_id) if f.parent_fork_id else None,
            created_at=f.created_at,
            created_by=f.created_by,
            reason=f.reason,
            metadata=f.metadata_,
            last_seq=int(f.last_seq or 0),
        )
        for f in forks
    ]


@router.get("/durable-sessions/{session_id}/events", response_model=List[DurableSessionEventOut])
async def admin_list_durable_session_events(
    session_id: uuid.UUID,
    fork_id: Optional[uuid.UUID] = Query(None),
    limit: int = Query(200, le=1000),
    offset: int = Query(0),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(superadmin_only),
):
    query = select(DurableSessionEvent).where(DurableSessionEvent.session_id == session_id)
    if fork_id:
        query = query.where(DurableSessionEvent.fork_id == fork_id)
    query = query.order_by(desc(DurableSessionEvent.created_at)).offset(offset).limit(limit)
    res = await db.execute(query)
    events = res.scalars().all()
    return [
        DurableSessionEventOut(
            id=str(e.id),
            session_id=str(e.session_id),
            fork_id=str(e.fork_id),
            seq=int(e.seq),
            event_type=e.event_type,
            actor_type=e.actor_type,
            actor_id=e.actor_id,
            idempotency_key=e.idempotency_key,
            txid=e.txid,
            payload=e.payload,
            created_at=e.created_at,
        )
        for e in events
    ]
