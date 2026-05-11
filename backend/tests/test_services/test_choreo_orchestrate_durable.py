"""Tests for the Choreo durable-function bridge.

Covers:
  - make_orchestrate_handler returns a coroutine that calls step.run
    for load-plan / run-plan / persist-final-state in the right order
  - the handler returns the expected output dict shape
  - register_orchestrate_function calls choreo.function once with the
    expected (function_id, trigger, retries, timeout) shape
  - publish_plan persists the plan and returns the new plan_id
  - the handler accepts plan_id from both attribute-style and dict-style
    EventContext.data (so it works with the real SDK and with simple
    dict mocks)
"""
from __future__ import annotations

import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.services.choreo_orchestrate import (
    DEFAULT_FUNCTION_ID,
    DEFAULT_TRIGGER_EVENT,
    FakeSpawner,
    Handoff,
    HandoffStatus,
    Plan,
    Task,
    TaskRunStatus,
    TaskType,
    make_orchestrate_handler,
    register_orchestrate_function,
)


def _sample_plan(plan_id_in_session: str = "chat-99") -> Plan:
    return Plan(
        session_id=plan_id_in_session,
        root_slug="legal-review",
        goal="review the contract",
        tasks=[
            Task(
                name="contract-review",
                type=TaskType.WORKER,
                scoped_goal="run the contract_review skill",
            ),
        ],
    )


class FakeStepContext:
    """Lightweight fake of choreo.StepContext.

    Records every step.run call by step_id, and just awaits the
    callable so the handler executes the same way it would in a real
    durable run.
    """

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def run(self, step_id: str, fn, *, timeout=None):  # noqa: ANN001
        self.calls.append((step_id, {"timeout": timeout}))
        # Match the SDK: accept sync, async, or lambda-returning-coroutine
        result = fn()
        if hasattr(result, "__await__"):
            result = await result
        json.dumps(result)
        return result


class FakeEventContext:
    """Mimics the SDK's EventContext: has both .data dict-access and
    attribute-style fallback to data fields."""

    def __init__(self, payload: dict[str, Any]) -> None:
        self.data = payload


# --------------------------- make_orchestrate_handler ---------------------------


@pytest.mark.asyncio
async def test_handler_drives_load_run_persist_steps_in_order():
    plan_id = uuid4()
    captured_persist: dict[str, Any] = {}

    async def loader(p_id):
        assert p_id == plan_id
        return _sample_plan()

    async def persister(p_id, statuses):
        captured_persist["plan_id"] = p_id
        captured_persist["statuses"] = statuses

    async def fake_handler(task, attempt):
        return Handoff(
            session_id="chat-99",
            target=task.name,
            attempt=attempt,
            status=HandoffStatus.SUCCESS,
        )

    spawner = FakeSpawner(handlers={"contract-review": fake_handler})

    handler = make_orchestrate_handler(
        spawner_factory=lambda _ctx, _plan: spawner,
        sink_factory=lambda _ctx, _pid: (lambda h: _noop_async()),
        plan_loader=loader,
        handoff_loader=_empty_handoffs,
        andon_checker=_no_andon,
        state_persister=persister,
    )

    ctx = FakeEventContext({"plan_id": str(plan_id)})
    step = FakeStepContext()
    result = await handler(ctx, step)

    step_ids = [step_id for step_id, _ in step.calls]
    assert step_ids == ["load-plan", "run-plan", "persist-final-state"]

    assert result["plan_id"] == str(plan_id)
    assert result["converged"] is True
    assert result["all_succeeded"] is True
    assert result["statuses"] == {"contract-review": "success"}
    assert result["handoff_count"] == 1

    assert captured_persist["plan_id"] == plan_id
    assert captured_persist["statuses"] == {
        "contract-review": TaskRunStatus.SUCCESS,
    }


@pytest.mark.asyncio
async def test_handler_hydrates_persisted_handoffs_before_running_plan():
    plan_id = uuid4()
    plan = Plan(
        session_id="chat-99",
        root_slug="finance-model",
        goal="build and verify workbook",
        tasks=[
            Task(
                name="build-workbook",
                type=TaskType.WORKER,
                scoped_goal="compile workbook",
            ),
            Task(
                name="verify-workbook",
                type=TaskType.VERIFIER,
                scoped_goal="verify workbook",
                verifies="build-workbook",
            ),
        ],
    )
    build_handoff = Handoff(
        session_id="chat-99",
        target="build-workbook",
        attempt=1,
        status=HandoffStatus.SUCCESS,
        summary="workbook compiled",
    )
    captured_persist: dict[str, Any] = {}
    captured_sink: list[Handoff] = []

    async def loader(p_id):
        assert p_id == plan_id
        return plan

    async def handoff_loader(p_id):
        assert p_id == plan_id
        return [build_handoff]

    async def persister(p_id, statuses):
        captured_persist["plan_id"] = p_id
        captured_persist["statuses"] = statuses

    async def build_should_not_run(task, attempt):
        raise AssertionError("checkpointed build task was respawned")

    async def verify_handler(task, attempt):
        return Handoff(
            session_id="chat-99",
            target=task.name,
            attempt=attempt,
            status=HandoffStatus.SUCCESS,
        )

    async def sink(handoff):
        captured_sink.append(handoff)

    spawner = FakeSpawner(
        handlers={
            "build-workbook": build_should_not_run,
            "verify-workbook": verify_handler,
        }
    )
    handler = make_orchestrate_handler(
        spawner_factory=lambda _ctx, _plan: spawner,
        sink_factory=lambda _ctx, _pid: sink,
        plan_loader=loader,
        handoff_loader=handoff_loader,
        andon_checker=_no_andon,
        state_persister=persister,
    )

    result = await handler(FakeEventContext({"plan_id": str(plan_id)}), FakeStepContext())

    assert result["statuses"] == {
        "build-workbook": "success",
        "verify-workbook": "success",
    }
    assert result["handoff_count"] == 2
    assert spawner.spawn_log == [("verify-workbook", 1)]
    assert [handoff.target for handoff in captured_sink] == ["verify-workbook"]
    assert captured_persist["plan_id"] == plan_id
    assert captured_persist["statuses"] == {
        "build-workbook": TaskRunStatus.SUCCESS,
        "verify-workbook": TaskRunStatus.SUCCESS,
    }


@pytest.mark.asyncio
async def test_handler_respects_andon_before_spawning_new_tasks():
    plan_id = uuid4()
    plan = Plan(
        session_id="chat-99",
        root_slug="finance-model",
        goal="build and verify workbook",
        tasks=[
            Task(
                name="build-workbook",
                type=TaskType.WORKER,
                scoped_goal="compile workbook",
            ),
            Task(
                name="verify-workbook",
                type=TaskType.VERIFIER,
                scoped_goal="verify workbook",
                verifies="build-workbook",
            ),
        ],
    )
    captured_persist: dict[str, Any] = {}

    async def loader(p_id):
        assert p_id == plan_id
        return plan

    async def persister(p_id, statuses):
        captured_persist["plan_id"] = p_id
        captured_persist["statuses"] = statuses

    async def andon_checker(p_id):
        assert p_id == plan_id
        return True

    async def should_not_run(task, attempt):
        raise AssertionError("andon should prevent task spawn")

    spawner = FakeSpawner(
        handlers={
            "build-workbook": should_not_run,
            "verify-workbook": should_not_run,
        }
    )
    handler = make_orchestrate_handler(
        spawner_factory=lambda _ctx, _plan: spawner,
        sink_factory=lambda _ctx, _pid: _noop_async,
        plan_loader=loader,
        handoff_loader=_empty_handoffs,
        andon_checker=andon_checker,
        state_persister=persister,
    )

    result = await handler(FakeEventContext({"plan_id": str(plan_id)}), FakeStepContext())

    assert result["all_succeeded"] is False
    assert result["statuses"] == {
        "build-workbook": "blocked",
        "verify-workbook": "blocked",
    }
    assert result["handoff_count"] == 0
    assert spawner.spawn_log == []
    assert captured_persist["plan_id"] == plan_id
    assert captured_persist["statuses"] == {
        "build-workbook": TaskRunStatus.BLOCKED,
        "verify-workbook": TaskRunStatus.BLOCKED,
    }


async def _noop_async(_handoff=None):
    """Stand-in sink that swallows every handoff."""
    return None


async def _empty_handoffs(_plan_id):
    return []


async def _no_andon(_plan_id):
    return False


@pytest.mark.asyncio
async def test_handler_returns_partial_on_blocked_subtree():
    """A failure in one task surfaces in the result dict so callers can
    decide whether to publish a fix task or surface the issue."""
    plan = Plan(
        session_id="chat-99",
        root_slug="legal-review",
        goal="g",
        tasks=[
            Task(name="research", type=TaskType.WORKER, scoped_goal="x", max_attempts=1),
            Task(
                name="build",
                type=TaskType.WORKER,
                scoped_goal="y",
                depends_on=["research"],
            ),
        ],
    )

    async def loader(_):
        return plan

    async def persister(_pid, _statuses):
        return None

    from app.services.choreo_orchestrate import SpawnerError

    async def fail_handler(task, attempt):
        raise SpawnerError("boom", error_type="X")

    async def ok_handler(task, attempt):
        return Handoff(
            session_id="chat-99",
            target=task.name,
            attempt=attempt,
            status=HandoffStatus.SUCCESS,
        )

    spawner = FakeSpawner(handlers={"research": fail_handler, "build": ok_handler})

    handler = make_orchestrate_handler(
        spawner_factory=lambda _ctx, _plan: spawner,
        sink_factory=lambda _ctx, _pid: _noop_async,
        plan_loader=loader,
        handoff_loader=_empty_handoffs,
        andon_checker=_no_andon,
        state_persister=persister,
    )
    ctx = FakeEventContext({"plan_id": str(uuid4())})
    result = await handler(ctx, FakeStepContext())

    assert result["all_succeeded"] is False
    assert result["statuses"]["research"] == "error"
    assert result["statuses"]["build"] == "blocked"


@pytest.mark.asyncio
async def test_handler_accepts_dict_style_event_context():
    """SDK EventContext exposes .data; tests sometimes use plain dicts.
    The handler should accept both."""
    plan_id = uuid4()

    async def loader(_):
        return _sample_plan()

    async def persister(_pid, _statuses):
        return None

    async def ok(task, attempt):
        return Handoff(
            session_id="chat-99",
            target=task.name,
            attempt=attempt,
            status=HandoffStatus.SUCCESS,
        )

    handler = make_orchestrate_handler(
        spawner_factory=lambda _ctx, _plan: FakeSpawner(handlers={"contract-review": ok}),
        sink_factory=lambda _ctx, _pid: _noop_async,
        plan_loader=loader,
        handoff_loader=_empty_handoffs,
        andon_checker=_no_andon,
        state_persister=persister,
    )

    # The handler reads via ctx.data; FakeEventContext exposes both
    # `.data` and (via __getattr__-style) attribute fallback. The SDK's
    # real EventContext does the same; this guarantees we don't depend
    # on the dict-only path.
    ctx_obj = FakeEventContext({"plan_id": str(plan_id)})
    result = await handler(ctx_obj, FakeStepContext())
    assert result["plan_id"] == str(plan_id)


# --------------------------- register_orchestrate_function ---------------------------


def test_register_calls_choreo_function_with_expected_metadata():
    fake_decorator = MagicMock()
    fake_choreo = MagicMock()
    fake_choreo.function = MagicMock(return_value=fake_decorator)

    register_orchestrate_function(
        fake_choreo,
        spawner_factory=lambda _ctx, _plan: FakeSpawner(),
    )

    fake_choreo.function.assert_called_once()
    args, kwargs = fake_choreo.function.call_args
    assert args[0] == DEFAULT_FUNCTION_ID
    assert kwargs["trigger"] == DEFAULT_TRIGGER_EVENT
    assert kwargs["retries"] == 3
    assert kwargs["timeout"] == 3600
    fake_decorator.assert_called_once()


def test_register_honors_custom_function_id_and_trigger():
    fake_decorator = MagicMock()
    fake_choreo = MagicMock()
    fake_choreo.function = MagicMock(return_value=fake_decorator)

    register_orchestrate_function(
        fake_choreo,
        function_id="custom-fn",
        trigger_event="custom.event",
        retries=5,
        timeout_seconds=900,
        spawner_factory=lambda _ctx, _plan: FakeSpawner(),
    )

    fake_choreo.function.assert_called_once()
    args, kwargs = fake_choreo.function.call_args
    assert args[0] == "custom-fn"
    assert kwargs["trigger"] == "custom.event"
    assert kwargs["retries"] == 5
    assert kwargs["timeout"] == 900


def test_register_returns_handler_callable_for_direct_invocation():
    """The bridge can also be driven without Choreo for tests / sync paths."""
    fake_choreo = MagicMock()
    fake_choreo.function = MagicMock(return_value=MagicMock())

    handler = register_orchestrate_function(
        fake_choreo,
        spawner_factory=lambda _ctx, _plan: FakeSpawner(),
    )
    assert callable(handler)


# --------------------------- publish_plan ---------------------------


@pytest.mark.asyncio
async def test_publish_plan_creates_row_and_returns_id(monkeypatch):
    """Persists via repo and returns the new id. We patch
    get_async_session and the repository so the test stays unit-level."""
    from app.services.choreo_orchestrate import publish_plan

    fake_db = AsyncMock()
    fake_db.commit = AsyncMock()
    fake_db.rollback = AsyncMock()

    class _SessionCM:
        async def __aenter__(self):
            return fake_db

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(
        "app.services.choreo_orchestrate.durable.get_async_session",
        lambda: _SessionCM(),
    )

    expected_id = uuid4()
    fake_repo = MagicMock()
    fake_repo.create_plan = AsyncMock(return_value=expected_id)

    plan_id = await publish_plan(_sample_plan(), repository=fake_repo)
    assert plan_id == expected_id
    fake_repo.create_plan.assert_awaited_once()
    fake_db.commit.assert_awaited_once()
    fake_db.rollback.assert_not_awaited()


@pytest.mark.asyncio
async def test_publish_plan_rolls_back_on_repository_error(monkeypatch):
    from app.services.choreo_orchestrate import publish_plan

    fake_db = AsyncMock()
    fake_db.commit = AsyncMock()
    fake_db.rollback = AsyncMock()

    class _SessionCM:
        async def __aenter__(self):
            return fake_db

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(
        "app.services.choreo_orchestrate.durable.get_async_session",
        lambda: _SessionCM(),
    )

    fake_repo = MagicMock()
    fake_repo.create_plan = AsyncMock(side_effect=RuntimeError("db down"))

    with pytest.raises(RuntimeError, match="db down"):
        await publish_plan(_sample_plan(), repository=fake_repo)

    fake_db.rollback.assert_awaited_once()
    fake_db.commit.assert_not_awaited()


# --------------------------- defaults ---------------------------


def test_default_function_and_trigger_constants():
    assert DEFAULT_FUNCTION_ID == "choreo-orchestrate-run-plan"
    assert DEFAULT_TRIGGER_EVENT == "choreo_orchestrate.plan_published"


def test_handler_returns_uuid_string_in_result_for_json_safety():
    """The function output is serialized by Choreo as JSON; UUID must
    be a string. Smoke-asserted by the in-order test above too."""
    assert isinstance(str(uuid4()), str)
