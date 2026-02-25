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
    assert context_request.context_metadata.get("takeover_session_id")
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
    resume_mock = AsyncMock(return_value=None)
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


@pytest.mark.asyncio
async def test_takeover_complete_uses_task_fallback_agent_auth_session(monkeypatch):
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
        extracted_data={"agent_auth_session_id": "sess-fallback"},
        status="needs_context",
        task_type="bookkeeping",
        business_profile_id=context_request.business_profile_id,
        lease_id=None,
        leased_by=None,
        leased_at=None,
        lease_expires_at=None,
    )

    class _FakeHttpResponse:
        def __init__(self, payload):
            self._payload = payload
            self.content = b"{}"

        def raise_for_status(self):
            return None

        def json(self):
            return self._payload

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, json=None):
            if url.endswith("/sessions/sess-fallback/complete"):
                return _FakeHttpResponse(
                    {
                        "authenticated": True,
                        "storage_state": {
                            "cookies": [{"name": "sid", "value": "1", "domain": ".xero.com", "path": "/"}],
                            "origins": [],
                        },
                    }
                )
            if url.endswith("/probe-auth"):
                return _FakeHttpResponse(
                    {
                        "authenticated": True,
                        "final_url": "https://go.xero.com/app/dashboard",
                    }
                )
            raise AssertionError(f"Unexpected URL: {url}")

    db = AsyncMock()
    db.execute = AsyncMock(side_effect=[_ScalarResult(context_request), _ScalarResult(None)])
    db.get = AsyncMock(return_value=task)
    db.commit = AsyncMock()
    db.add = lambda _obj: None

    monkeypatch.setattr(browser_context.rbac, "get_user_role_in_profile", AsyncMock(return_value="admin"))
    monkeypatch.setattr(browser_context, "_emit_task_durable_event", AsyncMock(return_value=None))
    monkeypatch.setattr(browser_context, "_resume_task_from_takeover", AsyncMock(return_value=None))
    monkeypatch.setattr(browser_context, "_has_fresh_stored_context", AsyncMock(return_value=False))
    monkeypatch.setattr(browser_context.settings, "AGENT_AUTH_SERVICE_URL", "http://agent-auth-service:8888")
    monkeypatch.setattr(browser_context.settings, "BOOKKEEPER_BROWSER_SERVICE_URL", "http://bookkeeper-browser-service:8888")
    monkeypatch.setattr(browser_context.httpx, "AsyncClient", _FakeAsyncClient)

    response = await browser_context.complete_takeover(
        request_id,
        browser_context.TakeoverCompleteRequest(context_metadata={}),
        db=db,
        current_user={"id": str(uuid4())},
    )

    assert response.resumed is True
    assert context_request.status == BrowserContextRequestStatus.PROVIDED.value
    assert context_request.context_metadata.get("context_refreshed") is True
    assert task.extracted_data.get("bookkeeper_auth_handoff_source") == "storage_state"


@pytest.mark.asyncio
async def test_takeover_complete_persists_google_storage_state_for_research(monkeypatch):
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
        domains=[".google.com", "mail.google.com"],
    )
    task = SimpleNamespace(
        id=context_request.task_id,
        extracted_data={"agent_auth_session_id": "sess-google"},
        status="needs_context",
        task_type="bank_transaction",
        business_profile_id=context_request.business_profile_id,
        lease_id=None,
        leased_by=None,
        leased_at=None,
        lease_expires_at=None,
    )

    class _FakeHttpResponse:
        def __init__(self, payload):
            self._payload = payload
            self.content = b"{}"

        def raise_for_status(self):
            return None

        def json(self):
            return self._payload

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, json=None):
            if url.endswith("/sessions/sess-google/complete"):
                return _FakeHttpResponse(
                    {
                        "authenticated": True,
                        "storage_state": {
                            "cookies": [{"name": "sid", "value": "1", "domain": ".google.com", "path": "/"}],
                            "origins": [{"origin": "https://mail.google.com", "localStorage": []}],
                        },
                    }
                )
            if url.endswith("/probe-auth"):
                return _FakeHttpResponse(
                    {
                        "authenticated": True,
                        "final_url": "https://mail.google.com/mail/u/0/#inbox",
                    }
                )
            raise AssertionError(f"Unexpected URL: {url}")

    db = AsyncMock()
    db.execute = AsyncMock(side_effect=[_ScalarResult(context_request), _ScalarResult(None)])
    db.get = AsyncMock(return_value=task)
    db.commit = AsyncMock()
    db.add = lambda _obj: None

    monkeypatch.setattr(browser_context.rbac, "get_user_role_in_profile", AsyncMock(return_value="admin"))
    monkeypatch.setattr(browser_context, "_emit_task_durable_event", AsyncMock(return_value=None))
    monkeypatch.setattr(browser_context, "_resume_task_from_takeover", AsyncMock(return_value=None))
    monkeypatch.setattr(browser_context, "_has_fresh_stored_context", AsyncMock(return_value=False))
    monkeypatch.setattr(browser_context.settings, "AGENT_AUTH_SERVICE_URL", "http://agent-auth-service:8888")
    monkeypatch.setattr(browser_context.settings, "RESEARCH_BROWSER_SERVICE_URL", "http://research-browser-service:8888")
    monkeypatch.setattr(browser_context.httpx, "AsyncClient", _FakeAsyncClient)

    response = await browser_context.complete_takeover(
        request_id,
        browser_context.TakeoverCompleteRequest(context_metadata={}),
        db=db,
        current_user={"id": str(uuid4())},
    )

    assert response.resumed is True
    assert context_request.status == BrowserContextRequestStatus.PROVIDED.value
    assert context_request.context_metadata.get("context_refreshed") is True
    assert context_request.context_metadata.get("managed_auth_provider") == "google"
    assert task.extracted_data.get("research_auth_handoff_source") == "storage_state"
    assert isinstance(task.extracted_data.get("research_takeover_storage_state"), dict)
    assert "bookkeeper_takeover_storage_state" not in task.extracted_data


@pytest.mark.asyncio
async def test_resume_clears_stale_needs_context_reason(monkeypatch):
    task = SimpleNamespace(
        id=uuid4(),
        task_type="bookkeeping",
        status="needs_context",
        business_profile_id=uuid4(),
        attempt_count=2,
        max_attempts=6,
        extracted_data={
            "reauth_handoff_required": True,
            "needs_context_reason": "Session refresh required",
            "blocked_reason": "login_wall",
            "auth_blocked": True,
            "reauth_required": True,
        },
        lease_id=uuid4(),
        leased_by="bookkeeper-worker",
        leased_at=datetime.utcnow(),
        lease_expires_at=datetime.utcnow() + timedelta(minutes=5),
    )

    monkeypatch.setattr(browser_context.settings, "CHOREO_ENABLED", False)
    event = await browser_context._resume_task_from_takeover(task, db=AsyncMock())

    assert event is None
    assert task.extracted_data["reauth_handoff_required"] is False
    assert task.extracted_data["auth_state"] == "authenticated"
    assert "needs_context_reason" not in task.extracted_data
    assert "blocked_reason" not in task.extracted_data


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
        completion_gate="browser_verification",
        bookkeeper_auth_handoff_source="storage_state",
        research_auth_handoff_source="storage_state",
    )

    assert model.auth_policy == "session_only"
    assert model.auth_probe_final_url == "https://login.xero.com/"
    assert model.auth_profile_state == "blocked"
    assert model.completion_gate == "browser_verification"
    assert model.bookkeeper_auth_handoff_source == "storage_state"
    assert model.research_auth_handoff_source == "storage_state"
