"""End-to-end test of the choreo_orchestrate prototype.

Covers schema validation, the failure classifier across every mode,
FakeSpawner mechanics, and the runner against:
  - happy path (single worker)
  - dependency ordering (research -> build -> verify)
  - failure-then-retry (cap-hit on attempt 1, success on attempt 2)
  - exhausted retries (terminal ERROR)
  - blockage propagation (failed task blocks dependent, siblings keep running)
  - verifier verdict round-trip + auto-injection of `verifies` into depends_on
"""
from __future__ import annotations

import asyncio

import pytest
from pydantic import ValidationError

from app.services.choreo_orchestrate import (
    FailureMode,
    FailureSignal,
    FakeSpawner,
    Handoff,
    HandoffStatus,
    Plan,
    PlanValidationError,
    RetryStrategy,
    SpawnerError,
    Task,
    TaskRunStatus,
    TaskType,
    VerifierVerdict,
    classify_failure,
    run_plan,
)


# --------------------------- Plan validation ---------------------------


def _make_task(name: str, **overrides) -> Task:
    base = dict(name=name, type=TaskType.WORKER, scoped_goal=f"goal for {name}")
    base.update(overrides)
    return Task(**base)


def test_plan_rejects_duplicate_task_names():
    with pytest.raises(ValidationError, match="duplicate"):
        Plan(
            session_id="s1",
            root_slug="x",
            goal="g",
            tasks=[_make_task("a"), _make_task("a")],
        )


def test_plan_rejects_unknown_dependency():
    with pytest.raises(ValidationError, match="depends on unknown task"):
        Plan(
            session_id="s1",
            root_slug="x",
            goal="g",
            tasks=[_make_task("a", depends_on=["ghost"])],
        )


def test_plan_rejects_cycle():
    with pytest.raises(ValidationError, match="cycle"):
        Plan(
            session_id="s1",
            root_slug="x",
            goal="g",
            tasks=[
                _make_task("a", depends_on=["b"]),
                _make_task("b", depends_on=["a"]),
            ],
        )


def test_plan_verifier_must_set_verifies():
    with pytest.raises(ValidationError, match="must set 'verifies'"):
        Plan(
            session_id="s1",
            root_slug="x",
            goal="g",
            tasks=[
                _make_task("worker-a"),
                _make_task("verify-a", type=TaskType.VERIFIER),
            ],
        )


def test_plan_verifier_target_must_exist():
    with pytest.raises(ValidationError, match="verifies unknown task"):
        Plan(
            session_id="s1",
            root_slug="x",
            goal="g",
            tasks=[
                _make_task("worker-a"),
                _make_task(
                    "verify-a",
                    type=TaskType.VERIFIER,
                    verifies="ghost",
                ),
            ],
        )


def test_plan_validation_error_inherits_value_error():
    """PlanValidationError is a real ValueError so callers that catch
    ValueError continue to work even when Pydantic wraps it."""
    assert issubclass(PlanValidationError, ValueError)


def test_plan_verifier_auto_injects_target_into_depends_on():
    """A verifier that doesn't list its target as a dep gets it added."""
    plan = Plan(
        session_id="s1",
        root_slug="x",
        goal="g",
        tasks=[
            _make_task("worker-a"),
            _make_task("verify-a", type=TaskType.VERIFIER, verifies="worker-a"),
        ],
    )
    verifier = plan.task("verify-a")
    assert "worker-a" in verifier.depends_on


# --------------------------- Failure classifier ---------------------------


def test_classify_oom_by_exit_code():
    c = classify_failure(FailureSignal(error_text="container died", exit_code=137))
    assert c.mode is FailureMode.OOM
    assert c.retry_strategy is RetryStrategy.RETRY_SMALLER_SCOPE


def test_classify_oom_by_text():
    c = classify_failure(FailureSignal(error_text="Process killed: OOMKilled"))
    assert c.mode is FailureMode.OOM


def test_classify_tool_error():
    c = classify_failure(FailureSignal(error_text="anthropic returned tool_use_failed"))
    assert c.mode is FailureMode.TOOL_ERROR
    assert c.retry_strategy is RetryStrategy.RETRY_SWAP_MODEL


def test_classify_network_drop():
    c = classify_failure(FailureSignal(error_text="ETIMEDOUT after 30s"))
    assert c.mode is FailureMode.NETWORK_DROP
    assert c.retry_strategy is RetryStrategy.RETRY_AS_IS


def test_classify_cap_hit_by_duration_ratio():
    c = classify_failure(
        FailureSignal(
            error_text="aborted",
            duration_seconds=540,
            timeout_seconds=600,
        )
    )
    assert c.mode is FailureMode.CAP_HIT
    assert c.retry_strategy is RetryStrategy.RETRY_SMALLER_SCOPE


def test_classify_cap_hit_below_threshold_falls_to_unknown():
    c = classify_failure(
        FailureSignal(
            error_text="weird",
            duration_seconds=300,
            timeout_seconds=600,
        )
    )
    assert c.mode is FailureMode.UNKNOWN
    assert c.retry_strategy is RetryStrategy.RETRY_ONCE_THEN_ABANDON


def test_classify_oom_wins_over_cap_hit_when_both_present():
    c = classify_failure(
        FailureSignal(
            error_text="OOMKilled",
            duration_seconds=590,
            timeout_seconds=600,
            exit_code=137,
        )
    )
    assert c.mode is FailureMode.OOM


# --------------------------- FakeSpawner ---------------------------


@pytest.mark.asyncio
async def test_fake_spawner_missing_handler_raises_spawner_error():
    spawner = FakeSpawner()
    task = _make_task("ghost")
    with pytest.raises(SpawnerError, match="no FakeSpawner handler"):
        await spawner.spawn(task=task, session_id="s1", attempt=1)


@pytest.mark.asyncio
async def test_fake_spawner_wraps_arbitrary_exception_as_spawner_error():
    async def boom(task, attempt):
        raise RuntimeError("kaboom")

    spawner = FakeSpawner(handlers={"x": boom})
    with pytest.raises(SpawnerError) as excinfo:
        await spawner.spawn(task=_make_task("x"), session_id="s1", attempt=1)
    assert excinfo.value.error_type == "RuntimeError"


@pytest.mark.asyncio
async def test_fake_spawner_maps_asyncio_timeout_to_spawner_error():
    """A handler that raises asyncio.TimeoutError surfaces as a
    SpawnerError with error_type='TimeoutError' so the classifier can
    map it (combined with duration evidence) to cap-hit later.
    """
    async def raises_timeout(task, attempt):
        raise asyncio.TimeoutError()

    spawner = FakeSpawner(handlers={"x": raises_timeout})
    with pytest.raises(SpawnerError) as excinfo:
        await spawner.spawn(task=_make_task("x"), session_id="s1", attempt=1)
    assert excinfo.value.error_type == "TimeoutError"


# --------------------------- Runner: happy path ---------------------------


def _ok_handoff(
    name: str,
    attempt: int,
    *,
    summary: str = "",
    artifacts: list[dict] | None = None,
) -> Handoff:
    return Handoff(
        session_id="s1",
        target=name,
        attempt=attempt,
        status=HandoffStatus.SUCCESS,
        summary=summary or f"{name} ok",
        artifacts=list(artifacts or []),
    )


@pytest.mark.asyncio
async def test_runner_single_worker_happy_path():
    plan = Plan(
        session_id="s1",
        root_slug="x",
        goal="g",
        tasks=[_make_task("only")],
    )

    async def h(task, attempt):
        return _ok_handoff("only", attempt)

    spawner = FakeSpawner(handlers={"only": h})
    result = await run_plan(plan, spawner)
    assert result.all_succeeded
    assert result.converged
    assert result.statuses["only"] is TaskRunStatus.SUCCESS
    assert spawner.spawn_log == [("only", 1)]


@pytest.mark.asyncio
async def test_runner_andon_stop_blocks_pending_without_spawning():
    plan = Plan(
        session_id="s1",
        root_slug="x",
        goal="g",
        tasks=[
            _make_task("build-workbook"),
            _make_task(
                "verify-workbook",
                type=TaskType.VERIFIER,
                verifies="build-workbook",
            ),
        ],
    )

    async def should_stop():
        return True

    spawner = FakeSpawner()
    result = await run_plan(plan, spawner, should_stop=should_stop)

    assert result.converged
    assert result.all_succeeded is False
    assert result.statuses == {
        "build-workbook": TaskRunStatus.BLOCKED,
        "verify-workbook": TaskRunStatus.BLOCKED,
    }
    assert spawner.spawn_log == []


@pytest.mark.asyncio
async def test_runner_hydrates_persisted_handoff_checkpoint_and_skips_completed_task():
    async def build_should_not_run(task, attempt):
        raise AssertionError("completed checkpointed task was respawned")

    async def verify_handler(task, attempt):
        assert task.args["_choreo_verifies"] == "build-workbook"
        assert task.args["_choreo_verified_handoffs"][0]["target"] == "build-workbook"
        assert task.args["_choreo_verified_artifacts"] == [{"id": "artifact-1"}]
        return _ok_handoff(task.name, attempt)

    plan = Plan(
        session_id="s1",
        root_slug="x",
        goal="g",
        tasks=[
            _make_task("build-workbook"),
            _make_task(
                "verify-workbook",
                type=TaskType.VERIFIER,
                verifies="build-workbook",
            ),
        ],
    )
    initial_handoff = _ok_handoff(
        "build-workbook",
        1,
        artifacts=[{"id": "artifact-1"}],
    )
    captured: list[Handoff] = []

    async def sink(handoff):
        captured.append(handoff)

    spawner = FakeSpawner(
        handlers={
            "build-workbook": build_should_not_run,
            "verify-workbook": verify_handler,
        }
    )
    result = await run_plan(
        plan,
        spawner,
        handoff_sink=sink,
        initial_handoffs=[initial_handoff],
    )

    assert result.all_succeeded
    assert result.statuses["build-workbook"] is TaskRunStatus.SUCCESS
    assert result.statuses["verify-workbook"] is TaskRunStatus.SUCCESS
    assert result.all_handoffs["build-workbook"] == [initial_handoff]
    assert spawner.spawn_log == [("verify-workbook", 1)]
    assert [h.target for h in captured] == ["verify-workbook"]


@pytest.mark.asyncio
async def test_runner_respects_dependencies():
    """research must finish before build runs; both before verify."""
    spawn_order: list[str] = []

    async def make_handler(name):
        async def h(task, attempt):
            spawn_order.append(name)
            return _ok_handoff(name, attempt)
        return h

    plan = Plan(
        session_id="s1",
        root_slug="x",
        goal="ship dark mode",
        tasks=[
            _make_task("research"),
            _make_task("build", depends_on=["research"]),
            _make_task("verify-build", type=TaskType.VERIFIER, verifies="build"),
        ],
    )

    spawner = FakeSpawner(
        handlers={
            "research": await make_handler("research"),
            "build": await make_handler("build"),
            "verify-build": await make_handler("verify-build"),
        }
    )
    result = await run_plan(plan, spawner)
    assert result.all_succeeded
    assert spawn_order == ["research", "build", "verify-build"]


# --------------------------- Runner: failure + retry ---------------------------


@pytest.mark.asyncio
async def test_runner_retries_after_classified_failure_then_succeeds():
    attempts: dict[str, int] = {"build": 0}

    async def build_handler(task, attempt):
        attempts["build"] += 1
        if attempt == 1:
            # Simulate a container OOM — no handoff produced.
            raise SpawnerError(
                "OOMKilled: container died",
                error_type="ContainerError",
                exit_code=137,
            )
        return _ok_handoff("build", attempt)

    plan = Plan(
        session_id="s1",
        root_slug="x",
        goal="g",
        tasks=[_make_task("build", max_attempts=3)],
    )
    spawner = FakeSpawner(handlers={"build": build_handler})
    result = await run_plan(plan, spawner)

    assert attempts["build"] == 2
    assert result.statuses["build"] is TaskRunStatus.SUCCESS
    history = result.all_handoffs["build"]
    assert len(history) == 2
    # First attempt is the synthetic failure handoff
    assert history[0].status is HandoffStatus.FAILURE
    assert history[0].failure_mode == FailureMode.OOM.value
    # Second attempt succeeded
    assert history[1].status is HandoffStatus.SUCCESS
    # Last handoff is the success
    assert result.handoffs["build"].status is HandoffStatus.SUCCESS


@pytest.mark.asyncio
async def test_runner_exhausts_retries_then_terminal_error():
    async def always_fails(task, attempt):
        raise SpawnerError("connection reset by peer", error_type="ConnectionError")

    plan = Plan(
        session_id="s1",
        root_slug="x",
        goal="g",
        tasks=[_make_task("flake", max_attempts=2)],
    )
    spawner = FakeSpawner(handlers={"flake": always_fails})
    result = await run_plan(plan, spawner)

    assert result.statuses["flake"] is TaskRunStatus.ERROR
    assert len(result.all_handoffs["flake"]) == 2
    for h in result.all_handoffs["flake"]:
        assert h.status is HandoffStatus.FAILURE
        assert h.failure_mode == FailureMode.NETWORK_DROP.value


# --------------------------- Runner: blockage propagation ---------------------------


@pytest.mark.asyncio
async def test_failed_task_blocks_dependent_but_siblings_still_run():
    """research_a fails -> build_a is BLOCKED. research_b succeeds, build_b runs."""

    async def fails(task, attempt):
        raise SpawnerError("kaboom", error_type="X")

    async def ok(task, attempt):
        return _ok_handoff(task.name, attempt)

    plan = Plan(
        session_id="s1",
        root_slug="x",
        goal="g",
        tasks=[
            _make_task("research-a", max_attempts=1),
            _make_task("research-b", max_attempts=1),
            _make_task("build-a", depends_on=["research-a"]),
            _make_task("build-b", depends_on=["research-b"]),
        ],
    )
    spawner = FakeSpawner(
        handlers={
            "research-a": fails,
            "research-b": ok,
            "build-a": ok,
            "build-b": ok,
        }
    )
    result = await run_plan(plan, spawner)

    assert result.statuses["research-a"] is TaskRunStatus.ERROR
    assert result.statuses["build-a"] is TaskRunStatus.BLOCKED
    assert result.statuses["research-b"] is TaskRunStatus.SUCCESS
    assert result.statuses["build-b"] is TaskRunStatus.SUCCESS
    # build-a must never have spawned
    spawned_names = [name for name, _ in spawner.spawn_log]
    assert "build-a" not in spawned_names


# --------------------------- Verifier verdict ---------------------------


# --------------------------- Handoff sink ---------------------------


@pytest.mark.asyncio
async def test_handoff_sink_fires_once_per_handoff_including_failures():
    """The sink should observe the synthetic failure handoff AND the
    successful retry handoff for the same task."""
    captured: list[Handoff] = []

    async def sink(handoff):
        captured.append(handoff)

    async def build_handler(task, attempt):
        if attempt == 1:
            raise SpawnerError("network blip", error_type="ConnectionError")
        return _ok_handoff("build", attempt)

    plan = Plan(
        session_id="s1",
        root_slug="x",
        goal="g",
        tasks=[_make_task("build", max_attempts=2)],
    )
    spawner = FakeSpawner(handlers={"build": build_handler})
    result = await run_plan(plan, spawner, handoff_sink=sink)

    assert result.statuses["build"] is TaskRunStatus.SUCCESS
    assert len(captured) == 2
    assert captured[0].status is HandoffStatus.FAILURE
    assert captured[0].attempt == 1
    assert captured[1].status is HandoffStatus.SUCCESS
    assert captured[1].attempt == 2


@pytest.mark.asyncio
async def test_handoff_sink_failure_does_not_break_loop():
    """A sink that raises must not crash the runner — Cursor's
    'correctness does not change when Slack is down' invariant."""
    call_count = 0

    async def flaky_sink(handoff):
        nonlocal call_count
        call_count += 1
        raise RuntimeError("sink exploded")

    async def h(task, attempt):
        return _ok_handoff(task.name, attempt)

    plan = Plan(
        session_id="s1",
        root_slug="x",
        goal="g",
        tasks=[_make_task("a"), _make_task("b", depends_on=["a"])],
    )
    spawner = FakeSpawner(handlers={"a": h, "b": h})
    result = await run_plan(plan, spawner, handoff_sink=flaky_sink)

    assert call_count == 2
    assert result.all_succeeded


# --------------------------- Verifier verdict ---------------------------


@pytest.mark.asyncio
async def test_verifier_verdict_round_trips_to_handoff():
    async def worker_h(task, attempt):
        return _ok_handoff(task.name, attempt)

    async def verifier_h(task, attempt):
        return Handoff(
            session_id="s1",
            target=task.name,
            attempt=attempt,
            status=HandoffStatus.SUCCESS,
            verdict=VerifierVerdict.LIVE_UI_VERIFIED,
            evidence={"acceptance_met": ["a", "b"]},
            summary="all acceptance met",
        )

    plan = Plan(
        session_id="s1",
        root_slug="x",
        goal="g",
        tasks=[
            _make_task("build"),
            _make_task("verify-build", type=TaskType.VERIFIER, verifies="build"),
        ],
    )
    spawner = FakeSpawner(handlers={"build": worker_h, "verify-build": verifier_h})
    result = await run_plan(plan, spawner)

    verdict_handoff = result.handoffs["verify-build"]
    assert verdict_handoff.verdict is VerifierVerdict.LIVE_UI_VERIFIED
    assert verdict_handoff.evidence == {"acceptance_met": ["a", "b"]}
    assert result.all_succeeded
