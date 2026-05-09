"""Bootstrap the choreo_orchestrate durable function.

Importing this module registers the run_plan handler with the shared
Choreo SDK instance so a published plan_id event actually triggers
execution. Module-level side-effect by design: matches the pattern
used by choreo_worker, engineering_choreo_worker, and
schedule_choreo_worker.

Default Spawner is LLMSpawner (HybrIE-routed). Tasks whose
`task.capability` is a SKILL.md id (contract_review,
compliance_check, verify_contract_review) get the SKILL.md as the
system prompt; tasks whose capability is a capabilities_gateway key
(generate_financial_model_workbook) currently fall back to a generic
system prompt — wire CapabilitiesGatewaySpawner with a real dispatcher
to dispatch through the gateway instead.

This module is imported from runtime_launcher.start_runtime_tasks
when CHOREO_ENABLED is true.
"""
from __future__ import annotations

import logging

from app.services.choreo_orchestrate import (
    LLMSpawner,
    register_orchestrate_function,
)
from app.services.choreo_runtime import choreo

logger = logging.getLogger(__name__)


def _spawner_factory(_ctx) -> LLMSpawner:
    """Default factory: a fresh LLMSpawner per durable run.

    The factory pattern (vs a singleton) lets the spawner pick up
    per-event configuration later — e.g. a different model_hint based
    on event metadata.
    """
    return LLMSpawner()


# Register at module import. Idempotency is handled by the Choreo SDK
# (function_id is unique).
_handler = register_orchestrate_function(
    choreo,
    spawner_factory=_spawner_factory,
)

logger.info(
    "choreo_orchestrate_worker: registered durable function "
    "(spawner=LLMSpawner, trigger=choreo_orchestrate.plan_published)"
)


__all__ = ["_handler"]
