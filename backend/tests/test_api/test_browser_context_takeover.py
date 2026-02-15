from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import sys
import types
from fastapi import HTTPException

if "supabase" not in sys.modules:
    supabase_stub = types.ModuleType("supabase")
    supabase_stub.create_client = lambda *args, **kwargs: None
    supabase_stub.Client = object
    sys.modules["supabase"] = supabase_stub

from app.api.v1 import browser_context
from app.models.browser_context import BrowserContextRequestStatus
from app.api.v1.worker import ExecutionDetailResponse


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
    assert task.status == "needs_context"
    assert task.extracted_data["reauth_handoff_required"] is True


@pytest.mark.asyncio
async def test_takeover_start_idempotent(monkeypatch):
    request_id = uuid4()
    existing_session_id = str(uuid4())
    context_request = SimpleNamespace(
        id=request_id,
        business_profile_id=uuid4(),
        task_id=uuid4(),
        status=BrowserContextRequestStatus.NEEDS_REAUTH.value,
        expires_at=datetime.utcnow() + timedelta(minutes=5),
        decline_reason="manual_takeover_in_progress",
        context_metadata={"takeover_session_id": existing_session_id},
    )

    db = AsyncMock()
    db.execute = AsyncMock(return_value=_ScalarResult(context_request))
    db.get = AsyncMock(return_value=None)
    db.commit = AsyncMock()

    monkeypatch.setattr(browser_context.rbac, "get_user_role_in_profile", AsyncMock(return_value="admin"))

    response = await browser_context.start_takeover(request_id, db=db, current_user={"id": str(uuid4())})

    assert response.status == BrowserContextRequestStatus.NEEDS_REAUTH.value
    assert response.takeover_session_id == existing_session_id
    db.commit.assert_not_called()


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
        encrypted_context={},
    )
    task = SimpleNamespace(
        id=context_request.task_id,
        extracted_data={},
        status="needs_context",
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
    monkeypatch.setattr(browser_context, "_has_fresh_stored_context", AsyncMock(return_value=True))

    payload = browser_context.TakeoverCompleteRequest(context_metadata={"source": "manual"})
    response = await browser_context.complete_takeover(request_id, payload, db=db, current_user={"id": str(uuid4())})

    assert response.resumed is True
    assert context_request.status == BrowserContextRequestStatus.PROVIDED.value
    assert context_request.context_metadata["source"] == "manual"
    resume_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_takeover_complete_requires_fresh_context(monkeypatch):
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
        encrypted_context={},
    )

    db = AsyncMock()
    db.execute = AsyncMock(return_value=_ScalarResult(context_request))
    db.get = AsyncMock(return_value=None)
    db.commit = AsyncMock()

    monkeypatch.setattr(browser_context.rbac, "get_user_role_in_profile", AsyncMock(return_value="admin"))
    monkeypatch.setattr(browser_context, "_has_fresh_stored_context", AsyncMock(return_value=False))

    with pytest.raises(HTTPException) as exc_info:
        await browser_context.complete_takeover(
            request_id,
            browser_context.TakeoverCompleteRequest(context_metadata={}),
            db=db,
            current_user={"id": str(uuid4())},
        )

    assert exc_info.value.status_code == 400
    assert "Fresh browser context not detected" in str(exc_info.value.detail)


def test_worker_execution_includes_additive_auth_fields():
    model = ExecutionDetailResponse(
        task_id=str(uuid4()),
        task_type="bookkeeping",
        summary="Bookkeeper execution",
        status="needs_context",
        confidence_score=75.0,
        is_executing=False,
        attempt_count=1,
        timeline=[],
        auth_state="unauthenticated",
        reauth_handoff_required=True,
        blocked_reason="login_wall",
        auth_policy="session_only",
        auth_probe_final_url="https://login.xero.com/",
        auth_probe_at=datetime.utcnow().isoformat(),
        auth_profile_state="blocked",
        reauth_requested_at=datetime.utcnow().isoformat(),
    )

    assert model.auth_policy == "session_only"
    assert model.auth_probe_final_url == "https://login.xero.com/"
    assert model.auth_profile_state == "blocked"
    # New additive bookkeeper completion diagnostics should have safe defaults.
    assert model.completion_gate == "none"
    assert model.bookkeeper_evidence is None
