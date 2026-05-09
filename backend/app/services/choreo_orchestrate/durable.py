"""Choreo durable-function bridge for choreo_orchestrate.

Wraps `run_plan` inside an `@choreo.function` so a published Plan
survives process restarts: Choreo's `step.run` checkpoints the load,
the run, and the final state-write so a worker that dies mid-flight
resumes from the last persisted step instead of re-spawning everything
from scratch.

Event contract
--------------
Trigger event payload:
    {
        "plan_id": "<uuid of choreo_plans row>",
        "session_id": "<chat session id, optional, kept for telemetry>"
    }

Lifecycle
---------
    1. publish_plan(db, plan)   -> plan_id
    2. caller emits Choreo event "choreo_orchestrate.plan_published"
       with {"plan_id": plan_id}
    3. registered function picks it up, drives run_plan to quiescence,
       persists final state. Re-entry on restart is safe.
"""
from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable
from uuid import UUID

from app.core.database import get_async_session
from app.services.choreo_orchestrate.plan import Plan, TaskRunStatus
from app.services.choreo_orchestrate.repository import ChoreoOrchestrateRepository
from app.services.choreo_orchestrate.runner import HandoffSink, PlanResult, run_plan
from app.services.choreo_orchestrate.sinks import fan_out, make_db_sink, make_logging_sink
from app.services.choreo_orchestrate.spawner import Spawner

logger = logging.getLogger(__name__)


# Default trigger event name. Callers override via register_orchestrate_function.
DEFAULT_TRIGGER_EVENT = "choreo_orchestrate.plan_published"
DEFAULT_FUNCTION_ID = "choreo-orchestrate-run-plan"


# spawner_factory takes both the Choreo EventContext AND the loaded
# Plan so factories can capture per-plan state (business_profile_id,
# session_id, etc.) into a closure.
SpawnerFactory = Callable[[Any, Plan], Spawner]
SinkFactory = Callable[[Any, UUID], HandoffSink]


async def publish_plan(
    plan: Plan,
    *,
    repository: ChoreoOrchestrateRepository | None = None,
) -> UUID:
    """Persist a Plan and return its plan_id. Caller is responsible for
    emitting the Choreo event afterwards (typically via
    `choreo.client.send_event(DEFAULT_TRIGGER_EVENT, {"plan_id": ...})`).

    Splitting persistence from event-emission lets the planner run in
    one transaction and the event in a separate transactional boundary
    — important when the planner is itself inside a request handler
    that may roll back.
    """
    repo = repository or ChoreoOrchestrateRepository()
    async with get_async_session() as db:
        try:
            plan_id = await repo.create_plan(db, plan)
            await db.commit()
            return plan_id
        except Exception:
            await db.rollback()
            raise


async def _load_plan(plan_id: UUID) -> Plan:
    repo = ChoreoOrchestrateRepository()
    async with get_async_session() as db:
        plan, _handoffs = await repo.load_plan(db, plan_id)
        return plan


async def _persist_final_state(
    plan_id: UUID,
    statuses: dict[str, TaskRunStatus],
) -> None:
    repo = ChoreoOrchestrateRepository()
    async with get_async_session() as db:
        try:
            await repo.update_plan_state(db, plan_id, statuses)
            await db.commit()
        except Exception:
            await db.rollback()
            raise


def _default_sink_factory(_ctx: Any, plan_id: UUID) -> HandoffSink:
    """Default sink: persist to DB AND emit a log line per handoff."""
    return fan_out(make_db_sink(plan_id), make_logging_sink())


def make_orchestrate_handler(
    *,
    spawner_factory: SpawnerFactory,
    sink_factory: SinkFactory | None = None,
    plan_loader: Callable[[UUID], Awaitable[Plan]] = _load_plan,
    state_persister: Callable[
        [UUID, dict[str, TaskRunStatus]], Awaitable[None]
    ] = _persist_final_state,
) -> Callable[[Any, Any], Awaitable[dict[str, Any]]]:
    """Build the Choreo function handler without binding it to a
    decorator. Useful for tests: pass mock plan_loader / state_persister
    and assert the handler does the right step.run calls.
    """
    sink_factory = sink_factory or _default_sink_factory

    async def handler(ctx: Any, step: Any) -> dict[str, Any]:
        raw_plan_id = ctx.data.get("plan_id") if hasattr(ctx, "data") else ctx["plan_id"]
        plan_id = UUID(str(raw_plan_id))

        plan: Plan = await step.run(
            "load-plan",
            lambda: plan_loader(plan_id),
            timeout=30,
        )

        spawner = spawner_factory(ctx, plan)
        sink = sink_factory(ctx, plan_id)

        result: PlanResult = await step.run(
            "run-plan",
            lambda: run_plan(plan, spawner, handoff_sink=sink),
        )

        await step.run(
            "persist-final-state",
            lambda: state_persister(plan_id, result.statuses),
            timeout=30,
        )

        return {
            "plan_id": str(plan_id),
            "converged": result.converged,
            "all_succeeded": result.all_succeeded,
            "statuses": {name: status.value for name, status in result.statuses.items()},
            "handoff_count": sum(len(hs) for hs in result.all_handoffs.values()),
        }

    return handler


def register_orchestrate_function(
    choreo: Any,
    *,
    function_id: str = DEFAULT_FUNCTION_ID,
    trigger_event: str = DEFAULT_TRIGGER_EVENT,
    retries: int = 3,
    timeout_seconds: int = 3600,
    spawner_factory: SpawnerFactory,
    sink_factory: SinkFactory | None = None,
) -> Callable[[Any, Any], Awaitable[dict[str, Any]]]:
    """Register the run-plan handler as a Choreo durable function.

    Returns the handler so callers can additionally invoke it directly
    in tests or non-Choreo paths (e.g. a synchronous chat short-circuit).
    Calling this is the only side-effect — no module-level decorator
    runs on import.
    """
    handler = make_orchestrate_handler(
        spawner_factory=spawner_factory,
        sink_factory=sink_factory,
    )

    decorator = choreo.function(
        function_id,
        trigger=trigger_event,
        retries=retries,
        timeout=timeout_seconds,
    )
    decorator(handler)

    logger.info(
        "choreo_orchestrate: registered function id=%s trigger=%s",
        function_id,
        trigger_event,
    )
    return handler
