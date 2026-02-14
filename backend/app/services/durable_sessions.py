import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError

from app.models.durable_session import DurableSessionFork, DurableSessionEvent


class DurableSessionEventTypes:
    # Minimal set (expand as we wire more instrumentation)
    TASK_LEASED = "TASK_LEASED"
    MODE_SELECTED = "MODE_SELECTED"

    PLAN_CREATED = "PLAN_CREATED"
    STEP_STARTED = "STEP_STARTED"
    STEP_COMPLETED = "STEP_COMPLETED"
    STEP_SKIPPED = "STEP_SKIPPED"
    STEP_FAILED = "STEP_FAILED"
    CHECKPOINT_CREATED = "CHECKPOINT_CREATED"

    SUBSTEP_STARTED = "SUBSTEP_STARTED"
    SUBSTEP_COMPLETED = "SUBSTEP_COMPLETED"
    SUBSTEP_FAILED = "SUBSTEP_FAILED"

    CONTEXT_REQUESTED = "CONTEXT_REQUESTED"
    CONTEXT_PROVIDED = "CONTEXT_PROVIDED"
    CONTEXT_DECLINED = "CONTEXT_DECLINED"
    CONTEXT_EXPIRED = "CONTEXT_EXPIRED"
    CONTEXT_NEEDS_REAUTH = "CONTEXT_NEEDS_REAUTH"

    BROWSER_EXECUTION_STARTED = "BROWSER_EXECUTION_STARTED"
    BROWSER_EXECUTION_COMPLETED = "BROWSER_EXECUTION_COMPLETED"
    RAW_OUTPUT_CAPTURED = "RAW_OUTPUT_CAPTURED"
    EXTRACTION_COMPUTED = "EXTRACTION_COMPUTED"
    CONFIDENCE_COMPUTED = "CONFIDENCE_COMPUTED"
    AUTH_PREFLIGHT_OK = "AUTH_PREFLIGHT_OK"
    AUTH_PREFLIGHT_FAILED = "AUTH_PREFLIGHT_FAILED"
    AUTH_PROBE_UNAUTHENTICATED = "AUTH_PROBE_UNAUTHENTICATED"
    TAKEOVER_REQUIRED = "TAKEOVER_REQUIRED"
    TAKEOVER_COMPLETED = "TAKEOVER_COMPLETED"
    AUTOMATION_RESUMED = "AUTOMATION_RESUMED"

    GRADUATION_ATTEMPTED = "GRADUATION_ATTEMPTED"
    GRADUATION_COMPLETED = "GRADUATION_COMPLETED"
    GRADUATION_FAILED = "GRADUATION_FAILED"

    # Bookkeeper reconciliation completion gates (deterministic success verification)
    RECONCILIATION_GATE_PASSED = "RECONCILIATION_GATE_PASSED"
    RECONCILIATION_GATE_FAILED = "RECONCILIATION_GATE_FAILED"

    # Lease watchdog signals (stuck-run immunity)
    LEASE_EXPIRED_RESET = "LEASE_EXPIRED_RESET"
    LEASE_STALLED_RESET = "LEASE_STALLED_RESET"

    HUMAN_ACTION = "HUMAN_ACTION"
    TASK_STATUS_CHANGED = "TASK_STATUS_CHANGED"


async def create_fork(
    db: AsyncSession,
    *,
    session_id: uuid.UUID,
    parent_fork_id: uuid.UUID | None = None,
    created_by: str | None = None,
    reason: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> DurableSessionFork:
    fork = DurableSessionFork(
        session_id=session_id,
        parent_fork_id=parent_fork_id,
        created_by=created_by,
        reason=reason,
        metadata_=metadata or {},
        last_seq=0,
    )
    db.add(fork)
    await db.flush()
    return fork


async def get_latest_fork(db: AsyncSession, *, session_id: uuid.UUID) -> DurableSessionFork | None:
    stmt = (
        select(DurableSessionFork)
        .where(DurableSessionFork.session_id == session_id)
        .order_by(DurableSessionFork.created_at.desc())
        .limit(1)
    )
    res = await db.execute(stmt)
    return res.scalar_one_or_none()


async def get_fork(db: AsyncSession, *, fork_id: uuid.UUID) -> DurableSessionFork | None:
    res = await db.execute(select(DurableSessionFork).where(DurableSessionFork.id == fork_id))
    return res.scalar_one_or_none()


async def append_event(
    db: AsyncSession,
    *,
    session_id: uuid.UUID,
    fork_id: uuid.UUID,
    event_type: str,
    payload: dict[str, Any] | None = None,
    actor_type: str | None = None,
    actor_id: str | None = None,
    idempotency_key: str | None = None,
    txid: str | None = None,
    created_at: datetime | None = None,
) -> DurableSessionEvent:
    """
    Append an event to a fork with monotonically increasing `seq`.

    - Uses SELECT .. FOR UPDATE on the fork row to serialize seq increments.
    - Supports idempotency_key (unique per session+fork+key) to dedupe retries.
    """
    created_at = created_at or datetime.utcnow()

    # Fast path: if idempotency_key is set and event exists, return it.
    if idempotency_key:
        existing_stmt = select(DurableSessionEvent).where(
            DurableSessionEvent.session_id == session_id,
            DurableSessionEvent.fork_id == fork_id,
            DurableSessionEvent.idempotency_key == idempotency_key,
        )
        existing_res = await db.execute(existing_stmt)
        existing = existing_res.scalar_one_or_none()
        if existing:
            return existing

    # Lock fork row for seq increment
    fork_stmt = (
        select(DurableSessionFork)
        .where(DurableSessionFork.id == fork_id)
        .with_for_update()
    )
    fork_res = await db.execute(fork_stmt)
    fork = fork_res.scalar_one()

    next_seq = int(fork.last_seq or 0) + 1
    fork.last_seq = next_seq

    ev = DurableSessionEvent(
        session_id=session_id,
        fork_id=fork_id,
        seq=next_seq,
        event_type=event_type,
        actor_type=actor_type,
        actor_id=actor_id,
        idempotency_key=idempotency_key,
        txid=txid,
        payload=payload or {},
        created_at=created_at,
    )
    db.add(ev)

    try:
        await db.flush()
    except IntegrityError:
        # If idempotency index raced, fetch the existing row.
        if idempotency_key:
            await db.rollback()
            existing_res = await db.execute(
                select(DurableSessionEvent).where(
                    DurableSessionEvent.session_id == session_id,
                    DurableSessionEvent.fork_id == fork_id,
                    DurableSessionEvent.idempotency_key == idempotency_key,
                )
            )
            existing = existing_res.scalar_one()
            return existing
        raise

    return ev


async def ensure_active_fork(
    db: AsyncSession,
    *,
    session_id: uuid.UUID,
    parent_fork_id: uuid.UUID | None = None,
    created_by: str | None = None,
    reason: str | None = None,
    metadata: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
) -> DurableSessionFork:
    """
    Create a new fork for a session.

    If idempotency_key is provided, we store it in fork.metadata and reuse
    an existing fork with the same key (best-effort).
    """
    if idempotency_key:
        stmt = (
            select(DurableSessionFork)
            .where(DurableSessionFork.session_id == session_id)
            .where(DurableSessionFork.metadata_["idempotency_key"].astext == idempotency_key)  # type: ignore[index]
            .order_by(DurableSessionFork.created_at.desc())
            .limit(1)
        )
        res = await db.execute(stmt)
        existing = res.scalar_one_or_none()
        if existing:
            return existing

    md = dict(metadata or {})
    if idempotency_key:
        md["idempotency_key"] = idempotency_key

    return await create_fork(
        db,
        session_id=session_id,
        parent_fork_id=parent_fork_id,
        created_by=created_by,
        reason=reason,
        metadata=md,
    )
