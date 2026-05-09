"""The driver loop.

`run_plan` is a pure-async function that walks a Plan to quiescence,
spawning eligible tasks via the Spawner and persisting one Handoff per
attempt. It is small on purpose: complexity that belongs in Choreo
(cross-process replay, durable timers, server-side state) stays in
Choreo. This loop only models the pattern Cursor's plugin describes:

  - tasks with deps satisfied get spawned
  - completed tasks unblock their dependents
  - failed tasks are classified and retried up to max_attempts
  - blocked / abandoned tasks halt their downstream subtree but the loop
    keeps running for siblings
  - quiescence = nothing in flight + no eligible pending tasks
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone

from typing import Awaitable, Callable

from app.services.choreo_orchestrate.failure_classifier import (
    FailureSignal,
    classify_failure,
)
from app.services.choreo_orchestrate.handoff import Handoff, HandoffStatus
from app.services.choreo_orchestrate.plan import (
    Plan,
    Task,
    TaskRunStatus,
)
from app.services.choreo_orchestrate.spawner import Spawner, SpawnerError

HandoffSink = Callable[[Handoff], Awaitable[None]]

logger = logging.getLogger(__name__)


@dataclass
class _TaskState:
    name: str
    status: TaskRunStatus = TaskRunStatus.PENDING
    attempts: int = 0
    handoffs: list[Handoff] = field(default_factory=list)


@dataclass
class PlanResult:
    """Final state of a run. `handoffs[name]` is the *last* handoff seen
    for that task. `all_handoffs[name]` keeps every attempt for audit.
    """

    plan: Plan
    handoffs: dict[str, Handoff]
    all_handoffs: dict[str, list[Handoff]]
    statuses: dict[str, TaskRunStatus]

    @property
    def converged(self) -> bool:
        """True if every task reached a terminal state."""
        return all(s != TaskRunStatus.PENDING and s != TaskRunStatus.RUNNING
                   for s in self.statuses.values())

    @property
    def all_succeeded(self) -> bool:
        return all(s == TaskRunStatus.SUCCESS for s in self.statuses.values())


def _eligible(plan: Plan, states: dict[str, _TaskState]) -> list[Task]:
    """Pending tasks whose deps have all reached SUCCESS. A dep in any
    other terminal state (BLOCKED, ERROR, PARTIAL) gates the dependent.
    """
    out: list[Task] = []
    for task in plan.tasks:
        st = states[task.name]
        if st.status is not TaskRunStatus.PENDING:
            continue
        deps_ok = True
        for dep in task.depends_on:
            dep_status = states[dep].status
            if dep_status is not TaskRunStatus.SUCCESS:
                deps_ok = False
                break
        if deps_ok:
            out.append(task)
    return out


def _propagate_blockage(plan: Plan, states: dict[str, _TaskState]) -> None:
    """Any pending task whose dep landed in a non-SUCCESS terminal state
    is itself terminal: BLOCKED. Idempotent — safe to call repeatedly.
    """
    blocked_terminals = (
        TaskRunStatus.BLOCKED,
        TaskRunStatus.ERROR,
        TaskRunStatus.PARTIAL,
    )
    changed = True
    while changed:
        changed = False
        for task in plan.tasks:
            st = states[task.name]
            if st.status is not TaskRunStatus.PENDING:
                continue
            for dep in task.depends_on:
                if states[dep].status in blocked_terminals:
                    st.status = TaskRunStatus.BLOCKED
                    changed = True
                    break


def _status_from_handoff(handoff: Handoff) -> TaskRunStatus:
    return {
        HandoffStatus.SUCCESS: TaskRunStatus.SUCCESS,
        HandoffStatus.PARTIAL: TaskRunStatus.PARTIAL,
        HandoffStatus.BLOCKED: TaskRunStatus.BLOCKED,
        HandoffStatus.ERROR: TaskRunStatus.ERROR,
        HandoffStatus.FAILURE: TaskRunStatus.ERROR,
    }[handoff.status]


def _synthetic_failure_handoff(
    *,
    task: Task,
    session_id: str,
    attempt: int,
    started_at: datetime,
    err: SpawnerError,
) -> Handoff:
    """Synthetic postmortem when a worker dies without writing a handoff."""
    duration = err.duration_seconds
    if duration is None:
        duration = (datetime.now(timezone.utc) - started_at).total_seconds()
    classification = classify_failure(
        FailureSignal(
            error_text=err.error_text,
            error_type=err.error_type,
            duration_seconds=duration,
            timeout_seconds=float(task.timeout_seconds),
            exit_code=err.exit_code,
        )
    )
    return Handoff(
        session_id=session_id,
        target=task.name,
        attempt=attempt,
        status=HandoffStatus.FAILURE,
        summary=(
            f"task '{task.name}' attempt {attempt} died without handoff "
            f"({classification.mode.value}: {classification.reason})"
        ),
        failure_mode=classification.mode.value,
        error_text=err.error_text,
        notes=[
            f"retry_strategy: {classification.retry_strategy.value}",
            f"error_type: {err.error_type}" if err.error_type else "error_type: (unknown)",
        ],
        started_at=started_at,
        finished_at=datetime.now(timezone.utc),
    )


async def _run_one_task(
    *,
    task: Task,
    session_id: str,
    attempt: int,
    spawner: Spawner,
) -> Handoff:
    started = datetime.now(timezone.utc)
    try:
        handoff = await spawner.spawn(
            task=task,
            session_id=session_id,
            attempt=attempt,
        )
        if handoff.target != task.name:
            handoff = handoff.model_copy(update={"target": task.name})
        if handoff.attempt != attempt:
            handoff = handoff.model_copy(update={"attempt": attempt})
        return handoff
    except SpawnerError as err:
        return _synthetic_failure_handoff(
            task=task,
            session_id=session_id,
            attempt=attempt,
            started_at=started,
            err=err,
        )


async def run_plan(
    plan: Plan,
    spawner: Spawner,
    *,
    handoff_sink: HandoffSink | None = None,
) -> PlanResult:
    """Walk `plan` to quiescence using `spawner`. Returns full state.

    Concurrency: every iteration spawns *all* currently-eligible pending
    tasks in parallel via asyncio.gather and waits for them all before
    re-evaluating the graph. This matches Cursor's plugin step semantics
    (one wave at a time) and keeps the loop trivially understandable.
    Real Choreo functions get the same shape via repeated `step.run`.

    `handoff_sink` is an optional best-effort observer fired once per
    handoff received (success, partial, error, or synthetic failure).
    A sink that raises is logged and swallowed; the loop continues.
    Use this to persist handoffs to a DB or push to an SSE stream
    without coupling the runner to that infrastructure.
    """
    states: dict[str, _TaskState] = {
        t.name: _TaskState(name=t.name) for t in plan.tasks
    }
    all_handoffs: dict[str, list[Handoff]] = {t.name: [] for t in plan.tasks}

    while True:
        _propagate_blockage(plan, states)
        eligible = _eligible(plan, states)
        if not eligible:
            break

        for t in eligible:
            states[t.name].status = TaskRunStatus.RUNNING
            states[t.name].attempts += 1

        coros = [
            _run_one_task(
                task=t,
                session_id=plan.session_id,
                attempt=states[t.name].attempts,
                spawner=spawner,
            )
            for t in eligible
        ]
        wave = await asyncio.gather(*coros)

        for task, handoff in zip(eligible, wave):
            st = states[task.name]
            st.handoffs.append(handoff)
            all_handoffs[task.name].append(handoff)

            if handoff_sink is not None:
                try:
                    await handoff_sink(handoff)
                except Exception:
                    logger.exception(
                        "handoff_sink raised for task=%s attempt=%d; "
                        "continuing loop",
                        task.name,
                        handoff.attempt,
                    )

            if handoff.is_retryable_failure and st.attempts < task.max_attempts:
                logger.info(
                    "task=%s attempt=%d failed (mode=%s); retrying",
                    task.name,
                    st.attempts,
                    handoff.failure_mode,
                )
                st.status = TaskRunStatus.PENDING
                continue

            st.status = _status_from_handoff(handoff)

    last_handoffs: dict[str, Handoff] = {}
    for name, hs in all_handoffs.items():
        if hs:
            last_handoffs[name] = hs[-1]

    statuses = {name: st.status for name, st in states.items()}
    return PlanResult(
        plan=plan,
        handoffs=last_handoffs,
        all_handoffs=all_handoffs,
        statuses=statuses,
    )
