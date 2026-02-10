from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
import sys
import types

if "supabase" not in sys.modules:
    supabase_stub = types.ModuleType("supabase")
    supabase_stub.create_client = lambda *args, **kwargs: None
    supabase_stub.Client = object
    sys.modules["supabase"] = supabase_stub

from app.api.v1 import browser_context
from app.models.browser_context import BrowserContextRequestStatus


class _ScalarResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


@pytest.mark.asyncio
async def test_takeover_start_sets_waiting_state(monkeypatch):
    request_id = uuid4()
    context_request = SimpleNamespace(
        id=request_id,
        business_profile_id=uuid4(),
        task_id=uuid4(),
        status=BrowserContextRequestStatus.PENDING.value,
        expires_at=datetime.utcnow() + timedelta(minutes=5),
        decline_reason=None,
        context_metadata={},
    )
    task = SimpleNamespace(
        id=context_request.task_id,
        extracted_data={},
        status="bookkeeping",
        lease_id=uuid4(),
        leased_by="bookkeeper-worker",
        leased_at=datetime.utcnow(),
        lease_expires_at=datetime.utcnow() + timedelta(minutes=5),
    )

    db = AsyncMock()
    db.execute = AsyncMock(return_value=_ScalarResult(context_request))
    db.get = AsyncMock(return_value=task)
    db.commit = AsyncMock()

    monkeypatch.setattr(browser_context.rbac, "get_user_role_in_profile", AsyncMock(return_value="admin"))

    response = await browser_context.start_takeover(request_id, db=db, current_user={"id": str(uuid4())})

    assert response.status == BrowserContextRequestStatus.NEEDS_REAUTH.value
    assert context_request.status == BrowserContextRequestStatus.NEEDS_REAUTH.value
    assert task.status == "needs_human"
    assert task.extracted_data["reauth_handoff_required"] is True


@pytest.mark.asyncio
async def test_takeover_complete_persists_context_and_resumes(monkeypatch):
    request_id = uuid4()
    context_request = SimpleNamespace(
        id=request_id,
        business_profile_id=uuid4(),
        task_id=uuid4(),
        status=BrowserContextRequestStatus.NEEDS_REAUTH.value,
        expires_at=datetime.utcnow() + timedelta(minutes=5),
        provided_at=None,
        decline_reason="manual_takeover_in_progress",
        context_metadata={},
    )
    task = SimpleNamespace(
        id=context_request.task_id,
        extracted_data={},
        status="needs_human",
        task_type="bookkeeping",
        business_profile_id=context_request.business_profile_id,
        lease_id=None,
        leased_by=None,
        leased_at=None,
        lease_expires_at=None,
    )

    db = AsyncMock()
    db.execute = AsyncMock(return_value=_ScalarResult(context_request))
    db.get = AsyncMock(return_value=task)
    db.commit = AsyncMock()

    monkeypatch.setattr(browser_context.rbac, "get_user_role_in_profile", AsyncMock(return_value="admin"))
    resume_mock = AsyncMock()
    monkeypatch.setattr(browser_context, "_resume_task_from_takeover", resume_mock)

    payload = browser_context.TakeoverCompleteRequest(context_metadata={"source": "manual"})
    response = await browser_context.complete_takeover(request_id, payload, db=db, current_user={"id": str(uuid4())})

    assert response.resumed is True
    assert context_request.status == BrowserContextRequestStatus.PROVIDED.value
    assert context_request.context_metadata["source"] == "manual"
    resume_mock.assert_awaited_once()


def test_worker_execution_includes_additive_auth_fields():
    model = browser_context.TakeoverStartResponse(
        request_id=uuid4(),
        takeover_session_id="session-1",
        status="needs_reauth",
        expires_at=datetime.utcnow(),
    )

    assert model.status == "needs_reauth"
    assert model.takeover_session_id == "session-1"
