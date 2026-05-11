"""Bootstrap the choreo_orchestrate durable function.

Importing this module registers the run_plan handler with the shared
Choreo SDK instance so a published plan_id event actually triggers
execution. Module-level side-effect by design: matches the pattern
used by choreo_worker, engineering_choreo_worker, and
schedule_choreo_worker.

Default Spawner is `CapabilitiesGatewaySpawner` whose dispatcher loops
back into `capabilities_gateway.CAPABILITY_HANDLERS`. That means a
choreo plan whose worker has `capability="generate_financial_model_workbook"`
ends up running the real workbook compiler — same code path the
legacy direct-dispatch hits, but with handoff streaming + retry
classification + verifier verdict layered on top.

Tasks whose `task.capability` is NOT a registered gateway handler will
fail with `UnknownCapability`. Legal-style worker tasks (which carry
SKILL ids like `contract_review`) won't work with this spawner today;
they'd need an LLM-backed Spawner registered as a fallback. Intentional
omission for now since chat-side dispatch currently routes through
capability-backed finance and growth plans.
"""
from __future__ import annotations

import contextlib
import logging
from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.api.business_scope import BusinessScope
from app.core.config import settings
from app.core.database import get_async_session
from app.models.task import BusinessProfile
from app.services.choreo_orchestrate import (
    CapabilitiesGatewaySpawner,
    Handoff,
    LLMSpawner,
    Plan,
    Spawner,
    register_orchestrate_function,
)
from app.services.choreo_orchestrate.plan import Task
from app.services.choreo_runtime import choreo

logger = logging.getLogger(__name__)


# Surfaced as args["_choreo_business_profile_id"] in every spawn call so
# the gateway dispatcher can reconstruct an `authorized_scope` without
# re-reading the plan row.
_BUSINESS_PROFILE_ARG_KEY = "_choreo_business_profile_id"

# System-user identity used for choreo-driven dispatches. is_superadmin
# bypasses capability ACL checks (e.g. run_growth_research's superadmin
# gate); the call is acting on behalf of the planner, not a UI user.
_SYSTEM_USER: dict[str, Any] = {
    "id": "00000000-0000-0000-0000-000000000000",
    "email": "system@stimulir.local",
    "is_superadmin": True,
}


async def _gateway_dispatcher(capability_key: str, args: dict[str, Any]) -> dict[str, Any]:
    """Look up the registered gateway handler and invoke it with a
    synthesized BusinessScope from the plan's business_profile_id.

    The handler signature accepts `db, args, current_user, scope,
    authorized_scope, invocation`. We pass `invocation=None` so any
    handler that uses invocation for async-scheduling falls through to
    its sync compilation path (e.g. _handle_generate_financial_model_
    workbook compiles the artifact inline instead of scheduling a
    background task).
    """
    from app.services.capabilities_gateway import (
        CAPABILITY_HANDLERS,
        normalize_capability_key,
    )

    canonical = normalize_capability_key(capability_key)
    handler = CAPABILITY_HANDLERS.get(canonical)
    if handler is None:
        raise RuntimeError(f"choreo gateway dispatcher: unknown capability '{capability_key}'")

    bp_raw = args.pop(_BUSINESS_PROFILE_ARG_KEY, None)
    if not bp_raw:
        raise RuntimeError(
            "choreo gateway dispatcher: missing _choreo_business_profile_id in args"
        )
    try:
        bp_id = UUID(str(bp_raw))
    except ValueError as exc:
        raise RuntimeError(
            f"choreo gateway dispatcher: invalid business_profile_id {bp_raw!r}"
        ) from exc

    # Strip trace args before handing off, but keep verifier payloads that are
    # the Choreo data plane between dependent tasks.
    verifier_payload_keys = {
        "_choreo_verifies",
        "_choreo_verified_handoffs",
        "_choreo_verified_artifacts",
    }
    clean_args = {
        k: v
        for k, v in args.items()
        if not k.startswith("_choreo_") or k in verifier_payload_keys
    }

    async with get_async_session() as db:
        result = await db.execute(
            select(BusinessProfile).where(BusinessProfile.id == bp_id)
        )
        profile = result.scalar_one_or_none()
        if profile is None:
            raise RuntimeError(
                f"choreo gateway dispatcher: business_profile_id {bp_id} not found"
            )
        await db.commit()

        authorized_scope = BusinessScope(
            business_profile_id=bp_id,
            profile=profile,
        )
        try:
            handler_result = await handler(
                db=db,
                args=clean_args,
                current_user=_SYSTEM_USER,
                scope={"businessProfileId": str(bp_id)},
                authorized_scope=authorized_scope,
                invocation=None,
            )
            await db.commit()
            return handler_result if isinstance(handler_result, dict) else {"success": True, "data": handler_result}
        except Exception:
            with contextlib.suppress(Exception):
                await db.rollback()
            raise


class _RoutingSpawner:
    """Routes each Task to the right spawner based on task.capability:

    - capability is a registered gateway handler -> CapabilitiesGatewaySpawner
      (real workbook compiler, growth research worker, etc.)
    - capability is unset OR not a registered handler -> LLMSpawner
      (verifier tasks with no capability, or skill-id-as-capability
      worker tasks like contract_review)
    """

    def __init__(self, *, gateway: Spawner, llm: Spawner) -> None:
        self._gateway = gateway
        self._llm = llm

    async def spawn(self, *, task: Task, session_id: str, attempt: int) -> Handoff:
        if task.capability:
            from app.services.capabilities_gateway import (
                CAPABILITY_HANDLERS,
                normalize_capability_key,
            )

            canonical = normalize_capability_key(task.capability)
            if canonical in CAPABILITY_HANDLERS:
                return await self._gateway.spawn(
                    task=task, session_id=session_id, attempt=attempt
                )
        return await self._llm.spawn(
            task=task, session_id=session_id, attempt=attempt
        )


def _spawner_factory(_ctx: Any, plan: Plan) -> _RoutingSpawner:
    """Per-plan routing spawner: gateway for capability-backed worker
    tasks, LLM for verifier / skill-only tasks. Plans without a
    business_profile_id (legacy / pre-multi-tenancy rows) raise loudly
    so the failure is visible in the synthetic handoff."""
    if not plan.business_profile_id:
        raise RuntimeError(
            f"choreo plan {plan.session_id} missing business_profile_id; "
            "cannot dispatch to capabilities_gateway"
        )
    gateway = CapabilitiesGatewaySpawner(
        dispatcher=_gateway_dispatcher,
        default_args={_BUSINESS_PROFILE_ARG_KEY: str(plan.business_profile_id)},
    )
    llm_metadata: dict[str, Any] = {}
    llm_execution_mode = str(
        getattr(settings, "CHOREO_ORCHESTRATE_LLM_EXECUTION_MODE", "") or ""
    ).strip()
    if llm_execution_mode:
        llm_metadata["execution_mode"] = llm_execution_mode
    llm_model = (
        str(getattr(settings, "CHOREO_ORCHESTRATE_LLM_MODEL", "") or "").strip()
        or str(getattr(settings, "DEFAULT_AGENT_MODEL", "") or "").strip()
        or None
    )
    llm = LLMSpawner(metadata=llm_metadata, model_hint=llm_model)
    return _RoutingSpawner(gateway=gateway, llm=llm)


_handler = register_orchestrate_function(
    choreo,
    spawner_factory=_spawner_factory,
)

logger.info(
    "choreo_orchestrate_worker: registered durable function "
    "(spawner=RoutingSpawner[gateway+llm], "
    "trigger=choreo_orchestrate.plan_published)"
)


__all__ = ["_handler"]
