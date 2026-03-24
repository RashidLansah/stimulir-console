"""
Business Contact Service

Per-person identity registry within business tenants.
Auto-populated from inbound messages, manually editable.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.business_contact import BusinessContact, BusinessContactIdentity
from app.models.communication import CommunicationChannelState, CommunicationRouteLink

logger = logging.getLogger(__name__)


def _normalize(value: str | None) -> str | None:
    if not value:
        return None
    return value.strip().lower() or None


def _display_or_peer(sender_name: str | None, peer_id: str) -> str:
    name = (sender_name or "").strip()
    return name if name else peer_id


# ---------------------------------------------------------------------------
# Auto-population
# ---------------------------------------------------------------------------

async def ensure_contact_for_identity(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    provider: str,
    account_id: str | None,
    peer_id: str,
    sender_name: str | None = None,
    route_link_id: UUID | None = None,
) -> BusinessContact:
    """
    Find or create a contact for the given platform identity.

    Called on every inbound message after route resolution.
    """
    provider_norm = _normalize(provider) or provider.strip().lower()
    account_norm = _normalize(account_id)
    peer_norm = _normalize(peer_id) or peer_id.strip()
    now = datetime.utcnow()

    # 1. Check if identity already exists
    identity_q = select(BusinessContactIdentity).where(
        BusinessContactIdentity.business_profile_id == business_profile_id,
        BusinessContactIdentity.provider == provider_norm,
        BusinessContactIdentity.peer_id == peer_norm,
    )
    if account_norm:
        identity_q = identity_q.where(BusinessContactIdentity.account_id == account_norm)
    else:
        identity_q = identity_q.where(BusinessContactIdentity.account_id.is_(None))

    result = await db.execute(identity_q)
    identity = result.scalar_one_or_none()

    if identity:
        # Update last_seen and display_name if changed
        identity.last_seen_at = now
        if sender_name and sender_name.strip() and sender_name.strip() != identity.display_name:
            identity.display_name = sender_name.strip()
        if route_link_id and not identity.route_link_id:
            identity.route_link_id = route_link_id

        # Update parent contact
        contact_result = await db.execute(
            select(BusinessContact).where(BusinessContact.id == identity.contact_id)
        )
        contact = contact_result.scalar_one_or_none()
        if contact:
            contact.last_seen_at = now
            # Follow merge chain
            if contact.merged_into_id:
                merged_result = await db.execute(
                    select(BusinessContact).where(BusinessContact.id == contact.merged_into_id)
                )
                merged = merged_result.scalar_one_or_none()
                if merged:
                    merged.last_seen_at = now
                    contact = merged
            await db.flush()
            return contact

    # 2. Identity doesn't exist — find or create contact
    display = _display_or_peer(sender_name, peer_norm)
    normalized = _normalize(display)

    # Try name-based matching within the tenant
    contact: BusinessContact | None = None
    if normalized and sender_name and sender_name.strip():
        name_result = await db.execute(
            select(BusinessContact).where(
                BusinessContact.business_profile_id == business_profile_id,
                BusinessContact.normalized_name == normalized,
                BusinessContact.is_active.is_(True),
                BusinessContact.merged_into_id.is_(None),
            ).limit(1)
        )
        contact = name_result.scalar_one_or_none()

    if not contact:
        contact = BusinessContact(
            business_profile_id=business_profile_id,
            display_name=display,
            normalized_name=normalized,
            first_seen_at=now,
            last_seen_at=now,
        )
        db.add(contact)
        await db.flush()
    else:
        contact.last_seen_at = now

    # 3. Create the identity
    new_identity = BusinessContactIdentity(
        contact_id=contact.id,
        business_profile_id=business_profile_id,
        provider=provider_norm,
        account_id=account_norm,
        peer_id=peer_norm,
        display_name=sender_name.strip() if sender_name and sender_name.strip() else None,
        route_link_id=route_link_id,
        last_seen_at=now,
    )
    db.add(new_identity)

    # Link route_link back to contact
    if route_link_id:
        route_result = await db.execute(
            select(CommunicationRouteLink).where(CommunicationRouteLink.id == route_link_id)
        )
        route_link = route_result.scalar_one_or_none()
        if route_link and not route_link.contact_id:
            route_link.contact_id = contact.id

    await db.flush()
    return contact


# ---------------------------------------------------------------------------
# Lookup
# ---------------------------------------------------------------------------

async def resolve_contact_by_identity(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    provider: str,
    peer_id: str,
    account_id: str | None = None,
) -> BusinessContact | None:
    """Look up a contact by platform identity."""
    q = select(BusinessContactIdentity).where(
        BusinessContactIdentity.business_profile_id == business_profile_id,
        BusinessContactIdentity.provider == _normalize(provider),
        BusinessContactIdentity.peer_id == _normalize(peer_id),
    )
    if account_id:
        q = q.where(BusinessContactIdentity.account_id == _normalize(account_id))

    result = await db.execute(q)
    identity = result.scalar_one_or_none()
    if not identity:
        return None

    contact_result = await db.execute(
        select(BusinessContact).where(BusinessContact.id == identity.contact_id)
    )
    contact = contact_result.scalar_one_or_none()
    # Follow merge chain
    if contact and contact.merged_into_id:
        merged_result = await db.execute(
            select(BusinessContact).where(BusinessContact.id == contact.merged_into_id)
        )
        contact = merged_result.scalar_one_or_none() or contact
    return contact


async def get_contact(
    db: AsyncSession,
    *,
    contact_id: UUID,
    business_profile_id: UUID,
) -> BusinessContact | None:
    """Get a contact by ID with tenant guard."""
    result = await db.execute(
        select(BusinessContact).where(
            BusinessContact.id == contact_id,
            BusinessContact.business_profile_id == business_profile_id,
        )
    )
    contact = result.scalar_one_or_none()
    if contact and contact.merged_into_id:
        merged_result = await db.execute(
            select(BusinessContact).where(BusinessContact.id == contact.merged_into_id)
        )
        contact = merged_result.scalar_one_or_none() or contact
    return contact


async def search_contacts(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    query: str | None = None,
    limit: int = 20,
    offset: int = 0,
    include_inactive: bool = False,
) -> tuple[list[BusinessContact], int]:
    """Search contacts by name within a business."""
    base = select(BusinessContact).where(
        BusinessContact.business_profile_id == business_profile_id,
        BusinessContact.merged_into_id.is_(None),
    )
    if not include_inactive:
        base = base.where(BusinessContact.is_active.is_(True))
    if query:
        base = base.where(BusinessContact.normalized_name.ilike(f"%{query.strip().lower()}%"))

    count_result = await db.execute(select(func.count()).select_from(base.subquery()))
    total = count_result.scalar() or 0

    rows_result = await db.execute(
        base.order_by(BusinessContact.last_seen_at.desc()).offset(offset).limit(limit)
    )
    contacts = list(rows_result.scalars().all())
    return contacts, total


# ---------------------------------------------------------------------------
# Outbound channel lookup
# ---------------------------------------------------------------------------

@dataclass
class ReachableChannel:
    provider: str
    account_id: str | None
    peer_id: str
    display_name: str | None
    is_primary: bool
    channel_status: str  # "connected" | "disconnected" | "unknown"


async def get_reachable_channels(
    db: AsyncSession,
    *,
    contact_id: UUID,
    business_profile_id: UUID,
) -> list[ReachableChannel]:
    """List all channels through which a contact can be reached."""
    result = await db.execute(
        select(BusinessContactIdentity).where(
            BusinessContactIdentity.contact_id == contact_id,
            BusinessContactIdentity.business_profile_id == business_profile_id,
        ).order_by(
            BusinessContactIdentity.is_primary.desc(),
            BusinessContactIdentity.last_seen_at.desc().nullslast(),
        )
    )
    identities = list(result.scalars().all())

    channels: list[ReachableChannel] = []
    for identity in identities:
        # Check channel connection status
        status = "unknown"
        account_key = identity.account_id or identity.peer_id
        if account_key:
            state_result = await db.execute(
                select(CommunicationChannelState.status).where(
                    CommunicationChannelState.provider == identity.provider,
                    CommunicationChannelState.account_key == account_key,
                ).limit(1)
            )
            state_status = state_result.scalar_one_or_none()
            if state_status:
                status = state_status

        channels.append(ReachableChannel(
            provider=identity.provider,
            account_id=identity.account_id,
            peer_id=identity.peer_id,
            display_name=identity.display_name,
            is_primary=identity.is_primary,
            channel_status=status,
        ))

    return channels


async def get_best_outbound_channel(
    db: AsyncSession,
    *,
    contact_id: UUID,
    business_profile_id: UUID,
    preferred_provider: str | None = None,
) -> ReachableChannel | None:
    """Pick the single best channel to reach a contact."""
    channels = await get_reachable_channels(db, contact_id=contact_id, business_profile_id=business_profile_id)
    if not channels:
        return None

    # Prefer connected channels
    connected = [c for c in channels if c.channel_status == "connected"]
    pool = connected if connected else channels

    # Prefer the specified provider
    if preferred_provider:
        provider_match = [c for c in pool if c.provider == _normalize(preferred_provider)]
        if provider_match:
            return provider_match[0]

    # Prefer contact's preferred_channel
    contact = await get_contact(db, contact_id=contact_id, business_profile_id=business_profile_id)
    if contact and contact.preferred_channel:
        pref_match = [c for c in pool if c.provider == _normalize(contact.preferred_channel)]
        if pref_match:
            return pref_match[0]

    # Fall back to first (already sorted by is_primary + last_seen)
    return pool[0]


# ---------------------------------------------------------------------------
# Merge
# ---------------------------------------------------------------------------

async def merge_contacts(
    db: AsyncSession,
    *,
    target_id: UUID,
    source_id: UUID,
    business_profile_id: UUID,
) -> BusinessContact:
    """Merge source contact into target. Moves all identities."""
    target_result = await db.execute(
        select(BusinessContact).where(
            BusinessContact.id == target_id,
            BusinessContact.business_profile_id == business_profile_id,
        )
    )
    target = target_result.scalar_one_or_none()
    if not target:
        raise ValueError("Target contact not found")

    source_result = await db.execute(
        select(BusinessContact).where(
            BusinessContact.id == source_id,
            BusinessContact.business_profile_id == business_profile_id,
        )
    )
    source = source_result.scalar_one_or_none()
    if not source:
        raise ValueError("Source contact not found")

    # Move identities
    identity_result = await db.execute(
        select(BusinessContactIdentity).where(BusinessContactIdentity.contact_id == source_id)
    )
    for identity in identity_result.scalars().all():
        identity.contact_id = target_id

    # Update route links
    route_result = await db.execute(
        select(CommunicationRouteLink).where(CommunicationRouteLink.contact_id == source_id)
    )
    for route_link in route_result.scalars().all():
        route_link.contact_id = target_id

    # Mark source as merged
    source.merged_into_id = target_id
    source.is_active = False

    # Update target last_seen
    if source.last_seen_at and (not target.last_seen_at or source.last_seen_at > target.last_seen_at):
        target.last_seen_at = source.last_seen_at

    await db.flush()
    return target
