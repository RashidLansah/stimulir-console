"""Handoff sinks — observers fired by the runner per handoff received.

Sinks are the seam between the pure-logic runner and side-effecting
infrastructure (DB, SSE, logs). The runner treats sinks as best-effort:
a sink that raises does not break the loop. This matches the
"correctness does not change when Slack is down" invariant from
Cursor's plugin.
"""
from __future__ import annotations

import logging
from typing import Awaitable, Callable
from uuid import UUID

from app.core.database import get_async_session
from app.services.choreo_orchestrate.handoff import Handoff
from app.services.choreo_orchestrate.repository import ChoreoOrchestrateRepository

logger = logging.getLogger(__name__)

HandoffSink = Callable[[Handoff], Awaitable[None]]


def make_db_sink(
    plan_id: UUID,
    repository: ChoreoOrchestrateRepository | None = None,
) -> HandoffSink:
    """Return a sink that persists every handoff to the choreo_handoffs
    table under `plan_id`. Each call opens its own session — the sink is
    safe to fire from inside any worker context, including a Choreo
    `step.run` that may be retried.
    """
    repo = repository or ChoreoOrchestrateRepository()

    async def _sink(handoff: Handoff) -> None:
        async with get_async_session() as db:
            try:
                await repo.persist_handoff(db, plan_id, handoff)
                await repo.checkpoint_handoff_state(db, plan_id, handoff)
                await db.commit()
            except Exception:
                logger.exception(
                    "choreo_orchestrate: failed to persist handoff "
                    "task=%s attempt=%d",
                    handoff.target,
                    handoff.attempt,
                )
                await db.rollback()
                raise

    return _sink


def make_logging_sink(level: int = logging.INFO) -> HandoffSink:
    """Cheap sink for tests and dev: logs each handoff."""

    async def _sink(handoff: Handoff) -> None:
        logger.log(
            level,
            "handoff target=%s attempt=%d status=%s%s",
            handoff.target,
            handoff.attempt,
            handoff.status.value,
            f" mode={handoff.failure_mode}" if handoff.failure_mode else "",
        )

    return _sink


def fan_out(*sinks: HandoffSink) -> HandoffSink:
    """Combine multiple sinks. Each is awaited in order; one raising
    does not skip the others — failures are logged and swallowed so
    downstream sinks still run.
    """

    async def _fanned(handoff: Handoff) -> None:
        for sink in sinks:
            try:
                await sink(handoff)
            except Exception:
                logger.exception(
                    "choreo_orchestrate: sink raised on handoff target=%s",
                    handoff.target,
                )

    return _fanned
