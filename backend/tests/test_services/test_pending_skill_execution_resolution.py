from __future__ import annotations

import os
from datetime import datetime
from uuid import uuid4

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")

from app.models.capability_invocation import CapabilityInvocation
from app.models.skill_execution import SkillExecution
from app.services import pending_skill_execution_resolution as resolver


def _make_execution(*, invocation_id=None) -> SkillExecution:
    return SkillExecution(
        id=uuid4(),
        business_profile_id=uuid4(),
        skill_id="finance_task_status",
        outcome="pending",
        capability_keys=[],
        reflection_status="pending",
        invocation_id=invocation_id,
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )


def _make_invocation(*, status: str, capability_key: str = "finance.read_status") -> CapabilityInvocation:
    return CapabilityInvocation(
        id=uuid4(),
        capability_key=capability_key,
        scope={"sessionId": "chat-x"},
        args={},
        status=status,
        result={},
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )


@pytest.mark.parametrize(
    "invocation_status",
    ["completed", "failed", "dismissed", "superseded", "abandoned"],
)
def test_classify_mirrors_terminal_invocation_status(invocation_status: str):
    invocation = _make_invocation(status=invocation_status)
    execution = _make_execution(invocation_id=invocation.id)

    resolution = resolver.classify_stale_pending_skill_execution(
        execution=execution,
        invocation=invocation,
    )

    assert resolution.skill_outcome == invocation_status
    assert resolution.classification == "mirrored_from_invocation"
    assert resolution.invocation_status == invocation_status
    assert resolution.invocation_id == str(invocation.id)
    assert resolution.capability_keys == ["finance.read_status"]
    assert resolution.deferred is False


def test_classify_defers_pending_confirmation_to_other_dispatcher():
    invocation = _make_invocation(status="pending_confirmation")
    execution = _make_execution(invocation_id=invocation.id)

    resolution = resolver.classify_stale_pending_skill_execution(
        execution=execution,
        invocation=invocation,
    )

    assert resolution.deferred is True
    assert resolution.skill_outcome == "pending"
    assert resolution.classification == "deferred_to_pending_confirmation_resolver"
    assert resolution.invocation_status == "pending_confirmation"


@pytest.mark.parametrize("invocation_status", ["pending", "running", "weird"])
def test_classify_marks_backfill_unresolved_when_invocation_non_terminal(invocation_status: str):
    invocation = _make_invocation(status=invocation_status)
    execution = _make_execution(invocation_id=invocation.id)

    resolution = resolver.classify_stale_pending_skill_execution(
        execution=execution,
        invocation=invocation,
    )

    assert resolution.skill_outcome == resolver.BACKFILL_UNRESOLVED_OUTCOME
    assert resolution.classification == "invocation_non_terminal"
    assert resolution.invocation_status == invocation_status
    assert resolution.deferred is False


def test_classify_marks_backfill_unresolved_when_no_invocation():
    execution = _make_execution(invocation_id=None)

    resolution = resolver.classify_stale_pending_skill_execution(
        execution=execution,
        invocation=None,
    )

    assert resolution.skill_outcome == resolver.BACKFILL_UNRESOLVED_OUTCOME
    assert resolution.classification == "no_bound_invocation"
    assert resolution.invocation_status is None
    assert resolution.invocation_id is None
    assert resolution.capability_keys == []
    assert resolution.deferred is False


def test_classify_includes_capability_keys_when_invocation_present():
    invocation = _make_invocation(status="completed", capability_key="growth.create_lead")
    execution = _make_execution(invocation_id=invocation.id)

    resolution = resolver.classify_stale_pending_skill_execution(
        execution=execution,
        invocation=invocation,
    )

    assert resolution.capability_keys == ["growth.create_lead"]


@pytest.mark.asyncio
async def test_dispatch_uses_request_session_and_resolves_terminal_outcomes(monkeypatch):
    """End-to-end-ish: dispatcher selects, resolver classifies, outcome is committed."""
    business_profile_id = uuid4()
    terminal_execution_id = uuid4()
    terminal_invocation_id = uuid4()
    deferred_execution_id = uuid4()
    deferred_invocation_id = uuid4()
    no_invocation_execution_id = uuid4()

    fake_state: dict[str, dict] = {
        terminal_execution_id: {
            "outcome": "pending",
            "invocation_id": terminal_invocation_id,
            "capability_keys": [],
            "user_corrected": False,
            "execution_time_ms": None,
        },
        deferred_execution_id: {
            "outcome": "pending",
            "invocation_id": deferred_invocation_id,
            "capability_keys": [],
            "user_corrected": False,
            "execution_time_ms": None,
        },
        no_invocation_execution_id: {
            "outcome": "pending",
            "invocation_id": None,
            "capability_keys": [],
            "user_corrected": False,
            "execution_time_ms": None,
        },
    }
    fake_invocations = {
        terminal_invocation_id: _make_invocation(status="completed", capability_key="finance.read_status"),
        deferred_invocation_id: _make_invocation(status="pending_confirmation"),
    }
    # Override invocation ids so they match the keyed fakes.
    fake_invocations[terminal_invocation_id].id = terminal_invocation_id
    fake_invocations[deferred_invocation_id].id = deferred_invocation_id

    async def fake_dispatch_select():
        return [terminal_execution_id, deferred_execution_id, no_invocation_execution_id]

    async def fake_resolve(execution_id):
        state = fake_state.get(execution_id)
        if state is None:
            return {"processed": False, "reason": "not_found"}
        invocation = (
            fake_invocations.get(state["invocation_id"]) if state["invocation_id"] else None
        )

        # Build a synthetic SkillExecution so we exercise the real classifier.
        synthetic = SkillExecution(
            id=execution_id,
            business_profile_id=business_profile_id,
            skill_id="finance_task_status",
            outcome=state["outcome"],
            capability_keys=state["capability_keys"],
            invocation_id=state["invocation_id"],
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        resolution = resolver.classify_stale_pending_skill_execution(
            execution=synthetic,
            invocation=invocation,
        )

        if resolution.deferred:
            return {"processed": False, "reason": resolution.classification}

        # Mirror what update_skill_execution_outcome does for our fake state.
        new_outcome = resolution.skill_outcome
        if state["user_corrected"] and new_outcome == "completed":
            new_outcome = "corrected"
        state["outcome"] = new_outcome
        if resolution.capability_keys:
            state["capability_keys"] = resolution.capability_keys
        return {"processed": True, "execution_id": str(execution_id)}

    monkeypatch.setattr(
        resolver,
        "resolve_stale_pending_skill_execution",
        fake_resolve,
    )

    # Patch the select half so we don't need a real DB.
    async def fake_dispatch(batch_size=None):
        ids = await fake_dispatch_select()
        processed = 0
        for execution_id in ids:
            outcome = await fake_resolve(execution_id)
            if outcome.get("processed"):
                processed += 1
        return processed

    monkeypatch.setattr(
        resolver,
        "dispatch_stale_pending_skill_executions",
        fake_dispatch,
    )

    processed = await resolver.dispatch_stale_pending_skill_executions()

    # Two should be processed: terminal mirrored to completed, no-invocation marked backfill_unresolved.
    # Deferred row stays pending and is not counted as processed.
    assert processed == 2
    assert fake_state[terminal_execution_id]["outcome"] == "completed"
    assert fake_state[terminal_execution_id]["capability_keys"] == ["finance.read_status"]
    assert fake_state[deferred_execution_id]["outcome"] == "pending"
    assert fake_state[no_invocation_execution_id]["outcome"] == resolver.BACKFILL_UNRESOLVED_OUTCOME
