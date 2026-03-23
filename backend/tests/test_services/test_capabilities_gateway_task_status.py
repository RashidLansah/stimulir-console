from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4
import importlib
import sys
import types

import pytest

from app.models.task import Task, TaskStatus


class _FakePosthogClient:
    def __init__(self, *args, **kwargs):
        pass

    def shutdown(self):
        return None


class _FakePosthogContext:
    def __enter__(self):
        return None

    def __exit__(self, exc_type, exc, tb):
        return False


sys.modules.setdefault(
    "posthog",
    types.SimpleNamespace(
        Posthog=_FakePosthogClient,
        new_context=lambda: _FakePosthogContext(),
        identify_context=lambda *args, **kwargs: None,
    ),
)
cg = importlib.import_module("app.services.capabilities_gateway")


def _make_task() -> Task:
    task = Task(
        id=uuid4(),
        task_type="reconciliation",
        summary="Review: Anthropic, PBC - GBP 90.0",
        status=TaskStatus.PENDING.value,
        confidence_score=75.0,
        extracted_data={},
        business_profile_id=uuid4(),
    )
    task.created_at = datetime.utcnow()
    return task


@pytest.mark.asyncio
async def test_handle_approve_task_delegates_to_tasks_api(monkeypatch):
    task = _make_task()
    db = AsyncMock()
    current_user = {"id": str(uuid4()), "email": "user@example.com"}

    monkeypatch.setattr(cg, "_get_task_in_scope", AsyncMock(return_value=task))

    updated_task = _make_task()
    updated_task.id = task.id
    updated_task.summary = task.summary
    updated_task.business_profile_id = task.business_profile_id
    updated_task.status = TaskStatus.BOOKKEEPING.value
    update_mock = AsyncMock(return_value=updated_task)
    monkeypatch.setattr(cg.tasks_api, "update_task", update_mock)

    result = await cg._handle_approve_task(
        db=db,
        args={"taskId": str(task.id)},
        current_user=current_user,
        authorized_scope=SimpleNamespace(business_profile_id=task.business_profile_id),
    )

    assert result["success"] is True
    assert result["data"]["task"]["status"] == TaskStatus.BOOKKEEPING.value
    update_mock.assert_awaited_once()
    kwargs = update_mock.await_args.kwargs
    assert kwargs["task_id"] == task.id
    assert kwargs["db"] is db
    assert kwargs["current_user"] == current_user
    assert kwargs["task_update"].status == TaskStatus.APPROVED.value
    assert kwargs["task_update"].verified_at is not None


@pytest.mark.asyncio
async def test_handle_reject_task_delegates_to_tasks_api(monkeypatch):
    task = _make_task()
    db = AsyncMock()
    current_user = {"id": str(uuid4()), "email": "user@example.com"}

    monkeypatch.setattr(cg, "_get_task_in_scope", AsyncMock(return_value=task))

    updated_task = _make_task()
    updated_task.id = task.id
    updated_task.summary = task.summary
    updated_task.business_profile_id = task.business_profile_id
    updated_task.status = TaskStatus.REJECTED.value
    update_mock = AsyncMock(return_value=updated_task)
    monkeypatch.setattr(cg.tasks_api, "update_task", update_mock)

    result = await cg._handle_reject_task(
        db=db,
        args={"taskId": str(task.id)},
        current_user=current_user,
        authorized_scope=SimpleNamespace(business_profile_id=task.business_profile_id),
    )

    assert result["success"] is True
    assert result["data"]["task"]["status"] == TaskStatus.REJECTED.value
    update_mock.assert_awaited_once()
    kwargs = update_mock.await_args.kwargs
    assert kwargs["task_id"] == task.id
    assert kwargs["db"] is db
    assert kwargs["current_user"] == current_user
    assert kwargs["task_update"].status == TaskStatus.REJECTED.value
    assert kwargs["task_update"].verified_at is not None


def test_enrich_result_cards_adds_embedded_runtime_metadata():
    invocation_id = uuid4()
    invocation = SimpleNamespace(id=invocation_id, ui_state={})

    result = cg._enrich_result_cards(
        {
            "success": True,
            "cards": [
                {
                    "cardId": f"integration:xero:{invocation_id}",
                    "type": "integration_connect",
                    "status": "in_progress",
                    "title": "Connect Xero",
                    "payload": {
                        "provider": "xero",
                        "authUrl": "https://example.test/oauth",
                        "businessProfileId": "bp-123",
                    },
                }
            ],
        },
        invocation=invocation,
        ui_state={},
    )

    card = result["cards"][0]
    assert card["version"] == 2
    assert card["status"] == "awaiting_external"
    assert card["instanceId"] == f"{invocation_id}:{card['cardId']}"
    assert card["actions"][0]["eventType"] == "resume"
    assert any(section["id"] == "connection-form" for section in card["sections"])


def test_result_has_pending_cards_treats_awaiting_external_as_pending():
    assert cg._result_has_pending_cards(
        {
            "cards": [
                {
                    "cardId": "integration:1",
                    "type": "integration_connect",
                    "status": "awaiting_external",
                    "title": "Connect",
                    "payload": {},
                }
            ]
        }
    ) is True


@pytest.mark.asyncio
async def test_handle_set_onboarding_goal_returns_ext_app_card(monkeypatch):
    invocation_id = uuid4()

    update_mock = AsyncMock(return_value=None)
    monkeypatch.setattr(cg, "_persist_user_metadata", update_mock)

    result = await cg._handle_set_onboarding_goal(
        args={"goal": "chase_invoices"},
        current_user={"id": str(uuid4())},
        invocation=SimpleNamespace(id=invocation_id),
    )

    assert result["success"] is True
    assert result["data"]["goal"] == "chase_invoices"
    assert result["cards"][0]["type"] == "onboarding_goal_select"
    update_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_handle_get_first_task_launcher_returns_suggestions():
    invocation_id = uuid4()

    result = await cg._handle_get_first_task_launcher(
        args={"goal": "reporting_insights"},
        invocation=SimpleNamespace(id=invocation_id),
    )

    assert result["success"] is True
    assert result["cards"][0]["type"] == "first_task_launcher"
    suggestions = result["data"]["suggestions"]
    assert len(suggestions) == 3
    assert any(item["label"] == "Build a reporting summary" for item in suggestions)


@pytest.mark.asyncio
async def test_handle_get_subscription_nudge_returns_limit_notice_when_limit_reached():
    invocation_id = uuid4()

    result = await cg._handle_get_subscription_nudge(
        args={"tier": "free", "usageRemaining": 0, "limitReached": True},
        invocation=SimpleNamespace(id=invocation_id),
    )

    assert result["success"] is True
    assert result["cards"][0]["type"] == "usage_limit_notice"
    assert result["data"]["limitReached"] is True


@pytest.mark.asyncio
async def test_handle_ui_event_persists_ext_app_draft_state():
    invocation_id = uuid4()
    invocation = SimpleNamespace(
        id=invocation_id,
        status="running",
        completed_at=None,
        error=None,
        result={
            "success": True,
            "cards": [
                {
                    "cardId": "integration:xero",
                    "type": "integration_connect",
                    "status": "in_progress",
                    "title": "Connect Xero",
                    "payload": {
                        "provider": "xero",
                        "authUrl": "https://example.test/oauth",
                    },
                }
            ],
        },
        ui_state={},
        step_number=0,
    )
    db = AsyncMock()
    db.execute.return_value = SimpleNamespace(scalar_one_or_none=lambda: invocation)

    _, result = await cg.handle_ui_event(
        db=db,
        current_user={"id": str(uuid4())},
        invocation_id=invocation_id,
        event_type="change",
        card_id="integration:xero",
        action_id="field:provider",
        instance_id=f"{invocation_id}:integration:xero",
        payload={"fieldId": "provider", "value": "xero"},
    )

    draft_state = invocation.ui_state["ext_apps"]["integration:xero"]
    assert draft_state["values"]["provider"] == "xero"
    card = result["cards"][0]
    assert card["payload"]["draftValues"]["provider"] == "xero"
    assert card["serverState"]["lastActionId"] == "field:provider"
