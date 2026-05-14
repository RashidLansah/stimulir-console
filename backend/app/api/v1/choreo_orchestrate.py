"""choreo_orchestrate REST API.

Five endpoints, all authenticated and scoped to a business profile
the caller is a member of.

  POST   /plans                  publish a Plan and emit the Choreo event
  GET    /plans/{plan_id}        load plan + every handoff persisted
  GET    /plans/{plan_id}/events SSE stream of handoff events as they land
  POST   /plans/{plan_id}/andon  toggle the andon flag (pauses new spawns)
  DELETE /plans/{plan_id}        purge a plan + handoffs after best-effort stop

Multi-tenancy
- POST requires plan.business_profile_id; user must be a ProfileMember
  of that profile or the request is denied (403).
- GET / andon / events: 404 if the plan's business_profile_id doesn't
  match a profile the caller is a member of. Returning 404 (not 403)
  avoids leaking the existence of plans across tenants.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any, AsyncGenerator
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import cast, func, select
from sqlalchemy.dialects.postgresql import JSONPATH
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.core.database import get_async_session, get_db
from app.models.choreo_orchestrate import ChoreoHandoffRow
from app.models.user import ProfileMember
from app.services.choreo_orchestrate import (
    DEFAULT_TRIGGER_EVENT,
    Plan,
    PlanValidationError,
    TaskRunStatus,
)
from app.services.choreo_orchestrate.repository import ChoreoOrchestrateRepository

logger = logging.getLogger(__name__)

router = APIRouter()


# =============================================================================
# Pydantic request / response models
# =============================================================================


class PublishPlanRequest(BaseModel):
    """The Plan payload to persist. The shape mirrors the Plan Pydantic
    schema in app.services.choreo_orchestrate.plan; we re-validate it
    here so the API surface stays stable even if the internal model
    grows additional fields.
    """

    plan: dict[str, Any] = Field(
        ...,
        description="Full Plan dict — see Plan / Task in choreo_orchestrate",
    )


class PublishPlanResponse(BaseModel):
    plan_id: str
    event_id: str | None = Field(
        default=None,
        description="Choreo event id if emission succeeded; null when "
        "Choreo event emission was skipped or failed (the plan row was "
        "still persisted; the runner can pick it up by other means).",
    )


class PlanListItem(BaseModel):
    plan_id: str
    session_id: str
    root_slug: str
    summary: str
    statuses: dict[str, str]
    andon: bool
    created_at: str
    updated_at: str
    is_active: bool = Field(
        description="True when at least one task is still pending or running.",
    )


class PlanListResponse(BaseModel):
    plans: list[PlanListItem]
    active_count: int
    total_count: int
    limit: int
    offset: int
    has_next: bool


class HandoffOut(BaseModel):
    target: str
    attempt: int
    status: str
    summary: str = ""
    artifacts: list[dict[str, Any]] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    follow_ups: list[str] = Field(default_factory=list)
    verdict: str | None = None
    evidence: dict[str, Any] = Field(default_factory=dict)
    failure_mode: str | None = None
    error_text: str | None = None


class PlanOut(BaseModel):
    plan_id: str
    session_id: str
    root_slug: str
    goal: str
    summary: str
    plan: dict[str, Any]
    statuses: dict[str, str]
    andon: bool
    handoffs: list[HandoffOut]


class AndonRequest(BaseModel):
    andon: bool


class AndonResponse(BaseModel):
    plan_id: str
    andon: bool


class PurgePlanResponse(BaseModel):
    plan_id: str
    purged: bool
    stopped: bool = Field(
        description="True when Andon was raised before deleting the run.",
    )


def _coerce_plan_statuses(raw: Any) -> dict[str, str]:
    """Normalize persisted plan state across JSONB decoder variants."""
    value = raw
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return {}
    if not isinstance(value, dict):
        return {}
    return {str(key): str(status) for key, status in value.items()}


def _plan_has_in_flight_status(statuses: dict[str, str], *, andon: bool) -> bool:
    if andon:
        return False
    in_flight = {TaskRunStatus.PENDING.value, TaskRunStatus.RUNNING.value}
    return any(status in in_flight for status in statuses.values())


_ACTIVE_PLAN_JSONPATH = '$.* ? (@ == "pending" || @ == "running")'


def _active_plan_jsonpath_filter(state_json: Any) -> Any:
    """Postgres requires the JSONPath argument to be typed explicitly."""
    return func.jsonb_path_exists(state_json, cast(_ACTIVE_PLAN_JSONPATH, JSONPATH))


# =============================================================================
# Multi-tenant scoping helpers
# =============================================================================


def _coerce_user_uuid(current_user: dict) -> UUID:
    raw = str(current_user.get("id") or "").strip()
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="missing user id",
        )
    try:
        return UUID(raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid user id",
        ) from exc


async def _assert_user_in_profile(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    user_id: UUID,
    not_found_status: int = status.HTTP_403_FORBIDDEN,
) -> None:
    """Raise HTTPException(403 / 404) when the user is not a member of
    the named profile. POST uses 403 (intent to act on a known scope);
    GET and andon use 404 to avoid leaking existence across tenants.
    """
    result = await db.execute(
        select(ProfileMember.id).where(
            ProfileMember.profile_id == business_profile_id,
            ProfileMember.user_id == user_id,
        )
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=not_found_status,
            detail="not a member of the target business profile"
            if not_found_status == status.HTTP_403_FORBIDDEN
            else "plan not found",
        )


async def _assert_user_owns_plan(
    db: AsyncSession,
    *,
    plan_id: UUID,
    plan_bp_id: UUID,
    plan_user_id: UUID | None,
    caller_user_id: UUID,
    not_found_status: int = status.HTTP_404_NOT_FOUND,
) -> None:
    """Strict per-tenant-user isolation for plan-touching endpoints.

    Choreo runs are attributed at the user level (``choreo_plans.user_id``).
    A teammate's plans must NOT leak into another user's surface — even
    inside the same business profile. Pre-migration rows have
    ``user_id IS NULL`` and are treated as not-yours (404) to be safe.

    Always returns 404 (not 403) so the API doesn't reveal whether a
    plan exists in someone else's space.
    """
    # Membership check first — if the caller isn't in the profile at all,
    # 404 immediately (same as the cross-tenant case).
    await _assert_user_in_profile(
        db,
        business_profile_id=plan_bp_id,
        user_id=caller_user_id,
        not_found_status=not_found_status,
    )
    if plan_user_id is None or plan_user_id != caller_user_id:
        raise HTTPException(
            status_code=not_found_status,
            detail=f"plan {plan_id} not found",
        )


# =============================================================================
# Choreo event emission helper
# =============================================================================


async def _emit_published_event(plan_id: UUID) -> str | None:
    """Best-effort: ask the shared Choreo client to emit the
    plan_published event. Logged-and-swallowed on failure so a Choreo
    outage doesn't block plan persistence.
    """
    try:
        from app.services.choreo_runtime import choreo
    except Exception:
        logger.warning(
            "choreo_orchestrate: choreo_runtime unavailable; "
            "skipping event emission for plan_id=%s",
            plan_id,
        )
        return None

    try:
        result = await choreo.send_event(
            DEFAULT_TRIGGER_EVENT,
            {"plan_id": str(plan_id)},
            idempotency_key=f"choreo_orchestrate:{plan_id}",
        )
        if isinstance(result, dict):
            event_id = result.get("id") or result.get("event_id")
            return str(event_id) if event_id else None
        return None
    except Exception as exc:
        logger.warning(
            "choreo_orchestrate: failed to emit plan_published event "
            "for plan_id=%s: %s",
            plan_id,
            exc,
        )
        return None


# =============================================================================
# Endpoints
# =============================================================================


@router.post(
    "/plans",
    response_model=PublishPlanResponse,
    status_code=status.HTTP_201_CREATED,
)
async def publish_plan_endpoint(
    payload: PublishPlanRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
) -> PublishPlanResponse:
    """Validate a Plan, persist it, and emit the Choreo trigger event.

    Plans must declare `business_profile_id`; the caller is verified
    against the profile membership table before persistence.
    """
    user_id = _coerce_user_uuid(current_user)
    try:
        plan = Plan.model_validate(payload.plan)
    except PlanValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"plan validation failed: {exc}",
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"plan parse failed: {exc}",
        ) from exc

    if not plan.business_profile_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="plan.business_profile_id is required",
        )
    try:
        bp_id = UUID(plan.business_profile_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="plan.business_profile_id must be a UUID",
        ) from exc

    await _assert_user_in_profile(
        db,
        business_profile_id=bp_id,
        user_id=user_id,
        not_found_status=status.HTTP_403_FORBIDDEN,
    )

    # Strict per-user attribution: the publisher is always the caller.
    # Any spoofed plan.user_id in the payload is overridden — clients
    # cannot publish a plan on someone else's behalf.
    plan = plan.model_copy(update={"user_id": str(user_id)})

    repo = ChoreoOrchestrateRepository()
    try:
        plan_id = await repo.create_plan(db, plan)
        await db.commit()
    except Exception:
        await db.rollback()
        logger.exception("choreo_orchestrate: failed to persist plan")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="failed to persist plan",
        )

    event_id = await _emit_published_event(plan_id)
    return PublishPlanResponse(plan_id=str(plan_id), event_id=event_id)


@router.get("/plans", response_model=PlanListResponse)
async def list_plans_endpoint(
    business_profile_id: UUID,
    active_only: bool = False,
    limit: int = 25,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
) -> PlanListResponse:
    """Recent plans the **caller** initiated, scoped to one business
    profile. Strict per-tenant-user isolation: a teammate's runs never
    surface here, even within the same org. Pre-migration plans with
    ``user_id IS NULL`` are also excluded (legacy rows have no proven
    owner).

    `active_only=true` returns only plans whose state_json has at
    least one pending / running task and no raised andon stop.
    """
    user_id = _coerce_user_uuid(current_user)
    await _assert_user_in_profile(
        db,
        business_profile_id=business_profile_id,
        user_id=user_id,
        not_found_status=status.HTTP_403_FORBIDDEN,
    )
    limit = max(1, min(int(limit or 25), 100))
    offset = max(0, int(offset or 0))

    from app.models.choreo_orchestrate import ChoreoPlanRow

    items: list[PlanListItem] = []

    # Strict per-tenant-user isolation: always filter to the caller's
    # plans and drop legacy unattributed rows (user_id IS NULL).
    mine_filter = (ChoreoPlanRow.user_id == user_id,)

    if active_only:
        active_filter = (
            ChoreoPlanRow.business_profile_id == business_profile_id,
            ChoreoPlanRow.andon.is_(False),
            _active_plan_jsonpath_filter(ChoreoPlanRow.state_json),
            *mine_filter,
        )
        active_count = int(
            (
                await db.execute(
                    select(func.count())
                    .select_from(ChoreoPlanRow)
                    .where(*active_filter)
                )
            ).scalar_one()
            or 0
        )
        total_count = active_count
        rows = (
            await db.execute(
                select(ChoreoPlanRow)
                .where(*active_filter)
                .order_by(ChoreoPlanRow.updated_at.desc())
                .offset(offset)
                .limit(limit)
            )
        ).scalars().all()
        page_rows = []
        for row in rows:
            statuses = _coerce_plan_statuses(row.state_json)
            page_rows.append(
                (
                    row,
                    statuses,
                    _plan_has_in_flight_status(statuses, andon=bool(row.andon)),
                )
            )
    else:
        base_filter = (
            ChoreoPlanRow.business_profile_id == business_profile_id,
            *mine_filter,
        )
        total_count = int(
            (
                await db.execute(
                    select(func.count())
                    .select_from(ChoreoPlanRow)
                    .where(*base_filter)
                )
            ).scalar_one()
            or 0
        )
        active_count = int(
            (
                await db.execute(
                    select(func.count())
                    .select_from(ChoreoPlanRow)
                    .where(
                        *base_filter,
                        ChoreoPlanRow.andon.is_(False),
                        _active_plan_jsonpath_filter(ChoreoPlanRow.state_json),
                    )
                )
            ).scalar_one()
            or 0
        )
        rows = (
            await db.execute(
                select(ChoreoPlanRow)
                .where(*base_filter)
                .order_by(ChoreoPlanRow.updated_at.desc())
                .offset(offset)
                .limit(limit)
            )
        ).scalars().all()
        page_rows = [
            (
                row,
                _coerce_plan_statuses(row.state_json),
                _plan_has_in_flight_status(
                    _coerce_plan_statuses(row.state_json),
                    andon=bool(row.andon),
                ),
            )
            for row in rows
        ]

    for row, statuses, is_active in page_rows:
        items.append(
            PlanListItem(
                plan_id=str(row.id),
                session_id=row.session_id,
                root_slug=row.root_slug,
                summary=row.summary or "",
                statuses=statuses,
                andon=bool(row.andon),
                created_at=row.created_at.isoformat() if row.created_at else "",
                updated_at=row.updated_at.isoformat() if row.updated_at else "",
                is_active=is_active,
            )
        )
    return PlanListResponse(
        plans=items,
        active_count=active_count,
        total_count=total_count,
        limit=limit,
        offset=offset,
        has_next=(offset + limit) < total_count,
    )


@router.get("/plans/{plan_id}", response_model=PlanOut)
async def get_plan_endpoint(
    plan_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
) -> PlanOut:
    """Return the full Plan row + all persisted handoffs in attempt
    order per task. Returns 404 when the plan doesn't exist, belongs to
    a profile the caller is not a member of, OR belongs to a different
    user inside the same profile. Strict per-user isolation — teammates'
    plans never surface here."""
    user_id = _coerce_user_uuid(current_user)
    repo = ChoreoOrchestrateRepository()

    # Scope check before full load: cheap and avoids returning data on
    # an unauthorized hit.
    try:
        plan_bp_id = await repo.get_plan_business_profile_id(db, plan_id)
        plan_user_id = await repo.get_plan_user_id(db, plan_id)
    except Exception as exc:
        message = str(exc).lower()
        if "no row" in message or "no result" in message:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"plan {plan_id} not found",
            ) from exc
        logger.exception("choreo_orchestrate: failed to resolve plan %s", plan_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="failed to load plan",
        ) from exc

    if plan_bp_id is None:
        # Pre-multi-tenancy plan — refuse to surface; covered by tests.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"plan {plan_id} not found",
        )

    await _assert_user_owns_plan(
        db,
        plan_id=plan_id,
        plan_bp_id=plan_bp_id,
        plan_user_id=plan_user_id,
        caller_user_id=user_id,
    )

    try:
        plan, handoffs = await repo.load_plan(db, plan_id)
    except Exception as exc:
        # NoResultFound bubbles up from scalar_one when the row doesn't
        # exist; treat any load error here as a 404 / 500 split.
        message = str(exc).lower()
        if "no row" in message or "no result" in message:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"plan {plan_id} not found",
            ) from exc
        logger.exception("choreo_orchestrate: failed to load plan %s", plan_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="failed to load plan",
        ) from exc

    # Reconstruct the latest status per task from the handoff history.
    statuses: dict[str, str] = {t.name: "pending" for t in plan.tasks}
    for h in handoffs:
        # Last handoff per task wins; iterating in attempt order means
        # the loop ends with the most recent.
        statuses[h.target] = h.status.value

    handoff_outs = [
        HandoffOut(
            target=h.target,
            attempt=h.attempt,
            status=h.status.value,
            summary=h.summary,
            artifacts=h.artifacts,
            notes=h.notes,
            follow_ups=h.follow_ups,
            verdict=h.verdict.value if h.verdict else None,
            evidence=h.evidence,
            failure_mode=h.failure_mode,
            error_text=h.error_text,
        )
        for h in handoffs
    ]

    return PlanOut(
        plan_id=str(plan_id),
        session_id=plan.session_id,
        root_slug=plan.root_slug,
        goal=plan.goal,
        summary=plan.summary,
        plan=plan.model_dump(mode="json"),
        statuses=statuses,
        andon=False,  # andon flag persisted on row but not surfaced
                       # via load_plan today; future: include in repo output
        handoffs=handoff_outs,
    )


# =============================================================================
# SSE handoff stream
# =============================================================================


# Poll interval and timeout chosen to match useAgentChat's existing SSE
# rhythms; both are overridable for tests.
_SSE_POLL_INTERVAL_SECONDS = 1.0
_SSE_OVERALL_TIMEOUT_SECONDS = 60 * 60  # 1h hard cap so connections don't leak
_SSE_QUIESCENT_GRACE_SECONDS = 5  # keep streaming briefly after quiescence


def _serialize_handoff_row(row: ChoreoHandoffRow) -> dict[str, Any]:
    return {
        "task_name": row.task_name,
        "attempt": row.attempt,
        "status": row.status,
        "summary": row.summary or "",
        "artifacts": list(row.artifacts or []),
        "notes": list(row.notes or []),
        "follow_ups": list(row.follow_ups or []),
        "verdict": row.verdict,
        "evidence": row.evidence or {},
        "failure_mode": row.failure_mode,
        "error_text": row.error_text,
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
    }


def _format_sse(event: str, data: dict[str, Any]) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n".encode()


async def _handoff_event_stream(
    plan_id: UUID,
    *,
    poll_interval: float = _SSE_POLL_INTERVAL_SECONDS,
    overall_timeout_seconds: float = _SSE_OVERALL_TIMEOUT_SECONDS,
    quiescent_grace_seconds: float = _SSE_QUIESCENT_GRACE_SECONDS,
) -> AsyncGenerator[bytes, None]:
    """Yield handoff.written / plan.quiescent / plan.timeout SSE events.

    Polls the choreo_handoffs table for new rows since the last seen
    `created_at` timestamp. After every wave of handoffs, checks the
    plan's state_json: if no task is still PENDING or RUNNING, emit
    plan.quiescent and stream for `quiescent_grace_seconds` more (catches
    a late-arriving handoff from a concurrent worker) before closing.
    """
    started = datetime.now(timezone.utc)
    last_seen_created_at: datetime | None = None

    while True:
        elapsed = (datetime.now(timezone.utc) - started).total_seconds()
        if elapsed > overall_timeout_seconds:
            yield _format_sse(
                "plan.timeout",
                {"plan_id": str(plan_id), "elapsed_seconds": int(elapsed)},
            )
            return

        async with get_async_session() as db:
            stmt = (
                select(ChoreoHandoffRow)
                .where(ChoreoHandoffRow.plan_id == plan_id)
                .order_by(ChoreoHandoffRow.created_at.asc(), ChoreoHandoffRow.attempt.asc())
            )
            if last_seen_created_at is not None:
                stmt = stmt.where(ChoreoHandoffRow.created_at > last_seen_created_at)

            result = await db.execute(stmt)
            new_rows: list[ChoreoHandoffRow] = list(result.scalars().all())

            for row in new_rows:
                yield _format_sse(
                    "handoff.written",
                    {"plan_id": str(plan_id), **_serialize_handoff_row(row)},
                )
                if row.failure_mode:
                    yield _format_sse(
                        "failure.classified",
                        {
                            "plan_id": str(plan_id),
                            "task_name": row.task_name,
                            "attempt": row.attempt,
                            "failure_mode": row.failure_mode,
                            "error_text": row.error_text,
                        },
                    )
                if row.created_at and (
                    last_seen_created_at is None or row.created_at > last_seen_created_at
                ):
                    last_seen_created_at = row.created_at

            # Check quiescence by reading plan.state_json
            try:
                from app.models.choreo_orchestrate import ChoreoPlanRow

                plan_result = await db.execute(
                    select(ChoreoPlanRow.state_json, ChoreoPlanRow.andon).where(
                        ChoreoPlanRow.id == plan_id
                    )
                )
                state_json, andon = plan_result.one()
            except Exception:
                state_json, andon = None, False

        if andon:
            yield _format_sse("plan.andon_raised", {"plan_id": str(plan_id)})

        normalized_state = _coerce_plan_statuses(state_json)
        if normalized_state:
            if not _plan_has_in_flight_status(normalized_state, andon=bool(andon)):
                yield _format_sse(
                    "plan.quiescent",
                    {"plan_id": str(plan_id), "statuses": normalized_state},
                )
                # Brief grace window so a late-arriving handoff still
                # reaches the client.
                await asyncio.sleep(quiescent_grace_seconds)
                # One last poll for any rows that landed during grace.
                async with get_async_session() as db:
                    grace_stmt = (
                        select(ChoreoHandoffRow)
                        .where(ChoreoHandoffRow.plan_id == plan_id)
                        .order_by(
                            ChoreoHandoffRow.created_at.asc(),
                            ChoreoHandoffRow.attempt.asc(),
                        )
                    )
                    if last_seen_created_at is not None:
                        grace_stmt = grace_stmt.where(
                            ChoreoHandoffRow.created_at > last_seen_created_at
                        )
                    grace_rows = (await db.execute(grace_stmt)).scalars().all()
                    for row in grace_rows:
                        yield _format_sse(
                            "handoff.written",
                            {"plan_id": str(plan_id), **_serialize_handoff_row(row)},
                        )
                return

        await asyncio.sleep(poll_interval)


@router.get(
    "/plans/{plan_id}/events",
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def stream_plan_events_endpoint(
    plan_id: UUID,
    current_user: dict = Depends(deps.get_current_user),
) -> StreamingResponse:
    """SSE stream of handoff events for a single plan. Events:

      event: handoff.written         data: {plan_id, task_name, attempt, status, ...}
      event: failure.classified      data: {plan_id, task_name, attempt, failure_mode, error_text}
      event: plan.andon_raised       data: {plan_id}
      event: plan.quiescent          data: {plan_id, statuses}
      event: plan.timeout            data: {plan_id, elapsed_seconds}

    Closes after plan.quiescent (with a brief grace window) or
    plan.timeout. Cross-tenant access returns 404 before the stream opens.
    """
    user_id = _coerce_user_uuid(current_user)
    repo = ChoreoOrchestrateRepository()

    async with get_async_session() as db:
        try:
            plan_bp_id = await repo.get_plan_business_profile_id(db, plan_id)
            plan_user_id = await repo.get_plan_user_id(db, plan_id)
        except Exception as exc:
            message = str(exc).lower()
            if "no row" in message or "no result" in message:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"plan {plan_id} not found",
                ) from exc
            logger.exception("choreo_orchestrate: failed to resolve plan %s", plan_id)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="failed to load plan",
            ) from exc

        if plan_bp_id is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"plan {plan_id} not found",
            )

        await _assert_user_owns_plan(
            db,
            plan_id=plan_id,
            plan_bp_id=plan_bp_id,
            plan_user_id=plan_user_id,
            caller_user_id=user_id,
        )

    return StreamingResponse(
        _handoff_event_stream(plan_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # disable proxy buffering
        },
    )


@router.post("/plans/{plan_id}/andon", response_model=AndonResponse)
async def toggle_andon_endpoint(
    plan_id: UUID,
    payload: AndonRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
) -> AndonResponse:
    """Raise or clear the andon flag. Set true to pause new spawns
    across the plan's subtree (a running task in flight finishes; new
    work is gated until cleared). Mirrors the Cursor plugin's
    `:rotating_light:` semantics. 404 on cross-tenant access."""
    user_id = _coerce_user_uuid(current_user)
    repo = ChoreoOrchestrateRepository()

    try:
        plan_bp_id = await repo.get_plan_business_profile_id(db, plan_id)
        plan_user_id = await repo.get_plan_user_id(db, plan_id)
    except Exception as exc:
        message = str(exc).lower()
        if "no row" in message or "no result" in message:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"plan {plan_id} not found",
            ) from exc
        logger.exception("choreo_orchestrate: failed to resolve plan %s", plan_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="failed to load plan",
        ) from exc

    if plan_bp_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"plan {plan_id} not found",
        )
    await _assert_user_owns_plan(
        db,
        plan_id=plan_id,
        plan_bp_id=plan_bp_id,
        plan_user_id=plan_user_id,
        caller_user_id=user_id,
    )

    try:
        await repo.set_andon(db, plan_id, payload.andon)
        await db.commit()
    except Exception as exc:
        await db.rollback()
        text = str(exc).lower()
        if "no row" in text or "no result" in text:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"plan {plan_id} not found",
            ) from exc
        logger.exception("choreo_orchestrate: failed to set andon for %s", plan_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="failed to update andon",
        ) from exc

    return AndonResponse(plan_id=str(plan_id), andon=payload.andon)


@router.delete("/plans/{plan_id}", response_model=PurgePlanResponse)
async def purge_plan_endpoint(
    plan_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
) -> PurgePlanResponse:
    """Stop and purge a Choreo plan from the worker-status lane.

    This is a cleanup operation for failed/dead runs. It first raises Andon so
    any cooperative runner stops spawning follow-on work, then deletes the plan
    row; handoff rows are removed by the database cascade. Cross-tenant access
    returns 404 to avoid leaking plan existence.
    """
    user_id = _coerce_user_uuid(current_user)
    repo = ChoreoOrchestrateRepository()

    try:
        plan_bp_id = await repo.get_plan_business_profile_id(db, plan_id)
        plan_user_id = await repo.get_plan_user_id(db, plan_id)
    except Exception as exc:
        message = str(exc).lower()
        if "no row" in message or "no result" in message:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"plan {plan_id} not found",
            ) from exc
        logger.exception("choreo_orchestrate: failed to resolve plan %s", plan_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="failed to load plan",
        ) from exc

    if plan_bp_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"plan {plan_id} not found",
        )

    await _assert_user_owns_plan(
        db,
        plan_id=plan_id,
        plan_bp_id=plan_bp_id,
        plan_user_id=plan_user_id,
        caller_user_id=user_id,
    )

    try:
        await repo.set_andon(db, plan_id, True)
        await db.commit()
        await repo.purge_plan(db, plan_id)
        await db.commit()
    except Exception as exc:
        await db.rollback()
        text = str(exc).lower()
        if "no row" in text or "no result" in text:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"plan {plan_id} not found",
            ) from exc
        logger.exception("choreo_orchestrate: failed to purge plan %s", plan_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="failed to purge plan",
        ) from exc

    return PurgePlanResponse(plan_id=str(plan_id), purged=True, stopped=True)
