from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Mapping, Optional
from uuid import UUID

from fastapi import HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import (
    TTL_SHORT,
    cache_delete,
    cache_get_json,
    cache_set_json,
)
from app.models.task import BusinessProfile

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class BusinessScope:
    business_profile_id: UUID
    profile: BusinessProfile


def _parse_business_profile_id(raw_business_profile_id: str, *, source_label: str) -> UUID:
    try:
        return UUID(raw_business_profile_id)
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid business_profile_id from {source_label}",
        ) from exc


def _raw_business_profile_id_from_context(context: Mapping[str, Any] | None) -> str:
    if not isinstance(context, Mapping):
        return ""
    return str(
        context.get("business_profile_id")
        or context.get("businessProfileId")
        or ""
    ).strip()


def resolve_business_profile_id_from_sources(
    *,
    request: Request | None = None,
    x_business_profile_id: Optional[str] = None,
    body_business_profile_id: UUID | str | None = None,
    body_context: Mapping[str, Any] | None = None,
    required: bool,
    context: str,
) -> UUID | None:
    raw_candidates: dict[str, str] = {}

    if request is not None:
        raw_query_business_profile_id = str(
            request.query_params.get("business_profile_id") or ""
        ).strip()
        if raw_query_business_profile_id:
            raw_candidates["query param"] = raw_query_business_profile_id

    raw_header_business_profile_id = str(x_business_profile_id or "").strip()
    if raw_header_business_profile_id:
        raw_candidates["X-Business-Profile-Id header"] = raw_header_business_profile_id

    raw_body_business_profile_id = str(body_business_profile_id or "").strip()
    if raw_body_business_profile_id:
        raw_candidates["request body"] = raw_body_business_profile_id

    raw_context_business_profile_id = _raw_business_profile_id_from_context(body_context)
    if raw_context_business_profile_id:
        raw_candidates["request context"] = raw_context_business_profile_id

    unique_values = {value for value in raw_candidates.values() if value}
    if len(unique_values) > 1:
        sources = ", ".join(sorted(raw_candidates.keys()))
        raise HTTPException(
            status_code=409,
            detail=(
                "Conflicting tenant scope across request sources "
                f"({sources}) for {context}"
            ),
        )

    if not raw_candidates:
        if required:
            raise HTTPException(
                status_code=400,
                detail=f"business_profile_id is required for {context}",
            )
        return None

    source_label, raw_business_profile_id = next(iter(raw_candidates.items()))
    return _parse_business_profile_id(
        raw_business_profile_id,
        source_label=source_label,
    )


def resolve_business_profile_id_from_request(
    request: Request,
    x_business_profile_id: Optional[str],
    *,
    required: bool,
    context: str,
) -> UUID | None:
    return resolve_business_profile_id_from_sources(
        request=request,
        x_business_profile_id=x_business_profile_id,
        required=required,
        context=context,
    )


def resolve_business_profile_id_from_context(
    context_payload: Mapping[str, Any] | None,
    *,
    required: bool,
    context: str,
) -> UUID | None:
    return resolve_business_profile_id_from_sources(
        body_context=context_payload,
        required=required,
        context=context,
    )


def ensure_business_profile_matches_scope(
    resolved_business_profile_id: UUID,
    requested_business_profile_id: UUID | str | None,
    *,
    context: str,
) -> UUID:
    raw_requested_business_profile_id = str(requested_business_profile_id or "").strip()
    if not raw_requested_business_profile_id:
        return resolved_business_profile_id

    requested_uuid = _parse_business_profile_id(
        raw_requested_business_profile_id,
        source_label=f"{context} request",
    )
    if requested_uuid != resolved_business_profile_id:
        raise HTTPException(
            status_code=409,
            detail=(
                "Conflicting tenant scope: request body business_profile_id does not "
                f"match resolved tenant for {context}"
            ),
        )
    return resolved_business_profile_id


# ---------------------------------------------------------------------------
# Cached membership lookup
# ---------------------------------------------------------------------------

async def _cached_membership_exists(
    db: AsyncSession,
    user_id: UUID,
    business_profile_id: UUID,
) -> bool:
    """Check membership with TTL cache. Returns True if member exists.

    This is the primary egress saver for the profile_members table
    (2.5M calls/month). On cache hit, the database is not queried at all.
    """
    from app.models.user import ProfileMember

    cache_key = f"profile_member:{user_id}:{business_profile_id}"
    cached = await cache_get_json(cache_key)
    if cached is not None:
        return bool(cached.get("exists", False))

    member_result = await db.execute(
        select(ProfileMember.id).where(
            ProfileMember.profile_id == business_profile_id,
            ProfileMember.user_id == user_id,
        )
    )
    exists = member_result.scalar_one_or_none() is not None
    await cache_set_json(
        cache_key,
        {"exists": exists},
        ttl=TTL_SHORT,
    )
    return exists


async def authorize_business_profile_access_or_superadmin(
    *,
    db: AsyncSession,
    business_profile_id: UUID,
    current_user: dict,
) -> BusinessProfile:
    if bool(current_user.get("is_superadmin")):
        result = await db.execute(
            select(BusinessProfile).where(BusinessProfile.id == business_profile_id)
        )
        profile = result.scalar_one_or_none()
        if not profile:
            raise HTTPException(status_code=404, detail="Business profile not found")
        return profile

    # For non-superadmin users, use the cached membership check to avoid
    # repeated profile_members queries (2.5M/month).  The profile SELECT
    # still runs because callers need the full ORM object.
    user_id_str = str(current_user.get("id") or "").strip()
    try:
        user_uuid = UUID(user_id_str)
    except Exception:
        raise HTTPException(
            status_code=403,
            detail="You don't have access to this business profile",
        )

    result = await db.execute(
        select(BusinessProfile).where(BusinessProfile.id == business_profile_id)
    )
    profile = result.scalar_one_or_none()
    if not profile:
        raise HTTPException(status_code=404, detail="Business profile not found")

    is_member = await _cached_membership_exists(db, user_uuid, business_profile_id)
    if not is_member:
        raise HTTPException(
            status_code=403,
            detail="You don't have access to this business profile",
        )
    return profile


async def resolve_authorized_business_scope(
    *,
    db: AsyncSession,
    current_user: dict,
    request: Request | None = None,
    x_business_profile_id: Optional[str] = None,
    body_business_profile_id: UUID | str | None = None,
    body_context: Mapping[str, Any] | None = None,
    required: bool,
    context: str,
) -> BusinessScope | None:
    business_profile_id = resolve_business_profile_id_from_sources(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=body_business_profile_id,
        body_context=body_context,
        required=required,
        context=context,
    )
    if business_profile_id is None:
        return None

    profile = await authorize_business_profile_access_or_superadmin(
        db=db,
        business_profile_id=business_profile_id,
        current_user=current_user,
    )
    return BusinessScope(
        business_profile_id=business_profile_id,
        profile=profile,
    )


# ---------------------------------------------------------------------------
# Cache invalidation helpers
# ---------------------------------------------------------------------------

async def invalidate_membership_cache(
    user_id: UUID | str,
    business_profile_id: UUID | str,
) -> None:
    """Invalidate cached membership lookup. Call on member add/remove/update."""
    await cache_delete(f"profile_member:{user_id}:{business_profile_id}")
