import asyncio

import pytest

from app.services.worker_runtime.durable_queue_runtime import DurableQueueRuntime
from app.services.worker_runtime.types import CleanupStats, DomainLease, RunOutcome


class _FakeDurableAdapter:
    name = "fake-durable"

    def __init__(self) -> None:
        self.startup_calls = 0
        self.heartbeat_calls = 0
        self.cleanup_calls = 0
        self.finalized: list[RunOutcome] = []

    async def startup(self) -> None:
        self.startup_calls += 1

    async def claim(self, requested_task_id: str | None, run_ctx: dict) -> DomainLease | None:
        if self.finalized:
            return None
        return DomainLease(task_id=requested_task_id or "task-1", lease_id="lease-1")

    async def execute(self, lease: DomainLease, ctx, step) -> dict:
        return {"task_id": lease.task_id, "ok": True}

    async def heartbeat(self, lease: DomainLease) -> bool:
        self.heartbeat_calls += 1
        return True

    async def finalize(self, lease: DomainLease, outcome: RunOutcome) -> None:
        self.finalized.append(outcome)

    async def cleanup_tick(self) -> CleanupStats:
        self.cleanup_calls += 1
        return CleanupStats(leases_reset=1, tasks_promoted=2, events_emitted=3)


@pytest.mark.asyncio
async def test_run_with_worker_loop_runs_startup_heartbeat_and_cleanup() -> None:
    adapter = _FakeDurableAdapter()
    runtime = DurableQueueRuntime(
        adapter,
        heartbeat_interval_s=0.02,
        cleanup_interval_s=0.02,
    )

    async def worker_loop() -> None:
        await asyncio.sleep(0.07)

    await runtime.run_with_worker_loop(worker_loop)

    assert adapter.startup_calls == 1
    assert adapter.heartbeat_calls >= 1
    assert adapter.cleanup_calls >= 1
    assert runtime.status.leases_reset >= 1
    assert runtime.status.tasks_promoted >= 2
    assert runtime.status.events_emitted >= 3
    assert runtime.status.running is False


@pytest.mark.asyncio
async def test_run_queue_loop_claims_executes_and_finalizes() -> None:
    adapter = _FakeDurableAdapter()
    runtime = DurableQueueRuntime(
        adapter,
        poll_interval_s=0.01,
        heartbeat_interval_s=0.05,
        cleanup_interval_s=0.05,
    )

    queue_task = asyncio.create_task(runtime.run_queue_loop(requested_task_id="task-abc"))

    for _ in range(20):
        if adapter.finalized:
            break
        await asyncio.sleep(0.01)

    await runtime.stop()
    queue_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await queue_task

    assert adapter.startup_calls == 1
    assert len(adapter.finalized) >= 1
    assert adapter.finalized[0].status == "completed"
    assert runtime.status.running is False
