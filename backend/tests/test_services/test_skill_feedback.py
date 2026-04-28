from __future__ import annotations

import os
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from types import SimpleNamespace

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")

from app.models.skill_execution import SkillExecution
from app.services import skill_feedback


class _ScalarOneResult:
    def __init__(self, item):
        self._item = item

    def scalar_one_or_none(self):
        return self._item


class _AllRowsResult:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _FakeSession:
    def __init__(self, responses):
        self._responses = list(responses)
        self.commit = AsyncMock()
        self.flush = AsyncMock()

    async def execute(self, _query):
        if not self._responses:
            raise AssertionError("unexpected execute call")
        return _ScalarOneResult(self._responses.pop(0))


@pytest.mark.asyncio
async def test_bind_skill_execution_invocation_sets_invocation_and_capability_keys():
    execution = SkillExecution(
        business_profile_id=uuid4(),
        skill_id="calendar_invite",
        outcome="pending",
    )
    invocation_id = uuid4()
    db = _FakeSession([execution])

    await skill_feedback.bind_skill_execution_invocation(
        db,
        execution_id=execution.id,
        invocation_id=invocation_id,
        capability_keys=["calendar_invite", ""],
        commit=True,
    )

    assert execution.invocation_id == invocation_id
    assert execution.capability_keys == ["calendar_invite"]
    db.flush.assert_awaited_once()
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_update_skill_execution_outcome_preserves_corrected_state():
    invocation_id = uuid4()
    execution = SkillExecution(
        business_profile_id=uuid4(),
        skill_id="send_via_email",
        outcome="corrected",
        user_corrected=True,
        invocation_id=invocation_id,
    )
    db = _FakeSession([execution])

    await skill_feedback.update_skill_execution_outcome(
        db,
        execution_id=execution.id,
        outcome="completed",
        capability_keys=["send_via_email"],
        invocation_id=invocation_id,
        commit=True,
    )

    assert execution.outcome == "corrected"
    assert execution.capability_keys == ["send_via_email"]
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_update_skill_execution_outcome_for_invocation_resolves_by_invocation():
    invocation_id = uuid4()
    execution = SkillExecution(
        business_profile_id=uuid4(),
        skill_id="integration_setup",
        outcome="pending",
        invocation_id=invocation_id,
    )
    db = _FakeSession([execution, execution])

    await skill_feedback.update_skill_execution_outcome_for_invocation(
        db,
        invocation_id=invocation_id,
        outcome="dismissed",
        capability_keys=["integration_setup"],
        commit=True,
    )

    assert execution.outcome == "dismissed"
    assert execution.capability_keys == ["integration_setup"]
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_compute_skill_metrics_excludes_superseded_from_denominator():
    row = SimpleNamespace(
        skill_id="finance_task_status",
        total=5,
        completed=2,
        corrected=1,
        failed=1,
        no_tool_intent=0,
        dismissed=0,
        abandoned=0,
        superseded=1,
        backfill_unresolved=0,
        user_corrections=1,
        avg_execution_ms=42,
    )
    db = AsyncMock()
    db.execute = AsyncMock(return_value=_AllRowsResult([row]))

    metrics = await skill_feedback.compute_skill_metrics(db, skill_id="finance_task_status")

    assert metrics["finance_task_status"]["total"] == 4
    assert metrics["finance_task_status"]["raw_total"] == 5
    assert metrics["finance_task_status"]["superseded"] == 1
    assert metrics["finance_task_status"]["backfill_unresolved"] == 0
    assert metrics["finance_task_status"]["success_rate"] == pytest.approx(0.75)


@pytest.mark.asyncio
async def test_compute_skill_metrics_excludes_backfill_unresolved_from_denominator():
    row = SimpleNamespace(
        skill_id="finance_task_status",
        total=10,
        completed=2,
        corrected=1,
        failed=1,
        no_tool_intent=0,
        dismissed=0,
        abandoned=0,
        superseded=0,
        backfill_unresolved=6,
        user_corrections=1,
        avg_execution_ms=42,
    )
    db = AsyncMock()
    db.execute = AsyncMock(return_value=_AllRowsResult([row]))

    metrics = await skill_feedback.compute_skill_metrics(db, skill_id="finance_task_status")

    # Effective denominator excludes the 6 backfill_unresolved rows.
    assert metrics["finance_task_status"]["total"] == 4
    assert metrics["finance_task_status"]["raw_total"] == 10
    assert metrics["finance_task_status"]["backfill_unresolved"] == 6
    # Success rate is computed against the effective denominator (4), not the raw total (10).
    assert metrics["finance_task_status"]["success_rate"] == pytest.approx(0.75)
    # Failure rate likewise — would have been 0.1 if backfill rows poisoned the denominator.
    assert metrics["finance_task_status"]["failure_rate"] == pytest.approx(0.25)
