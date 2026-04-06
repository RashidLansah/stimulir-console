from __future__ import annotations

import os
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")

from app.services import skill_reflection_worker as reflection_worker


@pytest.mark.asyncio
async def test_queue_adaptive_promotions_creates_business_and_skill_jobs(monkeypatch):
    business_profile_id = uuid4()
    other_business_profile_id = uuid4()

    monkeypatch.setattr(reflection_worker.settings, "ADAPTIVE_EXECUTION_ENABLED", True, raising=False)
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
    ]
    queue_business = AsyncMock(side_effect=[(None, business_jobs[0]), (None, business_jobs[1])])
    queue_skill = AsyncMock(side_effect=[(None, skill_jobs[0]), (None, skill_jobs[1]), (None, skill_jobs[2])])
    monkeypatch.setattr(reflection_worker, "queue_business_pattern_generation", queue_business)
    monkeypatch.setattr(reflection_worker, "queue_skill_adaptation_generation", queue_skill)

    summary = await reflection_worker._queue_adaptive_promotions(
        AsyncMock(),
        executions=[
            {"skill_id": "bookkeeper.reconcile", "business_profile_id": str(business_profile_id)},
            {"skill_id": "bookkeeper.reconcile", "business_profile_id": str(other_business_profile_id)},
            {"skill_id": "growth.score", "business_profile_id": str(other_business_profile_id)},
        ],
        aggregated={
            "bookkeeper.reconcile": {"correction_rate": 0.6, "failure_rate": 0.0},
            "growth.score": {"correction_rate": 0.0, "failure_rate": 0.45},
            "noop.skill": {"correction_rate": 0.1, "failure_rate": 0.1},
        },
    )

    assert summary["jobs_created"] == 5
    assert queue_business.await_count == 2
    assert queue_skill.await_count == 3
    assert {call.kwargs["business_profile_id"] for call in queue_business.await_args_list} == {
        business_profile_id,
        other_business_profile_id,
    }
    assert {call.kwargs["skill_id"] for call in queue_skill.await_args_list} == {
        "bookkeeper.reconcile",
        "growth.score",
    }
