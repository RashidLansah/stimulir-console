from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.integration import ConnectionSource, ConnectionStatus, IntegrationConnection
from app.models.tool_connections import AccountingToolConnection, MailToolConnection


AUTH_ERROR_MARKERS = (
    "invalid_grant",
    "invalid_client",
    "unauthorized",
    "forbidden",
    "reauth",
    "refresh token",
    "failed to refresh",
    "connect/token",
)


@dataclass
class ToolConnectionStatus:
    status: str
    owner_user_id: str | None = None
    tenant_id: str | None = None
    tenant_name: str | None = None
    connected_email: str | None = None
    scopes: list[str] | None = None
    access_token_expires_at: datetime | None = None
    refresh_token_expires_at: datetime | None = None
    last_refresh_attempt_at: datetime | None = None
    last_refresh_succeeded_at: datetime | None = None
    last_error: str | None = None


def _to_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(float(value), tz=timezone.utc)
    if isinstance(value, str) and value.strip():
        text = value.strip()
        if text.isdigit():
            return datetime.fromtimestamp(float(text), tz=timezone.utc)
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except Exception:
            return None
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)
    return None


def _requires_reauth(metadata: dict[str, Any] | None) -> bool:
    meta = dict(metadata or {})
    oauth_status = str(meta.get("oauth_status") or "").strip().lower()
    if oauth_status in {"reauth_required", "needs_reauth", "expired", "unauthorized"}:
        return True
    error_text = str(meta.get("last_refresh_error") or meta.get("last_error") or "").strip().lower()
    if not error_text:
        return False
    return any(marker in error_text for marker in AUTH_ERROR_MARKERS)


def _status_from_accounting(row: AccountingToolConnection | None) -> ToolConnectionStatus:
    if row is None:
        return ToolConnectionStatus(status="not_connected")
    metadata = dict(row.metadata_json or {})
    scopes = metadata.get("scopes")
    return ToolConnectionStatus(
        status="reauth_required" if _requires_reauth(metadata) else "connected",
        owner_user_id=str(row.user_id),
        tenant_id=str(row.tenant_id or "").strip() or None,
        tenant_name=str(row.tenant_name or "").strip() or None,
        scopes=[str(item).strip() for item in scopes if str(item).strip()] if isinstance(scopes, list) else None,
        access_token_expires_at=_to_datetime(metadata.get("access_token_expires_at")),
        refresh_token_expires_at=_to_datetime(metadata.get("refresh_token_expires_at")),
        last_refresh_attempt_at=_to_datetime(metadata.get("last_refresh_attempt_at")),
        last_refresh_succeeded_at=_to_datetime(metadata.get("last_refresh_succeeded_at")),
        last_error=str(metadata.get("last_error") or "").strip() or None,
    )


def _status_from_mail(row: MailToolConnection | None) -> ToolConnectionStatus:
    if row is None:
        return ToolConnectionStatus(status="not_connected")
    metadata = dict(row.metadata_json or {})
    return ToolConnectionStatus(
        status="reauth_required" if _requires_reauth(metadata) else "connected",
        owner_user_id=str(row.user_id),
        connected_email=str(row.connected_email or "").strip() or None,
        access_token_expires_at=_to_datetime(metadata.get("access_token_expires_at")),
        refresh_token_expires_at=_to_datetime(metadata.get("refresh_token_expires_at")),
        last_refresh_attempt_at=_to_datetime(metadata.get("last_refresh_attempt_at")),
        last_refresh_succeeded_at=_to_datetime(metadata.get("last_refresh_succeeded_at")),
        last_error=str(metadata.get("last_error") or "").strip() or None,
    )


async def load_accounting_tool_connection_status(
    db: AsyncSession,
    *,
    business_profile_id: UUID | str,
    provider: str,
    owner_user_id: UUID | str | None,
) -> ToolConnectionStatus:
    if owner_user_id is None:
        return ToolConnectionStatus(status="not_connected")
    result = await db.execute(
        select(AccountingToolConnection).where(
            AccountingToolConnection.business_profile_id == str(business_profile_id),
            AccountingToolConnection.provider == str(provider).strip().lower(),
            AccountingToolConnection.user_id == str(owner_user_id),
        )
    )
    return _status_from_accounting(result.scalar_one_or_none())


async def load_mail_tool_connection_status(
    db: AsyncSession,
    *,
    business_profile_id: UUID | str,
    provider: str,
    owner_user_id: UUID | str | None,
) -> ToolConnectionStatus:
    if owner_user_id is None:
        return ToolConnectionStatus(status="not_connected")
    result = await db.execute(
        select(MailToolConnection).where(
            MailToolConnection.business_profile_id == str(business_profile_id),
            MailToolConnection.provider == str(provider).strip().lower(),
            MailToolConnection.user_id == str(owner_user_id),
        )
    )
    return _status_from_mail(result.scalar_one_or_none())


def _projection_status(tool_status: ToolConnectionStatus) -> str:
    if tool_status.status == "connected":
        return ConnectionStatus.ACTIVE.value
    if tool_status.status == "not_connected":
        return ConnectionStatus.DISCONNECTED.value
    return ConnectionStatus.EXPIRED.value


async def sync_accounting_projection_from_tool_truth(
    db: AsyncSession,
    *,
    business_profile_id: UUID | str,
    provider: str,
    owner_user_id: UUID | str | None,
) -> ToolConnectionStatus:
    tool_status = await load_accounting_tool_connection_status(
        db,
        business_profile_id=business_profile_id,
        provider=provider,
        owner_user_id=owner_user_id,
    )
    if owner_user_id is None:
        return tool_status

    result = await db.execute(
        select(IntegrationConnection).where(
            and_(
                IntegrationConnection.business_profile_id == UUID(str(business_profile_id)),
                IntegrationConnection.provider == str(provider).strip().lower(),
                IntegrationConnection.connected_by == UUID(str(owner_user_id)),
            )
        )
    )
    rows = result.scalars().all()
    if not rows:
        return tool_status

    projection_status = _projection_status(tool_status)
    now = datetime.utcnow()
    changed = False
    for row in rows:
        if row.source != ConnectionSource.ACCOUNTINGCLI.value:
            continue
        if row.status == ConnectionStatus.DISCONNECTED.value:
            continue
        if row.status != projection_status:
            row.status = projection_status
            changed = True
        if row.tenant_id != tool_status.tenant_id:
            row.tenant_id = tool_status.tenant_id
            changed = True
        if row.tenant_name != tool_status.tenant_name:
            row.tenant_name = tool_status.tenant_name
            changed = True
        new_error = tool_status.last_error if tool_status.status != "connected" else None
        if (row.error_message or None) != new_error:
            row.error_message = new_error
            changed = True
        if changed:
            row.updated_at = now
    if changed:
        await db.commit()
    return tool_status
