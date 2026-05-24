"""Usage events — P0 of the engineering compute platform.

Three endpoints:

- ``POST /usage/events`` — SDK callback ingest. Authenticates by the
  raw API key only (no human user). Idempotent via the partial unique
  index on ``(business_profile_id, request_id) WHERE request_id IS NOT NULL``.

- ``GET /usage/summary`` — aggregated time-series + totals for the
  UsageChart card. Workspace scope via the normal header pattern.

- ``GET /usage/events`` — paginated list for the UsageTable card. Same
  workspace scope.

See ``docs/ENGINEERING_COMPUTE_PLATFORM_PLAN.md`` §3, §4 for the data
model and direct-routing telemetry contract.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Literal, Optional
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.business_scope import resolve_authorized_business_scope
from app.core.database import get_db
from app.models.engineering_compute import ApiKey, UsageEvent
from app.services import api_key_factory
from app.services import hybrie_meter
from app.services.autumn import AutumnError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/usage", tags=["usage-events"])


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------


UsageMode = Literal["mi", "byok", "byoc"]
SummaryWindow = Literal["7d", "30d", "month"]
SummaryGroupBy = Literal["provider", "model", "day"]


class UsageEventIn(BaseModel):
    request_id: Optional[str] = Field(default=None, max_length=255)
    ts: Optional[datetime] = None
    provider: str = Field(..., min_length=1, max_length=64)
    model: str = Field(..., min_length=1, max_length=128)
    mode: UsageMode
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cached_tokens: int = Field(default=0, ge=0)
    minutes_voice: float = Field(default=0.0, ge=0.0)
    cost_gbp: float = Field(default=0.0, ge=0.0)
    latency_ms: Optional[int] = Field(default=None, ge=0)
    status: str = Field(default="success", max_length=32)
    route_decision: Optional[str] = Field(default=None, max_length=64)
    adapter_id: Optional[str] = Field(default=None, max_length=255)
    adapter_coverage_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    metadata: dict[str, Any] = Field(default_factory=dict)


class UsageEventsBulkIn(BaseModel):
    events: list[UsageEventIn]
    api_key: Optional[str] = None


class UsageEventsBulkOut(BaseModel):
    accepted: int
    deduplicated: int


class UsageEventOut(BaseModel):
    id: UUID
    ts: datetime
    provider: str
    model: str
    mode: UsageMode
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    cost_gbp: float
    latency_ms: Optional[int]
    status: str
    route_decision: Optional[str]
    adapter_id: Optional[str]


class UsageEventListOut(BaseModel):
    events: list[UsageEventOut]
    next_cursor: Optional[str] = None


class UsageSummaryPoint(BaseModel):
    label: str
    ts: Optional[datetime] = None
    input_tokens: int
    output_tokens: int
    cost_gbp: float
    requests: int


class UsageSummaryTotals(BaseModel):
    input_tokens: int
    output_tokens: int
    cost_gbp: float
    requests: int


class UsageSummaryMeta(BaseModel):
    window: SummaryWindow
    group_by: SummaryGroupBy
    from_: datetime = Field(..., alias="from")
    to: datetime

    class Config:
        populate_by_name = True


class UsageSummaryOut(BaseModel):
    points: list[UsageSummaryPoint]
    totals: UsageSummaryTotals
    meta: UsageSummaryMeta


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _resolve_window(window: SummaryWindow, now: datetime) -> tuple[datetime, datetime]:
    if window == "7d":
        return now - timedelta(days=7), now
    if window == "30d":
        return now - timedelta(days=30), now
    # month: from first-of-current-month UTC to now
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return month_start, now


def _extract_presented_key(
    *,
    authorization: Optional[str],
    body_api_key: Optional[str],
) -> Optional[str]:
    raw = ""
    if authorization:
        stripped = authorization.strip()
        if stripped.lower().startswith("bearer "):
            raw = stripped.split(" ", 1)[1].strip()
        else:
            raw = stripped
    if not raw and body_api_key:
        raw = body_api_key.strip()
    return raw or None


async def _authenticate_api_key(
    db: AsyncSession,
    presented_key: str,
) -> ApiKey:
    """Return the ApiKey row that matches ``presented_key`` and is not revoked."""
    hashed = api_key_factory.hash_api_key(presented_key)
    result = await db.execute(
        select(ApiKey).where(
            ApiKey.api_key_hash == hashed,
            ApiKey.revoked_at.is_(None),
        )
    )
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=401, detail="Invalid or revoked API key")
    return row


def _event_row_dict(
    *,
    event: UsageEventIn,
    business_profile_id: UUID,
    api_key_id: UUID,
    fallback_ts: datetime,
) -> dict[str, Any]:
    return {
        "id": uuid4(),
        "business_profile_id": business_profile_id,
        "ts": event.ts or fallback_ts,
        "api_key_id": api_key_id,
        "provider": event.provider.strip().lower(),
        "model": event.model.strip(),
        "mode": event.mode,
        "input_tokens": int(event.input_tokens),
        "output_tokens": int(event.output_tokens),
        "cached_tokens": int(event.cached_tokens),
        "minutes_voice": Decimal(str(event.minutes_voice)),
        "cost_gbp": Decimal(str(event.cost_gbp)),
        "latency_ms": event.latency_ms,
        "status": event.status,
        "route_decision": event.route_decision,
        "adapter_id": event.adapter_id,
        "adapter_coverage_pct": (
            Decimal(str(event.adapter_coverage_pct))
            if event.adapter_coverage_pct is not None
            else None
        ),
        "request_id": event.request_id,
        # SQL column name; the ORM attribute is ``extra_metadata``.
        "metadata": dict(event.metadata or {}),
    }


def _row_to_out(row: UsageEvent) -> UsageEventOut:
    return UsageEventOut(
        id=row.id,
        ts=row.ts,
        provider=row.provider,
        model=row.model,
        mode=row.mode,  # type: ignore[arg-type]
        input_tokens=int(row.input_tokens),
        output_tokens=int(row.output_tokens),
        cached_tokens=int(row.cached_tokens),
        cost_gbp=float(row.cost_gbp or 0),
        latency_ms=row.latency_ms,
        status=row.status,
        route_decision=row.route_decision,
        adapter_id=row.adapter_id,
    )


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.post("/events", response_model=UsageEventsBulkOut)
async def ingest_usage_events(
    payload: UsageEventsBulkIn,
    authorization: Optional[str] = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> UsageEventsBulkOut:
    """SDK callback ingest. Authenticated by the API key alone (no user)."""
    presented = _extract_presented_key(
        authorization=authorization,
        body_api_key=payload.api_key,
    )
    if not presented:
        raise HTTPException(status_code=401, detail="API key required")

    api_key_row = await _authenticate_api_key(db, presented)

    if not payload.events:
        return UsageEventsBulkOut(accepted=0, deduplicated=0)

    fallback_ts = _now_utc()
    rows = [
        _event_row_dict(
            event=event,
            business_profile_id=api_key_row.business_profile_id,
            api_key_id=api_key_row.id,
            fallback_ts=fallback_ts,
        )
        for event in payload.events
    ]

    # Use ON CONFLICT DO NOTHING against the partial unique index on
    # (business_profile_id, request_id) WHERE request_id IS NOT NULL.
    # Events without a request_id always insert.
    stmt = (
        pg_insert(UsageEvent.__table__)
        .values(rows)
        .on_conflict_do_nothing(
            index_elements=["business_profile_id", "request_id"],
        )
        .returning(UsageEvent.__table__.c.id)
    )
    result = await db.execute(stmt)
    inserted_ids = [row[0] for row in result.fetchall()]
    inserted_count = len(inserted_ids)

    # Bump last_used_at on the api key.
    await db.execute(
        update(ApiKey)
        .where(ApiKey.id == api_key_row.id)
        .values(last_used_at=fallback_ts)
    )
    await db.commit()

    deduplicated = max(0, len(rows) - inserted_count)
    logger.info(
        "usage_events ingest business_profile_id=%s api_key_id=%s accepted=%d deduplicated=%d",
        api_key_row.business_profile_id,
        api_key_row.id,
        inserted_count,
        deduplicated,
    )

    # Meter the newly-inserted events into Autumn. Fire-and-forget pattern
    # from tasks.py:683 — never block the SDK callback on Autumn
    # availability. The meter helper sets metered_at/metered_error_at
    # internally for idempotency and backfill resumability.
    if inserted_ids:
        try:
            inserted_rows = (
                await db.execute(
                    select(UsageEvent).where(UsageEvent.id.in_(inserted_ids))
                )
            ).scalars().all()
            meter_result = await hybrie_meter.track_hybrie_batch(db, inserted_rows)
            await db.commit()
            if meter_result.failed:
                logger.warning(
                    "usage_events meter partial failure business_profile_id=%s metered=%d failed=%d",
                    api_key_row.business_profile_id,
                    meter_result.metered,
                    meter_result.failed,
                )
        except AutumnError as exc:
            logger.warning(
                "usage_events meter call failed business_profile_id=%s: %s",
                api_key_row.business_profile_id,
                exc.message,
            )
        except Exception:  # noqa: BLE001 — never bubble billing failures to the SDK
            logger.exception(
                "usage_events meter dispatch unexpectedly failed business_profile_id=%s",
                api_key_row.business_profile_id,
            )

    return UsageEventsBulkOut(accepted=inserted_count, deduplicated=deduplicated)


async def _query_summary(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    window: SummaryWindow,
    group_by: SummaryGroupBy,
) -> UsageSummaryOut:
    now = _now_utc()
    from_ts, to_ts = _resolve_window(window, now)

    base = select(
        func.coalesce(func.sum(UsageEvent.input_tokens), 0).label("input_tokens"),
        func.coalesce(func.sum(UsageEvent.output_tokens), 0).label("output_tokens"),
        func.coalesce(func.sum(UsageEvent.cost_gbp), 0).label("cost_gbp"),
        func.count(UsageEvent.id).label("requests"),
    ).where(
        UsageEvent.business_profile_id == business_profile_id,
        UsageEvent.ts >= from_ts,
        UsageEvent.ts < to_ts,
    )

    totals_row = (await db.execute(base)).one()

    if group_by == "provider":
        stmt = (
            base.add_columns(UsageEvent.provider.label("bucket"))
            .group_by(UsageEvent.provider)
            .order_by(desc("cost_gbp"))
        )
    elif group_by == "model":
        stmt = (
            base.add_columns(UsageEvent.model.label("bucket"))
            .group_by(UsageEvent.model)
            .order_by(desc("cost_gbp"))
        )
    else:  # day
        day_bucket = func.date_trunc("day", UsageEvent.ts).label("bucket")
        stmt = (
            base.add_columns(day_bucket)
            .group_by(day_bucket)
            .order_by(day_bucket)
        )

    rows = (await db.execute(stmt)).all()
    points: list[UsageSummaryPoint] = []
    for row in rows:
        # Mapping the row by accessing attributes — the columns are positional
        # so we go through ._mapping for safety.
        mapping = row._mapping
        bucket_value = mapping.get("bucket")
        if isinstance(bucket_value, datetime):
            label = bucket_value.date().isoformat()
            ts_value: Optional[datetime] = bucket_value
        else:
            label = str(bucket_value) if bucket_value is not None else "unknown"
            ts_value = None
        points.append(
            UsageSummaryPoint(
                label=label,
                ts=ts_value,
                input_tokens=int(mapping["input_tokens"] or 0),
                output_tokens=int(mapping["output_tokens"] or 0),
                cost_gbp=float(mapping["cost_gbp"] or 0),
                requests=int(mapping["requests"] or 0),
            )
        )

    totals_mapping = totals_row._mapping
    return UsageSummaryOut(
        points=points,
        totals=UsageSummaryTotals(
            input_tokens=int(totals_mapping["input_tokens"] or 0),
            output_tokens=int(totals_mapping["output_tokens"] or 0),
            cost_gbp=float(totals_mapping["cost_gbp"] or 0),
            requests=int(totals_mapping["requests"] or 0),
        ),
        meta=UsageSummaryMeta(
            window=window,
            group_by=group_by,
            **{"from": from_ts},
            to=to_ts,
        ),
    )


@router.get("/summary", response_model=UsageSummaryOut, response_model_by_alias=True)
async def usage_summary(
    request: Request,
    window: SummaryWindow = Query(default="7d"),
    group_by: SummaryGroupBy = Query(default="day"),
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict[str, Any] = Depends(deps.get_current_user),
) -> UsageSummaryOut:
    """Aggregated usage for the UsageChart card."""
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=None,
        required=True,
        context="usage summary",
    )
    if scope is None:
        raise HTTPException(status_code=400, detail="business_profile_id is required")

    return await _query_summary(
        db,
        business_profile_id=scope.business_profile_id,
        window=window,
        group_by=group_by,
    )


@router.get("/events", response_model=UsageEventListOut)
async def list_usage_events(
    request: Request,
    limit: int = Query(default=50, ge=1, le=500),
    cursor: Optional[str] = Query(default=None),
    provider: Optional[str] = Query(default=None),
    model: Optional[str] = Query(default=None),
    mode: Optional[UsageMode] = Query(default=None),
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict[str, Any] = Depends(deps.get_current_user),
) -> UsageEventListOut:
    """Paginated newest-first events for the UsageTable card.

    Cursor is the ISO-8601 ``ts`` of the last row in the previous page.
    """
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=None,
        required=True,
        context="list usage events",
    )
    if scope is None:
        raise HTTPException(status_code=400, detail="business_profile_id is required")

    stmt = (
        select(UsageEvent)
        .where(UsageEvent.business_profile_id == scope.business_profile_id)
        .order_by(UsageEvent.ts.desc())
        .limit(limit + 1)
    )
    if provider:
        stmt = stmt.where(UsageEvent.provider == provider.strip().lower())
    if model:
        stmt = stmt.where(UsageEvent.model == model)
    if mode:
        stmt = stmt.where(UsageEvent.mode == mode)
    if cursor:
        try:
            cursor_ts = datetime.fromisoformat(cursor)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Invalid cursor") from exc
        stmt = stmt.where(UsageEvent.ts < cursor_ts)

    result = await db.execute(stmt)
    rows = list(result.scalars().all())
    next_cursor: Optional[str] = None
    if len(rows) > limit:
        rows = rows[:limit]
        next_cursor = rows[-1].ts.isoformat()
    return UsageEventListOut(
        events=[_row_to_out(row) for row in rows],
        next_cursor=next_cursor,
    )
