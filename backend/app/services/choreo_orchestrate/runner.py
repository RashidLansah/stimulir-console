"""The driver loop.

`run_plan` is a pure-async function that walks a Plan to quiescence,
spawning eligible tasks via the Spawner and persisting one Handoff per
attempt. It is small on purpose: complexity that belongs in Choreo
(cross-process replay, durable timers, server-side state) stays in
Choreo. On replay, callers may hydrate already-persisted handoffs so the
loop continues from the durable checkpoint instead of respawning
completed work. This loop only models the pattern Cursor's plugin
describes:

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

from typing import Awaitable, Callable, Sequence

from app.services.choreo_orchestrate.failure_classifier import (
    FailureSignal,
    classify_failure,
)
from app.services.choreo_orchestrate.handoff import Handoff, HandoffStatus
from app.services.choreo_orchestrate.plan import (
    Plan,
    Task,
    TaskRunStatus,
    TaskType,
)
from app.services.choreo_orchestrate.retry_hint import (
    WORKER_ARG_RETRY_HINT_KEY,
    RetryHint,
    parse_retry_hint,
)
from app.services.choreo_orchestrate.spawner import Spawner, SpawnerError

HandoffSink = Callable[[Handoff], Awaitable[None]]
StopChecker = Callable[[], Awaitable[bool]]

logger = logging.getLogger(__name__)


@dataclass
class _TaskState:
    name: str
    status: TaskRunStatus = TaskRunStatus.PENDING
    attempts: int = 0
    handoffs: list[Handoff] = field(default_factory=list)
    # Verifier→worker feedback loop. When the verifier of this task
    # publishes a structured retry diagnosis (``evidence.choreo_retry``)
    # and the task still has retry budget, the hint is stashed here and
    # injected into the next spawn's args. Cleared after injection.
    retry_hint: RetryHint | None = None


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


def _block_pending_tasks(states: dict[str, _TaskState]) -> None:
    """Terminally stop tasks that have not produced a handoff yet.

    Used for a raised andon: completed/error tasks keep their evidence;
    pending tasks become BLOCKED so restore/list views converge instead
    of showing an eternal queued state.
    """
    for st in states.values():
        if st.status in (TaskRunStatus.PENDING, TaskRunStatus.RUNNING):
            st.status = TaskRunStatus.BLOCKED


def _status_from_handoff(handoff: Handoff) -> TaskRunStatus:
    return {
        HandoffStatus.SUCCESS: TaskRunStatus.SUCCESS,
        HandoffStatus.PARTIAL: TaskRunStatus.PARTIAL,
        HandoffStatus.BLOCKED: TaskRunStatus.BLOCKED,
        HandoffStatus.ERROR: TaskRunStatus.ERROR,
        HandoffStatus.FAILURE: TaskRunStatus.ERROR,
    }[handoff.status]


def _task_with_verifier_context(
    task: Task,
    *,
    all_handoffs: dict[str, list[Handoff]],
) -> Task:
    """Attach target worker handoffs to verifier tasks before spawning.

    The immutable Plan says what to verify; the runner owns the current
    handoff graph. Passing the target handoffs here lets LLM and
    capability-backed verifiers inspect the actual worker artifact rather
    than guessing from the scoped goal alone.
    """
    if task.type is not TaskType.VERIFIER or not task.verifies:
        return task
    verified_handoffs = all_handoffs.get(task.verifies) or []
    if not verified_handoffs:
        return task
    verified_artifacts: list[dict[str, object]] = []
    for handoff in verified_handoffs:
        verified_artifacts.extend(
            artifact
            for artifact in handoff.artifacts
            if isinstance(artifact, dict)
        )
    return task.model_copy(
        update={
            "args": {
                **dict(task.args or {}),
                "_choreo_verifies": task.verifies,
                "_choreo_verified_handoffs": [
                    handoff.model_dump(mode="json")
                    for handoff in verified_handoffs
                ],
                "_choreo_verified_artifacts": verified_artifacts,
            }
        }
    )


def _task_with_retry_hint(task: Task, hint: RetryHint | None) -> Task:
    """Inject the stashed verifier→worker retry hint into worker args.

    Worker tasks (or LLM workers that read structured args) check
    ``args["_choreo_retry_hint"]`` on each turn and treat it as
    authoritative feedback from the prior verifier. No-op when no hint
    is staged or when the task is not a worker.
    """
    if hint is None or task.type is not TaskType.WORKER:
        return task
    return task.model_copy(
        update={
            "args": {
                **dict(task.args or {}),
                WORKER_ARG_RETRY_HINT_KEY: hint.to_dict(),
            }
        }
    )


def _is_verifier_failure(handoff: Handoff) -> bool:
    """A verifier outcome that says "the worker output isn't acceptable"."""
    return handoff.status in (
        HandoffStatus.FAILURE,
        HandoffStatus.ERROR,
        HandoffStatus.BLOCKED,
        HandoffStatus.PARTIAL,
    )


def _hydrate_initial_handoffs(
    *,
    plan: Plan,
    states: dict[str, _TaskState],
    all_handoffs: dict[str, list[Handoff]],
    initial_handoffs: Sequence[Handoff],
) -> None:
    """Replay persisted handoffs into runner state before new spawns.

    Choreo may replay the enclosing `run-plan` step after a worker restart.
    Persisted handoffs are the durable checkpoint: successful tasks should be
    skipped, retryable failures should resume at the next attempt, and
    downstream tasks should become eligible from the recovered state.
    """
    tasks_by_name = {task.name: task for task in plan.tasks}
    for handoff in sorted(initial_handoffs, key=lambda h: (h.target, h.attempt)):
        task = tasks_by_name.get(handoff.target)
        st = states.get(handoff.target)
        if task is None or st is None:
            logger.warning(
                "ignoring persisted handoff for unknown task=%s attempt=%d",
                handoff.target,
                handoff.attempt,
            )
            continue

        st.handoffs.append(handoff)
        all_handoffs[handoff.target].append(handoff)
        st.attempts = max(st.attempts, handoff.attempt)

        if handoff.is_retryable_failure and st.attempts < task.max_attempts:
            st.status = TaskRunStatus.PENDING
            continue

        st.status = _status_from_handoff(handoff)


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
    # Propagate any structured evidence the spawner attached (e.g.
    # ``choreo_retry`` from a verifier capability's diagnosis) so the
    # runner's retry-hint loop sees it on the synthetic handoff.
    extra_evidence = dict(getattr(err, "evidence", None) or {})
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
        evidence=extra_evidence,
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
    initial_handoffs: Sequence[Handoff] | None = None,
    should_stop: StopChecker | None = None,
) -> PlanResult:
    """Walk `plan` to quiescence using `spawner`. Returns full state.

    Concurrency: every iteration spawns *all* currently-eligible pending
    tasks in parallel via asyncio.gather and waits for them all before
    re-evaluating the graph. This matches Cursor's plugin step semantics
    (one wave at a time) and keeps the loop trivially understandable.
    Real Choreo functions get the same shape via repeated `step.run`.

    `initial_handoffs` are previously persisted attempts for this plan.
    They are used as durable checkpoints and are not sent back to
    `handoff_sink`.

    `should_stop` lets a durable owner raise an andon between waves. When
    it returns true, no further workers are spawned and still-pending tasks
    are marked BLOCKED.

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

    if initial_handoffs:
        _hydrate_initial_handoffs(
            plan=plan,
            states=states,
            all_handoffs=all_handoffs,
            initial_handoffs=initial_handoffs,
        )

    while True:
        _propagate_blockage(plan, states)
        if should_stop is not None and await should_stop():
            logger.info(
                "choreo_orchestrate: stop requested for plan session=%s root=%s",
                plan.session_id,
                plan.root_slug,
            )
            _block_pending_tasks(states)
            break
        eligible = _eligible(plan, states)
        if not eligible:
            break

        for t in eligible:
            states[t.name].status = TaskRunStatus.RUNNING
            states[t.name].attempts += 1

        coros = []
        for t in eligible:
            prepared = _task_with_verifier_context(t, all_handoffs=all_handoffs)
            prepared = _task_with_retry_hint(prepared, states[t.name].retry_hint)
            coros.append(
                _run_one_task(
                    task=prepared,
                    session_id=plan.session_id,
                    attempt=states[t.name].attempts,
                    spawner=spawner,
                )
            )
            # Hint is consumed by this spawn; the verifier (or a follow-up
            # diagnosis) decides whether to stage a new one.
            states[t.name].retry_hint = None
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

            # Verifier→worker feedback loop. When a verifier reports a
            # rejection AND publishes a structured ``choreo_retry`` hint,
            # and the verified worker still has retry budget, reset both
            # tasks to PENDING and stash the hint for the worker's next
            # spawn. Bounded by ``worker.max_attempts`` — no infinite
            # loop because the worker's attempt counter keeps climbing.
            if (
                task.type is TaskType.VERIFIER
                and task.verifies
                and _is_verifier_failure(handoff)
            ):
                hint = parse_retry_hint(handoff.evidence)
                if hint is not None:
                    worker_task = next(
                        (wt for wt in plan.tasks if wt.name == task.verifies),
                        None,
                    )
                    worker_st = states.get(task.verifies)
                    if (
                        worker_task is not None
                        and worker_st is not None
                        and worker_st.attempts < worker_task.max_attempts
                    ):
                        logger.info(
                            "verifier=%s rejected worker=%s with diagnosis=%s; "
                            "scheduling worker retry (attempt %d/%d) with hint",
                            task.name,
                            worker_task.name,
                            hint.failure_mode,
                            worker_st.attempts + 1,
                            worker_task.max_attempts,
                        )
                        worker_st.retry_hint = hint
                        worker_st.status = TaskRunStatus.PENDING
                        # Reset the verifier too so it can re-verify the
                        # new worker output. Decrement attempts so the
                        # verifier's own ``max_attempts`` cap doesn't trip
                        # on the first verifier-driven loop.
                        st.status = TaskRunStatus.PENDING
                        st.attempts = max(0, st.attempts - 1)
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
