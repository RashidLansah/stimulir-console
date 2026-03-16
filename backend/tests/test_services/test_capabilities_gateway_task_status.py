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
