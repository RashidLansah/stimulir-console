"""End-to-end test for the verifier→worker retry-hint loop.

Covers:
  - Detection helpers (missing artifact, malformed JSON, ext-app
    failure, incomplete text)
  - ``RetryHint`` schema validation
  - Runner closes the loop: a worker emits a bad output, the verifier
    diagnoses it, the worker re-runs with ``args["_choreo_retry_hint"]``
    injected and produces a corrected output, the verifier accepts it.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.services.choreo_orchestrate import (
    CHOREO_RETRY_EVIDENCE_KEY,
    FAILURE_MODE_EXTAPP_FAILED,
    FAILURE_MODE_INCOMPLETE_TEXT,
    FAILURE_MODE_MALFORMED_JSON,
    FAILURE_MODE_MISSING_ARTIFACT,
    FakeSpawner,
    Handoff,
    HandoffStatus,
    Plan,
    RetryHint,
    Task,
    TaskRunStatus,
    TaskType,
    VerifierVerdict,
    WORKER_ARG_RETRY_HINT_KEY,
    build_retry_hint,
    detect_extapp_failure,
    detect_incomplete_text,
    detect_malformed_json,
    detect_missing_artifact,
    diagnose_worker_failure,
    parse_retry_hint,
    run_plan,
)


# ---------------------------------------------------------------------------
# Detection helpers
# ---------------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _worker_handoff(assistant_text: str, **evidence_extra) -> Handoff:
    return Handoff(
        session_id="s-1",
        target="build-workbook",
        attempt=1,
        status=HandoffStatus.SUCCESS,
        summary="worker output",
        evidence={"assistantText": assistant_text, **evidence_extra},
        started_at=_now(),
        finished_at=_now(),
    )


def test_detect_missing_artifact_on_empty_text():
    # An empty assistant text produces no `_iter_text_chunks` candidates,
    # which hits the "no chunks" branch with its own message. The
    # function may also pick up the same condition via "no <antartifact>"
    # depending on how evidence is structured — both are valid
    # diagnoses, so just assert the failure mode is right.
    hint = detect_missing_artifact({"assistantText": ""})
    assert hint is not None
    assert hint.failure_mode == FAILURE_MODE_MISSING_ARTIFACT
    assert "antartifact" in hint.hint.lower() or "no visible output" in hint.hint.lower()


def test_detect_missing_artifact_on_plain_text():
    hint = detect_missing_artifact(_worker_handoff("Sure — here's the workbook."))
    assert hint is not None
    assert hint.failure_mode == FAILURE_MODE_MISSING_ARTIFACT


def test_detect_missing_artifact_on_unclosed_tag():
    hint = detect_missing_artifact(_worker_handoff("<antartifact id='x'>partial body"))
    assert hint is not None
    assert "without a matching </antartifact>" in hint.hint


def test_detect_missing_artifact_returns_none_when_block_is_complete():
    text = "<antartifact id='x' type='application/json'>{\"a\":1}</antartifact>"
    assert detect_missing_artifact(_worker_handoff(text)) is None


def test_detect_malformed_json_in_antartifact():
    text = "<antartifact id='x' type='application/json'>{a: 1, b}</antartifact>"
    hint = detect_malformed_json(_worker_handoff(text))
    assert hint is not None
    assert hint.failure_mode == FAILURE_MODE_MALFORMED_JSON
    assert "won't parse" in hint.hint


def test_detect_malformed_json_in_fenced_block():
    text = "```json\n{not: valid}\n```"
    hint = detect_malformed_json(_worker_handoff(text))
    assert hint is not None
    assert hint.failure_mode == FAILURE_MODE_MALFORMED_JSON
    assert "fenced block" in hint.hint


def test_detect_malformed_json_returns_none_on_valid_payload():
    text = "<antartifact id='x' type='application/json'>{\"k\":1}</antartifact>"
    assert detect_malformed_json(_worker_handoff(text)) is None


def test_detect_incomplete_text_on_trailing_comma():
    hint = detect_incomplete_text(_worker_handoff("Here are the next steps,"))
    assert hint is not None
    assert hint.failure_mode == FAILURE_MODE_INCOMPLETE_TEXT


def test_detect_incomplete_text_returns_none_on_complete_sentence():
    text = "Built the workbook. It captures the requested timeline."
    assert detect_incomplete_text(_worker_handoff(text)) is None


def test_detect_extapp_failure_from_tool_calls():
    handoff = _worker_handoff(
        "Tried to enrich leads.",
        toolCalls=[
            {
                "name": "run_growth_radar_search",
                "result": {"success": False, "error": "rate limited (429)"},
            }
        ],
    )
    hint = detect_extapp_failure(handoff)
    assert hint is not None
    assert hint.failure_mode == FAILURE_MODE_EXTAPP_FAILED
    assert "run_growth_radar_search" in hint.hint
    assert "rate limited" in hint.hint


def test_diagnose_worker_failure_prefers_missing_artifact():
    handoff = _worker_handoff("")
    hint = diagnose_worker_failure(handoff)
    assert hint is not None
    assert hint.failure_mode == FAILURE_MODE_MISSING_ARTIFACT


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


def test_build_retry_hint_roundtrip():
    payload = build_retry_hint(
        failure_mode=FAILURE_MODE_MISSING_ARTIFACT,
        hint="re-emit the workbook",
        evidence_pointer="verifier:verify-workbook:1",
    )
    assert payload["failure_mode"] == FAILURE_MODE_MISSING_ARTIFACT
    parsed = parse_retry_hint({CHOREO_RETRY_EVIDENCE_KEY: payload})
    assert isinstance(parsed, RetryHint)
    assert parsed.hint == "re-emit the workbook"
    assert parsed.evidence_pointer == "verifier:verify-workbook:1"


def test_parse_retry_hint_returns_none_on_malformed_payload():
    assert parse_retry_hint(None) is None
    assert parse_retry_hint({}) is None
    assert parse_retry_hint({CHOREO_RETRY_EVIDENCE_KEY: "not-a-dict"}) is None
    assert parse_retry_hint({CHOREO_RETRY_EVIDENCE_KEY: {"failure_mode": "nope"}}) is None


# ---------------------------------------------------------------------------
# Runner — full loop
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_verifier_failure_with_retry_hint_loops_worker_to_success():
    """Worker fails the verifier's check on attempt 1 (missing artifact);
    runner injects the hint into attempt 2; worker now emits the artifact
    and the verifier accepts it on its second pass.
    """
    worker_attempts: list[dict] = []
    verifier_attempts: list[dict] = []

    async def worker_handler(task: Task, attempt: int):
        worker_attempts.append(
            {
                "attempt": attempt,
                "hint": dict(task.args or {}).get(WORKER_ARG_RETRY_HINT_KEY),
            }
        )
        if attempt == 1:
            # No artifact — verifier should reject.
            return Handoff(
                session_id="s1",
                target=task.name,
                attempt=attempt,
                status=HandoffStatus.SUCCESS,
                summary="text only, no artifact",
                evidence={"assistantText": "Here is the workbook plan."},
                started_at=_now(),
                finished_at=_now(),
            )
        # Attempt 2: emit a proper artifact.
        return Handoff(
            session_id="s1",
            target=task.name,
            attempt=attempt,
            status=HandoffStatus.SUCCESS,
            summary="emitted artifact",
            evidence={
                "assistantText": (
                    "<antartifact id='x' type='application/json' title='Workbook'>"
                    "{\"rows\": [], \"capabilities\": {\"editable\": true}}"
                    "</antartifact>"
                )
            },
            started_at=_now(),
            finished_at=_now(),
        )

    async def verifier_handler(task: Task, attempt: int):
        verifier_attempts.append({"attempt": attempt})
        # Read the worker's last handoff that the runner injected.
        verified = (task.args or {}).get("_choreo_verified_handoffs") or []
        worker_text = ""
        for h in verified:
            evidence = h.get("evidence") if isinstance(h, dict) else None
            if isinstance(evidence, dict):
                txt = evidence.get("assistantText")
                if isinstance(txt, str) and txt:
                    worker_text = txt
        hint = detect_missing_artifact({"assistantText": worker_text})
        if hint is not None:
            return Handoff(
                session_id="s1",
                target=task.name,
                attempt=attempt,
                status=HandoffStatus.FAILURE,
                summary="missing artifact",
                verdict=VerifierVerdict.VERIFIER_FAILED,
                evidence={CHOREO_RETRY_EVIDENCE_KEY: hint.to_dict()},
                started_at=_now(),
                finished_at=_now(),
            )
        return Handoff(
            session_id="s1",
            target=task.name,
            attempt=attempt,
            status=HandoffStatus.SUCCESS,
            summary="artifact verified",
            verdict=VerifierVerdict.LIVE_UI_VERIFIED,
            evidence={"artifact_count": 1},
            started_at=_now(),
            finished_at=_now(),
        )

    plan = Plan(
        session_id="s-loop-1",
        root_slug="workbook-loop",
        goal="emit workbook then verify",
        summary="loop test",
        tasks=[
            Task(
                name="build-workbook",
                type=TaskType.WORKER,
                scoped_goal="emit the workbook artifact",
                capability="generate_workbook",
                max_attempts=3,
            ),
            Task(
                name="verify-workbook",
                type=TaskType.VERIFIER,
                scoped_goal="check the workbook",
                verifies="build-workbook",
                max_attempts=1,
            ),
        ],
    )
    spawner = FakeSpawner(
        handlers={
            "build-workbook": worker_handler,
            "verify-workbook": verifier_handler,
        }
    )

    result = await run_plan(plan, spawner)

    # Worker ran twice; the second attempt carried the hint injected by
    # the runner.
    assert [a["attempt"] for a in worker_attempts] == [1, 2]
    assert worker_attempts[0]["hint"] is None
    assert worker_attempts[1]["hint"] is not None
    assert worker_attempts[1]["hint"]["failure_mode"] == FAILURE_MODE_MISSING_ARTIFACT

    # Verifier re-ran after the worker retried.
    assert len(verifier_attempts) == 2

    # Plan converged to success.
    assert result.statuses["build-workbook"] is TaskRunStatus.SUCCESS
    assert result.statuses["verify-workbook"] is TaskRunStatus.SUCCESS
    assert result.handoffs["verify-workbook"].verdict == VerifierVerdict.LIVE_UI_VERIFIED


@pytest.mark.asyncio
async def test_verifier_failure_without_hint_does_not_retry_worker():
    """Legacy verifier behavior: a verifier that fails without emitting
    ``choreo_retry`` evidence leaves the plan in a failed state without
    looping the worker. Opt-in is the safety net for legacy plans."""
    worker_attempts: list[int] = []

    async def worker_handler(task: Task, attempt: int):
        worker_attempts.append(attempt)
        return Handoff(
            session_id="s1",
            target=task.name,
            attempt=attempt,
            status=HandoffStatus.SUCCESS,
            summary="worker output",
            evidence={"assistantText": ""},
            started_at=_now(),
            finished_at=_now(),
        )

    async def verifier_handler(task: Task, attempt: int):
        # Verifier fails but emits no diagnosis → no retry loop.
        return Handoff(
            session_id="s1",
            target=task.name,
            attempt=attempt,
            status=HandoffStatus.FAILURE,
            summary="no good",
            verdict=VerifierVerdict.VERIFIER_FAILED,
            started_at=_now(),
            finished_at=_now(),
        )

    plan = Plan(
        session_id="s-no-loop",
        root_slug="no-loop",
        goal="g",
        summary="s",
        tasks=[
            Task(
                name="build",
                type=TaskType.WORKER,
                scoped_goal="build",
                max_attempts=3,
            ),
            Task(
                name="verify",
                type=TaskType.VERIFIER,
                scoped_goal="check",
                verifies="build",
                max_attempts=1,
            ),
        ],
    )
    spawner = FakeSpawner(
        handlers={"build": worker_handler, "verify": verifier_handler}
    )
    result = await run_plan(plan, spawner)
    # Worker ran exactly once — no diagnosis means no retry loop.
    assert worker_attempts == [1]
    assert result.statuses["verify"] is TaskRunStatus.ERROR


@pytest.mark.asyncio
async def test_verifier_retry_hint_loop_bounded_by_worker_max_attempts():
    """If the worker keeps producing diagnosable failures, the loop
    terminates at ``worker.max_attempts`` rather than running forever."""
    worker_runs = 0

    async def worker_handler(task: Task, attempt: int):
        nonlocal worker_runs
        worker_runs += 1
        return Handoff(
            session_id="s1",
            target=task.name,
            attempt=attempt,
            status=HandoffStatus.SUCCESS,
            summary="still no artifact",
            evidence={"assistantText": "I will not emit an artifact, ever"},
            started_at=_now(),
            finished_at=_now(),
        )

    async def verifier_handler(task: Task, attempt: int):
        return Handoff(
            session_id="s1",
            target=task.name,
            attempt=attempt,
            status=HandoffStatus.FAILURE,
            summary="missing artifact",
            verdict=VerifierVerdict.VERIFIER_FAILED,
            evidence={
                CHOREO_RETRY_EVIDENCE_KEY: build_retry_hint(
                    failure_mode=FAILURE_MODE_MISSING_ARTIFACT,
                    hint="re-emit the artifact",
                )
            },
            started_at=_now(),
            finished_at=_now(),
        )

    plan = Plan(
        session_id="s-bounded",
        root_slug="bounded",
        goal="g",
        summary="s",
        tasks=[
            Task(
                name="build",
                type=TaskType.WORKER,
                scoped_goal="build",
                max_attempts=3,
            ),
            Task(
                name="verify",
                type=TaskType.VERIFIER,
                scoped_goal="check",
                verifies="build",
                max_attempts=1,
            ),
        ],
    )
    spawner = FakeSpawner(
        handlers={"build": worker_handler, "verify": verifier_handler}
    )
    result = await run_plan(plan, spawner)
    # Worker tried exactly max_attempts times (3) — the loop stops at the cap.
    assert worker_runs == 3
    # Plan ends in error: worker never converged, verifier's last verdict is failure.
    assert result.statuses["verify"] is TaskRunStatus.ERROR
