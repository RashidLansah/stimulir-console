from datetime import datetime
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import AsyncMock

import pytest

from app.models.task import TaskStatus, TaskType
from app.services import bookkeeper_worker as bw


class _SessionCtx:
    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, exc_type, exc, tb):
        return False


def _make_task(extracted_data: dict | None = None):
    return SimpleNamespace(
        id=uuid4(),
        status=TaskStatus.LEASED.value,
        task_type=TaskType.BOOKKEEPING.value,
        lease_id=uuid4(),
        leased_by="bookkeeper-worker",
        leased_at=datetime.utcnow(),
        lease_expires_at=datetime.utcnow(),
        completed_at=None,
        extracted_data=extracted_data or {},
    )


def _make_session(task):
    return SimpleNamespace(
        execute=AsyncMock(return_value=SimpleNamespace(scalar_one_or_none=lambda: task)),
        commit=AsyncMock(),
    )


@pytest.mark.asyncio
async def test_complete_task_restores_original_type_and_sets_approved(monkeypatch):
    task = _make_task({"original_task_type": TaskType.RECONCILIATION.value})
    session = _make_session(task)
    monkeypatch.setattr(bw, "get_async_session", lambda: _SessionCtx(session))

    await bw._complete_task(
        str(task.id),
        result={"reconciled": True, "method": "match"},
        recording={"url": "https://recording.example/test.mp4", "duration": 13.2},
    )

    assert task.status == TaskStatus.APPROVED.value
    assert task.task_type == TaskType.RECONCILIATION.value
    assert task.lease_id is None
    assert task.leased_by is None
    assert task.leased_at is None
    assert task.lease_expires_at is None
    assert task.extracted_data["bookkeeper_success"] is True
    assert task.extracted_data["bookkeeper_terminal_state"] == "approved_reconciliation"
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_complete_task_falls_back_to_reconciliation_when_original_missing(monkeypatch):
    task = _make_task({})
    session = _make_session(task)
    monkeypatch.setattr(bw, "get_async_session", lambda: _SessionCtx(session))

    await bw._complete_task(
        str(task.id),
        result={"reconciled": True},
        recording={"url": None, "duration": None},
    )

    assert task.status == TaskStatus.APPROVED.value
    assert task.task_type == TaskType.RECONCILIATION.value


@pytest.mark.asyncio
async def test_complete_task_never_leaves_successful_task_as_bookkeeping(monkeypatch):
    task = _make_task({"original_task_type": TaskType.BOOKKEEPING.value})
    session = _make_session(task)
    monkeypatch.setattr(bw, "get_async_session", lambda: _SessionCtx(session))

    await bw._complete_task(
        str(task.id),
        result={"reconciled": True},
        recording={"url": None, "duration": None},
    )

    assert task.status == TaskStatus.APPROVED.value
    assert task.task_type != TaskType.BOOKKEEPING.value


@pytest.mark.asyncio
async def test_complete_task_accepts_browser_verification_completion_gate(monkeypatch):
    task = _make_task(
        {
            "original_task_type": TaskType.RECONCILIATION.value,
            "bookkeeper_takeover_storage_state": {"cookies": [{"name": "sid", "value": "1"}], "origins": []},
            "bookkeeper_takeover_storage_state_at": datetime.utcnow().isoformat(),
        }
    )
    session = _make_session(task)
    monkeypatch.setattr(bw, "get_async_session", lambda: _SessionCtx(session))

    await bw._complete_task(
        str(task.id),
        result={
            "reconciled": True,
            "completion_gate": "browser_verification",
            "completion_gate_reason": "browser_agent_confirmed_reconciled",
            "bookkeeper_auth_handoff_source": "storage_state",
        },
        recording={"url": None, "duration": None},
    )

    assert task.status == TaskStatus.APPROVED.value
    assert task.extracted_data["bookkeeper_completion_gate"] == "browser_verification"
    assert task.extracted_data["bookkeeper_completion_gate_reason"] == "browser_agent_confirmed_reconciled"
    assert task.extracted_data["bookkeeper_result"]["bookkeeper_auth_handoff_source"] == "storage_state"
    assert "bookkeeper_takeover_storage_state" not in task.extracted_data
