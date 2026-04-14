from __future__ import annotations

import asyncio
import sys
import types

import pytest

from app.services.runtime_launcher import start_runtime_tasks, stop_runtime_tasks


def _disable_unrelated_scheduler_tasks(monkeypatch) -> None:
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


def _inject_scheduler_module(monkeypatch, module_name: str, run_loop) -> None:
    module = types.ModuleType(module_name)
    module.run_loop = run_loop
    monkeypatch.setitem(sys.modules, module_name, module)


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
