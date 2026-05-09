"""choreo_orchestrate REST API.

Three endpoints, all authenticated and scoped to a business profile
the caller is a member of.

  POST   /plans                 publish a Plan and emit the Choreo event
  GET    /plans/{plan_id}       load plan + every handoff persisted
  POST   /plans/{plan_id}/andon toggle the andon flag (pauses new spawns)

Multi-tenancy
- POST requires plan.business_profile_id; user must be a ProfileMember
  of that profile or the request is denied (403).
- GET / andon: 404 if the plan's business_profile_id doesn't match a
  profile the caller is a member of. Returning 404 (not 403) avoids
  leaking the existence of plans across tenants.
"""
from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.core.database import get_db
from app.models.user import ProfileMember
from app.services.choreo_orchestrate import (
    DEFAULT_TRIGGER_EVENT,
    Plan,
    PlanValidationError,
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


@router.get("/plans/{plan_id}", response_model=PlanOut)
async def get_plan_endpoint(
    plan_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
) -> PlanOut:
    """Return the full Plan row + all persisted handoffs in attempt
    order per task. Returns 404 when the plan doesn't exist OR when it
    belongs to a profile the caller is not a member of (avoids leaking
    cross-tenant existence)."""
    user_id = _coerce_user_uuid(current_user)
    repo = ChoreoOrchestrateRepository()

    # Scope check before full load: cheap and avoids returning data on
    # an unauthorized hit.
    try:
        plan_bp_id = await repo.get_plan_business_profile_id(db, plan_id)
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

    await _assert_user_in_profile(
        db,
        business_profile_id=plan_bp_id,
        user_id=user_id,
        not_found_status=status.HTTP_404_NOT_FOUND,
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
    await _assert_user_in_profile(
        db,
        business_profile_id=plan_bp_id,
        user_id=user_id,
        not_found_status=status.HTTP_404_NOT_FOUND,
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
