"""Workspace API key management — P0 of the engineering compute platform.

CRUD over ``ApiKey`` rows for the active workspace. The plaintext key is
revealed exactly once on create, mirroring the licenses-mint flow in
``app/api/v1/licenses.py`` (~lines 483-547). Subsequent reads only expose
``prefix`` — the redacted first segment of the key.

Auth model:
- Bearer JWT for the human user (``deps.get_current_user``)
- Workspace scope resolved through ``resolve_authorized_business_scope``
  using the ``X-Business-Profile-Id`` header (or query / body).

See ``docs/ENGINEERING_COMPUTE_PLATFORM_PLAN.md`` §3 + §8 for context.

engcmpt003 — OpenRouter-style per-key controls:
- ``credit_limit_pence`` (None = unlimited)
- ``credit_limit_reset_period`` (daily | weekly | monthly | None lifetime)
- ``expires_in_days`` — wire shape on create/PATCH; the server computes
  ``expires_at = now + timedelta(days=...)``. Accepting absolute
  timestamps from clients is brittle around timezones, so we don't.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.business_scope import resolve_authorized_business_scope
from app.core.database import get_db
from app.models.engineering_compute import ApiKey
from app.services import api_key_factory

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/workspace/api-keys", tags=["workspace-api-keys"])


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------


Env = Literal["prod", "staging", "dev"]
ResetPeriod = Literal["daily", "weekly", "monthly"]


class ApiKeyCreateIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    env: Env = Field(default="prod")
    ip_allowlist: list[str] = Field(default_factory=list)
    # engcmpt003 fields ----------------------------------------------------
    credit_limit_pence: int | None = Field(default=None, ge=0)
    credit_limit_reset_period: ResetPeriod | None = Field(default=None)
    # Wire shape for expiration — we accept days here so the LLM/UI can't
    # send timezone-skewed absolutes. ``expires_at = now + delta`` is
    # computed server-side. Max ~10 years.
    expires_in_days: int | None = Field(default=None, gt=0, le=3650)


class ApiKeyUpdateIn(BaseModel):
    """PATCH body — every field is optional; missing keys leave the row
    alone, explicit ``null`` clears the field (Pydantic v2 + ``exclude_unset``
    pattern in the handler).
    """

    credit_limit_pence: int | None = Field(default=None, ge=0)
    credit_limit_reset_period: ResetPeriod | None = Field(default=None)
    expires_in_days: int | None = Field(default=None, gt=0, le=3650)


class ApiKeyCreatedOut(BaseModel):
    """Reveal-once response — only emitted from POST."""

    id: UUID
    name: str
    env: Env
    prefix: str
    key: str  # plaintext, returned exactly once
    ip_allowlist: list[str]
    created_at: datetime
    credit_limit_pence: int | None = None
    credit_limit_reset_period: ResetPeriod | None = None
    credit_period_start: Optional[datetime] = None
    expires_at: Optional[datetime] = None


class ApiKeyOut(BaseModel):
    """List / GET shape — never contains the plaintext key."""

    id: UUID
    name: str
    env: Env
    prefix: str
    ip_allowlist: list[str]
    status: Literal["active", "revoked", "expired"]
    created_at: datetime
    last_used_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None
    # engcmpt003 fields ----------------------------------------------------
    credit_limit_pence: int | None = None
    credit_limit_reset_period: ResetPeriod | None = None
    credit_period_start: Optional[datetime] = None
    expires_at: Optional[datetime] = None


class ApiKeyListOut(BaseModel):
    api_keys: list[ApiKeyOut]


class ApiKeyRevokeOut(BaseModel):
    success: bool
    id: UUID
    revoked_at: datetime


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _row_status(row: ApiKey) -> Literal["active", "revoked", "expired"]:
    if row.revoked_at is not None:
        return "revoked"
    expires_at = getattr(row, "expires_at", None)
    if expires_at is not None and _now_utc() >= expires_at:
        return "expired"
    return "active"


def _to_list_out(row: ApiKey) -> ApiKeyOut:
    # Use getattr() for the engcmpt003 fields so tests still pass with
    # SimpleNamespace fakes that predate those columns.
    return ApiKeyOut(
        id=row.id,
        name=row.name,
        env=row.env,  # type: ignore[arg-type]
        prefix=row.prefix,
        ip_allowlist=list(row.ip_allowlist or []),
        status=_row_status(row),
        created_at=row.created_at,
        last_used_at=row.last_used_at,
        revoked_at=row.revoked_at,
        credit_limit_pence=getattr(row, "credit_limit_pence", None),
        credit_limit_reset_period=getattr(row, "credit_limit_reset_period", None),
        credit_period_start=getattr(row, "credit_period_start", None),
        expires_at=getattr(row, "expires_at", None),
    )


def _derive_prefix(api_key: str) -> str:
    """First 12 chars of the key — public, redacted view used in tables."""
    return api_key[:12]


def _parse_user_uuid(current_user: dict[str, Any]) -> Optional[UUID]:
    raw = str(current_user.get("id") or "").strip()
    if not raw:
        return None
    try:
        return UUID(raw)
    except (TypeError, ValueError):
        return None


def _expires_at_from_days(days: int | None, *, base: datetime | None = None) -> datetime | None:
    if days is None:
        return None
    return (base or _now_utc()) + timedelta(days=int(days))


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.post("/", response_model=ApiKeyCreatedOut)
async def create_api_key(
    payload: ApiKeyCreateIn,
    request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict[str, Any] = Depends(deps.get_current_user),
) -> ApiKeyCreatedOut:
    """Mint a new workspace API key. The plaintext is returned once."""
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=None,
        required=True,
        context="create workspace api key",
    )
    if scope is None:
        raise HTTPException(status_code=400, detail="business_profile_id is required")

    plaintext_key = api_key_factory.generate_api_key()
    api_key_hash = api_key_factory.hash_api_key(plaintext_key)
    prefix = _derive_prefix(plaintext_key)

    now = _now_utc()
    expires_at = _expires_at_from_days(payload.expires_in_days, base=now)
    credit_period_start = now if payload.credit_limit_pence is not None else None

    row = ApiKey(
        business_profile_id=scope.business_profile_id,
        env=payload.env,
        name=payload.name,
        prefix=prefix,
        api_key_hash=api_key_hash,
        hash_algorithm=api_key_factory.hash_algorithm(),
        ip_allowlist=list(payload.ip_allowlist or []),
        credit_limit_pence=payload.credit_limit_pence,
        credit_limit_reset_period=payload.credit_limit_reset_period,
        credit_period_start=credit_period_start,
        expires_at=expires_at,
        created_by=_parse_user_uuid(current_user),
        created_at=now,
    )
    db.add(row)
    await db.flush()
    await db.commit()
    await db.refresh(row)

    logger.info(
        "workspace_api_key created business_profile_id=%s api_key_id=%s env=%s "
        "credit_limit_pence=%s reset=%s expires_at=%s",
        scope.business_profile_id,
        row.id,
        row.env,
        row.credit_limit_pence,
        row.credit_limit_reset_period,
        row.expires_at.isoformat() if row.expires_at else None,
    )

    return ApiKeyCreatedOut(
        id=row.id,
        name=row.name,
        env=row.env,  # type: ignore[arg-type]
        prefix=row.prefix,
        key=plaintext_key,
        ip_allowlist=list(row.ip_allowlist or []),
        created_at=row.created_at,
        credit_limit_pence=row.credit_limit_pence,
        credit_limit_reset_period=row.credit_limit_reset_period,  # type: ignore[arg-type]
        credit_period_start=row.credit_period_start,
        expires_at=row.expires_at,
    )


@router.get("/", response_model=ApiKeyListOut)
async def list_api_keys(
    request: Request,
    include_revoked: bool = Query(default=False),
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict[str, Any] = Depends(deps.get_current_user),
) -> ApiKeyListOut:
    """List active (or all) API keys in the active workspace."""
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=None,
        required=True,
        context="list workspace api keys",
    )
    if scope is None:
        raise HTTPException(status_code=400, detail="business_profile_id is required")

    stmt = (
        select(ApiKey)
        .where(ApiKey.business_profile_id == scope.business_profile_id)
        .order_by(ApiKey.created_at.desc())
    )
    if not include_revoked:
        stmt = stmt.where(ApiKey.revoked_at.is_(None))

    result = await db.execute(stmt)
    rows = result.scalars().all()
    return ApiKeyListOut(api_keys=[_to_list_out(row) for row in rows])


@router.patch("/{api_key_id}", response_model=ApiKeyOut)
async def update_api_key(
    request: Request,
    api_key_id: UUID = Path(...),
    payload: ApiKeyUpdateIn = Body(...),
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict[str, Any] = Depends(deps.get_current_user),
) -> ApiKeyOut:
    """Update credit_limit_pence, credit_limit_reset_period, or expires_at
    on an existing key. Accepts the same three optional fields; null
    values clear the field.

    Cannot edit name, env, prefix, or hash — those are immutable once
    minted (a new key is the right way to change them).

    Pydantic v2 ``exclude_unset`` is the contract: a key being PRESENT in
    the body (even as ``null``) is the signal to write; a key absent from
    the body is left alone.
    """
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=None,
        required=True,
        context="update workspace api key",
    )
    if scope is None:
        raise HTTPException(status_code=400, detail="business_profile_id is required")

    result = await db.execute(
        select(ApiKey).where(
            ApiKey.id == api_key_id,
            ApiKey.business_profile_id == scope.business_profile_id,
        )
    )
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="API key not found")
    if row.revoked_at is not None:
        raise HTTPException(status_code=409, detail="API key is revoked; cannot update")

    diff = payload.model_dump(exclude_unset=True)
    now = _now_utc()

    if "credit_limit_pence" in diff:
        new_limit = diff["credit_limit_pence"]
        row.credit_limit_pence = new_limit
        if new_limit is None:
            # Clearing the limit clears the anchor too — there's nothing
            # to count against.
            row.credit_period_start = None
        elif row.credit_period_start is None:
            # Newly setting a limit on a key that had none — anchor the
            # rolling window from now.
            row.credit_period_start = now

    if "credit_limit_reset_period" in diff:
        row.credit_limit_reset_period = diff["credit_limit_reset_period"]

    if "expires_in_days" in diff:
        days = diff["expires_in_days"]
        row.expires_at = _expires_at_from_days(days, base=now) if days is not None else None

    await db.flush()
    await db.commit()
    await db.refresh(row)

    logger.info(
        "workspace_api_key updated business_profile_id=%s api_key_id=%s "
        "credit_limit_pence=%s reset=%s expires_at=%s",
        scope.business_profile_id,
        row.id,
        row.credit_limit_pence,
        row.credit_limit_reset_period,
        row.expires_at.isoformat() if row.expires_at else None,
    )
    return _to_list_out(row)


@router.delete("/{api_key_id}", response_model=ApiKeyRevokeOut)
async def revoke_api_key(
    request: Request,
    api_key_id: UUID = Path(...),
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict[str, Any] = Depends(deps.get_current_user),
) -> ApiKeyRevokeOut:
    """Revoke an API key. Idempotent: already-revoked returns 200 with the
    existing ``revoked_at``.
    """
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=None,
        required=True,
        context="revoke workspace api key",
    )
    if scope is None:
        raise HTTPException(status_code=400, detail="business_profile_id is required")

    result = await db.execute(
        select(ApiKey).where(
            ApiKey.id == api_key_id,
            ApiKey.business_profile_id == scope.business_profile_id,
        )
    )
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="API key not found")

    if row.revoked_at is not None:
        return ApiKeyRevokeOut(success=True, id=row.id, revoked_at=row.revoked_at)

    row.revoked_at = _now_utc()
    row.revoked_by = _parse_user_uuid(current_user)
    await db.flush()
    await db.commit()
    await db.refresh(row)

    logger.info(
        "workspace_api_key revoked business_profile_id=%s api_key_id=%s",
        scope.business_profile_id,
        row.id,
    )
    return ApiKeyRevokeOut(success=True, id=row.id, revoked_at=row.revoked_at)
