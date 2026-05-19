"""Repository for choreo_orchestrate plan + handoff rows.

Async API over the SQLAlchemy models in `app.models.choreo_orchestrate`.
Owns the Pydantic <-> ORM round-trip so the runner and sinks never
touch SQLAlchemy directly.

Idempotency: persist_handoff uses (plan_id, task_name, attempt) as the
natural key. A Choreo step replay rewrites the same row rather than
appending a duplicate, which matches `step.run`'s replay-on-restart
semantics.
"""
from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import ValidationError

from app.models.choreo_orchestrate import ChoreoHandoffRow, ChoreoPlanRow
from app.services.choreo_orchestrate.handoff import (
    Handoff,
    HandoffStatus,
    VerifierVerdict,
)
from app.services.choreo_orchestrate.plan import Plan, TaskRunStatus


def _handoff_to_row_dict(handoff: Handoff, plan_id: UUID) -> dict[str, Any]:
    return {
        "plan_id": plan_id,
        "task_name": handoff.target,
        "attempt": handoff.attempt,
        "status": handoff.status.value,
        "summary": handoff.summary,
        "artifacts": list(handoff.artifacts),
        "notes": list(handoff.notes),
        "follow_ups": list(handoff.follow_ups),
        "verdict": handoff.verdict.value if handoff.verdict else None,
        "evidence": dict(handoff.evidence),
        "failure_mode": handoff.failure_mode,
        "error_text": handoff.error_text,
        "started_at": handoff.started_at,
        "finished_at": handoff.finished_at,
    }


def _row_to_handoff(row: ChoreoHandoffRow, *, session_id: str) -> Handoff:
    return Handoff(
        session_id=session_id,
        target=row.task_name,
        attempt=row.attempt,
        status=HandoffStatus(row.status),
        summary=row.summary or "",
        artifacts=list(row.artifacts or []),
        notes=list(row.notes or []),
        follow_ups=list(row.follow_ups or []),
        verdict=VerifierVerdict(row.verdict) if row.verdict else None,
        evidence=dict(row.evidence or {}),
        failure_mode=row.failure_mode,
        error_text=row.error_text,
        started_at=row.started_at,
        finished_at=row.finished_at,
    )


def _task_status_from_handoff(
    handoff: Handoff,
    *,
    max_attempts: int | None = None,
) -> TaskRunStatus:
    """Map a persisted handoff to the plan state row.

    If the handoff is retryable and attempts remain, the task is still
    pending from the plan's perspective. Otherwise the worker outcome becomes
    the task's terminal state.
    """
    if (
        max_attempts is not None
        and handoff.is_retryable_failure
        and handoff.attempt < max_attempts
    ):
        return TaskRunStatus.PENDING
    return {
        HandoffStatus.SUCCESS: TaskRunStatus.SUCCESS,
        HandoffStatus.PARTIAL: TaskRunStatus.PARTIAL,
        HandoffStatus.BLOCKED: TaskRunStatus.BLOCKED,
        HandoffStatus.ERROR: TaskRunStatus.ERROR,
        HandoffStatus.FAILURE: TaskRunStatus.ERROR,
    }[handoff.status]


class ChoreoOrchestrateRepository:
    """Persistence façade for plans and handoffs.

    All methods take an `AsyncSession` so callers control the
    transaction boundary (matches the rest of the codebase).
    """

    async def create_plan(self, db: AsyncSession, plan: Plan) -> UUID:
        """Insert a new Plan row. Returns the generated UUID.

        plan.business_profile_id and plan.user_id (when set) are mirrored
        onto the row so downstream queries can scope efficiently via the
        indexed columns without re-parsing plan_json.
        """
        bp_id: UUID | None = None
        if plan.business_profile_id:
            bp_id = UUID(plan.business_profile_id)
        user_id: UUID | None = None
        if plan.user_id:
            try:
                user_id = UUID(plan.user_id)
            except (TypeError, ValueError):
                user_id = None
        row = ChoreoPlanRow(
            session_id=plan.session_id,
            business_profile_id=bp_id,
            user_id=user_id,
            root_slug=plan.root_slug,
            goal=plan.goal,
            summary=plan.summary,
            plan_json=plan.model_dump(mode="json"),
            state_json={t.name: TaskRunStatus.PENDING.value for t in plan.tasks},
            andon=False,
        )
        db.add(row)
        await db.flush()
        return row.id

    async def get_plan_business_profile_id(
        self,
        db: AsyncSession,
        plan_id: UUID,
    ) -> UUID | None:
        """Return the business_profile_id stored on a plan row.

        Used by API handlers to enforce row-level scoping without
        loading the full plan + handoffs. Raises if the plan doesn't
        exist (caller maps to 404).
        """
        result = await db.execute(
            select(ChoreoPlanRow.business_profile_id).where(ChoreoPlanRow.id == plan_id)
        )
        return result.scalar_one()

    async def get_plan_user_id(
        self,
        db: AsyncSession,
        plan_id: UUID,
    ) -> UUID | None:
        """Return the user_id stored on a plan row.

        Used to enforce per-tenant-user scoping (e.g. "my runs" surfaces,
        per-user audit, optional row-level access checks). Raises if the
        plan doesn't exist (caller maps to 404).
        """
        result = await db.execute(
            select(ChoreoPlanRow.user_id).where(ChoreoPlanRow.id == plan_id)
        )
        return result.scalar_one()

    async def persist_handoff(
        self,
        db: AsyncSession,
        plan_id: UUID,
        handoff: Handoff,
    ) -> None:
        """Upsert a handoff row keyed by (plan_id, task_name, attempt).

        Postgres ON CONFLICT DO UPDATE so durable replay rewrites
        instead of duplicating.
        """
        payload = _handoff_to_row_dict(handoff, plan_id=plan_id)
        stmt = pg_insert(ChoreoHandoffRow).values(**payload)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_choreo_handoffs_plan_task_attempt",
            set_={
                "status": stmt.excluded.status,
                "summary": stmt.excluded.summary,
                "artifacts": stmt.excluded.artifacts,
                "notes": stmt.excluded.notes,
                "follow_ups": stmt.excluded.follow_ups,
                "verdict": stmt.excluded.verdict,
                "evidence": stmt.excluded.evidence,
                "failure_mode": stmt.excluded.failure_mode,
                "error_text": stmt.excluded.error_text,
                "started_at": stmt.excluded.started_at,
                "finished_at": stmt.excluded.finished_at,
            },
        )
        await db.execute(stmt)

    async def update_plan_state(
        self,
        db: AsyncSession,
        plan_id: UUID,
        statuses: dict[str, TaskRunStatus],
    ) -> None:
        """Replace the plan's state_json with the latest per-task status."""
        result = await db.execute(
            select(ChoreoPlanRow).where(ChoreoPlanRow.id == plan_id)
        )
        plan_row = result.scalar_one()
        plan_row.state_json = {name: s.value for name, s in statuses.items()}

    async def checkpoint_handoff_state(
        self,
        db: AsyncSession,
        plan_id: UUID,
        handoff: Handoff,
    ) -> None:
        """Advance state_json for a single persisted handoff.

        This gives restore/list views a durable checkpoint before the whole
        plan reaches final quiescence. The authoritative audit record remains
        the handoff row; this state is a compact per-task summary.
        """
        result = await db.execute(
            select(ChoreoPlanRow).where(ChoreoPlanRow.id == plan_id)
        )
        plan_row = result.scalar_one()
        max_attempts: int | None = None
        try:
            plan = Plan.model_validate(plan_row.plan_json)
            max_attempts = plan.task(handoff.target).max_attempts
        except (KeyError, TypeError, ValueError, ValidationError):
            max_attempts = None

        state = dict(plan_row.state_json or {})
        state[handoff.target] = _task_status_from_handoff(
            handoff,
            max_attempts=max_attempts,
        ).value
        plan_row.state_json = state

    async def set_andon(
        self,
        db: AsyncSession,
        plan_id: UUID,
        andon: bool,
    ) -> None:
        """Toggle the andon flag. New spawns must respect this when set."""
        result = await db.execute(
            select(ChoreoPlanRow).where(ChoreoPlanRow.id == plan_id)
        )
        plan_row = result.scalar_one()
        plan_row.andon = andon

    async def purge_plan(
        self,
        db: AsyncSession,
        plan_id: UUID,
    ) -> None:
        """Delete a plan and its handoffs.

        The handoff foreign key uses ON DELETE CASCADE; this method is the
        UI cleanup path for dead/failed Choreo runs after callers have already
        performed tenant scoping and raised Andon as a stop signal.
        """
        result = await db.execute(
            select(ChoreoPlanRow).where(ChoreoPlanRow.id == plan_id)
        )
        plan_row = result.scalar_one()
        await db.delete(plan_row)

    async def is_andon_raised(
        self,
        db: AsyncSession,
        plan_id: UUID,
    ) -> bool:
        """Return whether the plan's andon flag is raised."""
        result = await db.execute(
            select(ChoreoPlanRow.andon).where(ChoreoPlanRow.id == plan_id)
        )
        return bool(result.scalar_one())

    async def load_plan(
        self,
        db: AsyncSession,
        plan_id: UUID,
    ) -> tuple[Plan, list[Handoff]]:
        """Load a Plan + every handoff row, ordered by (task, attempt)."""
        plan_result = await db.execute(
            select(ChoreoPlanRow).where(ChoreoPlanRow.id == plan_id)
        )
        plan_row = plan_result.scalar_one()
        plan = Plan.model_validate(plan_row.plan_json)

        handoff_result = await db.execute(
            select(ChoreoHandoffRow)
            .where(ChoreoHandoffRow.plan_id == plan_id)
            .order_by(ChoreoHandoffRow.task_name, ChoreoHandoffRow.attempt)
        )
        rows = handoff_result.scalars().all()
        handoffs = [_row_to_handoff(row, session_id=plan.session_id) for row in rows]
        return plan, handoffs
