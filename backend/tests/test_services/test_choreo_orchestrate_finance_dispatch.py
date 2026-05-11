"""Tests for the finance_ops Choreo dispatch helpers."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest

from app.services.choreo_orchestrate import (
    TaskType,
    build_financial_modeling_plan,
    dispatch_financial_modeling,
)


_BP_ID = UUID("11111111-1111-1111-1111-111111111111")


def test_build_plan_emits_worker_routing_to_existing_capability():
    plan = build_financial_modeling_plan(
        business_profile_id=_BP_ID,
        session_id="chat-7",
        args={
            "title": "Series A model",
            "currency": "USD",
            "timelineMonths": 36,
            "assumptions": {"arr": 1_200_000},
        },
    )
    assert plan.session_id == "chat-7"
    assert plan.business_profile_id == str(_BP_ID)
    assert "Series A model" in plan.goal
    assert plan.root_slug.startswith("finance-model-")

    names = [t.name for t in plan.tasks]
    assert names == ["build-workbook", "verify-workbook"]

    worker = plan.task("build-workbook")
    assert worker.type is TaskType.WORKER
    assert worker.capability == "generate_financial_model_workbook"
    assert "Series A model" in worker.scoped_goal
    assert "36 months" in worker.scoped_goal
    assert "USD" in worker.scoped_goal
    assert worker.args["assumptions"] == {"arr": 1_200_000}

    verifier = plan.task("verify-workbook")
    assert verifier.type is TaskType.VERIFIER
    assert verifier.verifies == "build-workbook"
    assert "build-workbook" in verifier.depends_on
    assert "Verdict: live-ui-verified" in verifier.scoped_goal
    assert "live-doc-verified" not in verifier.scoped_goal


def test_build_plan_clamps_timeline_months_into_valid_range():
    plan_low = build_financial_modeling_plan(
        business_profile_id=_BP_ID,
        session_id="s",
        args={"title": "X", "timelineMonths": 0},
    )
    assert "1 months" in plan_low.task("build-workbook").scoped_goal

    plan_high = build_financial_modeling_plan(
        business_profile_id=_BP_ID,
        session_id="s",
        args={"title": "X", "timelineMonths": 999},
    )
    assert "60 months" in plan_high.task("build-workbook").scoped_goal


def test_build_plan_does_not_invent_currency_or_timeline_when_missing():
    plan = build_financial_modeling_plan(
        business_profile_id=_BP_ID,
        session_id="s",
        args={"title": "X"},
    )
    worker = plan.task("build-workbook")
    assert "GBP" not in worker.scoped_goal
    assert "12 months" not in worker.scoped_goal
    assert "Currency matches the explicit user/source assumptions" in worker.acceptance
    assert "Timeline matches the explicit user/source assumptions" in worker.acceptance


@pytest.mark.asyncio
async def test_dispatch_financial_modeling_publishes_and_returns_id():
    expected = uuid4()

    fake_publish = AsyncMock(return_value=expected)
    with patch(
        "app.services.choreo_orchestrate.finance_dispatch.publish_plan",
        new=fake_publish,
    ):
        result = await dispatch_financial_modeling(
            business_profile_id=_BP_ID,
            session_id="chat-7",
            args={"title": "Series A model"},
        )

    assert result["plan_id"] == str(expected)
    assert "Series A model" in result["summary"]
    fake_publish.assert_awaited_once()


# --------------------------- Gateway integration ---------------------------


def test_choreo_finance_capability_registered_in_gateway():
    from app.services.capabilities_gateway import (
        CAPABILITY_HANDLERS,
        CAPABILITY_REGISTRY,
    )

    key = "run_choreo_financial_model_workbook"
    assert key in CAPABILITY_REGISTRY
    assert key in CAPABILITY_HANDLERS
    definition = CAPABILITY_REGISTRY[key]
    assert "finance_ops" in definition.domains
    assert definition.kind == "action"


@pytest.mark.asyncio
async def test_handle_run_choreo_financial_model_workbook_publishes_and_emits():
    from app.services.capabilities_gateway import _handle_run_choreo_financial_model_workbook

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
            "root_slug": "finance-model-x",
            "summary": "Financial model build for X",
        }
    )

    fake_authorized_scope = MagicMock()
    fake_authorized_scope.business_profile_id = _BP_ID

    with patch(
        "app.services.choreo_orchestrate.dispatch_financial_modeling",
        new=fake_dispatch,
    ), patch(
        "app.services.choreo_runtime.choreo",
        fake_choreo,
        create=True,
    ):
        result = await _handle_run_choreo_financial_model_workbook(
            args={"title": "X", "currency": "GBP"},
            scope={"chatSessionId": "chat-99"},
            authorized_scope=fake_authorized_scope,
            invocation=None,
        )

    assert result["success"] is True
    assert result["planId"] == str(expected)
    fake_dispatch.assert_awaited_once()
    assert captured["name"] == "choreo_orchestrate.plan_published"
    assert captured["data"] == {"plan_id": str(expected)}
    assert captured["idempotency_key"] == f"choreo_orchestrate:{expected}"
    card = result["cards"][0]
    assert card["type"] == "choreo_orchestrate_plan"
    assert card["payload"]["expectedArtifact"] == {
        "identifier": f"choreo-plan-{expected}:workbook",
        "title": "X",
        "type": "application/vnd.stimulir.workbook+json",
        "content": "",
    }


@pytest.mark.asyncio
async def test_choreo_finance_handler_resolves_source_prompt_from_scope():
    """sourcePromptRef:'latest_user_message' should be resolved against
    the scope's chat history before the plan is published. Existing
    finance flows rely on this resolution; the choreo wrapper must
    preserve it."""
    from app.services.capabilities_gateway import (
        _handle_run_choreo_financial_model_workbook,
    )

    expected = uuid4()
    captured_args: dict = {}

    async def fake_dispatch(*, business_profile_id, session_id, args):
        captured_args.update(args)
        return {"plan_id": str(expected), "root_slug": "x", "summary": "x"}

    fake_choreo = MagicMock()

    async def fake_send(name, data, idempotency_key=None):
        return None

    fake_choreo.send = fake_send

    fake_authorized_scope = MagicMock()
    fake_authorized_scope.business_profile_id = _BP_ID

    with patch(
        "app.services.choreo_orchestrate.dispatch_financial_modeling",
        new=fake_dispatch,
    ), patch(
        "app.services.capabilities_gateway._resolve_source_prompt",
        return_value="resolved prompt content",
    ), patch(
        "app.services.choreo_runtime.choreo",
        fake_choreo,
        create=True,
    ):
        await _handle_run_choreo_financial_model_workbook(
            args={"title": "X", "sourcePromptRef": "latest_user_message"},
            scope={"chatSessionId": "chat-99"},
            authorized_scope=fake_authorized_scope,
            invocation=None,
        )

    assert captured_args["sourcePrompt"] == "resolved prompt content"
