"""Tests for Growth worker Choreo dispatch helpers."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest

from app.services.choreo_orchestrate import (
    TaskType,
    build_growth_worker_plan,
    dispatch_growth_worker,
)


_BP_ID = UUID("11111111-1111-1111-1111-111111111111")


def test_build_growth_worker_plan_routes_content_chain_to_internal_capability():
    plan = build_growth_worker_plan(
        worker_key="content_chain",
        business_profile_id=_BP_ID,
        session_id="chat-growth-1",
        args={
            "topic": "Adaptive intelligence",
            "platforms": ["x", "linkedin"],
            "_choreo_attempt": 9,
        },
    )

    assert plan.session_id == "chat-growth-1"
    assert plan.business_profile_id == str(_BP_ID)
    assert plan.root_slug.startswith("growth-content-chain-adaptive-intelligence")
    assert "Content Skill Graph" in plan.summary

    assert [task.name for task in plan.tasks] == ["dispatch-content-chain", "collect-content-chain"]
    task = plan.task("dispatch-content-chain")
    assert task.type is TaskType.WORKER
    assert task.capability == "generate_growth_content_chain"
    assert task.args == {"topic": "Adaptive intelligence", "platforms": ["x", "linkedin"]}
    assert "Choreo handoff card" in task.acceptance[1]
    wait_task = plan.task("collect-content-chain")
    assert wait_task.type is TaskType.VERIFIER
    assert wait_task.capability == "await_growth_worker_task"
    assert wait_task.depends_on == ["dispatch-content-chain"]
    assert wait_task.verifies == "dispatch-content-chain"


def test_build_growth_worker_plan_routes_radar_search_to_internal_capability():
    plan = build_growth_worker_plan(
        worker_key="demand_radar_search",
        business_profile_id=_BP_ID,
        session_id="chat-growth-2",
        args={"platform": "reddit", "keywords": ["month end close"]},
    )

    task = plan.task("dispatch-demand-radar-search")
    assert task.capability == "run_growth_radar_search"
    assert "month end close" in plan.summary


@pytest.mark.asyncio
async def test_dispatch_growth_worker_publishes_and_returns_id():
    expected = uuid4()
    fake_publish = AsyncMock(return_value=expected)

    with patch("app.services.choreo_orchestrate.growth_dispatch.publish_plan", new=fake_publish):
        result = await dispatch_growth_worker(
            worker_key="company_research",
            business_profile_id=_BP_ID,
            session_id="chat-growth-3",
            args={"query": "AI finance ops companies"},
        )

    assert result["plan_id"] == str(expected)
    assert result["worker_key"] == "company_research"
    assert "Company research" in result["summary"]
    fake_publish.assert_awaited_once()


def test_choreo_growth_capabilities_registered_in_gateway():
    from app.services.capabilities_gateway import CAPABILITY_HANDLERS, CAPABILITY_REGISTRY

    for key in (
        "run_choreo_growth_radar",
        "run_choreo_growth_radar_search",
        "run_choreo_growth_research",
        "run_choreo_growth_content_chain",
        "run_choreo_growth_experiment",
    ):
        assert key in CAPABILITY_REGISTRY
        assert key in CAPABILITY_HANDLERS
        definition = CAPABILITY_REGISTRY[key]
        assert "growth_ops" in definition.domains
        assert definition.ext_app_supported is True
    assert "await_growth_worker_task" in CAPABILITY_REGISTRY
    assert "await_growth_worker_task" in CAPABILITY_HANDLERS


@pytest.mark.asyncio
async def test_handle_run_choreo_growth_content_chain_publishes_and_emits():
    from app.services.capabilities_gateway import _handle_run_choreo_growth_content_chain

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
            "root_slug": "growth-content-chain-adaptive-intelligence",
            "summary": "Content Skill Graph dispatch for Adaptive intelligence",
            "worker_key": "content_chain",
        }
    )

    fake_authorized_scope = MagicMock()
    fake_authorized_scope.business_profile_id = _BP_ID

    with patch(
        "app.services.choreo_orchestrate.dispatch_growth_worker",
        new=fake_dispatch,
    ), patch(
        "app.services.choreo_runtime.choreo",
        fake_choreo,
        create=True,
    ):
        result = await _handle_run_choreo_growth_content_chain(
            args={"topic": "Adaptive intelligence"},
            scope={"chatSessionId": "chat-growth-99"},
            authorized_scope=fake_authorized_scope,
            invocation=None,
        )

    assert result["success"] is True
    assert result["planId"] == str(expected)
    assert result["data"]["result"]["plan_id"] == str(expected)
    fake_dispatch.assert_awaited_once()
    assert fake_dispatch.await_args.kwargs["worker_key"] == "content_chain"
    assert fake_dispatch.await_args.kwargs["session_id"] == "chat-growth-99"
    assert captured["name"] == "choreo_orchestrate.plan_published"
    assert captured["data"] == {"plan_id": str(expected)}
    assert captured["idempotency_key"] == f"choreo_orchestrate:{expected}"

    card = result["cards"][0]
    assert card["type"] == "choreo_orchestrate_plan"
    assert "expectedArtifact" not in card["payload"]


@pytest.mark.asyncio
async def test_await_growth_worker_task_refreshes_polled_task_rows():
    from app.services import capabilities_gateway as gateway

    task_id = uuid4()
    artifact_id = uuid4()
    statements = []

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def scalars(self):
            return self

        def all(self):
            return self._rows

    async def execute(statement):
        statements.append(statement)
        status = "running" if len(statements) == 1 else "completed"
        return _Result([
            SimpleNamespace(
                id=task_id,
                status=status,
                artifact_id=artifact_id,
                last_error=None,
            )
        ])

    db = AsyncMock()
    db.execute.side_effect = execute
    db.commit = AsyncMock()
    authorized_scope = SimpleNamespace(business_profile_id=_BP_ID)

    with patch.object(
        gateway.growth_api,
        "_mark_stale_growth_worker_task_if_needed",
        new=AsyncMock(return_value=False),
    ), patch.object(
        gateway,
        "_growth_worker_runtime_card_for_task",
        new=AsyncMock(return_value={"type": "growth_content_chain", "payload": {}}),
    ), patch.object(
        gateway.asyncio,
        "sleep",
        new=AsyncMock(),
    ):
        result = await gateway._handle_await_growth_worker_task(
            db=db,
            args={
                "waitTimeoutSeconds": 5,
                "_choreo_verified_handoffs": [
                    {"evidence": {"taskId": str(task_id)}}
                ],
            },
            authorized_scope=authorized_scope,
        )

    assert result["success"] is True
    assert result["data"]["result"]["task_ids"] == [str(task_id)]
    assert result["data"]["result"]["artifact_ids"] == [str(artifact_id)]
    assert len(statements) == 2
    assert all(
        statement.get_execution_options().get("populate_existing") is True
        for statement in statements
    )
