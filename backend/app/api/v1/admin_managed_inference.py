"""Admin endpoints for Managed Inference (MI) provider configuration.

Superadmin-only routes for the Overlord UI to manage upstream credentials
stored in ``platform_inference_config``. Rotation, activation, soft-delete,
upstream verification, and a cross-workspace MI cost rollup all live here.

Response contract for the frontend agent:

    GET /api/v1/admin/managed-inference/
    -> { "configs": [ {
        id, provider, display_name, status, masked_secret,
        upstream_base_url, last_verified_at, last_error,
        updated_at, updated_by_email
      }, ... ] }

    POST /api/v1/admin/managed-inference/
        body { provider, secret, display_name?, upstream_base_url? }
    -> 201 + same row shape; demotes any prior active row for that
       provider (transactional rotation).

    PATCH /api/v1/admin/managed-inference/{id}/activate
    -> swap active row; siblings demoted to 'disabled'.

    POST /api/v1/admin/managed-inference/{id}/verify
    -> { id, status, last_verified_at, last_error, message }

    DELETE /api/v1/admin/managed-inference/{id}
    -> { id, status: "disabled" } (soft-delete only)

    GET /api/v1/admin/managed-inference/usage-rollup?period_start&period_end
    -> { period_start, period_end, total_cost_pence, total_cost_gbp,
         requests, by_workspace, by_provider }

All mutating endpoints invalidate the resolver cache for the affected
provider so the next inference request picks up the change immediately.

Plaintext secrets are NEVER returned. The list endpoint masks via
literal ``XXXX`` (not last-4 of plaintext — keeps the assertion
"response body never contains the secret" trivially provable).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Optional
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.admin import superadmin_only
from app.core.database import get_db
from app.models.engineering_compute import UsageEvent
from app.models.platform_inference_config import PlatformInferenceConfig
from app.models.task import BusinessProfile
from app.models.user import User
from app.services import platform_inference_resolver
from app.services.integration_crypto import decrypt_secret, encrypt_secret

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/admin/managed-inference",
    tags=["admin-managed-inference"],
)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


ALLOWED_PROVIDERS: frozenset[str] = frozenset(
    {"nebius", "aws_bedrock", "together_ai", "azure_openai"}
)

_VERIFY_TIMEOUT_SECONDS: float = 5.0
_MASK_SUFFIX: str = "XXXX"


# ---------------------------------------------------------------------------
# Pydantic schemas — request bodies + response shapes
# ---------------------------------------------------------------------------


class ManagedInferenceCreateIn(BaseModel):
    provider: str = Field(..., min_length=1, max_length=64)
    secret: str = Field(..., min_length=1)
    display_name: Optional[str] = Field(default=None, max_length=255)
    upstream_base_url: Optional[str] = Field(default=None, max_length=512)


class ManagedInferenceConfigOut(BaseModel):
    id: UUID
    provider: str
    display_name: Optional[str]
    status: str
    masked_secret: str
    upstream_base_url: Optional[str]
    last_verified_at: Optional[datetime]
    last_error: Optional[str]
    updated_at: datetime
    updated_by_email: Optional[str]


class ManagedInferenceListOut(BaseModel):
    configs: list[ManagedInferenceConfigOut]


class ManagedInferenceVerifyOut(BaseModel):
    id: UUID
    status: str
    last_verified_at: Optional[datetime]
    last_error: Optional[str]
    message: str


class ManagedInferenceDeleteOut(BaseModel):
    id: UUID
    status: str


class UsageRollupWorkspaceItem(BaseModel):
    business_profile_id: UUID
    name: Optional[str]
    requests: int
    cost_pence: int


class UsageRollupProviderItem(BaseModel):
    provider: str
    requests: int
    cost_pence: int


class UsageRollupOut(BaseModel):
    period_start: datetime
    period_end: datetime
    total_cost_pence: int
    total_cost_gbp: float
    requests: int
    by_workspace: list[UsageRollupWorkspaceItem]
    by_provider: list[UsageRollupProviderItem]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_provider(raw: str) -> str:
    return str(raw or "").strip().lower()


def _mask_for_provider(provider: str) -> str:
    """Public, safe display for a hidden secret.

    Literal ``XXXX`` suffix avoids accidentally leaking trailing
    plaintext bytes (see advisor note: last-4-of-plaintext would risk
    the response body containing a substring of the real secret).
    """
    return f"{provider}...{_MASK_SUFFIX}"


def _to_out(
    row: PlatformInferenceConfig, *, updater_email: Optional[str] = None
) -> ManagedInferenceConfigOut:
    return ManagedInferenceConfigOut(
        id=row.id,
        provider=row.provider,
        display_name=row.display_name,
        status=row.status,
        masked_secret=_mask_for_provider(row.provider),
        upstream_base_url=row.upstream_base_url,
        last_verified_at=row.last_verified_at,
        last_error=row.last_error,
        updated_at=row.updated_at,
        updated_by_email=updater_email,
    )


async def _resolve_updater_emails(
    db: AsyncSession, rows: list[PlatformInferenceConfig]
) -> dict[UUID, str]:
    """Batch-fetch updater emails for a set of rows. Returns ``{}`` on miss."""
    user_ids = {row.updated_by for row in rows if row.updated_by is not None}
    if not user_ids:
        return {}
    result = await db.execute(
        select(User.id, User.email).where(User.id.in_(user_ids))
    )
    return {uid: email for uid, email in result.all() if email}


async def _demote_active_for_provider(
    db: AsyncSession, *, provider: str, except_row_id: Optional[UUID] = None
) -> None:
    """Mark every currently-active row for ``provider`` as disabled.

    The partial unique index ``uq_platform_inference_config_active_provider``
    would block a second active insert, so demoting siblings BEFORE the
    activation write is required when rotating or activating.
    """
    stmt = (
        update(PlatformInferenceConfig)
        .where(
            PlatformInferenceConfig.provider == provider,
            PlatformInferenceConfig.status == "active",
        )
        .values(status="disabled", updated_at=_now_utc())
    )
    if except_row_id is not None:
        stmt = stmt.where(PlatformInferenceConfig.id != except_row_id)
    await db.execute(stmt)


def _parse_superadmin_uuid(superadmin: Any) -> Optional[UUID]:
    """Pull the User UUID off the ``superadmin_only`` dependency result."""
    raw = getattr(superadmin, "id", None)
    if raw is None:
        return None
    if isinstance(raw, UUID):
        return raw
    try:
        return UUID(str(raw))
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Verify-endpoint upstream client (module-level for monkeypatching in tests)
# ---------------------------------------------------------------------------


def _get_verify_http_client() -> httpx.AsyncClient:
    """Return an httpx client for the verify upstream ping.

    Tests monkeypatch this factory with a client wired to an
    ``httpx.MockTransport`` for hermetic verification.
    """
    return httpx.AsyncClient(timeout=_VERIFY_TIMEOUT_SECONDS)


@dataclass(slots=True)
class _VerifyResult:
    status: str  # 'active' | 'invalid'
    detail: Optional[str]
    checked_at: datetime


async def _ping_upstream(
    *, base_url: str, secret: str
) -> _VerifyResult:
    """GET ``{base_url}/v1/models`` with the secret as Bearer. 5s timeout."""
    url = f"{base_url.rstrip('/')}/v1/models"
    try:
        async with _get_verify_http_client() as client:
            response = await client.get(
                url,
                headers={"Authorization": f"Bearer {secret}"},
            )
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout) as exc:
        return _VerifyResult(
            status="invalid",
            detail=f"upstream unreachable: {exc}",
            checked_at=_now_utc(),
        )
    except httpx.HTTPError as exc:
        return _VerifyResult(
            status="invalid",
            detail=f"upstream http error: {exc}",
            checked_at=_now_utc(),
        )

    if response.status_code == 200:
        return _VerifyResult(status="active", detail=None, checked_at=_now_utc())
    body_snippet = (response.text or "")[:200]
    return _VerifyResult(
        status="invalid",
        detail=f"upstream {response.status_code}: {body_snippet}",
        checked_at=_now_utc(),
    )


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.get("/", response_model=ManagedInferenceListOut)
async def list_managed_inference_configs(
    db: AsyncSession = Depends(get_db),
    superadmin: User = Depends(superadmin_only),
) -> ManagedInferenceListOut:
    """List every row (active + disabled + invalid). Secrets are masked."""
    _ = superadmin  # auth-only dependency
    result = await db.execute(
        select(PlatformInferenceConfig).order_by(
            PlatformInferenceConfig.provider.asc(),
            PlatformInferenceConfig.updated_at.desc(),
        )
    )
    rows = list(result.scalars().all())
    email_map = await _resolve_updater_emails(db, rows)
    return ManagedInferenceListOut(
        configs=[
            _to_out(row, updater_email=email_map.get(row.updated_by) if row.updated_by else None)
            for row in rows
        ]
    )


@router.post(
    "/",
    response_model=ManagedInferenceConfigOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_managed_inference_config(
    payload: ManagedInferenceCreateIn,
    db: AsyncSession = Depends(get_db),
    superadmin: User = Depends(superadmin_only),
) -> ManagedInferenceConfigOut:
    """Create (or rotate) the active config for a provider.

    Demotes the existing active row for the provider to 'disabled' inside
    the same transaction, then inserts the new row as 'active'. The
    resolver cache is invalidated so the next inference request picks up
    the new secret immediately.
    """
    provider = _normalize_provider(payload.provider)
    if provider not in ALLOWED_PROVIDERS:
        raise HTTPException(
            status_code=422, detail=f"Unknown MI provider: {payload.provider!r}"
        )

    try:
        encrypted = encrypt_secret(payload.secret).value
    except ValueError as exc:
        logger.error("MI config encryption failure: %s", exc)
        raise HTTPException(
            status_code=500, detail="MI encryption is unavailable"
        ) from exc

    # Rotation = demote then insert. Single transaction; commit at the end.
    await _demote_active_for_provider(db, provider=provider)

    now = _now_utc()
    row = PlatformInferenceConfig(
        provider=provider,
        display_name=payload.display_name,
        encrypted_secret=encrypted,
        status="active",
        upstream_base_url=(payload.upstream_base_url or None),
        created_at=now,
        updated_at=now,
        updated_by=_parse_superadmin_uuid(superadmin),
    )
    db.add(row)
    try:
        await db.flush()
        await db.commit()
    except SQLAlchemyError as exc:
        await db.rollback()
        logger.error(
            "MI config create failed provider=%s err=%s", provider, exc
        )
        raise HTTPException(
            status_code=500, detail="Failed to persist MI config"
        ) from exc

    await db.refresh(row)
    platform_inference_resolver.invalidate_cache(provider)

    email_map = await _resolve_updater_emails(db, [row])
    logger.info(
        "MI config created row_id=%s provider=%s status=%s",
        row.id,
        row.provider,
        row.status,
    )
    return _to_out(
        row,
        updater_email=email_map.get(row.updated_by) if row.updated_by else None,
    )


@router.patch(
    "/{config_id}/activate", response_model=ManagedInferenceConfigOut
)
async def activate_managed_inference_config(
    config_id: UUID = Path(...),
    db: AsyncSession = Depends(get_db),
    superadmin: User = Depends(superadmin_only),
) -> ManagedInferenceConfigOut:
    """Promote a specific row to 'active', demoting siblings."""
    row = await db.get(PlatformInferenceConfig, config_id)
    if row is None:
        raise HTTPException(status_code=404, detail="MI config not found")

    await _demote_active_for_provider(
        db, provider=row.provider, except_row_id=row.id
    )

    row.status = "active"
    row.updated_at = _now_utc()
    row.updated_by = _parse_superadmin_uuid(superadmin)

    try:
        await db.commit()
    except SQLAlchemyError as exc:
        await db.rollback()
        logger.error(
            "MI config activate failed row_id=%s err=%s", config_id, exc
        )
        raise HTTPException(
            status_code=500, detail="Failed to activate MI config"
        ) from exc

    await db.refresh(row)
    platform_inference_resolver.invalidate_cache(row.provider)
    email_map = await _resolve_updater_emails(db, [row])
    logger.info(
        "MI config activated row_id=%s provider=%s", row.id, row.provider
    )
    return _to_out(
        row,
        updater_email=email_map.get(row.updated_by) if row.updated_by else None,
    )


@router.post(
    "/{config_id}/verify", response_model=ManagedInferenceVerifyOut
)
async def verify_managed_inference_config(
    config_id: UUID = Path(...),
    db: AsyncSession = Depends(get_db),
    superadmin: User = Depends(superadmin_only),
) -> ManagedInferenceVerifyOut:
    """Ping the upstream ``/v1/models`` endpoint with this row's secret."""
    _ = superadmin
    row = await db.get(PlatformInferenceConfig, config_id)
    if row is None:
        raise HTTPException(status_code=404, detail="MI config not found")

    try:
        plaintext = decrypt_secret(row.encrypted_secret)
    except (ValueError, TypeError) as exc:
        logger.warning(
            "MI verify decrypt failed row_id=%s provider=%s err=%s",
            row.id,
            row.provider,
            exc,
        )
        row.status = "invalid"
        row.last_error = f"decrypt failed: {exc}"
        row.last_verified_at = _now_utc()
        row.updated_at = _now_utc()
        await db.commit()
        await db.refresh(row)
        platform_inference_resolver.invalidate_cache(row.provider)
        return ManagedInferenceVerifyOut(
            id=row.id,
            status=row.status,
            last_verified_at=row.last_verified_at,
            last_error=row.last_error,
            message="decrypt failed",
        )

    # Fallback chain for the verify URL: row override > settings.HYBRIE_API_URL.
    from app.core.config import settings  # local import to keep tests light

    base_url = (
        row.upstream_base_url
        or getattr(settings, "HYBRIE_API_URL", None)
        or "http://localhost:8011"
    )

    verify_result = await _ping_upstream(base_url=base_url, secret=plaintext)

    row.status = verify_result.status
    row.last_error = verify_result.detail
    row.last_verified_at = verify_result.checked_at
    row.updated_at = verify_result.checked_at

    try:
        await db.commit()
    except SQLAlchemyError as exc:
        await db.rollback()
        logger.error(
            "MI verify commit failed row_id=%s err=%s", config_id, exc
        )
        raise HTTPException(
            status_code=500, detail="Failed to persist verify result"
        ) from exc

    await db.refresh(row)
    platform_inference_resolver.invalidate_cache(row.provider)
    return ManagedInferenceVerifyOut(
        id=row.id,
        status=row.status,
        last_verified_at=row.last_verified_at,
        last_error=row.last_error,
        message="ok" if verify_result.status == "active" else "verification failed",
    )


@router.delete("/{config_id}", response_model=ManagedInferenceDeleteOut)
async def delete_managed_inference_config(
    config_id: UUID = Path(...),
    hard: bool = Query(
        default=False,
        description="When true, hard-delete (DROP row). Requires status='disabled' first. "
                    "Default false → soft-delete (flip status to 'disabled', preserve audit trail).",
    ),
    db: AsyncSession = Depends(get_db),
    superadmin: User = Depends(superadmin_only),
) -> ManagedInferenceDeleteOut:
    """Two-mode delete:

    - ``hard=false`` (default): soft-delete by flipping ``status`` to
      ``'disabled'``. Preserves the audit trail of past upstream credentials.
    - ``hard=true``: hard-delete the row from the table. Refuses if the
      row is currently ``'active'`` — operator must disable first. This is
      the "remove a stale bootstrap row" path; it's irreversible.
    """
    row = await db.get(PlatformInferenceConfig, config_id)
    if row is None:
        raise HTTPException(status_code=404, detail="MI config not found")

    if hard:
        if row.status == "active":
            raise HTTPException(
                status_code=400,
                detail="Refusing to hard-delete an active credential. "
                       "Disable it first (or activate a different row), then retry with hard=true.",
            )
        captured_provider = row.provider
        captured_id = row.id
        try:
            await db.delete(row)
            await db.commit()
        except SQLAlchemyError as exc:
            await db.rollback()
            logger.error(
                "MI config hard-delete failed row_id=%s err=%s", config_id, exc
            )
            raise HTTPException(
                status_code=500, detail="Failed to remove MI config"
            ) from exc
        # Cache invalidation here is defensive — a disabled row shouldn't be
        # cached as the active credential, but if it was (race window during
        # rotation), the next request must miss and re-resolve.
        platform_inference_resolver.invalidate_cache(captured_provider)
        logger.info(
            "MI config hard-deleted row_id=%s provider=%s by=%s",
            captured_id, captured_provider, superadmin.email if superadmin else "?",
        )
        return ManagedInferenceDeleteOut(id=captured_id, status="deleted")

    # Soft-delete path (default).
    row.status = "disabled"
    row.updated_at = _now_utc()
    row.updated_by = _parse_superadmin_uuid(superadmin)
    try:
        await db.commit()
    except SQLAlchemyError as exc:
        await db.rollback()
        logger.error(
            "MI config soft-delete failed row_id=%s err=%s", config_id, exc
        )
        raise HTTPException(
            status_code=500, detail="Failed to disable MI config"
        ) from exc

    await db.refresh(row)
    platform_inference_resolver.invalidate_cache(row.provider)
    logger.info(
        "MI config soft-deleted row_id=%s provider=%s", row.id, row.provider
    )
    return ManagedInferenceDeleteOut(id=row.id, status=row.status)


# ---------------------------------------------------------------------------
# Cross-workspace usage rollup
# ---------------------------------------------------------------------------


def _default_rollup_window() -> tuple[datetime, datetime]:
    """30-day window ending now, in UTC."""
    end = _now_utc()
    start = end - timedelta(days=30)
    return start, end


def _gbp_to_pence(value: Decimal) -> int:
    """ROUND_HALF_UP cost_gbp to integer pence."""
    pence = (value * Decimal(100)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(pence)


_PERIOD_ENUM_VALUES = {"this_month", "last_month", "last_3_months"}


def _period_enum_to_window(period: str) -> tuple[datetime, datetime]:
    """Translate the frontend's friendly period enum to (start, end) UTC.

    The admin Managed Inference page sends `?period=this_month|last_month|last_3_months`;
    the SQL aggregation needs explicit datetime bounds. This shim keeps
    the customer-facing query string ergonomic while the storage path stays
    timestamp-exact.
    """
    now = datetime.now(timezone.utc)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if period == "this_month":
        if month_start.month == 12:
            end = month_start.replace(year=month_start.year + 1, month=1)
        else:
            end = month_start.replace(month=month_start.month + 1)
        return month_start, end
    if period == "last_month":
        if month_start.month == 1:
            start = month_start.replace(year=month_start.year - 1, month=12)
        else:
            start = month_start.replace(month=month_start.month - 1)
        return start, month_start
    if period == "last_3_months":
        # Three full calendar months ending at the start of the current month.
        start = month_start
        for _ in range(3):
            if start.month == 1:
                start = start.replace(year=start.year - 1, month=12)
            else:
                start = start.replace(month=start.month - 1)
        return start, month_start
    raise ValueError(f"Unknown period: {period!r}")


@router.get("/usage-rollup", response_model=UsageRollupOut)
async def usage_rollup(
    period: Optional[str] = Query(
        default=None,
        description="Friendly window enum: this_month | last_month | last_3_months. "
                    "If supplied, takes precedence over period_start/period_end.",
    ),
    period_start: Optional[datetime] = Query(default=None),
    period_end: Optional[datetime] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    superadmin: User = Depends(superadmin_only),
) -> UsageRollupOut:
    """Aggregate MI cost (cost_gbp * 100 -> pence) across all customers.

    Groups by workspace + provider for the operator's "who is using how
    much MI?" dashboard. ``mode='mi'`` filter is the billable-flow gate.

    Window resolution order:
      1. ``?period=<enum>`` if present (translated to start/end)
      2. Explicit ``?period_start=&period_end=`` if present
      3. Default rollup window (current month)
    """
    _ = superadmin

    # Frontend ergonomics: accept the friendly enum and translate.
    if period is not None:
        period_clean = period.strip().lower()
        if period_clean and period_clean not in _PERIOD_ENUM_VALUES:
            raise HTTPException(
                status_code=422,
                detail=f"period must be one of {sorted(_PERIOD_ENUM_VALUES)}",
            )
        if period_clean:
            period_start, period_end = _period_enum_to_window(period_clean)

    start, end = period_start, period_end
    if start is None or end is None:
        default_start, default_end = _default_rollup_window()
        if start is None:
            start = default_start
        if end is None:
            end = default_end

    base_filters = (
        UsageEvent.mode == "mi",
        UsageEvent.ts >= start,
        UsageEvent.ts < end,
    )

    totals_row = (
        await db.execute(
            select(
                func.coalesce(func.sum(UsageEvent.cost_gbp), 0),
                func.count(UsageEvent.id),
            ).where(*base_filters)
        )
    ).one()
    total_cost_gbp_raw, total_requests = totals_row
    total_cost_gbp_dec = Decimal(str(total_cost_gbp_raw or 0))
    total_cost_pence = _gbp_to_pence(total_cost_gbp_dec)

    workspace_rows = (
        await db.execute(
            select(
                UsageEvent.business_profile_id,
                BusinessProfile.name,
                func.count(UsageEvent.id),
                func.coalesce(func.sum(UsageEvent.cost_gbp), 0),
            )
            .outerjoin(
                BusinessProfile,
                BusinessProfile.id == UsageEvent.business_profile_id,
            )
            .where(*base_filters)
            .group_by(UsageEvent.business_profile_id, BusinessProfile.name)
            .order_by(func.coalesce(func.sum(UsageEvent.cost_gbp), 0).desc())
        )
    ).all()

    provider_rows = (
        await db.execute(
            select(
                UsageEvent.provider,
                func.count(UsageEvent.id),
                func.coalesce(func.sum(UsageEvent.cost_gbp), 0),
            )
            .where(*base_filters)
            .group_by(UsageEvent.provider)
            .order_by(func.coalesce(func.sum(UsageEvent.cost_gbp), 0).desc())
        )
    ).all()

    by_workspace = [
        UsageRollupWorkspaceItem(
            business_profile_id=bp_id,
            name=name,
            requests=int(requests or 0),
            cost_pence=_gbp_to_pence(Decimal(str(cost or 0))),
        )
        for bp_id, name, requests, cost in workspace_rows
    ]
    by_provider = [
        UsageRollupProviderItem(
            provider=provider,
            requests=int(requests or 0),
            cost_pence=_gbp_to_pence(Decimal(str(cost or 0))),
        )
        for provider, requests, cost in provider_rows
    ]

    return UsageRollupOut(
        period_start=start,
        period_end=end,
        total_cost_pence=total_cost_pence,
        total_cost_gbp=float(total_cost_gbp_dec),
        requests=int(total_requests or 0),
        by_workspace=by_workspace,
        by_provider=by_provider,
    )


__all__ = ["router"]
