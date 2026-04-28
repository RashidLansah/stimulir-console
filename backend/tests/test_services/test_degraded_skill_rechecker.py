from __future__ import annotations

import os
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")

from app.models.adaptive_execution import AdapterGenerationJobStatus
from app.services import degraded_skill_rechecker as rechecker


def _degraded_metrics(*, total: int = 5, failure_rate: float = 0.8) -> dict:
    """Synthesize a metrics dict that promotion_signal will classify as degraded."""
    return {
        "total": total,
        "raw_total": total,
        "completed": int(total * (1 - failure_rate)),
        "corrected": 0,
        "failed": int(total * failure_rate),
        "no_tool_intent": 0,
        "dismissed": 0,
        "abandoned": 0,
        "superseded": 0,
        "backfill_unresolved": 0,
        "success_rate": (1 - failure_rate),
        "correction_rate": 0.0,
        "no_intent_rate": 0.0,
        "failure_rate": failure_rate,
        "abandoned_rate": 0.0,
        "avg_execution_ms": 100,
    }


def _stable_metrics() -> dict:
    return {
        "total": 5,
        "raw_total": 5,
        "completed": 5,
        "corrected": 0,
        "failed": 0,
        "no_tool_intent": 0,
        "dismissed": 0,
        "abandoned": 0,
        "superseded": 0,
        "backfill_unresolved": 0,
        "success_rate": 1.0,
        "correction_rate": 0.0,
        "no_intent_rate": 0.0,
        "failure_rate": 0.0,
        "abandoned_rate": 0.0,
        "avg_execution_ms": 100,
    }


@pytest.mark.asyncio
async def test_should_queue_returns_true_when_no_active_job_no_recent_pack_no_recent_failure(monkeypatch):
    db = MagicMock()

    async def fake_has_active(*args, **kwargs):
        return False

    async def fake_last_failure(*args, **kwargs):
        return None

    async def fake_latest_pack(*args, **kwargs):
        return None

    monkeypatch.setattr(rechecker, "_has_active_job", fake_has_active)
    monkeypatch.setattr(rechecker, "_last_failure_time", fake_last_failure)
    monkeypatch.setattr(rechecker, "_latest_successful_job_time", fake_latest_pack)

    ok, reason = await rechecker._should_queue(
        db,
        business_profile_id=uuid4(),
        scope_type=rechecker.SKILL_ADAPTATION_SCOPE,
        scope_key="signal_search",
        now=datetime.utcnow(),
    )
    assert ok is True
    assert reason is None


@pytest.mark.asyncio
async def test_should_queue_skips_when_active_job_exists(monkeypatch):
    db = MagicMock()

    async def fake_has_active(*args, **kwargs):
        return True

    monkeypatch.setattr(rechecker, "_has_active_job", fake_has_active)
    monkeypatch.setattr(rechecker, "_last_failure_time", AsyncMock(return_value=None))
    monkeypatch.setattr(rechecker, "_latest_successful_job_time", AsyncMock(return_value=None))

    ok, reason = await rechecker._should_queue(
        db,
        business_profile_id=uuid4(),
        scope_type=rechecker.SKILL_ADAPTATION_SCOPE,
        scope_key="signal_search",
        now=datetime.utcnow(),
    )
    assert ok is False
    assert reason == "active_job_exists"


@pytest.mark.asyncio
async def test_should_queue_skips_when_failure_within_cooldown(monkeypatch):
    db = MagicMock()
    now = datetime.utcnow()
    recent_failure = now - timedelta(minutes=5)

    monkeypatch.setattr(rechecker, "_has_active_job", AsyncMock(return_value=False))
    monkeypatch.setattr(rechecker, "_last_failure_time", AsyncMock(return_value=recent_failure))
    monkeypatch.setattr(rechecker, "_latest_successful_job_time", AsyncMock(return_value=None))
    # Default cooldown is 60m → 5m ago is still within cooldown.

    ok, reason = await rechecker._should_queue(
        db,
        business_profile_id=uuid4(),
        scope_type=rechecker.SKILL_ADAPTATION_SCOPE,
        scope_key="signal_search",
        now=now,
    )
    assert ok is False
    assert reason == "in_retry_cooldown"


@pytest.mark.asyncio
async def test_should_queue_allows_after_cooldown_expires(monkeypatch):
    db = MagicMock()
    now = datetime.utcnow()
    old_failure = now - timedelta(minutes=120)

    monkeypatch.setattr(rechecker, "_has_active_job", AsyncMock(return_value=False))
    monkeypatch.setattr(rechecker, "_last_failure_time", AsyncMock(return_value=old_failure))
    monkeypatch.setattr(rechecker, "_latest_successful_job_time", AsyncMock(return_value=None))

    ok, reason = await rechecker._should_queue(
        db,
        business_profile_id=uuid4(),
        scope_type=rechecker.SKILL_ADAPTATION_SCOPE,
        scope_key="signal_search",
        now=now,
    )
    assert ok is True
    assert reason is None


@pytest.mark.asyncio
async def test_should_queue_skips_when_fresh_successful_generation_exists(monkeypatch):
    db = MagicMock()
    now = datetime.utcnow()
    fresh_success = now - timedelta(hours=1)

    monkeypatch.setattr(rechecker, "_has_active_job", AsyncMock(return_value=False))
    monkeypatch.setattr(rechecker, "_last_failure_time", AsyncMock(return_value=None))
    monkeypatch.setattr(rechecker, "_latest_successful_job_time", AsyncMock(return_value=fresh_success))
    # Default refresh window is 7 days → 1h-old success is "fresh".

    ok, reason = await rechecker._should_queue(
        db,
        business_profile_id=uuid4(),
        scope_type=rechecker.SKILL_ADAPTATION_SCOPE,
        scope_key="signal_search",
        now=now,
    )
    assert ok is False
    assert reason == "fresh_successful_generation"


@pytest.mark.asyncio
async def test_should_queue_proceeds_when_pack_approved_but_job_failed(monkeypatch):
    """Critical correctness check: pack APPROVED is not proof a HybrIE adapter exists."""
    db = MagicMock()
    now = datetime.utcnow()

    monkeypatch.setattr(rechecker, "_has_active_job", AsyncMock(return_value=False))
    monkeypatch.setattr(rechecker, "_last_failure_time", AsyncMock(return_value=now - timedelta(hours=24)))
    # No SUCCEEDED job — even though the pack is approved, last_successful_job_time is None.
    monkeypatch.setattr(rechecker, "_latest_successful_job_time", AsyncMock(return_value=None))

    ok, reason = await rechecker._should_queue(
        db,
        business_profile_id=uuid4(),
        scope_type=rechecker.SKILL_ADAPTATION_SCOPE,
        scope_key="signal_search",
        now=now,
    )
    assert ok is True
    assert reason is None


@pytest.mark.asyncio
async def test_dispatch_recheck_tick_aborts_when_no_base_model(monkeypatch):
    monkeypatch.setattr(rechecker.settings, "ADAPTIVE_EXECUTION_BASE_MODEL_ID", "", raising=False)

    outcome = await rechecker.dispatch_recheck_tick()

    assert outcome["queued"] == 0
    assert outcome["reason"] == "base_model_not_configured"


@pytest.mark.asyncio
async def test_process_business_skips_when_no_peer_admitted(monkeypatch):
    db = MagicMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()

    async def fake_select_peer(*args, **kwargs):
        return None

    monkeypatch.setattr(rechecker, "select_workspace_peer_execution_plan", fake_select_peer)
    # If peer is None we should bail out before reaching metrics.
    monkeypatch.setattr(
        rechecker, "compute_skill_metrics", AsyncMock(side_effect=AssertionError("must not be called"))
    )

    decisions = await rechecker._process_business(
        db,
        business_profile_id=uuid4(),
        base_model_id="qwen",
        remaining_budget=10,
        now=datetime.utcnow(),
    )
    assert decisions == []


@pytest.mark.asyncio
async def test_process_business_queues_skill_then_business_pattern(monkeypatch):
    business_id = uuid4()
    db = MagicMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()

    fake_peer = SimpleNamespace(as_metadata=lambda: {"peer_id": "peer-1"})

    monkeypatch.setattr(
        rechecker,
        "select_workspace_peer_execution_plan",
        AsyncMock(return_value=fake_peer),
    )
    monkeypatch.setattr(
        rechecker,
        "compute_skill_metrics",
        AsyncMock(return_value={"signal_search": _degraded_metrics(failure_rate=1.0)}),
    )
    # Allow both queue calls (skill + business_pattern)
    monkeypatch.setattr(rechecker, "_has_active_job", AsyncMock(return_value=False))
    monkeypatch.setattr(rechecker, "_last_failure_time", AsyncMock(return_value=None))
    monkeypatch.setattr(rechecker, "_latest_successful_job_time", AsyncMock(return_value=None))

    skill_job = SimpleNamespace(id=uuid4())
    business_job = SimpleNamespace(id=uuid4())
    skill_pack = SimpleNamespace(id=uuid4())
    business_pack = SimpleNamespace(id=uuid4())

    queue_skill = AsyncMock(return_value=(skill_pack, skill_job))
    queue_business = AsyncMock(return_value=(business_pack, business_job))
    monkeypatch.setattr(rechecker, "queue_skill_adaptation_generation", queue_skill)
    monkeypatch.setattr(rechecker, "queue_business_pattern_generation", queue_business)

    decisions = await rechecker._process_business(
        db,
        business_profile_id=business_id,
        base_model_id="qwen",
        remaining_budget=10,
        now=datetime.utcnow(),
    )

    queued = [d for d in decisions if d.queued]
    assert len(queued) == 2
    assert {d.scope_type for d in queued} == {
        rechecker.SKILL_ADAPTATION_SCOPE,
        rechecker.BUSINESS_PATTERN_SCOPE,
    }
    assert queue_skill.await_count == 1
    assert queue_business.await_count == 1


@pytest.mark.asyncio
async def test_process_business_skips_skill_with_active_job(monkeypatch):
    business_id = uuid4()
    db = MagicMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()

    monkeypatch.setattr(
        rechecker,
        "select_workspace_peer_execution_plan",
        AsyncMock(return_value=SimpleNamespace(as_metadata=lambda: {"peer_id": "peer-1"})),
    )
    monkeypatch.setattr(
        rechecker,
        "compute_skill_metrics",
        AsyncMock(return_value={"signal_search": _degraded_metrics(failure_rate=1.0)}),
    )
    monkeypatch.setattr(rechecker, "_has_active_job", AsyncMock(return_value=True))
    monkeypatch.setattr(rechecker, "_last_failure_time", AsyncMock(return_value=None))
    monkeypatch.setattr(rechecker, "_latest_successful_job_time", AsyncMock(return_value=None))

    queue_skill = AsyncMock()
    queue_business = AsyncMock()
    monkeypatch.setattr(rechecker, "queue_skill_adaptation_generation", queue_skill)
    monkeypatch.setattr(rechecker, "queue_business_pattern_generation", queue_business)

    decisions = await rechecker._process_business(
        db,
        business_profile_id=business_id,
        base_model_id="qwen",
        remaining_budget=10,
        now=datetime.utcnow(),
    )

    assert all(not d.queued for d in decisions)
    skill_decisions = [d for d in decisions if d.scope_type == rechecker.SKILL_ADAPTATION_SCOPE]
    assert skill_decisions and skill_decisions[0].skip_reason == "active_job_exists"
    assert queue_skill.await_count == 0
    assert queue_business.await_count == 0


@pytest.mark.asyncio
async def test_process_business_skips_when_no_skill_is_degraded(monkeypatch):
    business_id = uuid4()
    db = MagicMock()
    db.commit = AsyncMock()

    monkeypatch.setattr(
        rechecker,
        "select_workspace_peer_execution_plan",
        AsyncMock(return_value=SimpleNamespace(as_metadata=lambda: {"peer_id": "peer-1"})),
    )
    monkeypatch.setattr(
        rechecker,
        "compute_skill_metrics",
        AsyncMock(return_value={"signal_search": _stable_metrics()}),
    )
    queue_skill = AsyncMock()
    queue_business = AsyncMock()
    monkeypatch.setattr(rechecker, "queue_skill_adaptation_generation", queue_skill)
    monkeypatch.setattr(rechecker, "queue_business_pattern_generation", queue_business)

    decisions = await rechecker._process_business(
        db,
        business_profile_id=business_id,
        base_model_id="qwen",
        remaining_budget=10,
        now=datetime.utcnow(),
    )
    assert decisions == []
    assert queue_skill.await_count == 0
    assert queue_business.await_count == 0


@pytest.mark.asyncio
async def test_process_business_respects_remaining_budget(monkeypatch):
    business_id = uuid4()
    db = MagicMock()
    db.commit = AsyncMock()

    monkeypatch.setattr(
        rechecker,
        "select_workspace_peer_execution_plan",
        AsyncMock(return_value=SimpleNamespace(as_metadata=lambda: {"peer_id": "peer-1"})),
    )
    monkeypatch.setattr(
        rechecker,
        "compute_skill_metrics",
        AsyncMock(
            return_value={
                "skill_a": _degraded_metrics(failure_rate=1.0),
                "skill_b": _degraded_metrics(failure_rate=1.0),
                "skill_c": _degraded_metrics(failure_rate=1.0),
            }
        ),
    )
    monkeypatch.setattr(rechecker, "_has_active_job", AsyncMock(return_value=False))
    monkeypatch.setattr(rechecker, "_last_failure_time", AsyncMock(return_value=None))
    monkeypatch.setattr(rechecker, "_latest_successful_job_time", AsyncMock(return_value=None))

    queue_skill = AsyncMock(return_value=(SimpleNamespace(id=uuid4()), SimpleNamespace(id=uuid4())))
    queue_business = AsyncMock(return_value=(SimpleNamespace(id=uuid4()), SimpleNamespace(id=uuid4())))
    monkeypatch.setattr(rechecker, "queue_skill_adaptation_generation", queue_skill)
    monkeypatch.setattr(rechecker, "queue_business_pattern_generation", queue_business)

    decisions = await rechecker._process_business(
        db,
        business_profile_id=business_id,
        base_model_id="qwen",
        remaining_budget=2,
        now=datetime.utcnow(),
    )

    queued = [d for d in decisions if d.queued]
    # Budget=2 -> at most 2 skill queues, business_pattern check still runs but
    # only after the budget hits 0 we return early.
    assert sum(1 for d in queued if d.scope_type == rechecker.SKILL_ADAPTATION_SCOPE) == 2
    assert queue_skill.await_count == 2


def test_floor_int_clamps_below_minimum():
    assert rechecker._floor_int(0, default=5, minimum=1) == 1
    assert rechecker._floor_int(None, default=5, minimum=1) == 5
    assert rechecker._floor_int("not-a-number", default=5, minimum=1) == 5
    assert rechecker._floor_int(100, default=5, minimum=1) == 100


def test_constants_match_models():
    """Guard rail: scope strings and statuses must stay in sync with the model enums."""
    assert AdapterGenerationJobStatus.QUEUED.value in rechecker._ACTIVE_JOB_STATUSES
    assert AdapterGenerationJobStatus.RUNNING.value in rechecker._ACTIVE_JOB_STATUSES
    assert AdapterGenerationJobStatus.FAILED.value in rechecker._TERMINAL_FAILURE_JOB_STATUSES
    assert AdapterGenerationJobStatus.CANCELLED.value in rechecker._TERMINAL_FAILURE_JOB_STATUSES
    assert rechecker._SUCCEEDED_JOB_STATUS == AdapterGenerationJobStatus.SUCCEEDED.value
