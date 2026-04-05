from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.communication import CommunicationChannelState, CommunicationRouteLink
from app.models.task import BusinessProfile
from app.services.integration_crypto import decrypt_secret, encrypt_secret

_UNSET = object()  # Sentinel for "parameter not passed"


@dataclass
class ResolvedCommunicationRoute:
    business_profile_id: str | None = None
    user_id: str | None = None
    agent_id: str | None = None
    route_link_id: str | None = None
    score: int = 0


@dataclass
class WorkspaceInstallationSummary:
    provider: str
    account_id: str
    business_profile_id: str
    team_name: str | None = None
    connected_identity: str | None = None
    status: str = "disconnected"
    linked_at: datetime | None = None
    metadata: dict[str, Any] | None = None
    ownership_scope: str = "workspace"
    user_id: str | None = None
    connected_by_email: str | None = None


_ONBOARDING_TOKEN_RE = re.compile(
    r"\bbp(?:[_:-])?([0-9a-fA-F]{32}|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})\b"
)


def _normalize_token(value: str | None) -> str | None:
    raw = str(value or "").strip().lower()
    return raw or None


def _route_score(link: CommunicationRouteLink) -> int:
    score = int(link.priority or 0) * 100
    if link.account_id:
        score += 3
    if link.peer_id:
        score += 4
    if link.thread_id:
        score += 5
    return score


def _route_matches(
    link: CommunicationRouteLink,
    *,
    provider: str,
    account_id: str | None,
    peer_id: str | None,
    thread_id: str | None,
) -> bool:
    if _normalize_token(link.provider) != provider:
        return False
    if not bool(link.enabled):
        return False
    if link.account_id and _normalize_token(link.account_id) != account_id:
        return False
    if link.peer_id and _normalize_token(link.peer_id) != peer_id:
        return False
    if link.thread_id and _normalize_token(link.thread_id) != thread_id:
        return False
    return True


def _match_clause(column, value: str | None):
    return column.is_(None) if value is None else column == value


def _shallow_merge_dict(base: dict[str, Any] | None, update: dict[str, Any] | None) -> dict[str, Any]:
    merged: dict[str, Any] = dict(base or {})
    for key, value in (update or {}).items():
        merged[str(key)] = value
    return merged


def _extract_onboarding_business_profile_id(text: str | None) -> str | None:
    raw = str(text or "").strip()
    if not raw:
        return None
    match = _ONBOARDING_TOKEN_RE.search(raw)
    if not match:
        return None
    try:
        return str(UUID(match.group(1)))
    except ValueError:
        return None


async def _business_profile_exists(db: AsyncSession, business_profile_id: str) -> bool:
    try:
        business_uuid = UUID(str(business_profile_id))
    except ValueError:
        return False
    result = await db.execute(select(BusinessProfile.id).where(BusinessProfile.id == business_uuid))
    return result.scalar_one_or_none() is not None


async def _upsert_onboarding_route_link(
    db: AsyncSession,
    *,
    provider: str,
    business_profile_id: str,
    account_id: str | None,
    peer_id: str | None,
    thread_id: str | None,
) -> CommunicationRouteLink | None:
    provider_norm = _normalize_token(provider)
    account_norm = _normalize_token(account_id)
    peer_norm = _normalize_token(peer_id)
    thread_norm = _normalize_token(thread_id)
    if not provider_norm or (peer_norm is None and thread_norm is None):
        return None

    business_uuid = UUID(str(business_profile_id))
    result = await db.execute(
        select(CommunicationRouteLink).where(
            CommunicationRouteLink.provider == provider_norm,
            CommunicationRouteLink.business_profile_id == business_uuid,
            CommunicationRouteLink.enabled.is_(True),
            _match_clause(CommunicationRouteLink.account_id, account_norm),
            _match_clause(CommunicationRouteLink.peer_id, peer_norm),
            _match_clause(CommunicationRouteLink.thread_id, thread_norm),
        )
    )
    row = result.scalar_one_or_none()
    if row is not None:
        return row

    row = CommunicationRouteLink(
        business_profile_id=business_uuid,
        provider=provider_norm,
        account_id=account_norm,
        peer_id=peer_norm,
        thread_id=thread_norm,
        enabled=True,
        priority=100,
        metadata_json={"source": "onboarding_token", "auto_created": True},
    )
    db.add(row)
    await db.flush()
    return row


async def resolve_communication_route(
    db: AsyncSession,
    *,
    provider: str,
    account_id: str | None = None,
    peer_id: str | None = None,
    thread_id: str | None = None,
    text: str | None = None,
    user_id: str | UUID | None = None,
) -> ResolvedCommunicationRoute:
    provider_norm = _normalize_token(provider)
    if not provider_norm:
        return ResolvedCommunicationRoute()

    result = await db.execute(
        select(CommunicationRouteLink).where(
            CommunicationRouteLink.provider == provider_norm,
            CommunicationRouteLink.enabled.is_(True),
        )
    )
    links = list(result.scalars().all())

    account_norm = _normalize_token(account_id)
    peer_norm = _normalize_token(peer_id)
    thread_norm = _normalize_token(thread_id)

    user_uuid_str = str(user_id).strip() if user_id else None
    best: CommunicationRouteLink | None = None
    best_score = -1
    for link in links:
        if not _route_matches(
            link,
            provider=provider_norm,
            account_id=account_norm,
            peer_id=peer_norm,
            thread_id=thread_norm,
        ):
            continue
        score = _route_score(link)
        # User-owned routes get a strong preference bonus
        if user_uuid_str and link.user_id and str(link.user_id) == user_uuid_str:
            score += 10
        if score > best_score:
            best = link
            best_score = score

    if not best:
        onboarding_business_profile_id = _extract_onboarding_business_profile_id(text)
        if onboarding_business_profile_id and await _business_profile_exists(db, onboarding_business_profile_id):
            linked = await _upsert_onboarding_route_link(
                db,
                provider=provider_norm,
                business_profile_id=onboarding_business_profile_id,
                account_id=account_norm,
                peer_id=peer_norm,
                thread_id=thread_norm,
            )
            if linked is not None:
                return ResolvedCommunicationRoute(
                    business_profile_id=onboarding_business_profile_id,
                    user_id=str(linked.user_id) if linked.user_id else None,
                    agent_id=str(linked.agent_id or "").strip() or None,
                    route_link_id=str(linked.id),
                    score=max(_route_score(linked), 100),
                )
        return ResolvedCommunicationRoute()

    return ResolvedCommunicationRoute(
        business_profile_id=str(best.business_profile_id),
        user_id=str(best.user_id) if best.user_id else None,
        agent_id=str(best.agent_id or "").strip() or None,
        route_link_id=str(best.id),
        score=best_score,
    )


async def get_channel_state(
    db: AsyncSession,
    *,
    provider: str,
    account_key: str,
    user_id: str | UUID | None = _UNSET,
) -> CommunicationChannelState | None:
    """Get a channel state row.

    - user_id=<UUID>: match that specific user's connection
    - user_id=None: match workspace-level (user_id IS NULL)
    - user_id not passed (_UNSET): match ANY row (first connected, then any)
    """
    provider_norm = _normalize_token(provider)
    account_norm = _normalize_token(account_key)
    if not provider_norm or not account_norm:
        return None

    query = select(CommunicationChannelState).where(
        CommunicationChannelState.provider == provider_norm,
        CommunicationChannelState.account_key == account_norm,
    )
    if user_id is not _UNSET:
        if user_id is not None:
            query = query.where(CommunicationChannelState.user_id == UUID(str(user_id)))
        else:
            query = query.where(CommunicationChannelState.user_id.is_(None))

    # Prefer connected rows over disconnected
    result = await db.execute(
        query.order_by(
            (CommunicationChannelState.status == "connected").desc(),
            CommunicationChannelState.updated_at.desc(),
        ).limit(1)
    )
    return result.scalar_one_or_none()


async def read_channel_state_payload(
    db: AsyncSession,
    *,
    provider: str,
    account_key: str,
    user_id: str | UUID | None = _UNSET,
) -> dict[str, Any]:
    row = await get_channel_state(db, provider=provider, account_key=account_key, user_id=user_id)
    state_payload: dict[str, Any] | None = None
    if row and row.state_encrypted:
        try:
            state_payload = json.loads(decrypt_secret(row.state_encrypted))
        except Exception:
            state_payload = None
    return {
        "provider": _normalize_token(provider),
        "account_key": _normalize_token(account_key),
        "status": str(row.status or "disconnected") if row else "disconnected",
        "connected_identity": str(row.connected_identity or "").strip() or None if row else None,
        "linked_at": row.linked_at.isoformat() if row and row.linked_at else None,
        "disconnected_at": row.disconnected_at.isoformat() if row and row.disconnected_at else None,
        "last_error": str(row.last_error or "").strip() or None if row else None,
        "metadata": dict(row.metadata_json or {}) if row else {},
        "state": state_payload,
        "ownership_scope": str(row.ownership_scope or "workspace") if row else "workspace",
        "user_id": str(row.user_id) if row and row.user_id else None,
        "business_profile_id": str(row.business_profile_id) if row and row.business_profile_id else None,
    }


async def upsert_channel_state_payload(
    db: AsyncSession,
    *,
    provider: str,
    account_key: str,
    state: dict[str, Any] | None,
    metadata: dict[str, Any] | None = None,
    status: str | None = None,
    connected_identity: str | None = None,
    linked_at: datetime | None = None,
    disconnected_at: datetime | None = None,
    last_error: str | None = None,
    business_profile_id: str | UUID | None = None,
    user_id: str | UUID | None = None,
    ownership_scope: str | None = None,
) -> CommunicationChannelState:
    provider_norm = _normalize_token(provider)
    account_norm = _normalize_token(account_key)
    if not provider_norm or not account_norm:
        raise ValueError("provider and account_key are required")

    user_uuid = UUID(str(user_id)) if user_id else None
    row = await get_channel_state(db, provider=provider_norm, account_key=account_norm, user_id=user_uuid)
    if row is None:
        row = CommunicationChannelState(provider=provider_norm, account_key=account_norm)
        if user_uuid:
            row.user_id = user_uuid
        db.add(row)

    if state is not None:
        row.state_encrypted = encrypt_secret(json.dumps(state, separators=(",", ":"), sort_keys=True)).value
    if metadata is not None:
        row.metadata_json = metadata
    if status is not None:
        row.status = str(status or "").strip() or "disconnected"
    row.connected_identity = str(connected_identity or "").strip() or None
    row.linked_at = linked_at
    row.disconnected_at = disconnected_at
    row.last_error = str(last_error or "").strip() or None
    if business_profile_id is not None:
        row.business_profile_id = UUID(str(business_profile_id))
    if user_id is not None:
        row.user_id = user_uuid
    if ownership_scope is not None:
        row.ownership_scope = str(ownership_scope).strip() or "workspace"
    await db.flush()
    return row


async def clear_channel_state_payload(
    db: AsyncSession,
    *,
    provider: str,
    account_key: str,
) -> None:
    row = await get_channel_state(db, provider=provider, account_key=account_key)
    if row is None:
        return
    row.state_encrypted = None
    row.metadata_json = {}
    row.status = "disconnected"
    row.connected_identity = None
    row.linked_at = None
    row.disconnected_at = datetime.utcnow()
    row.last_error = None
    await db.flush()


async def upsert_communication_route_link(
    db: AsyncSession,
    *,
    provider: str,
    business_profile_id: str | UUID,
    account_id: str | None = None,
    peer_id: str | None = None,
    thread_id: str | None = None,
    user_id: str | UUID | None = None,
    ops_domain: str | None = None,
    agent_id: str | None = None,
    priority: int = 0,
    enabled: bool = True,
    metadata: dict[str, Any] | None = None,
) -> CommunicationRouteLink:
    provider_norm = _normalize_token(provider)
    account_norm = _normalize_token(account_id)
    peer_norm = _normalize_token(peer_id)
    thread_norm = _normalize_token(thread_id)
    if not provider_norm:
        raise ValueError("provider is required")

    business_uuid = UUID(str(business_profile_id))
    user_uuid = UUID(str(user_id)) if user_id else None
    result = await db.execute(
        select(CommunicationRouteLink).where(
            CommunicationRouteLink.provider == provider_norm,
            CommunicationRouteLink.business_profile_id == business_uuid,
            _match_clause(CommunicationRouteLink.account_id, account_norm),
            _match_clause(CommunicationRouteLink.peer_id, peer_norm),
            _match_clause(CommunicationRouteLink.thread_id, thread_norm),
        )
    )
    row = result.scalar_one_or_none()
    if row is None:
        row = CommunicationRouteLink(
            provider=provider_norm,
            business_profile_id=business_uuid,
            account_id=account_norm,
            peer_id=peer_norm,
            thread_id=thread_norm,
        )
        db.add(row)

    row.user_id = user_uuid
    row.ops_domain = str(ops_domain or "").strip() or row.ops_domain
    row.agent_id = str(agent_id or "").strip() or None
    row.priority = int(priority)
    row.enabled = bool(enabled)
    row.metadata_json = _shallow_merge_dict(dict(row.metadata_json or {}), metadata)
    await db.flush()
    return row


async def find_conflicting_workspace_route(
    db: AsyncSession,
    *,
    provider: str,
    account_id: str,
    business_profile_id: str | UUID,
) -> CommunicationRouteLink | None:
    provider_norm = _normalize_token(provider)
    account_norm = _normalize_token(account_id)
    if not (provider_norm and account_norm):
        return None
    business_uuid = UUID(str(business_profile_id))
    result = await db.execute(
        select(CommunicationRouteLink).where(
            CommunicationRouteLink.provider == provider_norm,
            CommunicationRouteLink.account_id == account_norm,
            CommunicationRouteLink.peer_id.is_(None),
            CommunicationRouteLink.thread_id.is_(None),
            CommunicationRouteLink.enabled.is_(True),
            CommunicationRouteLink.business_profile_id != business_uuid,
        )
    )
    return result.scalar_one_or_none()


async def check_channel_ownership(
    db: AsyncSession,
    *,
    provider: str,
    account_key: str,
    current_user_id: str | UUID,
) -> dict[str, Any]:
    """Check if the current user owns the channel connection.

    All communication adapter connections are user-scoped.
    Returns ownership status mirroring the mail adapter pattern.
    """
    user_row = await get_channel_state(db, provider=provider, account_key=account_key, user_id=current_user_id)
    if user_row and user_row.status == "connected":
        return {
            "owned": True,
            "status": "connected",
            "owner_user_id": str(user_row.user_id),
            "ownership_scope": "user",
        }

    return {
        "owned": False,
        "status": "not_connected",
        "owner_user_id": None,
        "ownership_scope": "workspace",
    }


async def list_business_workspace_installations(
    db: AsyncSession,
    *,
    provider: str,
    business_profile_id: str | UUID,
    user_id: str | UUID | None = None,
) -> list[WorkspaceInstallationSummary]:
    provider_norm = _normalize_token(provider)
    if not provider_norm:
        return []
    business_uuid = UUID(str(business_profile_id))
    query = select(CommunicationRouteLink).where(
        CommunicationRouteLink.provider == provider_norm,
        CommunicationRouteLink.business_profile_id == business_uuid,
        CommunicationRouteLink.enabled.is_(True),
        CommunicationRouteLink.peer_id.is_(None),
        CommunicationRouteLink.thread_id.is_(None),
    )
    if user_id is not None:
        query = query.where(CommunicationRouteLink.user_id == UUID(str(user_id)))
    result = await db.execute(query)
    links = list(result.scalars().all())
    if not links:
        return []

    summaries: list[WorkspaceInstallationSummary] = []
    for link in links:
        account_id = _normalize_token(link.account_id)
        if not account_id:
            continue
        state_payload = await read_channel_state_payload(db, provider=provider_norm, account_key=account_id)
        metadata = _shallow_merge_dict(
            dict(link.metadata_json or {}),
            dict(state_payload.get("metadata") or {}),
        )
        # Resolve ownership from channel state or route link
        link_user_id = str(link.user_id) if link.user_id else None
        ownership = str(state_payload.get("ownership_scope") or "workspace")
        connected_by = None
        if link_user_id:
            try:
                from app.models.user import User
                user_row = await db.execute(select(User.email).where(User.id == link.user_id))
                user_email = user_row.scalar_one_or_none()
                connected_by = str(user_email) if user_email else None
            except Exception:
                pass

        summaries.append(
            WorkspaceInstallationSummary(
                provider=provider_norm,
                account_id=account_id,
                business_profile_id=str(link.business_profile_id),
                team_name=str(metadata.get("team_name") or metadata.get("team") or "").strip() or None,
                connected_identity=str(state_payload.get("connected_identity") or "").strip() or None,
                status=str(state_payload.get("status") or "disconnected"),
                linked_at=datetime.fromisoformat(state_payload["linked_at"]) if state_payload.get("linked_at") else None,
                metadata=metadata,
                ownership_scope=ownership if link_user_id else "workspace",
                user_id=link_user_id,
                connected_by_email=connected_by,
            )
        )
    summaries.sort(key=lambda row: (row.linked_at or datetime.min), reverse=True)
    return summaries
