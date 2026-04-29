from __future__ import annotations

import os
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")

from app.services import skill_reflection_worker as reflection_worker


class _ImmediateStep:
    async def run(self, _name, fn):
        return await fn()


class _AsyncNullContext:
    async def __aenter__(self):
        return AsyncMock()

    async def __aexit__(self, exc_type, exc, tb):
        return False


@pytest.mark.asyncio
async def test_reflect_on_skill_executions_drains_backfill_unresolved(monkeypatch):
    execution_id = uuid4()
    business_profile_id = uuid4()
    mark_reflected = AsyncMock()
    emit_skill_evolution = AsyncMock()

    monkeypatch.setattr(
        reflection_worker,
        "get_pending_reflections",
        AsyncMock(
            return_value=[
                SimpleNamespace(
                    id=execution_id,
                    skill_id="finance_task_status",
                    business_profile_id=business_profile_id,
                    outcome="backfill_unresolved",
                    correction_diff=None,
                    invocation_id=None,
                )
            ]
        ),
    )
    monkeypatch.setattr(reflection_worker, "get_async_session", lambda: _AsyncNullContext())
    monkeypatch.setattr(reflection_worker, "mark_reflected", mark_reflected)
    monkeypatch.setattr(
        reflection_worker,
        "compute_skill_metrics",
        AsyncMock(return_value={}),
    )
    monkeypatch.setattr(
        reflection_worker,
        "_queue_adaptive_promotions",
        AsyncMock(return_value={"jobs_created": 0, "job_ids": []}),
    )
    monkeypatch.setattr(reflection_worker, "emit_skill_evolution_event", emit_skill_evolution)

    result = await reflection_worker.reflect_on_skill_executions(None, _ImmediateStep())

    assert result["outcome"] == "completed"
    assert result["reflected"] == 1
    mark_reflected.assert_awaited_once()
    reflection_payload = mark_reflected.await_args.kwargs["reflection_result"]
    assert reflection_payload["classification"] == "historical_backfill"
    emit_skill_evolution.assert_awaited_once()


@pytest.mark.asyncio
async def test_queue_adaptive_promotions_creates_business_and_skill_jobs_when_peer_ready(monkeypatch):
    business_profile_id = uuid4()
    other_business_profile_id = uuid4()

    monkeypatch.setattr(reflection_worker.settings, "ADAPTIVE_EXECUTION_ENABLED", False, raising=False)
    monkeypatch.setattr(
        reflection_worker.settings,
        "ADAPTIVE_EXECUTION_BASE_MODEL_ID",
        "Qwen/Qwen3-4B-Instruct-2507",
        raising=False,
    )

    business_jobs = [
        SimpleNamespace(id=uuid4()),
        SimpleNamespace(id=uuid4()),
    ]
    skill_jobs = [
        SimpleNamespace(id=uuid4()),
        SimpleNamespace(id=uuid4()),
        SimpleNamespace(id=uuid4()),
        SimpleNamespace(id=uuid4()),
    ]
    queue_business = AsyncMock(side_effect=[(None, business_jobs[0]), (None, business_jobs[1])])
    queue_skill = AsyncMock(side_effect=[(None, skill_jobs[0]), (None, skill_jobs[1]), (None, skill_jobs[2]), (None, skill_jobs[3])])
    select_peer = AsyncMock(return_value=SimpleNamespace(peer_id="peer-adapter-ready"))
    monkeypatch.setattr(reflection_worker, "queue_business_pattern_generation", queue_business)
    monkeypatch.setattr(reflection_worker, "queue_skill_adaptation_generation", queue_skill)
    monkeypatch.setattr(reflection_worker, "select_workspace_peer_execution_plan", select_peer)

    summary = await reflection_worker._queue_adaptive_promotions(
        AsyncMock(),
        executions=[
            {"skill_id": "bookkeeper.reconcile", "business_profile_id": str(business_profile_id)},
            {"skill_id": "bookkeeper.reconcile", "business_profile_id": str(other_business_profile_id)},
            {"skill_id": "growth.score", "business_profile_id": str(other_business_profile_id)},
            {"skill_id": "finance_task_status", "business_profile_id": str(business_profile_id)},
        ],
        aggregated={
            "bookkeeper.reconcile": {"correction_rate": 0.6, "failure_rate": 0.0},
            "growth.score": {"correction_rate": 0.0, "failure_rate": 0.45},
            "finance_task_status": {"correction_rate": 0.0, "failure_rate": 0.0, "no_intent_rate": 1.0},
            "noop.skill": {"correction_rate": 0.1, "failure_rate": 0.1},
        },
    )

    assert summary["jobs_created"] == 6
    assert queue_business.await_count == 2
    assert queue_skill.await_count == 4
    assert select_peer.await_count == 2
    assert {call.kwargs["business_profile_id"] for call in queue_business.await_args_list} == {
        business_profile_id,
        other_business_profile_id,
    }
    assert {call.kwargs["skill_id"] for call in queue_skill.await_args_list} == {
        "bookkeeper.reconcile",
        "growth.score",
        "finance_task_status",
    }


@pytest.mark.asyncio
async def test_queue_adaptive_promotions_skips_without_adapter_ready_peer(monkeypatch):
    business_profile_id = uuid4()

    monkeypatch.setattr(
        reflection_worker.settings,
        "ADAPTIVE_EXECUTION_BASE_MODEL_ID",
        "Qwen/Qwen3-4B-Instruct-2507",
        raising=False,
    )
    queue_business = AsyncMock()
    queue_skill = AsyncMock()
    select_peer = AsyncMock(return_value=None)
    monkeypatch.setattr(reflection_worker, "queue_business_pattern_generation", queue_business)
    monkeypatch.setattr(reflection_worker, "queue_skill_adaptation_generation", queue_skill)
    monkeypatch.setattr(reflection_worker, "select_workspace_peer_execution_plan", select_peer)

    summary = await reflection_worker._queue_adaptive_promotions(
        AsyncMock(),
        executions=[
            {"skill_id": "finance_task_status", "business_profile_id": str(business_profile_id)},
        ],
        aggregated={
            "finance_task_status": {"correction_rate": 0.0, "failure_rate": 0.0, "no_intent_rate": 1.0},
        },
    )

    assert summary == {"jobs_created": 0, "job_ids": []}
    assert select_peer.await_count == 1
    queue_business.assert_not_awaited()
    queue_skill.assert_not_awaited()


@pytest.mark.asyncio
async def test_queue_adaptive_promotions_creates_jobs_for_stable_success(monkeypatch):
    business_profile_id = uuid4()

    monkeypatch.setattr(
        reflection_worker.settings,
        "ADAPTIVE_EXECUTION_BASE_MODEL_ID",
        "Qwen/Qwen3-4B-Instruct-2507",
        raising=False,
    )
    business_job = SimpleNamespace(id=uuid4())
    skill_job = SimpleNamespace(id=uuid4())
    queue_business = AsyncMock(return_value=(None, business_job))
    queue_skill = AsyncMock(return_value=(None, skill_job))
    select_peer = AsyncMock(return_value=SimpleNamespace(peer_id="peer-adapter-ready"))
    monkeypatch.setattr(reflection_worker, "queue_business_pattern_generation", queue_business)
    monkeypatch.setattr(reflection_worker, "queue_skill_adaptation_generation", queue_skill)
    monkeypatch.setattr(reflection_worker, "select_workspace_peer_execution_plan", select_peer)

    summary = await reflection_worker._queue_adaptive_promotions(
        AsyncMock(),
        executions=[
            {
                "skill_id": "finance_task_status",
                "business_profile_id": str(business_profile_id),
                "outcome": "completed",
            },
        ],
        aggregated={
            "finance_task_status": {
                "total": 5,
                "completed": 4,
                "corrected": 0,
                "success_rate": 0.8,
                "correction_rate": 0.0,
                "failure_rate": 0.0,
                "no_intent_rate": 0.0,
            },
        },
    )

    assert summary["jobs_created"] == 2
    queue_business.assert_awaited_once()
    queue_skill.assert_awaited_once()
    assert queue_skill.await_args.kwargs["skill_id"] == "finance_task_status"
    assert queue_business.await_args.kwargs["business_profile_id"] == business_profile_id
