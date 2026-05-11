"""Tests for LLMSpawner and parse_handoff_text.

Covers:
  - parse_handoff_text on a contract_review-style response (acceptance
    block populates evidence, no verdict on a worker)
  - parse_handoff_text on a verify_contract_review-style response
    (Verdict line populates verdict on a verifier)
  - LLMSpawner builds an InferenceRequest with the SKILL.md system
    prompt + scoped_goal user content
  - LLMSpawner appends task.args as a yaml-style block to the user
    content
  - LLMSpawner raises SpawnerError on response.success=False
  - LLMSpawner raises SpawnerError on empty response.text
  - LLMSpawner falls back to a default system prompt when the skill
    can't be resolved
  - End-to-end through the runner with a stub router producing varied
    responses across tasks: handoffs persist, verdicts attach
"""
from __future__ import annotations

import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services.choreo_orchestrate import (
    Handoff,
    HandoffStatus,
    LLMSpawner,
    Plan,
    SpawnerError,
    Task,
    TaskRunStatus,
    TaskType,
    VerifierVerdict,
    parse_handoff_text,
    run_plan,
)


def _worker(name: str = "contract-review", **overrides) -> Task:
    base = dict(name=name, type=TaskType.WORKER, scoped_goal=f"goal for {name}")
    base.update(overrides)
    return Task(**base)


def _verifier(name: str, target: str, **overrides) -> Task:
    base = dict(
        name=name,
        type=TaskType.VERIFIER,
        scoped_goal=f"verify {target}",
        verifies=target,
    )
    base.update(overrides)
    return Task(**base)


# --------------------------- parse_handoff_text ---------------------------


def test_parse_handoff_text_extracts_acceptance_block_into_evidence():
    """contract_review style — `- key: value` bullets fold into evidence."""
    body = """
# Contract review for Acme MSA

- termination clause: 12 month notice (medium risk)
- liability cap: capped at fees, no carve-out (high)

acceptance:
  - clauses_reviewed: 12
  - high_risk_findings: 3
  - missing_info: 1
"""
    handoff = parse_handoff_text(
        text=body,
        task=_worker("contract-review"),
        session_id="s1",
        attempt=1,
    )
    assert handoff.status is HandoffStatus.SUCCESS
    assert handoff.evidence == {
        "clauses_reviewed": 12,
        "high_risk_findings": 3,
        "missing_info": 1,
    }
    assert handoff.verdict is None
    assert "Acme MSA" in handoff.summary


def test_parse_handoff_text_with_verifier_extracts_verdict():
    body = """
## Verification
live-ui-verified

## Target
contract-review

acceptance:
  - spot_checks: 3
  - matches: 3
"""
    handoff = parse_handoff_text(
        text=body,
        task=_verifier("verify-contract-review", "contract-review"),
        session_id="s1",
        attempt=1,
    )
    assert handoff.verdict is VerifierVerdict.LIVE_UI_VERIFIED
    assert handoff.evidence == {"spot_checks": 3, "matches": 3}


def test_parse_handoff_text_handles_underscore_to_hyphen_in_verdict():
    body = "Verdict: verifier_blocked"
    handoff = parse_handoff_text(
        text=body,
        task=_verifier("v", "w"),
        session_id="s1",
        attempt=1,
    )
    assert handoff.verdict is VerifierVerdict.VERIFIER_BLOCKED


def test_parse_handoff_text_ignores_unknown_verdict():
    body = "Verdict: something-made-up"
    handoff = parse_handoff_text(
        text=body,
        task=_verifier("v", "w"),
        session_id="s1",
        attempt=1,
    )
    assert handoff.verdict is None


def test_parse_handoff_text_ignores_verdict_on_worker_task():
    """Workers can self-report verdicts but we only persist them on
    actual verifier tasks, matching Cursor's plugin discipline."""
    body = "Verdict: live-ui-verified\n\nsome content"
    handoff = parse_handoff_text(
        text=body,
        task=_worker("not-a-verifier"),
        session_id="s1",
        attempt=1,
    )
    assert handoff.verdict is None


def test_parse_handoff_text_no_acceptance_block_yields_empty_evidence():
    body = "just some prose with no acceptance block"
    handoff = parse_handoff_text(
        text=body,
        task=_worker(),
        session_id="s1",
        attempt=1,
    )
    assert handoff.evidence == {}
    assert handoff.summary == "just some prose with no acceptance block"


def test_parse_handoff_text_acceptance_block_terminated_by_non_bullet():
    body = """
acceptance:
  - clauses_reviewed: 5

This paragraph terminates the block, the next bullet is not part of it:
  - this_should_not_be_evidence: nope
"""
    handoff = parse_handoff_text(
        text=body,
        task=_worker(),
        session_id="s1",
        attempt=1,
    )
    assert handoff.evidence == {"clauses_reviewed": 5}
    assert "this_should_not_be_evidence" not in handoff.evidence


# --------------------------- LLMSpawner ---------------------------


def _success_response(text: str) -> Any:
    resp = MagicMock()
    resp.success = True
    resp.text = text
    resp.raw_error = None
    return resp


def _failure_response(error_text: str) -> Any:
    resp = MagicMock()
    resp.success = False
    resp.text = ""
    resp.raw_error = error_text
    return resp


@pytest.mark.asyncio
async def test_llm_spawner_builds_request_with_skill_system_prompt():
    captured_request: dict[str, Any] = {}

    fake_router = MagicMock()

    async def chat(request):
        captured_request["messages"] = request.messages
        captured_request["max_tokens"] = request.max_tokens
        captured_request["metadata"] = request.metadata
        return _success_response("OK\n")

    fake_router.chat = chat

    async def loader(capability_id):
        if capability_id == "contract_review":
            return "# Contract Review\nYou are a legal worker..."
        return None

    spawner = LLMSpawner(router=fake_router, skill_text_loader=loader)
    task = _worker("contract-review", capability="contract_review")
    handoff = await spawner.spawn(task=task, session_id="s1", attempt=1)

    assert handoff.status is HandoffStatus.SUCCESS
    assert captured_request["messages"][0]["role"] == "system"
    assert "Contract Review" in captured_request["messages"][0]["content"]
    assert captured_request["messages"][1]["role"] == "user"
    assert "goal for contract-review" in captured_request["messages"][1]["content"]
    assert captured_request["metadata"]["choreo_task"] == "contract-review"
    assert captured_request["metadata"]["choreo_attempt"] == 1


@pytest.mark.asyncio
async def test_llm_spawner_preserves_internal_execution_metadata():
    captured_request: dict[str, Any] = {}

    async def chat(request):
        captured_request["metadata"] = request.metadata
        return _success_response("OK\n")

    fake_router = MagicMock()
    fake_router.chat = chat

    async def loader(_capability_id):
        return None

    spawner = LLMSpawner(
        router=fake_router,
        skill_text_loader=loader,
        metadata={"execution_mode": "local"},
    )
    await spawner.spawn(task=_worker("contract-review"), session_id="s1", attempt=1)

    assert captured_request["metadata"]["execution_mode"] == "local"
    assert captured_request["metadata"]["choreo_task"] == "contract-review"


@pytest.mark.asyncio
async def test_llm_spawner_retries_with_hybrie_supported_execution_mode():
    calls: list[dict[str, Any]] = []

    async def chat(request):
        calls.append(dict(request.metadata))
        if len(calls) == 1:
            return _failure_response(
                json.dumps(
                    {
                        "error": {
                            "type": "invalid_request",
                            "field": "x-hybrie-execution-mode",
                            "message": "execution mode 'local' is not allowed",
                            "supported_execution_modes": ["cloud"],
                        }
                    }
                )
            )
        assert request.metadata["execution_mode"] == "cloud"
        return _success_response("OK\n")

    fake_router = MagicMock()
    fake_router.chat = chat

    async def loader(_capability_id):
        return None

    spawner = LLMSpawner(
        router=fake_router,
        skill_text_loader=loader,
        metadata={"execution_mode": "local"},
    )
    handoff = await spawner.spawn(task=_worker("contract-review"), session_id="s1", attempt=1)

    assert handoff.status is HandoffStatus.SUCCESS
    assert [call["execution_mode"] for call in calls] == ["local", "cloud"]
    assert calls[1]["choreo_task"] == "contract-review"


@pytest.mark.asyncio
async def test_llm_spawner_does_not_set_execution_mode_without_metadata():
    captured_request: dict[str, Any] = {}

    async def chat(request):
        captured_request["metadata"] = request.metadata
        return _success_response("OK\n")

    fake_router = MagicMock()
    fake_router.chat = chat

    async def loader(_capability_id):
        return None

    spawner = LLMSpawner(router=fake_router, skill_text_loader=loader)
    await spawner.spawn(task=_worker("contract-review"), session_id="s1", attempt=1)

    assert "execution_mode" not in captured_request["metadata"]
    assert captured_request["metadata"]["choreo_task"] == "contract-review"


@pytest.mark.asyncio
async def test_llm_spawner_passes_configured_model_hint_to_router():
    captured_request: dict[str, Any] = {}

    async def chat(request):
        captured_request["model_hint"] = request.model_hint
        return _success_response("OK\n")

    fake_router = MagicMock()
    fake_router.chat = chat

    async def loader(_capability_id):
        return None

    spawner = LLMSpawner(
        router=fake_router,
        skill_text_loader=loader,
        model_hint="MiniMaxAI/MiniMax-M2.5",
    )
    await spawner.spawn(task=_worker("contract-review"), session_id="s1", attempt=1)

    assert captured_request["model_hint"] == "MiniMaxAI/MiniMax-M2.5"


@pytest.mark.asyncio
async def test_llm_spawner_falls_back_to_default_system_prompt_when_skill_missing():
    captured_messages: list[Any] = []

    async def chat(request):
        captured_messages.extend(request.messages)
        return _success_response("done")

    fake_router = MagicMock()
    fake_router.chat = chat

    async def loader(_capability_id):
        return None

    spawner = LLMSpawner(router=fake_router, skill_text_loader=loader)
    task = _worker(capability="ghost_skill")
    await spawner.spawn(task=task, session_id="s1", attempt=1)

    system_msg = captured_messages[0]
    assert system_msg["role"] == "system"
    assert "planner/worker/verifier" in system_msg["content"]


@pytest.mark.asyncio
async def test_llm_spawner_appends_task_args_block_to_user_content():
    captured: dict[str, Any] = {}

    async def chat(request):
        captured["user"] = request.messages[1]["content"]
        return _success_response("ok")

    fake_router = MagicMock()
    fake_router.chat = chat

    async def loader(_):
        return None

    spawner = LLMSpawner(router=fake_router, skill_text_loader=loader)
    task = _worker(args={"foo": "bar", "max": 10})
    await spawner.spawn(task=task, session_id="s1", attempt=1)

    user = captured["user"]
    assert "args:" in user
    assert "foo: bar" in user
    assert "max: 10" in user


@pytest.mark.asyncio
async def test_llm_spawner_raises_on_router_failure():
    fake_router = MagicMock()
    fake_router.chat = AsyncMock(return_value=_failure_response("upstream rate limit"))

    async def loader(_):
        return None

    spawner = LLMSpawner(router=fake_router, skill_text_loader=loader)
    with pytest.raises(SpawnerError) as excinfo:
        await spawner.spawn(task=_worker(), session_id="s1", attempt=1)
    assert excinfo.value.error_type == "LLMRouterError"
    assert "upstream rate limit" in excinfo.value.error_text


@pytest.mark.asyncio
async def test_llm_spawner_raises_on_empty_text():
    fake_router = MagicMock()
    fake_router.chat = AsyncMock(return_value=_success_response(""))

    async def loader(_):
        return None

    spawner = LLMSpawner(router=fake_router, skill_text_loader=loader)
    with pytest.raises(SpawnerError) as excinfo:
        await spawner.spawn(task=_worker(), session_id="s1", attempt=1)
    assert excinfo.value.error_type == "EmptyResponse"


# --------------------------- End-to-end via run_plan ---------------------------


@pytest.mark.asyncio
async def test_llm_spawner_drives_a_legal_review_plan_end_to_end():
    """Plan: contract-review (worker) -> verify-contract-review (verifier).
    Stub router returns a contract-review acceptance block on the worker
    call and a Verdict line on the verifier call. End state should be
    all_succeeded with verdict attached on the verifier handoff."""

    call_log: list[str] = []

    async def chat(request):
        # Distinguish worker vs verifier by the user message.
        user = request.messages[1]["content"]
        if "verify" in user:
            call_log.append("verifier")
            return _success_response(
                """
Verdict: live-ui-verified

acceptance:
  - spot_checks: 3
  - matches: 3
"""
            )
        call_log.append("worker")
        return _success_response(
            """
# Review

acceptance:
  - clauses_reviewed: 8
  - high_risk_findings: 2
  - missing_info: 0
"""
        )

    fake_router = MagicMock()
    fake_router.chat = chat

    async def loader(capability_id):
        return f"# Skill {capability_id}\n"

    spawner = LLMSpawner(router=fake_router, skill_text_loader=loader)

    plan = Plan(
        session_id="legal-1",
        root_slug="legal-review",
        goal="review the MSA",
        tasks=[
            Task(
                name="contract-review",
                type=TaskType.WORKER,
                scoped_goal="review the attached MSA",
                capability="contract_review",
            ),
            Task(
                name="verify-contract-review",
                type=TaskType.VERIFIER,
                scoped_goal="verify the contract review",
                verifies="contract-review",
                capability="verify_contract_review",
            ),
        ],
    )

    captured: list[Handoff] = []

    async def sink(handoff: Handoff) -> None:
        captured.append(handoff)

    result = await run_plan(plan, spawner, handoff_sink=sink)

    assert call_log == ["worker", "verifier"]
    assert result.statuses["contract-review"] is TaskRunStatus.SUCCESS
    assert result.statuses["verify-contract-review"] is TaskRunStatus.SUCCESS

    review_handoff = result.handoffs["contract-review"]
    assert review_handoff.evidence == {
        "clauses_reviewed": 8,
        "high_risk_findings": 2,
        "missing_info": 0,
    }
    assert review_handoff.verdict is None

    verify_handoff = result.handoffs["verify-contract-review"]
    assert verify_handoff.verdict is VerifierVerdict.LIVE_UI_VERIFIED
    assert verify_handoff.evidence == {"spot_checks": 3, "matches": 3}

    assert len(captured) == 2  # one per task
