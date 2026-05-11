"""Choreo durable-function bridge for choreo_orchestrate.

Wraps `run_plan` inside an `@choreo.function` so a published Plan
survives process restarts. Choreo checkpoints step boundaries; persisted
handoff rows provide the intra-`run-plan` checkpoint and are refreshed
inside that step before any new worker is spawned.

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
    3. registered function picks it up, loads the immutable Plan, then
       inside the `run-plan` durable step loads any persisted handoffs,
       drives run_plan to quiescence from that checkpoint, and persists
       final state. Re-entry on restart is safe.
"""
from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable
from uuid import UUID

from app.core.database import get_async_session
from app.services.choreo_orchestrate.handoff import Handoff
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
LoadedPlan = tuple[Plan, list[Handoff]]
HandoffLoader = Callable[[UUID], Awaitable[list[Handoff]]]
AndonChecker = Callable[[UUID], Awaitable[bool]]


def _serialize_loaded_plan(loaded_plan: Plan | LoadedPlan) -> dict[str, Any]:
    if isinstance(loaded_plan, tuple):
        plan, handoffs = loaded_plan
    else:
        plan = loaded_plan
        handoffs = []
    return {
        "plan": plan.model_dump(mode="json"),
        "handoffs": [h.model_dump(mode="json") for h in handoffs],
    }


def _deserialize_loaded_plan(payload: Any) -> LoadedPlan:
    if isinstance(payload, tuple):
        # Unit-test compatibility for direct loader outputs that bypass
        # Choreo's JSON checkpoint boundary.
        plan, handoffs = payload
        return plan, handoffs
    if isinstance(payload, Plan):
        return payload, []
    if not isinstance(payload, dict):
        raise TypeError(f"invalid loaded plan payload: {type(payload).__name__}")
    plan_payload = payload.get("plan")
    if not isinstance(plan_payload, dict):
        raise TypeError("loaded plan payload missing plan object")
    raw_handoffs = payload.get("handoffs") or []
    return (
        Plan.model_validate(plan_payload),
        [Handoff.model_validate(h) for h in raw_handoffs],
    )


def _serialize_result(result: PlanResult) -> dict[str, Any]:
    return {
        "converged": result.converged,
        "all_succeeded": result.all_succeeded,
        "statuses": {name: status.value for name, status in result.statuses.items()},
        "handoff_count": sum(len(hs) for hs in result.all_handoffs.values()),
    }


def _statuses_from_payload(payload: dict[str, Any]) -> dict[str, TaskRunStatus]:
    statuses = payload.get("statuses")
    if not isinstance(statuses, dict):
        raise TypeError("run-plan payload missing statuses")
    return {str(name): TaskRunStatus(str(status)) for name, status in statuses.items()}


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


async def _load_handoffs(plan_id: UUID) -> list[Handoff]:
    repo = ChoreoOrchestrateRepository()
    async with get_async_session() as db:
        _plan, handoffs = await repo.load_plan(db, plan_id)
        return handoffs


async def _is_andon_raised(plan_id: UUID) -> bool:
    repo = ChoreoOrchestrateRepository()
    async with get_async_session() as db:
        return await repo.is_andon_raised(db, plan_id)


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
    plan_loader: Callable[[UUID], Awaitable[Plan | LoadedPlan]] = _load_plan,
    handoff_loader: HandoffLoader = _load_handoffs,
    andon_checker: AndonChecker = _is_andon_raised,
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

        async def _load_plan_step() -> dict[str, Any]:
            return _serialize_loaded_plan(await plan_loader(plan_id))

        loaded_payload = await step.run(
            "load-plan",
            _load_plan_step,
            timeout=30,
        )
        plan, loaded_handoff_fallback = _deserialize_loaded_plan(loaded_payload)

        spawner = spawner_factory(ctx, plan)
        sink = sink_factory(ctx, plan_id)

        async def _run_from_latest_checkpoint() -> dict[str, Any]:
            try:
                initial_handoffs = await handoff_loader(plan_id)
            except Exception:
                if not loaded_handoff_fallback:
                    raise
                logger.exception(
                    "choreo_orchestrate: failed to refresh handoffs; "
                    "falling back to load-plan checkpoint"
                )
                initial_handoffs = loaded_handoff_fallback
            result = await run_plan(
                plan,
                spawner,
                handoff_sink=sink,
                initial_handoffs=initial_handoffs,
                should_stop=lambda: andon_checker(plan_id),
            )
            return _serialize_result(result)

        result_payload: dict[str, Any] = await step.run(
            "run-plan",
            _run_from_latest_checkpoint,
        )
        statuses = _statuses_from_payload(result_payload)

        async def _persist_final_state_step() -> dict[str, Any]:
            await state_persister(plan_id, statuses)
            return {"persisted": True}

        await step.run(
            "persist-final-state",
            _persist_final_state_step,
            timeout=30,
        )

        return {
            "plan_id": str(plan_id),
            "converged": bool(result_payload.get("converged")),
            "all_succeeded": bool(result_payload.get("all_succeeded")),
            "statuses": {
                name: status.value for name, status in statuses.items()
            },
            "handoff_count": int(result_payload.get("handoff_count") or 0),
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
