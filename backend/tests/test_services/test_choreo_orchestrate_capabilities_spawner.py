"""Tests for CapabilitiesGatewaySpawner.

Covers the dispatcher contract, success → Handoff mapping, and the
several failure paths (gateway returned success=False, gateway raised,
dispatcher returned non-dict, task missing capability).

Real gateway integration is exercised in tests that wire a live
capability handler — out of scope for this prototype suite.
"""
from __future__ import annotations

from typing import Any

import pytest

from app.services.choreo_orchestrate import (
    CapabilitiesGatewaySpawner,
    HandoffStatus,
    Plan,
    SpawnerError,
    Task,
    TaskRunStatus,
    TaskType,
    run_plan,
)


def _task(
    name: str = "review",
    *,
    capability: str | None = "run_legal_contract_review",
    **overrides: Any,
) -> Task:
    base = dict(
        name=name,
        type=TaskType.WORKER,
        scoped_goal=f"goal {name}",
        capability=capability,
    )
    base.update(overrides)
    return Task(**base)


# --------------------------- happy paths ---------------------------


@pytest.mark.asyncio
async def test_spawn_calls_dispatcher_with_capability_and_merged_args():
    captured: dict[str, Any] = {}

    async def dispatcher(capability_key, args):
        captured["key"] = capability_key
        captured["args"] = args
        return {"success": True, "summary": "done", "chainId": "chain-1"}

    spawner = CapabilitiesGatewaySpawner(
        dispatcher=dispatcher,
        default_args={"locale": "en-GB"},
    )
    task = _task(args={"documentRef": "art-42"})
    handoff = await spawner.spawn(task=task, session_id="s1", attempt=1)

    assert captured["key"] == "run_legal_contract_review"
    # task.args + default_args + the choreo trace fields
    assert captured["args"]["documentRef"] == "art-42"
    assert captured["args"]["locale"] == "en-GB"
    assert captured["args"]["_choreo_session_id"] == "s1"
    assert captured["args"]["_choreo_task_name"] == "review"
    assert captured["args"]["_choreo_attempt"] == 1

    assert handoff.status is HandoffStatus.SUCCESS
    assert handoff.summary == "done"
    assert handoff.evidence["capability"] == "run_legal_contract_review"
    assert handoff.evidence["chainId"] == "chain-1"


@pytest.mark.asyncio
async def test_spawn_treats_missing_success_key_as_success_when_no_error():
    """Many gateway results omit `success` and instead return a card
    or text; the spawner should not require an explicit success key."""

    async def dispatcher(_key, _args):
        return {"text": "ok", "cards": [{"title": "Hello", "type": "card"}]}

    spawner = CapabilitiesGatewaySpawner(dispatcher=dispatcher)
    handoff = await spawner.spawn(task=_task(), session_id="s1", attempt=1)
    assert handoff.status is HandoffStatus.SUCCESS
    assert handoff.summary == "ok"


@pytest.mark.asyncio
async def test_spawn_extracts_card_title_when_no_summary_field():
    async def dispatcher(_key, _args):
        return {"cards": [{"title": "Card title here", "type": "review"}]}

    spawner = CapabilitiesGatewaySpawner(dispatcher=dispatcher)
    handoff = await spawner.spawn(task=_task(), session_id="s1", attempt=1)
    assert handoff.summary == "Card title here"


@pytest.mark.asyncio
async def test_spawn_carries_artifacts_through_to_handoff():
    async def dispatcher(_key, _args):
        return {
            "summary": "ok",
            "artifact": {"id": "art-1", "type": "text/markdown"},
            "artifacts": [{"id": "art-2", "type": "image/png"}],
            "artifactPayload": {
                "identifier": "art-3",
                "title": "Workbook",
                "type": "application/vnd.stimulir.workbook+json",
                "content": "{}",
            },
            "cards": [
                {
                    "type": "worker_dispatch_progress",
                    "payload": {
                        "workerType": "Financial Model Workbook",
                        "artifactPayload": {
                            "identifier": "art-3",
                            "title": "Workbook",
                            "type": "application/vnd.stimulir.workbook+json",
                            "content": "{}",
                        },
                    },
                },
                {
                    "type": "worker_dispatch_progress",
                    "payload": {
                        "workerType": "Financial Model Workbook",
                        "artifactPayload": {
                            "identifier": "queued-art",
                            "title": "Queued artifact",
                            "type": "application/vnd.stimulir.workbook+json",
                            "content": "",
                        },
                    },
                },
                {"type": "ext-app", "payload": {"appId": "review"}},
            ],
        }

    spawner = CapabilitiesGatewaySpawner(dispatcher=dispatcher)
    handoff = await spawner.spawn(task=_task(), session_id="s1", attempt=1)
    assert {"id": "art-1", "type": "text/markdown"} in handoff.artifacts
    assert {"id": "art-2", "type": "image/png"} in handoff.artifacts
    assert {
        "identifier": "art-3",
        "title": "Workbook",
        "type": "application/vnd.stimulir.workbook+json",
        "content": "{}",
    } in handoff.artifacts
    assert sum(1 for a in handoff.artifacts if a.get("identifier") == "art-3") == 1
    assert not any(a.get("type") == "worker_dispatch_progress" for a in handoff.artifacts)
    assert not any(a.get("identifier") == "queued-art" for a in handoff.artifacts)
    assert not any(a.get("type") == "ext-app" for a in handoff.artifacts)


@pytest.mark.asyncio
async def test_spawn_carries_nested_growth_worker_evidence_for_choreo_waiter():
    async def dispatcher(_key, _args):
        return {
            "success": True,
            "data": {
                "result": {
                    "task_id": "11111111-1111-1111-1111-111111111111",
                    "task_ids": ["11111111-1111-1111-1111-111111111111"],
                    "skill_id": "growth.content_chain.v1",
                    "topic": "Adaptive intelligence",
                }
            },
            "cards": [
                {
                    "type": "worker_dispatch_progress",
                    "payload": {
                        "workerType": "Content Skill Graph",
                        "taskId": "11111111-1111-1111-1111-111111111111",
                    },
                }
            ],
        }

    spawner = CapabilitiesGatewaySpawner(dispatcher=dispatcher)
    handoff = await spawner.spawn(
        task=_task(capability="generate_growth_content_chain"),
        session_id="s1",
        attempt=1,
    )

    assert handoff.evidence["capability"] == "generate_growth_content_chain"
    assert handoff.evidence["taskId"] == "11111111-1111-1111-1111-111111111111"
    assert handoff.evidence["taskIds"] == ["11111111-1111-1111-1111-111111111111"]
    assert handoff.evidence["skillId"] == "growth.content_chain.v1"
    assert handoff.evidence["topic"] == "Adaptive intelligence"
    assert handoff.evidence["cards"][0]["type"] == "worker_dispatch_progress"


# --------------------------- failure paths ---------------------------


@pytest.mark.asyncio
async def test_spawn_raises_spawner_error_on_explicit_failure():
    async def dispatcher(_key, _args):
        return {
            "success": False,
            "error": "rate_limited",
            "errorCode": "RATE_LIMITED",
        }

    spawner = CapabilitiesGatewaySpawner(dispatcher=dispatcher)
    with pytest.raises(SpawnerError) as excinfo:
        await spawner.spawn(task=_task(), session_id="s1", attempt=1)
    assert excinfo.value.error_type == "RATE_LIMITED"
    assert "rate_limited" in excinfo.value.error_text


@pytest.mark.asyncio
async def test_spawn_raises_spawner_error_when_dispatcher_raises():
    async def dispatcher(_key, _args):
        raise RuntimeError("connection reset")

    spawner = CapabilitiesGatewaySpawner(dispatcher=dispatcher)
    with pytest.raises(SpawnerError) as excinfo:
        await spawner.spawn(task=_task(), session_id="s1", attempt=1)
    assert excinfo.value.error_type == "RuntimeError"
    assert "connection reset" in excinfo.value.error_text


@pytest.mark.asyncio
async def test_spawn_raises_when_dispatcher_returns_non_dict():
    async def dispatcher(_key, _args):
        return "raw text"  # type: ignore[return-value]

    spawner = CapabilitiesGatewaySpawner(dispatcher=dispatcher)
    with pytest.raises(SpawnerError) as excinfo:
        await spawner.spawn(task=_task(), session_id="s1", attempt=1)
    assert excinfo.value.error_type == "BadDispatcherShape"


@pytest.mark.asyncio
async def test_spawn_raises_when_task_has_no_capability():
    async def dispatcher(_key, _args):
        return {"success": True}

    spawner = CapabilitiesGatewaySpawner(dispatcher=dispatcher)
    task = _task(capability=None)
    with pytest.raises(SpawnerError) as excinfo:
        await spawner.spawn(task=task, session_id="s1", attempt=1)
    assert excinfo.value.error_type == "MissingCapability"


# --------------------------- end-to-end via run_plan ---------------------------


@pytest.mark.asyncio
async def test_capabilities_spawner_drives_a_two_task_plan():
    """Plan with two capability-backed workers; dispatcher returns
    different shapes per call. End state: both succeed, handoffs carry
    capability metadata in evidence."""
    call_log: list[str] = []

    async def dispatcher(capability_key, _args):
        call_log.append(capability_key)
        if capability_key == "run_legal_contract_review":
            return {
                "success": True,
                "summary": "review complete",
                "chainId": "ch-1",
            }
        return {
            "success": True,
            "summary": "compliance complete",
            "chainId": "ch-2",
        }

    spawner = CapabilitiesGatewaySpawner(dispatcher=dispatcher)
    plan = Plan(
        session_id="s1",
        business_profile_id="11111111-1111-1111-1111-111111111111",
        root_slug="legal-review",
        goal="g",
        tasks=[
            Task(
                name="contract-review",
                type=TaskType.WORKER,
                scoped_goal="x",
                capability="run_legal_contract_review",
            ),
            Task(
                name="compliance-check",
                type=TaskType.WORKER,
                scoped_goal="y",
                capability="run_legal_compliance_check",
                depends_on=["contract-review"],
            ),
        ],
    )

    result = await run_plan(plan, spawner)
    assert call_log == ["run_legal_contract_review", "run_legal_compliance_check"]
    assert result.statuses["contract-review"] is TaskRunStatus.SUCCESS
    assert result.statuses["compliance-check"] is TaskRunStatus.SUCCESS
    assert result.handoffs["contract-review"].evidence["chainId"] == "ch-1"
    assert result.handoffs["compliance-check"].evidence["chainId"] == "ch-2"
