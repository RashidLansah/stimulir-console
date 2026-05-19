"""End-to-end test for the capability-handler retry-hint loop.

Proves that:

  1. A verifier capability handler that returns ``{success: False,
     choreo_retry: {...}}`` reaches the runner as a synthetic failure
     handoff carrying the diagnosis in ``handoff.evidence``.
  2. The runner's verifier→worker retry hook picks up the diagnosis and
     re-spawns the worker with ``args["_choreo_retry_hint"]`` populated.
  3. A worker capability handler that calls ``consume_retry_hint`` reads
     the staged hint cleanly on the retry attempt.
  4. ``format_retry_hint_block`` produces the documented envelope.

This is the integration story for #1 on the post-loop roadmap: the
mechanism for handler-backed Choreo plans to participate in the retry
loop without each capability re-implementing the schema.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest

from app.services.choreo_orchestrate import (
    CHOREO_RETRY_EVIDENCE_KEY,
    CapabilitiesGatewaySpawner,
    FAILURE_MODE_EXTAPP_FAILED,
    Plan,
    Task,
    TaskRunStatus,
    TaskType,
    WORKER_ARG_RETRY_HINT_KEY,
    build_retry_hint,
    consume_retry_hint,
    diagnose_for_evidence,
    format_retry_hint_block,
    run_plan,
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# consume_retry_hint
# ---------------------------------------------------------------------------


def test_consume_retry_hint_pops_validated_hint_off_args():
    args: dict[str, Any] = {
        "sourcePrompt": "build the workbook",
        WORKER_ARG_RETRY_HINT_KEY: {
            "failure_mode": "malformed_json",
            "hint": "re-emit with valid JSON",
        },
    }
    hint = consume_retry_hint(args)
    assert isinstance(hint, dict)
    assert hint["failure_mode"] == "malformed_json"
    assert hint["hint"] == "re-emit with valid JSON"
    # The key is removed so downstream args don't carry the internal field.
    assert WORKER_ARG_RETRY_HINT_KEY not in args
    assert args["sourcePrompt"] == "build the workbook"


def test_consume_retry_hint_returns_none_when_missing():
    args: dict[str, Any] = {"sourcePrompt": "build"}
    assert consume_retry_hint(args) is None
    assert args == {"sourcePrompt": "build"}


def test_consume_retry_hint_returns_none_for_malformed_payload():
    args: dict[str, Any] = {
        WORKER_ARG_RETRY_HINT_KEY: {"failure_mode": "not-a-real-mode", "hint": ""},
    }
    assert consume_retry_hint(args) is None


# ---------------------------------------------------------------------------
# format_retry_hint_block
# ---------------------------------------------------------------------------


def test_format_retry_hint_block_returns_envelope_when_hint_present():
    block = format_retry_hint_block(
        {
            "failure_mode": "missing_artifact",
            "hint": "Re-emit the artifact JSON inline.",
            "evidence_pointer": "verifier:verify-workbook:1",
        }
    )
    assert "<choreo_retry_hint>" in block
    assert "</choreo_retry_hint>" in block
    assert "missing_artifact" in block
    assert "Re-emit the artifact JSON inline." in block
    assert "verifier:verify-workbook:1" in block


def test_format_retry_hint_block_empty_string_on_missing_hint_text():
    assert format_retry_hint_block({"failure_mode": "missing_artifact"}) == ""
    assert format_retry_hint_block(None) == ""
    assert format_retry_hint_block({}) == ""


# ---------------------------------------------------------------------------
# diagnose_for_evidence
# ---------------------------------------------------------------------------


def test_diagnose_for_evidence_returns_choreo_retry_key_on_failure():
    handoff_shape = {
        "assistantText": "Here's the plan with no artifact.",
    }
    diagnosis = diagnose_for_evidence(handoff_shape)
    assert CHOREO_RETRY_EVIDENCE_KEY in diagnosis
    assert diagnosis[CHOREO_RETRY_EVIDENCE_KEY]["failure_mode"] == "missing_artifact"


def test_diagnose_for_evidence_empty_when_nothing_diagnosable():
    handoff_shape = {
        "assistantText": (
            "<antartifact id='x' type='application/json'>"
            "{\"rows\": []}"
            "</antartifact>\n\nWorkbook ready."
        ),
    }
    assert diagnose_for_evidence(handoff_shape) == {}


# ---------------------------------------------------------------------------
# Round-trip: capability spawner -> runner -> verifier→worker retry hook
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_capability_spawner_round_trips_choreo_retry_to_runner_retry_loop():
    """Worker capability returns success on attempt 1 but its widget
    output is rejected by the verifier capability, which emits a
    structured diagnosis. The runner stashes the hint, retries the
    worker; the second attempt finds the hint in its args via
    ``consume_retry_hint`` and produces a clean output the verifier
    accepts."""
    worker_attempts: list[dict[str, Any]] = []
    verifier_attempts: list[dict[str, Any]] = []

    async def dispatcher(capability: str, args: dict[str, Any]) -> dict[str, Any]:
        if capability == "build_widget":
            attempt = int(args.get("_choreo_attempt") or 1)
            hint = consume_retry_hint(args)
            worker_attempts.append({"attempt": attempt, "hint": hint})
            if attempt == 1:
                # First attempt produces text-only output (no <antartifact>).
                # Spawner promotes ``assistantText`` from the top level onto
                # the handoff's evidence, where the verifier can read it.
                return {
                    "success": True,
                    "summary": "drafted plan",
                    "assistantText": "Sketched the workbook.",
                }
            # Retry: emit a proper artifact.
            return {
                "success": True,
                "summary": "emitted artifact",
                "assistantText": (
                    "<antartifact id='x' type='application/json' title='Workbook'>"
                    "{\"rows\": [], \"capabilities\": {\"editable\": true}}"
                    "</antartifact>\n\nReady."
                ),
            }
        if capability == "verify_widget":
            attempt = int(args.get("_choreo_attempt") or 1)
            verifier_attempts.append({"attempt": attempt})
            verified_handoffs = args.get("_choreo_verified_handoffs") or []
            worker_text = ""
            for handoff in verified_handoffs:
                if not isinstance(handoff, dict):
                    continue
                evidence = handoff.get("evidence") if isinstance(handoff.get("evidence"), dict) else None
                if not evidence:
                    continue
                if isinstance(evidence.get("assistantText"), str):
                    worker_text = evidence["assistantText"]
            diagnosis = diagnose_for_evidence({"assistantText": worker_text})
            if diagnosis:
                # Verifier rejection — return success=False with the
                # diagnosis so the spawner forwards it through to the
                # runner's retry loop.
                return {
                    "success": False,
                    "error": "missing artifact",
                    **diagnosis,
                }
            return {
                "success": True,
                "summary": "verified",
                "verdict": "live-ui-verified",
            }
        raise AssertionError(f"unexpected capability {capability!r}")

    spawner = CapabilitiesGatewaySpawner(dispatcher=dispatcher)
    plan = Plan(
        session_id="s-cap-loop-1",
        root_slug="cap-loop",
        goal="build then verify the widget",
        summary="cap loop test",
        tasks=[
            Task(
                name="build-widget",
                type=TaskType.WORKER,
                scoped_goal="emit the widget artifact",
                capability="build_widget",
                max_attempts=3,
            ),
            Task(
                name="verify-widget",
                type=TaskType.VERIFIER,
                scoped_goal="check the widget",
                capability="verify_widget",
                verifies="build-widget",
                max_attempts=1,
            ),
        ],
    )

    result = await run_plan(plan, spawner)

    # Worker ran twice. The second attempt received the hint via
    # consume_retry_hint, proving the spawner→runner→worker arg
    # injection actually traveled through the synthetic failure handoff.
    assert [a["attempt"] for a in worker_attempts] == [1, 2]
    assert worker_attempts[0]["hint"] is None
    assert worker_attempts[1]["hint"] is not None
    assert worker_attempts[1]["hint"]["failure_mode"] == "missing_artifact"

    # Verifier re-ran after the worker retried and accepted on pass 2.
    assert len(verifier_attempts) == 2

    # Plan converged successfully.
    assert result.statuses["build-widget"] is TaskRunStatus.SUCCESS
    assert result.statuses["verify-widget"] is TaskRunStatus.SUCCESS


@pytest.mark.asyncio
async def test_capability_spawner_drops_diagnosis_when_verifier_returns_clean_failure():
    """A verifier capability that returns success=False WITHOUT a
    ``choreo_retry`` field produces a normal failure handoff — the
    retry-hint loop does not fire and the plan ends in error after
    exhausting the worker's budget. Opt-in by emitting the diagnosis."""
    worker_attempts: list[int] = []

    async def dispatcher(capability: str, args: dict[str, Any]) -> dict[str, Any]:
        if capability == "w":
            worker_attempts.append(int(args.get("_choreo_attempt") or 1))
            return {"success": True, "summary": "did nothing useful"}
        if capability == "v":
            return {"success": False, "error": "I just don't like it"}
        raise AssertionError(f"unexpected capability {capability!r}")

    spawner = CapabilitiesGatewaySpawner(dispatcher=dispatcher)
    plan = Plan(
        session_id="s-cap-loop-2",
        root_slug="cap-loop-2",
        goal="g",
        summary="s",
        tasks=[
            Task(name="w", type=TaskType.WORKER, scoped_goal="w", capability="w", max_attempts=2),
            Task(name="v", type=TaskType.VERIFIER, scoped_goal="v", capability="v", verifies="w", max_attempts=1),
        ],
    )
    result = await run_plan(plan, spawner)
    # Worker ran exactly once — no diagnosis means no retry loop.
    assert worker_attempts == [1]
    assert result.statuses["v"] is TaskRunStatus.ERROR


@pytest.mark.asyncio
async def test_capability_spawner_uses_build_retry_hint_for_explicit_diagnosis():
    """A verifier capability that explicitly builds a hint with
    ``build_retry_hint`` (rather than auto-diagnosing) round-trips the
    same way through the spawner+runner."""
    worker_attempts: list[dict[str, Any]] = []
    verifier_call_count = {"n": 0}

    async def dispatcher(capability: str, args: dict[str, Any]) -> dict[str, Any]:
        if capability == "w":
            attempt = int(args.get("_choreo_attempt") or 1)
            hint = consume_retry_hint(args)
            worker_attempts.append({"attempt": attempt, "hint": hint})
            return {"success": True, "summary": f"attempt {attempt}"}
        if capability == "v":
            verifier_call_count["n"] += 1
            if verifier_call_count["n"] == 1:
                return {
                    "success": False,
                    "error": "rejected",
                    CHOREO_RETRY_EVIDENCE_KEY: build_retry_hint(
                        failure_mode=FAILURE_MODE_EXTAPP_FAILED,
                        hint="the radar capability returned an error, fall back to direct synthesis",
                    ),
                }
            return {"success": True, "summary": "verified", "verdict": "live-ui-verified"}
        raise AssertionError

    spawner = CapabilitiesGatewaySpawner(dispatcher=dispatcher)
    plan = Plan(
        session_id="s-cap-loop-3",
        root_slug="cap-loop-3",
        goal="g",
        summary="s",
        tasks=[
            Task(name="w", type=TaskType.WORKER, scoped_goal="w", capability="w", max_attempts=2),
            Task(name="v", type=TaskType.VERIFIER, scoped_goal="v", capability="v", verifies="w", max_attempts=1),
        ],
    )
    result = await run_plan(plan, spawner)
    assert [a["attempt"] for a in worker_attempts] == [1, 2]
    assert worker_attempts[1]["hint"]["failure_mode"] == FAILURE_MODE_EXTAPP_FAILED
    assert "fall back to direct synthesis" in worker_attempts[1]["hint"]["hint"]
    assert result.statuses["w"] is TaskRunStatus.SUCCESS
    assert result.statuses["v"] is TaskRunStatus.SUCCESS
