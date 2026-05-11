"""Tests for choreo_orchestrate persistence: repository conversion,
sink helpers, and the runner's handoff_sink wiring against the
repository.

Repository SQL is exercised end-to-end in integration tests (against a
real Postgres). Here we cover the conversion functions, mock-driven
session ops, and the sink composition helpers — the pure pieces that
benefit from fast unit tests.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest

from app.services.choreo_orchestrate.handoff import (
    Handoff,
    HandoffStatus,
    VerifierVerdict,
)
from app.services.choreo_orchestrate.plan import Plan, Task, TaskRunStatus, TaskType
from app.services.choreo_orchestrate.repository import (
    ChoreoOrchestrateRepository,
    _handoff_to_row_dict,
    _row_to_handoff,
)
from app.services.choreo_orchestrate.sinks import (
    fan_out,
    make_db_sink,
    make_logging_sink,
)


def _sample_plan() -> Plan:
    return Plan(
        session_id="chat-42",
        root_slug="contract-review-q2",
        goal="review the MSA",
        summary="ship a clause-by-clause review",
        tasks=[
            Task(
                name="contract-review",
                type=TaskType.WORKER,
                scoped_goal="run the contract review skill",
            ),
            Task(
                name="verify-contract-review",
                type=TaskType.VERIFIER,
                scoped_goal="verify the review",
                verifies="contract-review",
            ),
        ],
    )


def _sample_handoff(status: HandoffStatus = HandoffStatus.SUCCESS) -> Handoff:
    return Handoff(
        session_id="chat-42",
        target="contract-review",
        attempt=1,
        status=status,
        summary="review complete",
        artifacts=[{"id": "art-1", "type": "text/markdown"}],
        notes=["clause 4.2 is high risk"],
        follow_ups=["draft redline for clause 4.2"],
        evidence={"clauses_reviewed": 12},
    )


def _verifier_handoff() -> Handoff:
    return Handoff(
        session_id="chat-42",
        target="verify-contract-review",
        attempt=1,
        status=HandoffStatus.SUCCESS,
        verdict=VerifierVerdict.LIVE_UI_VERIFIED,
        evidence={"spot_checks": 3, "matches": 3},
        summary="verifier passed",
    )


# --------------------------- Conversion functions ---------------------------


def test_handoff_to_row_dict_shape_includes_all_fields():
    plan_id = uuid4()
    handoff = _sample_handoff()
    row = _handoff_to_row_dict(handoff, plan_id=plan_id)

    assert row["plan_id"] == plan_id
    assert row["task_name"] == "contract-review"
    assert row["attempt"] == 1
    assert row["status"] == "success"
    assert row["summary"] == "review complete"
    assert row["artifacts"] == [{"id": "art-1", "type": "text/markdown"}]
    assert row["notes"] == ["clause 4.2 is high risk"]
    assert row["follow_ups"] == ["draft redline for clause 4.2"]
    assert row["verdict"] is None
    assert row["evidence"] == {"clauses_reviewed": 12}
    assert row["failure_mode"] is None
    assert row["error_text"] is None
    assert isinstance(row["started_at"], datetime)
    assert isinstance(row["finished_at"], datetime)


def test_handoff_to_row_dict_persists_verifier_verdict():
    row = _handoff_to_row_dict(_verifier_handoff(), plan_id=uuid4())
    assert row["verdict"] == "live-ui-verified"
    assert row["evidence"] == {"spot_checks": 3, "matches": 3}


def test_handoff_to_row_dict_lists_are_copies_not_aliases():
    """Mutating the source after conversion must not affect the row dict."""
    handoff = _sample_handoff()
    row = _handoff_to_row_dict(handoff, plan_id=uuid4())
    handoff.notes.append("late addition")
    assert "late addition" not in row["notes"]


def test_row_to_handoff_round_trips_a_clean_handoff():
    fake_row = MagicMock()
    fake_row.task_name = "contract-review"
    fake_row.attempt = 2
    fake_row.status = "success"
    fake_row.summary = "ok"
    fake_row.artifacts = [{"id": "a"}]
    fake_row.notes = ["n"]
    fake_row.follow_ups = ["f"]
    fake_row.verdict = None
    fake_row.evidence = {"k": "v"}
    fake_row.failure_mode = None
    fake_row.error_text = None
    fake_row.started_at = datetime.now(timezone.utc)
    fake_row.finished_at = datetime.now(timezone.utc)

    handoff = _row_to_handoff(fake_row, session_id="chat-42")
    assert handoff.session_id == "chat-42"
    assert handoff.target == "contract-review"
    assert handoff.attempt == 2
    assert handoff.status is HandoffStatus.SUCCESS
    assert handoff.evidence == {"k": "v"}


def test_row_to_handoff_round_trips_verifier_verdict():
    fake_row = MagicMock()
    fake_row.task_name = "verify-contract-review"
    fake_row.attempt = 1
    fake_row.status = "success"
    fake_row.summary = ""
    fake_row.artifacts = None  # JSONB nulls become Python None
    fake_row.notes = None
    fake_row.follow_ups = None
    fake_row.verdict = "live-ui-verified"
    fake_row.evidence = {"spot_checks": 3}
    fake_row.failure_mode = None
    fake_row.error_text = None
    fake_row.started_at = datetime.now(timezone.utc)
    fake_row.finished_at = datetime.now(timezone.utc)

    handoff = _row_to_handoff(fake_row, session_id="chat-42")
    assert handoff.verdict is VerifierVerdict.LIVE_UI_VERIFIED
    assert handoff.artifacts == []
    assert handoff.notes == []
    assert handoff.follow_ups == []


# --------------------------- Repository (mocked AsyncSession) ---------------------------


@pytest.mark.asyncio
async def test_create_plan_adds_and_flushes_row_with_pending_state():
    db = AsyncMock()
    db.add = MagicMock()
    db.flush = AsyncMock()

    repo = ChoreoOrchestrateRepository()
    await repo.create_plan(db, _sample_plan())

    db.add.assert_called_once()
    added = db.add.call_args.args[0]
    assert added.session_id == "chat-42"
    assert added.root_slug == "contract-review-q2"
    assert added.goal == "review the MSA"
    assert added.summary == "ship a clause-by-clause review"
    assert added.state_json == {
        "contract-review": "pending",
        "verify-contract-review": "pending",
    }
    assert added.andon is False
    db.flush.assert_awaited_once()


@pytest.mark.asyncio
async def test_persist_handoff_issues_one_execute_call():
    """Verifier that the upsert path issues an execute. Real SQL is
    Postgres-specific (ON CONFLICT) so we rely on integration tests for
    the conflict semantics — here we just confirm the call shape."""
    db = AsyncMock()
    db.execute = AsyncMock()

    repo = ChoreoOrchestrateRepository()
    await repo.persist_handoff(db, plan_id=uuid4(), handoff=_sample_handoff())

    db.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_update_plan_state_writes_status_dict():
    fake_plan_row = MagicMock()
    fake_plan_row.state_json = {}

    scalar_one = MagicMock(return_value=fake_plan_row)
    fetched = MagicMock()
    fetched.scalar_one = scalar_one

    db = AsyncMock()
    db.execute = AsyncMock(return_value=fetched)

    repo = ChoreoOrchestrateRepository()
    await repo.update_plan_state(
        db,
        plan_id=uuid4(),
        statuses={
            "contract-review": TaskRunStatus.SUCCESS,
            "verify-contract-review": TaskRunStatus.PENDING,
        },
    )

    assert fake_plan_row.state_json == {
        "contract-review": "success",
        "verify-contract-review": "pending",
    }


@pytest.mark.asyncio
async def test_checkpoint_handoff_state_updates_one_task_from_plan_attempt_budget():
    fake_plan_row = MagicMock()
    fake_plan_row.plan_json = _sample_plan().model_dump(mode="json")
    fake_plan_row.state_json = {
        "contract-review": "pending",
        "verify-contract-review": "pending",
    }

    fetched = MagicMock()
    fetched.scalar_one = MagicMock(return_value=fake_plan_row)

    db = AsyncMock()
    db.execute = AsyncMock(return_value=fetched)

    repo = ChoreoOrchestrateRepository()
    await repo.checkpoint_handoff_state(
        db,
        plan_id=uuid4(),
        handoff=_sample_handoff(HandoffStatus.SUCCESS),
    )

    assert fake_plan_row.state_json == {
        "contract-review": "success",
        "verify-contract-review": "pending",
    }


@pytest.mark.asyncio
async def test_checkpoint_handoff_state_keeps_retryable_failure_pending_until_attempts_exhausted():
    plan = _sample_plan().model_copy(
        update={
            "tasks": [
                Task(
                    name="contract-review",
                    type=TaskType.WORKER,
                    scoped_goal="run the contract review skill",
                    max_attempts=2,
                )
            ]
        }
    )
    fake_plan_row = MagicMock()
    fake_plan_row.plan_json = plan.model_dump(mode="json")
    fake_plan_row.state_json = {"contract-review": "pending"}

    fetched = MagicMock()
    fetched.scalar_one = MagicMock(return_value=fake_plan_row)

    db = AsyncMock()
    db.execute = AsyncMock(return_value=fetched)

    repo = ChoreoOrchestrateRepository()
    await repo.checkpoint_handoff_state(
        db,
        plan_id=uuid4(),
        handoff=_sample_handoff(HandoffStatus.FAILURE),
    )
    assert fake_plan_row.state_json == {"contract-review": "pending"}

    await repo.checkpoint_handoff_state(
        db,
        plan_id=uuid4(),
        handoff=_sample_handoff(HandoffStatus.FAILURE).model_copy(update={"attempt": 2}),
    )
    assert fake_plan_row.state_json == {"contract-review": "error"}


@pytest.mark.asyncio
async def test_set_andon_toggles_flag_on_loaded_row():
    fake_plan_row = MagicMock()
    fake_plan_row.andon = False

    fetched = MagicMock()
    fetched.scalar_one = MagicMock(return_value=fake_plan_row)

    db = AsyncMock()
    db.execute = AsyncMock(return_value=fetched)

    repo = ChoreoOrchestrateRepository()
    await repo.set_andon(db, plan_id=uuid4(), andon=True)
    assert fake_plan_row.andon is True


@pytest.mark.asyncio
async def test_is_andon_raised_reads_flag():
    fetched = MagicMock()
    fetched.scalar_one = MagicMock(return_value=True)

    db = AsyncMock()
    db.execute = AsyncMock(return_value=fetched)

    repo = ChoreoOrchestrateRepository()
    assert await repo.is_andon_raised(db, plan_id=uuid4()) is True


# --------------------------- Sink helpers ---------------------------


@pytest.mark.asyncio
async def test_logging_sink_emits_record_per_handoff(caplog):
    sink = make_logging_sink(level=logging.INFO)
    with caplog.at_level(logging.INFO):
        await sink(_sample_handoff())
        await sink(
            Handoff(
                session_id="s",
                target="t",
                attempt=1,
                status=HandoffStatus.FAILURE,
                failure_mode="oom",
            )
        )
    msgs = [r.message for r in caplog.records]
    assert any("status=success" in m for m in msgs)
    assert any("status=failure" in m and "mode=oom" in m for m in msgs)


@pytest.mark.asyncio
async def test_fan_out_swallows_sink_failures_and_continues():
    seen: list[str] = []

    async def good(handoff):
        seen.append("good")

    async def bad(handoff):
        seen.append("bad")
        raise RuntimeError("boom")

    async def also_good(handoff):
        seen.append("also_good")

    fan = fan_out(good, bad, also_good)
    await fan(_sample_handoff())
    # all three fired even though `bad` raised
    assert seen == ["good", "bad", "also_good"]


@pytest.mark.asyncio
async def test_db_sink_persists_handoff_and_checkpoint_state(monkeypatch):
    fake_db = AsyncMock()
    fake_db.commit = AsyncMock()
    fake_db.rollback = AsyncMock()

    class _SessionCM:
        async def __aenter__(self):
            return fake_db

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(
        "app.services.choreo_orchestrate.sinks.get_async_session",
        lambda: _SessionCM(),
    )

    fake_repo = MagicMock()
    fake_repo.persist_handoff = AsyncMock()
    fake_repo.checkpoint_handoff_state = AsyncMock()

    plan_id = uuid4()
    handoff = _sample_handoff()
    sink = make_db_sink(plan_id, repository=fake_repo)
    await sink(handoff)

    fake_repo.persist_handoff.assert_awaited_once_with(fake_db, plan_id, handoff)
    fake_repo.checkpoint_handoff_state.assert_awaited_once_with(fake_db, plan_id, handoff)
    fake_db.commit.assert_awaited_once()
    fake_db.rollback.assert_not_awaited()


# --------------------------- Runner + Repository wiring ---------------------------


@pytest.mark.asyncio
async def test_runner_drives_a_repository_backed_sink_end_to_end():
    """run_plan + a sink backed by a fake repository persists every
    handoff including synthetic failures. This is the shape the durable
    Choreo bridge will use in batch 3."""

    persisted: list[tuple[UUID, Handoff]] = []
    plan_id = uuid4()

    async def repo_sink(handoff):
        persisted.append((plan_id, handoff))

    from app.services.choreo_orchestrate import (
        FakeSpawner,
        SpawnerError,
        run_plan,
    )

    async def build_handler(task, attempt):
        if attempt == 1:
            raise SpawnerError("ETIMEDOUT after 30s", error_type="ConnectionError")
        return Handoff(
            session_id="chat-42",
            target=task.name,
            attempt=attempt,
            status=HandoffStatus.SUCCESS,
            summary="ok",
        )

    plan = _sample_plan()
    plan = plan.model_copy(
        update={
            "tasks": [
                Task(
                    name="contract-review",
                    type=TaskType.WORKER,
                    scoped_goal="run review",
                    max_attempts=2,
                ),
            ]
        }
    )
    spawner = FakeSpawner(handlers={"contract-review": build_handler})
    result = await run_plan(plan, spawner, handoff_sink=repo_sink)

    assert result.statuses["contract-review"] is TaskRunStatus.SUCCESS
    assert len(persisted) == 2
    failure_handoff = persisted[0][1]
    success_handoff = persisted[1][1]
    assert failure_handoff.status is HandoffStatus.FAILURE
    assert failure_handoff.failure_mode == "network-drop"
    assert success_handoff.status is HandoffStatus.SUCCESS
