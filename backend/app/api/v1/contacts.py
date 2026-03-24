"""
Business Contacts API

CRUD endpoints for per-person identity registry within business tenants.
"""
from __future__ import annotations

from datetime import datetime
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.business_scope import resolve_authorized_business_scope
from app.core.database import get_db
from app.models.business_contact import BusinessContact, BusinessContactIdentity
from app.services.business_contacts import (
    get_contact,
    get_reachable_channels,
    merge_contacts,
    search_contacts,
)

router = APIRouter()


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------

class ContactIdentityOut(BaseModel):
    id: str
    provider: str
    account_id: Optional[str] = None
    peer_id: str
    display_name: Optional[str] = None
    is_primary: bool = False
    verified: bool = False
    last_seen_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class ContactOut(BaseModel):
    id: str
    display_name: str
    notes: Optional[str] = None
    tags: List[str] = []
    preferred_channel: Optional[str] = None
    linked_user_id: Optional[str] = None
    is_active: bool = True
    first_seen_at: datetime
    last_seen_at: datetime
    identities: List[ContactIdentityOut] = []

    class Config:
        from_attributes = True


class ContactListOut(BaseModel):
    contacts: List[ContactOut]
    total: int
    limit: int
    offset: int


class ContactIdentityCreateRequest(BaseModel):
    provider: str = Field(..., min_length=1)
    account_id: Optional[str] = None
    peer_id: str = Field(..., min_length=1)
    is_primary: bool = False


class ContactCreateRequest(BaseModel):
    display_name: str = Field(..., min_length=1, max_length=255)
    tags: List[str] = Field(default_factory=list)
    preferred_channel: Optional[str] = None
    notes: Optional[str] = None
    identities: List[ContactIdentityCreateRequest] = Field(default_factory=list)


class ContactUpdateRequest(BaseModel):
    display_name: Optional[str] = Field(default=None, max_length=255)
    tags: Optional[List[str]] = None
    preferred_channel: Optional[str] = None
    notes: Optional[str] = None


class ContactMergeRequest(BaseModel):
    merge_from_id: str


class ReachableChannelOut(BaseModel):
    provider: str
    account_id: Optional[str] = None
    peer_id: str
    display_name: Optional[str] = None
    is_primary: bool = False
    channel_status: str = "unknown"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _resolve_business_profile_id(
    *,
    request: Request,
    x_business_profile_id: str | None,
    db: AsyncSession,
    current_user: dict,
) -> UUID:
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        required=True,
        context="contacts",
    )
    if scope is None:
        raise HTTPException(status_code=400, detail="business_profile_id required")
    return scope.business_profile_id


def _contact_to_out(contact: BusinessContact) -> ContactOut:
    return ContactOut(
        id=str(contact.id),
        display_name=contact.display_name,
        notes=contact.notes,
        tags=contact.tags or [],
        preferred_channel=contact.preferred_channel,
        linked_user_id=str(contact.linked_user_id) if contact.linked_user_id else None,
        is_active=contact.is_active,
        first_seen_at=contact.first_seen_at,
        last_seen_at=contact.last_seen_at,
        identities=[
            ContactIdentityOut(
                id=str(i.id),
                provider=i.provider,
                account_id=i.account_id,
                peer_id=i.peer_id,
                display_name=i.display_name,
                is_primary=i.is_primary,
                verified=i.verified,
                last_seen_at=i.last_seen_at,
            )
            for i in (contact.identities or [])
        ],
    )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("", response_model=ContactListOut)
async def list_contacts(
    request: Request,
    search: Optional[str] = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    bp_id = await _resolve_business_profile_id(
        request=request, x_business_profile_id=x_business_profile_id, db=db, current_user=current_user
    )
    contacts, total = await search_contacts(
        db, business_profile_id=bp_id, query=search, limit=limit, offset=offset
    )
    return ContactListOut(
        contacts=[_contact_to_out(c) for c in contacts],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{contact_id}", response_model=ContactOut)
async def get_contact_detail(
    contact_id: UUID,
    request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    bp_id = await _resolve_business_profile_id(
        request=request, x_business_profile_id=x_business_profile_id, db=db, current_user=current_user
    )
    contact = await get_contact(db, contact_id=contact_id, business_profile_id=bp_id)
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")
    return _contact_to_out(contact)


@router.post("", response_model=ContactOut, status_code=201)
async def create_contact(
    body: ContactCreateRequest,
    request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    bp_id = await _resolve_business_profile_id(
        request=request, x_business_profile_id=x_business_profile_id, db=db, current_user=current_user
    )
    now = datetime.utcnow()
    normalized = body.display_name.strip().lower() if body.display_name else None
    contact = BusinessContact(
        business_profile_id=bp_id,
        display_name=body.display_name.strip(),
        normalized_name=normalized,
        notes=body.notes,
        tags=body.tags or [],
        preferred_channel=body.preferred_channel,
        first_seen_at=now,
        last_seen_at=now,
    )
    db.add(contact)
    await db.flush()

    for ident in body.identities:
        db.add(BusinessContactIdentity(
            contact_id=contact.id,
            business_profile_id=bp_id,
            provider=ident.provider.strip().lower(),
            account_id=ident.account_id.strip().lower() if ident.account_id else None,
            peer_id=ident.peer_id.strip().lower(),
            is_primary=ident.is_primary,
        ))
    await db.commit()
    await db.refresh(contact)
    return _contact_to_out(contact)


@router.patch("/{contact_id}", response_model=ContactOut)
async def update_contact(
    contact_id: UUID,
    body: ContactUpdateRequest,
    request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    bp_id = await _resolve_business_profile_id(
        request=request, x_business_profile_id=x_business_profile_id, db=db, current_user=current_user
    )
    contact = await get_contact(db, contact_id=contact_id, business_profile_id=bp_id)
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")

    if body.display_name is not None:
        contact.display_name = body.display_name.strip()
        contact.normalized_name = body.display_name.strip().lower() if body.display_name.strip() else None
    if body.tags is not None:
        contact.tags = body.tags
    if body.preferred_channel is not None:
        contact.preferred_channel = body.preferred_channel.strip() or None
    if body.notes is not None:
        contact.notes = body.notes

    await db.commit()
    await db.refresh(contact)
    return _contact_to_out(contact)


@router.post("/{contact_id}/identities", response_model=ContactIdentityOut, status_code=201)
async def add_identity(
    contact_id: UUID,
    body: ContactIdentityCreateRequest,
    request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    bp_id = await _resolve_business_profile_id(
        request=request, x_business_profile_id=x_business_profile_id, db=db, current_user=current_user
    )
    contact = await get_contact(db, contact_id=contact_id, business_profile_id=bp_id)
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")

    # Check uniqueness
    existing = await db.execute(
        select(BusinessContactIdentity).where(
            BusinessContactIdentity.business_profile_id == bp_id,
            BusinessContactIdentity.provider == body.provider.strip().lower(),
            BusinessContactIdentity.peer_id == body.peer_id.strip().lower(),
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Identity already exists in this business")

    # If is_primary, unset other primaries for same provider
    if body.is_primary:
        for ident in contact.identities or []:
            if ident.provider == body.provider.strip().lower() and ident.is_primary:
                ident.is_primary = False

    identity = BusinessContactIdentity(
        contact_id=contact.id,
        business_profile_id=bp_id,
        provider=body.provider.strip().lower(),
        account_id=body.account_id.strip().lower() if body.account_id else None,
        peer_id=body.peer_id.strip().lower(),
        is_primary=body.is_primary,
    )
    db.add(identity)
    await db.commit()
    await db.refresh(identity)

    return ContactIdentityOut(
        id=str(identity.id),
        provider=identity.provider,
        account_id=identity.account_id,
        peer_id=identity.peer_id,
        display_name=identity.display_name,
        is_primary=identity.is_primary,
        verified=identity.verified,
        last_seen_at=identity.last_seen_at,
    )


@router.delete("/{contact_id}/identities/{identity_id}", status_code=204)
async def remove_identity(
    contact_id: UUID,
    identity_id: UUID,
    request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    bp_id = await _resolve_business_profile_id(
        request=request, x_business_profile_id=x_business_profile_id, db=db, current_user=current_user
    )
    result = await db.execute(
        select(BusinessContactIdentity).where(
            BusinessContactIdentity.id == identity_id,
            BusinessContactIdentity.contact_id == contact_id,
            BusinessContactIdentity.business_profile_id == bp_id,
        )
    )
    identity = result.scalar_one_or_none()
    if not identity:
        raise HTTPException(status_code=404, detail="Identity not found")
    await db.delete(identity)
    await db.commit()


@router.post("/{contact_id}/merge", response_model=ContactOut)
async def merge_contact(
    contact_id: UUID,
    body: ContactMergeRequest,
    request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    bp_id = await _resolve_business_profile_id(
        request=request, x_business_profile_id=x_business_profile_id, db=db, current_user=current_user
    )
    try:
        contact = await merge_contacts(
            db,
            target_id=contact_id,
            source_id=UUID(body.merge_from_id),
            business_profile_id=bp_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    await db.commit()
    await db.refresh(contact)
    return _contact_to_out(contact)


@router.get("/{contact_id}/channels", response_model=List[ReachableChannelOut])
async def list_reachable_channels(
    contact_id: UUID,
    request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    bp_id = await _resolve_business_profile_id(
        request=request, x_business_profile_id=x_business_profile_id, db=db, current_user=current_user
    )
    contact = await get_contact(db, contact_id=contact_id, business_profile_id=bp_id)
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")

    channels = await get_reachable_channels(db, contact_id=contact.id, business_profile_id=bp_id)
    return [
        ReachableChannelOut(
            provider=c.provider,
            account_id=c.account_id,
            peer_id=c.peer_id,
            display_name=c.display_name,
            is_primary=c.is_primary,
            channel_status=c.channel_status,
        )
        for c in channels
    ]
