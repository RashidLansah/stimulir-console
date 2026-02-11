from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Awaitable, Callable, Optional

from .types import CleanupStats, DomainLease, DurableQueueAdapter, RunOutcome

logger = logging.getLogger(__name__)


@dataclass
class DurableRuntimeStatus:
    running: bool = False
    started_at: Optional[datetime] = None
    last_heartbeat_at: Optional[datetime] = None
    cleanup_ticks: int = 0
    leases_reset: int = 0
    tasks_promoted: int = 0
    events_emitted: int = 0
    last_error: Optional[str] = None


class DurableQueueRuntime:
    """
    Shared lifecycle runtime for durable queue workers.

    Supports two modes:
    - `run_with_worker_loop`: wraps an existing blocking worker loop with
      startup/heartbeat/cleanup reliability primitives.
    - `run_queue_loop`: claim/execute/finalize loop for adapter-driven queues.
    """

    def __init__(
        self,
        adapter: DurableQueueAdapter,
        *,
        poll_interval_s: float = 5.0,
        heartbeat_interval_s: float = 30.0,
        cleanup_interval_s: float = 30.0,
    ) -> None:
        self._adapter = adapter
        self._poll_interval_s = max(0.01, float(poll_interval_s))
        self._heartbeat_interval_s = max(0.01, float(heartbeat_interval_s))
        self._cleanup_interval_s = max(0.01, float(cleanup_interval_s))
        self._stop_event = asyncio.Event()
        self.status = DurableRuntimeStatus()

    async def stop(self) -> None:
        self._stop_event.set()

    async def run_with_worker_loop(self, worker_loop: Callable[[], Awaitable[None]]) -> None:
        await self._adapter.startup()
        self.status.running = True
        self.status.started_at = datetime.utcnow()

        heartbeat_task = asyncio.create_task(self._heartbeat_loop())
        cleanup_task = asyncio.create_task(self._cleanup_loop())

        try:
            await worker_loop()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.status.last_error = str(exc)
            logger.error("durable_runtime_worker_loop_failed adapter=%s error=%s", self._adapter.name, exc)
            raise
        finally:
            await self.stop()
            for task in (heartbeat_task, cleanup_task):
                task.cancel()
            for task in (heartbeat_task, cleanup_task):
                try:
                    await task
                except asyncio.CancelledError:
                    pass
                except Exception as exc:  # pragma: no cover - defensive
                    logger.warning(
                        "durable_runtime_background_task_failed adapter=%s error=%s",
                        self._adapter.name,
                        exc,
                    )
            self.status.running = False

    async def run_queue_loop(self, requested_task_id: str | None = None) -> None:
        await self._adapter.startup()
        self.status.running = True
        self.status.started_at = datetime.utcnow()

        heartbeat_task = asyncio.create_task(self._heartbeat_loop())
        cleanup_task = asyncio.create_task(self._cleanup_loop())

        try:
            while not self._stop_event.is_set():
                lease = await self._adapter.claim(requested_task_id, run_ctx={"runtime": self._adapter.name})
                if lease is None:
                    await asyncio.sleep(self._poll_interval_s)
                    continue

                try:
                    output = await self._adapter.execute(lease, ctx={}, step={})
                    outcome = RunOutcome(status="completed", output=output)
                except Exception as exc:
                    logger.exception(
                        "durable_runtime_execute_failed adapter=%s task_id=%s",
                        self._adapter.name,
                        lease.task_id,
                    )
                    outcome = RunOutcome(status="failed", error=str(exc), retryable=True)
                await self._adapter.finalize(lease, outcome)
        finally:
            await self.stop()
            for task in (heartbeat_task, cleanup_task):
                task.cancel()
            for task in (heartbeat_task, cleanup_task):
                try:
                    await task
                except asyncio.CancelledError:
                    pass
            self.status.running = False

    async def _heartbeat_loop(self) -> None:
        synthetic_lease = DomainLease(task_id=f"{self._adapter.name}:runtime")
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self._heartbeat_interval_s)
                break
            except asyncio.TimeoutError:
                pass

            ok = await self._adapter.heartbeat(synthetic_lease)
            if ok:
                self.status.last_heartbeat_at = datetime.utcnow()

    async def _cleanup_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self._cleanup_interval_s)
                break
            except asyncio.TimeoutError:
                pass

            stats = await self._adapter.cleanup_tick()
            self._record_cleanup_stats(stats)

    def _record_cleanup_stats(self, stats: CleanupStats) -> None:
        self.status.cleanup_ticks += 1
        self.status.leases_reset += int(stats.leases_reset or 0)
        self.status.tasks_promoted += int(stats.tasks_promoted or 0)
        self.status.events_emitted += int(stats.events_emitted or 0)
        if stats.leases_reset or stats.tasks_promoted or stats.events_emitted:
            logger.info(
                "durable_runtime_cleanup adapter=%s tick=%s leases_reset=%s tasks_promoted=%s events_emitted=%s",
                self._adapter.name,
                self.status.cleanup_ticks,
                stats.leases_reset,
                stats.tasks_promoted,
                stats.events_emitted,
            )
