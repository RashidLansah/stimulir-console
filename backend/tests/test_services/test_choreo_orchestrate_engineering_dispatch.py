"""Tests for Engineering code-runtime Choreo dispatch helpers."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest

from app.services.choreo_orchestrate import (
    TaskType,
    build_engineering_task_plan,
    dispatch_engineering_task,
)


_BP_ID = UUID("11111111-1111-1111-1111-111111111111")


def test_build_engineering_task_plan_uses_agent_os_pi_worker_loop():
    plan = build_engineering_task_plan(
        business_profile_id=_BP_ID,
        session_id="chat-engineering-1",
        args={
            "taskPrompt": "Create a smoke file and read it back.",
            "contextSnapshot": {"chat_mode": "workspace"},
            "_choreo_attempt": 2,
        },
    )

    assert plan.session_id == "chat-engineering-1"
    assert plan.business_profile_id == str(_BP_ID)
    assert plan.root_slug.startswith("engineering-create-a-smoke-file")
    assert [task.name for task in plan.tasks] == [
        "prepare-runtime",
        "implement-with-pi",
        "collect-implementation",
        "verify-work",
        "sync-back",
    ]

    prepare = plan.task("prepare-runtime")
    assert prepare.type is TaskType.WORKER
    assert prepare.capability == "prepare_engineering_code_runtime"
    assert "_choreo_attempt" not in prepare.args

    implement = plan.task("implement-with-pi")
    assert implement.type is TaskType.WORKER
    assert implement.capability == "run_engineering_code_runtime_task"
    assert implement.depends_on == ["prepare-runtime"]
    assert "No direct HybrIE fallback was used" in implement.acceptance

    collect = plan.task("collect-implementation")
    assert collect.type is TaskType.VERIFIER
    assert collect.capability == "collect_engineering_code_runtime_result"
    assert collect.verifies == "implement-with-pi"

    verify = plan.task("verify-work")
    assert verify.type is TaskType.VERIFIER
    assert verify.capability == "verify_engineering_code_runtime_result"
    assert verify.depends_on == ["collect-implementation"]

    sync = plan.task("sync-back")
    assert sync.type is TaskType.VERIFIER
    assert sync.capability == "sync_engineering_code_runtime_result"
    assert sync.depends_on == ["verify-work"]


@pytest.mark.asyncio
async def test_dispatch_engineering_task_publishes_and_returns_id():
    expected = uuid4()
    fake_publish = AsyncMock(return_value=expected)

    with patch("app.services.choreo_orchestrate.engineering_dispatch.publish_plan", new=fake_publish):
        result = await dispatch_engineering_task(
            business_profile_id=_BP_ID,
            session_id="chat-engineering-2",
            args={"taskPrompt": "Run tests and summarize failures."},
        )

    assert result["plan_id"] == str(expected)
    assert result["root_slug"].startswith("engineering-run-tests")
    assert "Engineering code-runtime task" in result["summary"]
    fake_publish.assert_awaited_once()


@pytest.mark.asyncio
async def test_engineering_runtime_handoff_preserves_verifier_evidence():
    from app.services.choreo_orchestrate import CapabilitiesGatewaySpawner

    plan = build_engineering_task_plan(
        business_profile_id=_BP_ID,
        session_id="chat-engineering-3",
        args={"taskPrompt": "Create a smoke file."},
    )

    async def dispatcher(capability_key: str, args: dict):
        assert capability_key == "run_engineering_code_runtime_task"
        assert args["_choreo_task_name"] == "implement-with-pi"
        return {
            "success": True,
            "summary": "Created smoke file",
            "developerSessionId": "chat-engineering-3:scratch:schema:choreo-wsscratch-v1",
            "actionId": "action-1",
            "assistantText": "Agent OS Pi UI smoke test",
            "terminal": {"stopReason": "end_turn"},
            "toolCalls": [{"type": "tool_call_start", "tool": "write"}],
            "repo": None,
            "cwd": "/workspace",
            "workspaceMode": "scratch",
        }

    handoff = await CapabilitiesGatewaySpawner(dispatcher=dispatcher).spawn(
        task=plan.task("implement-with-pi"),
        session_id=plan.session_id,
        attempt=1,
    )

    assert handoff.summary == "Created smoke file"
    assert handoff.evidence["developerSessionId"].startswith("chat-engineering-3:")
    assert handoff.evidence["assistantText"] == "Agent OS Pi UI smoke test"
    assert handoff.evidence["terminal"] == {"stopReason": "end_turn"}
    assert handoff.evidence["toolCalls"][0]["tool"] == "write"
    assert handoff.evidence["workspaceMode"] == "scratch"


def test_choreo_engineering_capabilities_registered_in_gateway():
    from app.services.capabilities_gateway import CAPABILITY_HANDLERS, CAPABILITY_REGISTRY, list_capability_definitions

    public_key = "run_choreo_engineering_task"
    assert public_key in CAPABILITY_REGISTRY
    assert public_key in CAPABILITY_HANDLERS
    assert CAPABILITY_REGISTRY[public_key].ext_app_supported is True

    internal_keys = {
        "prepare_engineering_code_runtime",
        "run_engineering_code_runtime_task",
        "collect_engineering_code_runtime_result",
        "verify_engineering_code_runtime_result",
        "sync_engineering_code_runtime_result",
    }
    for key in internal_keys:
        assert key in CAPABILITY_REGISTRY
        assert key in CAPABILITY_HANDLERS

    visible = {
        definition.key
        for definition in list_capability_definitions(
            scope={"opsDomain": "engineering_ops"},
            current_user={"id": str(uuid4()), "is_superadmin": False},
        )
    }
    assert public_key in visible
    assert not internal_keys.intersection(visible)


@pytest.mark.asyncio
async def test_handle_run_choreo_engineering_task_publishes_and_emits():
    from app.services.capabilities_gateway import _handle_run_choreo_engineering_task

    expected = uuid4()
    captured: dict = {}

    fake_choreo = MagicMock()

    async def fake_send(name, data, idempotency_key=None):
        captured["name"] = name
        captured["data"] = data
        captured["idempotency_key"] = idempotency_key

    fake_choreo.send = fake_send
    fake_dispatch = AsyncMock(
        return_value={
            "plan_id": str(expected),
            "root_slug": "engineering-create-smoke-file",
            "summary": "Engineering code-runtime task for create smoke file",
        }
    )

    fake_authorized_scope = MagicMock()
    fake_authorized_scope.business_profile_id = _BP_ID

    with patch(
        "app.services.choreo_orchestrate.dispatch_engineering_task",
        new=fake_dispatch,
    ), patch(
        "app.services.choreo_runtime.choreo",
        fake_choreo,
        create=True,
    ):
        result = await _handle_run_choreo_engineering_task(
            args={"taskPrompt": "Create a smoke file"},
            scope={"chatSessionId": "chat-engineering-99"},
            current_user={"id": str(uuid4())},
            authorized_scope=fake_authorized_scope,
            invocation=None,
        )

    assert result["success"] is True
    assert result["planId"] == str(expected)
    fake_dispatch.assert_awaited_once()
    assert fake_dispatch.await_args.kwargs["session_id"] == "chat-engineering-99"
    assert captured["name"] == "choreo_orchestrate.plan_published"
    assert captured["data"] == {"plan_id": str(expected)}
    assert captured["idempotency_key"] == f"choreo_orchestrate:{expected}"
    card = result["cards"][0]
    assert card["type"] == "choreo_orchestrate_plan"
    assert card["payload"]["planId"] == str(expected)
