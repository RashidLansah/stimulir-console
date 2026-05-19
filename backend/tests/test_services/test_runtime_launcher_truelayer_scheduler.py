from __future__ import annotations

import asyncio
import builtins
import sys
import types

import pytest

from app.services.runtime_launcher import start_runtime_tasks, stop_runtime_tasks


def _disable_unrelated_scheduler_tasks(
    monkeypatch,
    adapter_dispatcher=None,
    pending_confirmation_dispatcher=None,
    pending_skill_execution_dispatcher=None,
    degraded_skill_rechecker_dispatcher=None,
) -> None:
    async def _passthrough_singleton_runner(*, name, lock_id, runner, retry_interval_seconds=15.0):
        await runner()

    monkeypatch.setattr(
        "app.services.runtime_launcher.run_with_pg_advisory_lock",
        _passthrough_singleton_runner,
    )
    monkeypatch.setattr("app.services.runtime_launcher.settings.TRUELAYER_SYNC_SCHEDULER_ENABLED", False, raising=False)
    monkeypatch.setattr("app.services.runtime_launcher.settings.PLAID_SYNC_SCHEDULER_ENABLED", False, raising=False)
    monkeypatch.setattr("app.services.runtime_launcher.settings.TRUELAYER_CONSENT_REMINDER_ENABLED", False, raising=False)
    monkeypatch.setattr("app.services.runtime_launcher.settings.EXPERIMENT_SCHEDULER_ENABLED", False, raising=False)
    monkeypatch.setattr("app.services.runtime_launcher.settings.NOTIFICATION_DISPATCHER_ENABLED", False, raising=False)
    monkeypatch.setattr("app.services.runtime_launcher.settings.ENGINEERING_OPS_ENABLED", False, raising=False)
    monkeypatch.setattr("app.services.runtime_launcher.settings.SIGNUP_ONBOARDING_SCHEDULER_ENABLED", False, raising=False)
    monkeypatch.setattr("app.services.runtime_launcher.settings.LINEAR_INGESTION_ENABLED", False, raising=False)
    monkeypatch.setattr("app.services.runtime_launcher.settings.OPS_OUTBOX_DISPATCHER_ENABLED", False, raising=False)
    # skill_feedback_dispatcher defaults to True and its real run_loop hits the DB
    # (SELECT FROM skill_executions WHERE reflection_status = 'pending') which hangs
    # on SQLite-in-memory + the thread-based pytest-timeout. Force-disable it here.
    monkeypatch.setattr("app.services.runtime_launcher.settings.SKILL_FEEDBACK_DISPATCHER_ENABLED", False, raising=False)
    monkeypatch.setattr(
        "app.services.runtime_launcher.settings.PENDING_CONFIRMATION_RESOLUTION_ENABLED",
        False,
        raising=False,
    )
    monkeypatch.setattr(
        "app.services.runtime_launcher.settings.PENDING_SKILL_EXECUTION_RESOLUTION_ENABLED",
        False,
        raising=False,
    )
    monkeypatch.setattr(
        "app.services.runtime_launcher.settings.DEGRADED_SKILL_RECHECKER_ENABLED",
        False,
        raising=False,
    )
    # schedule_ticker has NO feature flag in runtime_launcher — it always starts when
    # run_scheduler is True. Its real impl queries scheduled_chats and then sleeps in
    # a way that does not cooperate with CancelledError during teardown, which caused
    # the test to time out. Replace the module with a cancellable no-op before the
    # local import inside start_runtime_tasks resolves it.
    async def _noop_schedule_ticker() -> None:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            raise

    fake_schedule_module = types.ModuleType("app.services.schedule_choreo_worker")
    fake_schedule_module.start_schedule_ticker = _noop_schedule_ticker
    monkeypatch.setitem(sys.modules, "app.services.schedule_choreo_worker", fake_schedule_module)

    async def _noop_adapter_dispatcher() -> None:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            raise

    fake_adapter_module = types.ModuleType("app.services.adaptive_execution_generation_worker")
    fake_adapter_module.start_adapter_generation_dispatcher = adapter_dispatcher or _noop_adapter_dispatcher
    monkeypatch.setitem(sys.modules, "app.services.adaptive_execution_generation_worker", fake_adapter_module)

    async def _noop_pending_confirmation_dispatcher() -> None:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            raise

    fake_pending_confirmation_module = types.ModuleType("app.services.pending_confirmation_resolution")
    fake_pending_confirmation_module.start_pending_confirmation_resolution_dispatcher = (
        pending_confirmation_dispatcher or _noop_pending_confirmation_dispatcher
    )
    monkeypatch.setitem(
        sys.modules,
        "app.services.pending_confirmation_resolution",
        fake_pending_confirmation_module,
    )

    async def _noop_pending_skill_execution_dispatcher() -> None:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            raise

    fake_pending_skill_execution_module = types.ModuleType(
        "app.services.pending_skill_execution_resolution"
    )
    fake_pending_skill_execution_module.start_pending_skill_execution_resolution_dispatcher = (
        pending_skill_execution_dispatcher or _noop_pending_skill_execution_dispatcher
    )
    monkeypatch.setitem(
        sys.modules,
        "app.services.pending_skill_execution_resolution",
        fake_pending_skill_execution_module,
    )

    async def _noop_degraded_skill_rechecker_dispatcher() -> None:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            raise

    fake_degraded_skill_rechecker_module = types.ModuleType(
        "app.services.degraded_skill_rechecker"
    )
    fake_degraded_skill_rechecker_module.start_degraded_skill_rechecker_dispatcher = (
        degraded_skill_rechecker_dispatcher or _noop_degraded_skill_rechecker_dispatcher
    )
    monkeypatch.setitem(
        sys.modules,
        "app.services.degraded_skill_rechecker",
        fake_degraded_skill_rechecker_module,
    )


def _inject_scheduler_module(monkeypatch, module_name: str, run_loop) -> None:
    module = types.ModuleType(module_name)
    module.run_loop = run_loop
    monkeypatch.setitem(sys.modules, module_name, module)


@pytest.mark.asyncio
async def test_bookkeeper_choreo_role_registers_orchestrate_worker(monkeypatch):
    imported_fromlists: list[tuple[str, tuple[str, ...]]] = []
    real_import = builtins.__import__

    def _tracking_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "app.services" and fromlist:
            imported_fromlists.append((name, tuple(str(item) for item in fromlist)))
        return real_import(name, globals, locals, fromlist, level)

    async def _sleep_forever():
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            raise

    fake_bookkeeper = types.ModuleType("app.services.bookkeeper_worker")
    fake_bookkeeper.start_bookkeeper_lease_watchdog = _sleep_forever
    fake_accounting = types.ModuleType("app.services.accounting_publish_worker")
    fake_orchestrate = types.ModuleType("app.services.choreo_orchestrate_worker")
    fake_choreo_worker = types.ModuleType("app.services.choreo_worker")
    fake_choreo_worker.start_choreo_worker = _sleep_forever
    fake_choreo_worker.start_lease_cleanup_worker = _sleep_forever

    monkeypatch.setitem(sys.modules, "app.services.bookkeeper_worker", fake_bookkeeper)
    monkeypatch.setitem(sys.modules, "app.services.accounting_publish_worker", fake_accounting)
    monkeypatch.setitem(sys.modules, "app.services.choreo_orchestrate_worker", fake_orchestrate)
    monkeypatch.setitem(sys.modules, "app.services.choreo_worker", fake_choreo_worker)
    monkeypatch.setattr(builtins, "__import__", _tracking_import)
    monkeypatch.setattr("app.services.runtime_launcher.settings.CHOREO_ENABLED", True, raising=False)
    monkeypatch.setattr("app.services.runtime_launcher.settings.BOOKKEEPER_ENABLED", True, raising=False)
    monkeypatch.setattr(
        "app.services.runtime_launcher.settings.WORKER_RUNTIME_DURABLE_ENABLED",
        True,
        raising=False,
    )

    tasks = await start_runtime_tasks("worker-bookkeeper")
    try:
        assert tasks.choreo_worker_task is not None
        assert any(
            "choreo_orchestrate_worker" in fromlist
            for _name, fromlist in imported_fromlists
        )
    finally:
        await stop_runtime_tasks(tasks)


@pytest.mark.asyncio
async def test_start_runtime_tasks_starts_truelayer_scheduler(monkeypatch):
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def _fake_run_loop():
        started.set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    _disable_unrelated_scheduler_tasks(monkeypatch)
    monkeypatch.setattr("app.services.runtime_launcher.settings.TRUELAYER_SYNC_SCHEDULER_ENABLED", True, raising=False)
    _inject_scheduler_module(monkeypatch, "app.services.truelayer_sync_scheduler", _fake_run_loop)

    tasks = await start_runtime_tasks("scheduler")
    try:
        assert tasks.truelayer_sync_task is not None
        await asyncio.wait_for(started.wait(), timeout=1)
    finally:
        await stop_runtime_tasks(tasks)

    assert cancelled.is_set()


@pytest.mark.asyncio
async def test_start_runtime_tasks_starts_experiment_scheduler(monkeypatch):
    started = asyncio.Event()
    cancelled = asyncio.Event()

    class _FakeExperimentScheduler:
        async def run_loop(self):
            started.set()
            try:
                await asyncio.sleep(3600)
            except asyncio.CancelledError:
                cancelled.set()
                raise

    _disable_unrelated_scheduler_tasks(monkeypatch)
    monkeypatch.setattr("app.services.runtime_launcher.settings.EXPERIMENT_SCHEDULER_ENABLED", True, raising=False)

    fake_module = types.ModuleType("app.services.experiment_scheduler")
    fake_module.ExperimentScheduler = _FakeExperimentScheduler
    monkeypatch.setitem(sys.modules, "app.services.experiment_scheduler", fake_module)

    tasks = await start_runtime_tasks("scheduler")
    try:
        assert tasks.experiment_scheduler_task is not None
        await asyncio.wait_for(started.wait(), timeout=1)
    finally:
        await stop_runtime_tasks(tasks)

    assert cancelled.is_set()


@pytest.mark.asyncio
async def test_start_runtime_tasks_starts_notification_dispatcher(monkeypatch):
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def _fake_notification_dispatcher():
        started.set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    _disable_unrelated_scheduler_tasks(monkeypatch)
    monkeypatch.setattr("app.services.runtime_launcher.settings.NOTIFICATION_DISPATCHER_ENABLED", True, raising=False)

    fake_module = types.ModuleType("app.services.notification_dispatcher")
    fake_module.start_notification_dispatcher = _fake_notification_dispatcher
    monkeypatch.setitem(sys.modules, "app.services.notification_dispatcher", fake_module)

    tasks = await start_runtime_tasks("scheduler")
    try:
        assert tasks.notification_dispatcher_task is not None
        await asyncio.wait_for(started.wait(), timeout=1)
    finally:
        await stop_runtime_tasks(tasks)

    assert cancelled.is_set()


@pytest.mark.asyncio
async def test_start_runtime_tasks_starts_skill_feedback_dispatcher(monkeypatch):
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def _fake_skill_feedback_dispatcher():
        started.set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    _disable_unrelated_scheduler_tasks(monkeypatch)
    monkeypatch.setattr(
        "app.services.runtime_launcher.settings.SKILL_FEEDBACK_DISPATCHER_ENABLED",
        True,
        raising=False,
    )

    fake_module = types.ModuleType("app.services.skill_reflection_worker")
    fake_module.start_skill_feedback_dispatcher = _fake_skill_feedback_dispatcher
    monkeypatch.setitem(sys.modules, "app.services.skill_reflection_worker", fake_module)

    tasks = await start_runtime_tasks("scheduler")
    try:
        assert tasks.skill_feedback_dispatcher_task is not None
        await asyncio.wait_for(started.wait(), timeout=1)
    finally:
        await stop_runtime_tasks(tasks)

    assert cancelled.is_set()


@pytest.mark.asyncio
async def test_start_runtime_tasks_starts_adapter_generation_dispatcher(monkeypatch):
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def _fake_adapter_dispatcher():
        started.set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    _disable_unrelated_scheduler_tasks(monkeypatch, adapter_dispatcher=_fake_adapter_dispatcher)

    tasks = await start_runtime_tasks("scheduler")
    try:
        assert tasks.adapter_generation_dispatcher_task is not None
        await asyncio.wait_for(started.wait(), timeout=1)
    finally:
        await stop_runtime_tasks(tasks)

    assert cancelled.is_set()


@pytest.mark.asyncio
async def test_start_runtime_tasks_starts_pending_confirmation_resolution_dispatcher(monkeypatch):
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def _fake_pending_confirmation_dispatcher():
        started.set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    _disable_unrelated_scheduler_tasks(
        monkeypatch,
        pending_confirmation_dispatcher=_fake_pending_confirmation_dispatcher,
    )
    monkeypatch.setattr(
        "app.services.runtime_launcher.settings.PENDING_CONFIRMATION_RESOLUTION_ENABLED",
        True,
        raising=False,
    )

    tasks = await start_runtime_tasks("scheduler")
    try:
        assert tasks.pending_confirmation_resolution_task is not None
        await asyncio.wait_for(started.wait(), timeout=1)
    finally:
        await stop_runtime_tasks(tasks)

    assert cancelled.is_set()


@pytest.mark.asyncio
async def test_start_runtime_tasks_starts_degraded_skill_rechecker_dispatcher(monkeypatch):
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def _fake_degraded_skill_rechecker_dispatcher():
        started.set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    _disable_unrelated_scheduler_tasks(
        monkeypatch,
        degraded_skill_rechecker_dispatcher=_fake_degraded_skill_rechecker_dispatcher,
    )
    monkeypatch.setattr(
        "app.services.runtime_launcher.settings.DEGRADED_SKILL_RECHECKER_ENABLED",
        True,
        raising=False,
    )

    tasks = await start_runtime_tasks("scheduler")
    try:
        assert tasks.degraded_skill_rechecker_task is not None
        await asyncio.wait_for(started.wait(), timeout=1)
    finally:
        await stop_runtime_tasks(tasks)

    assert cancelled.is_set()


@pytest.mark.asyncio
async def test_start_runtime_tasks_starts_pending_skill_execution_resolution_dispatcher(monkeypatch):
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def _fake_pending_skill_execution_dispatcher():
        started.set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    _disable_unrelated_scheduler_tasks(
        monkeypatch,
        pending_skill_execution_dispatcher=_fake_pending_skill_execution_dispatcher,
    )
    monkeypatch.setattr(
        "app.services.runtime_launcher.settings.PENDING_SKILL_EXECUTION_RESOLUTION_ENABLED",
        True,
        raising=False,
    )

    tasks = await start_runtime_tasks("scheduler")
    try:
        assert tasks.pending_skill_execution_resolution_task is not None
        await asyncio.wait_for(started.wait(), timeout=1)
    finally:
        await stop_runtime_tasks(tasks)

    assert cancelled.is_set()


@pytest.mark.asyncio
async def test_start_runtime_tasks_starts_truelayer_consent_scheduler(monkeypatch):
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def _fake_run_loop():
        started.set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    _disable_unrelated_scheduler_tasks(monkeypatch)
    monkeypatch.setattr("app.services.runtime_launcher.settings.TRUELAYER_CONSENT_REMINDER_ENABLED", True, raising=False)
    _inject_scheduler_module(monkeypatch, "app.services.truelayer_consent_scheduler", _fake_run_loop)

    tasks = await start_runtime_tasks("scheduler")
    try:
        assert tasks.truelayer_consent_reminder_task is not None
        await asyncio.wait_for(started.wait(), timeout=1)
    finally:
        await stop_runtime_tasks(tasks)

    assert cancelled.is_set()


@pytest.mark.asyncio
async def test_start_runtime_tasks_starts_plaid_scheduler(monkeypatch):
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def _fake_run_loop():
        started.set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    _disable_unrelated_scheduler_tasks(monkeypatch)
    monkeypatch.setattr("app.services.runtime_launcher.settings.PLAID_SYNC_SCHEDULER_ENABLED", True, raising=False)
    _inject_scheduler_module(monkeypatch, "app.services.plaid_sync_scheduler", _fake_run_loop)

    tasks = await start_runtime_tasks("scheduler")
    try:
        assert tasks.plaid_sync_task is not None
        await asyncio.wait_for(started.wait(), timeout=1)
    finally:
        await stop_runtime_tasks(tasks)

    assert cancelled.is_set()
