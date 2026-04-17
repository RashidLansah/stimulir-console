from __future__ import annotations

import os
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")

from app.models.skill_execution import SkillExecution
from app.services import skill_feedback


class _ScalarOneResult:
    def __init__(self, item):
        self._item = item

    def scalar_one_or_none(self):
        return self._item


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
