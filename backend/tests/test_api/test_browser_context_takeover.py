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
from app.api.v1 import worker as worker_api
from app.models.browser_context import BrowserContextRequestStatus
from app.api.v1.worker import ExecutionDetailResponse


class _ScalarResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


class _Scalars:
    def __init__(self, values):
        self._values = values

    def all(self):
        return self._values


class _ScalarListResult:
    def __init__(self, values):
        self._values = values

    def scalars(self):
        return _Scalars(self._values)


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
    monkeypatch.setattr(browser_context.settings, "AGENT_AUTH_SERVICE_URL", "")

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
    existing_agent_auth_session_id = str(uuid4())
    context_request = SimpleNamespace(
        id=request_id,
        business_profile_id=uuid4(),
        task_id=uuid4(),
        status=BrowserContextRequestStatus.NEEDS_REAUTH.value,
        expires_at=datetime.utcnow() + timedelta(minutes=5),
        decline_reason="manual_takeover_in_progress",
        context_metadata={
            "takeover_session_id": existing_session_id,
            "agent_auth_session_id": existing_agent_auth_session_id,
            "managed_auth_provider": "xero",
        },
    )

    db = AsyncMock()
    db.execute = AsyncMock(return_value=_ScalarResult(context_request))
    db.get = AsyncMock(return_value=None)
    db.commit = AsyncMock()

    class _StatusResponse:
        status_code = 200

        def json(self):
            return {"provider": "xero"}

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def get(self, _url):
            return _StatusResponse()

    monkeypatch.setattr(browser_context.rbac, "get_user_role_in_profile", AsyncMock(return_value="admin"))
    monkeypatch.setattr(browser_context.settings, "AGENT_AUTH_SERVICE_URL", "http://agent-auth-service:8888")
    monkeypatch.setattr(browser_context.httpx, "AsyncClient", _FakeAsyncClient)

    response = await browser_context.start_takeover(request_id, db=db, current_user={"id": str(uuid4())})

    assert response.status == BrowserContextRequestStatus.NEEDS_REAUTH.value
    assert response.takeover_session_id == existing_session_id
    assert response.agent_auth_session_id == existing_agent_auth_session_id
    db.commit.assert_not_called()


@pytest.mark.asyncio
async def test_takeover_start_mobile_returns_direct_novnc_url(monkeypatch):
    request_id = uuid4()
    agent_auth_session_id = str(uuid4())
    business_profile_id = uuid4()
    context_request = SimpleNamespace(
        id=request_id,
        business_profile_id=business_profile_id,
        task_id=uuid4(),
        domains=[".xero.com"],
        status=BrowserContextRequestStatus.PENDING.value,
        expires_at=datetime.utcnow() + timedelta(minutes=5),
        decline_reason=None,
        context_metadata={},
    )

    db = AsyncMock()
    db.execute = AsyncMock(side_effect=[_ScalarResult(context_request), _ScalarResult(None)])
    db.get = AsyncMock(return_value=None)
    db.commit = AsyncMock()

    class _CreateResponse:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {
                "session_id": agent_auth_session_id,
                "viewer_url": f"http://agent-auth-service:8888/sessions/{agent_auth_session_id}",
            }

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, _url, json=None):
            return _CreateResponse()

    monkeypatch.setattr(browser_context.rbac, "get_user_role_in_profile", AsyncMock(return_value="admin"))
    monkeypatch.setattr(browser_context.settings, "AGENT_AUTH_SERVICE_URL", "http://agent-auth-service:8888")
    monkeypatch.setattr(browser_context.settings, "AGENT_AUTH_PUBLIC_URL", "https://api.stimulir.com:8893")
    monkeypatch.setattr(browser_context.settings, "AGENT_AUTH_NOVNC_PUBLIC_PORT", 6083)
    monkeypatch.setattr(browser_context.httpx, "AsyncClient", _FakeAsyncClient)

    response = await browser_context.start_takeover(
        request_id,
        x_stimulir_client_platform="mobile",
        db=db,
        current_user={"id": str(uuid4())},
    )

    assert response.agent_auth_session_id == agent_auth_session_id
    assert response.viewer_url == f"https://api.stimulir.com:8893/sessions/{agent_auth_session_id}"
    assert (
        response.viewer_url_mobile
        == "https://api.stimulir.com:6083/vnc.html?autoconnect=true&reconnect=true&resize=remote&path=websockify&host=api.stimulir.com&port=6083"
    )


@pytest.mark.asyncio
async def test_direct_push_merges_provider_cookie_scope(monkeypatch):
    business_profile_id = uuid4()
    stored_context = SimpleNamespace(
        business_profile_id=business_profile_id,
        cookies=[
            {"name": "xero_sid", "value": "x1", "domain": ".xero.com", "path": "/", "sameSite": "Lax"},
            {"name": "SID", "value": "old", "domain": ".google.com", "path": "/", "sameSite": "Lax"},
        ],
        domains=[".xero.com"],
        user_agent="UA/old",
        updated_at=datetime.utcnow() - timedelta(minutes=2),
        updated_by=uuid4(),
        refresh_requested=True,
        refresh_requested_at=datetime.utcnow() - timedelta(minutes=2),
        refresh_reason="stale_context",
        refresh_domains=[".google.com"],
    )

    db = AsyncMock()
    db.execute = AsyncMock(return_value=_ScalarResult(stored_context))
    db.commit = AsyncMock()
    db.add = AsyncMock()

    monkeypatch.setattr(
        browser_context,
        "_resolve_required_business_profile_id",
        AsyncMock(return_value=business_profile_id),
    )
    monkeypatch.setattr(browser_context.rbac, "get_user_role_in_profile", AsyncMock(return_value="admin"))

    response = await browser_context.push_cookies_direct(
        browser_context.DirectPushCookiesRequest(
            cookies=[{"name": "SID", "value": "new", "domain": ".google.com", "path": "/", "sameSite": "no_restriction"}],
            domains=[".google.com"],
            provider="google",
            user_agent="UA/new",
        ),
        request=SimpleNamespace(),
        business_profile_id=business_profile_id,
        x_business_profile_id=None,
        db=db,
        current_user={"id": str(uuid4())},
    )

    cookie_by_key = {
        (cookie.get("name"), cookie.get("domain"), cookie.get("path")): cookie
        for cookie in stored_context.cookies
    }
    assert ("xero_sid", ".xero.com", "/") in cookie_by_key
    assert cookie_by_key[("SID", ".google.com", "/")]["value"] == "new"
    assert ".xero.com" in stored_context.domains
    assert ".google.com" in stored_context.domains
    assert "mail.google.com" in stored_context.domains
    assert response.success is True
    assert response.cookie_count == 1
    db.add.assert_not_called()
    db.commit.assert_awaited_once()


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
async def test_takeover_complete_google_probe_failure_soft_fails_and_resumes(monkeypatch):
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
        extracted_data={"agent_auth_session_id": "sess-google-soft-fail"},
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
            if url.endswith("/sessions/sess-google-soft-fail/complete"):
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
                raise RuntimeError("HTTP 400 Unsupported provider")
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
    assert context_request.context_metadata.get("probe_gate_soft_fail") is True
    assert "Unsupported provider" in (context_request.context_metadata.get("probe_gate_error") or "")
    assert task.extracted_data.get("research_auth_handoff_source") == "storage_state"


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
        tags=["needs_reauth", "auto_matched"],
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
    assert task.tags == ["auto_matched"]


@pytest.mark.asyncio
async def test_resume_research_takeover_increments_enqueue_seq(monkeypatch):
    task = SimpleNamespace(
        id=uuid4(),
        task_type="bank_transaction",
        status="needs_context",
        business_profile_id=uuid4(),
        attempt_count=1,
        max_attempts=3,
        extracted_data={
            "reauth_handoff_required": True,
            "research_enqueue_seq": 2,
            "blocked_reason": "login_wall",
        },
        lease_id=uuid4(),
        leased_by="choreo-worker",
        leased_at=datetime.utcnow(),
        lease_expires_at=datetime.utcnow() + timedelta(minutes=5),
    )

    monkeypatch.setattr(browser_context.settings, "CHOREO_ENABLED", True)
    event = await browser_context._resume_task_from_takeover(task, db=AsyncMock())

    assert task.status == "leased"
    assert task.extracted_data["reauth_handoff_required"] is False
    assert task.extracted_data["auth_state"] == "authenticated"
    assert task.extracted_data["research_enqueue_seq"] == 3
    assert event is not None
    assert event["kind"] == "research"
    assert event["enqueue_seq"] == 3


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
        audit_mode_preference="retro_video",
        audit_mode_effective="timeline",
        audit_fallback_applied=True,
        audit_fallback_reason="Retro video unavailable for this task",
        audit_videos=[],
        audit_domain="finance",
    )

    assert model.auth_policy == "session_only"
    assert model.auth_probe_final_url == "https://login.xero.com/"
    assert model.auth_profile_state == "blocked"
    assert model.completion_gate == "browser_verification"
    assert model.bookkeeper_auth_handoff_source == "storage_state"
    assert model.research_auth_handoff_source == "storage_state"
    assert model.audit_mode_preference == "retro_video"
    assert model.audit_mode_effective == "timeline"
    assert model.audit_fallback_applied is True


@pytest.mark.asyncio
async def test_execution_detail_groups_ingestion_and_research_worker_flows(monkeypatch):
    task_id = uuid4()
    business_profile_id = uuid4()
    now = datetime.utcnow()

    task = SimpleNamespace(
        id=task_id,
        task_type="bank_transaction",
        summary="Reconcile payment",
        status="leased",
        execution_mode="browser",
        confidence_score=65.0,
        extracted_data={"browser_context_request_id": str(uuid4())},
        execution_timeline=None,
        source_task_id=None,
        session_recording_url=None,
        session_recording_duration=None,
        leased_at=now,
        leased_by="choreo-worker",
        attempt_count=1,
        business_profile_id=business_profile_id,
        lease_id=uuid4(),
        executor_type=None,
        audit_mode_preference="timeline",
    )
    latest_fork = SimpleNamespace(
        id=uuid4(),
        created_by="choreo-worker",
        created_at=now,
    )
    events = [
        SimpleNamespace(
            event_type=worker_api.ds.DurableSessionEventTypes.TASK_LEASED,
            created_at=now,
            seq=1,
            idempotency_key="leased",
            payload={"description": "Task leased"},
        ),
        SimpleNamespace(
            event_type=worker_api.ds.DurableSessionEventTypes.STEP_COMPLETED,
            created_at=now + timedelta(seconds=1),
            seq=2,
            idempotency_key="ingestion-step",
            payload={
                "step_name": "ingestion",
                "result": {"status": "no_match", "invoice_found": False, "skip_research": False},
                "description": "Ingestion completed",
            },
        ),
        SimpleNamespace(
            event_type=worker_api.ds.DurableSessionEventTypes.CONFIDENCE_COMPUTED,
            created_at=now + timedelta(seconds=2),
            seq=3,
            idempotency_key="ingestion-confidence",
            payload={"source": "ingestion_agent", "confidence": 0.65},
        ),
        SimpleNamespace(
            event_type=worker_api.ds.DurableSessionEventTypes.STEP_STARTED,
            created_at=now + timedelta(seconds=3),
            seq=4,
            idempotency_key="research-step",
            payload={"description": "browser-research"},
        ),
    ]

    db = AsyncMock()
    db.execute = AsyncMock(
        side_effect=[
            _ScalarResult(task),  # load task
            _ScalarResult(latest_fork),  # latest durable fork
            _ScalarListResult(events),  # durable events
            _ScalarResult(now + timedelta(seconds=3)),  # last durable event timestamp
        ]
    )

    monkeypatch.setattr(worker_api.rbac, "get_user_role_in_profile", AsyncMock(return_value="owner"))
    monkeypatch.setattr(worker_api.settings, "LIVE_VIEW_ENABLED", False)

    response = await worker_api.get_execution_detail(
        task_id,
        db=db,
        current_user={"id": str(uuid4())},
    )

    sections_by_worker = {section.worker: section for section in response.worker_flows}
    assert "ingestion_worker" in sections_by_worker
    assert "research_worker" in sections_by_worker
    assert any(
        "ingestion" in str(step.get("label", "")).lower()
        for step in sections_by_worker["ingestion_worker"].flow_steps
    )


@pytest.mark.asyncio
async def test_execution_detail_sanitizes_bookkeeper_model_output_and_milestones(monkeypatch):
    task_id = uuid4()
    business_profile_id = uuid4()
    now = datetime.utcnow()
    attempts = [
        {
            "attempt": 1,
            "timestamp": now.isoformat(),
            "history": [
                {
                    "type": "action",
                    "timestamp": (now + timedelta(seconds=1)).isoformat(),
                    "description": "model_output=AgentOutput(thinking=\"I should inspect the next row\")",
                },
                {
                    "type": "navigate",
                    "timestamp": (now + timedelta(seconds=2)).isoformat(),
                    "description": "Navigated to https://go.xero.com/app!BANKREC",
                },
                {
                    "type": "action",
                    "timestamp": (now + timedelta(seconds=3)).isoformat(),
                    "description": "Found statement line and selected matching transaction",
                },
                {
                    "type": "click",
                    "timestamp": (now + timedelta(seconds=4)).isoformat(),
                    "description": "Clicked role=button \"Reconcile\"",
                },
            ],
            "research_completed_at": (now + timedelta(seconds=5)).isoformat(),
        }
    ]
    task = SimpleNamespace(
        id=task_id,
        task_type="bookkeeping",
        summary="Bookkeeping execution",
        status="approved",
        execution_mode="browser",
        confidence_score=92.0,
        extracted_data={
            "browserExecution": {"attempts": attempts},
            "bookkeeper_success": True,
            "bookkeeper_completion_gate": "browser_verification",
            "browser_context_request_id": str(uuid4()),
        },
        execution_timeline=None,
        source_task_id=None,
        session_recording_url=None,
        session_recording_duration=None,
        leased_at=now,
        leased_by="bookkeeper-worker",
        attempt_count=1,
        business_profile_id=business_profile_id,
        lease_id=uuid4(),
        executor_type=None,
        audit_mode_preference="timeline",
    )
    latest_fork = SimpleNamespace(
        id=uuid4(),
        created_by="bookkeeper-worker",
        created_at=now,
    )

    db = AsyncMock()
    db.execute = AsyncMock(
        side_effect=[
            _ScalarResult(task),  # load task
            _ScalarResult(latest_fork),  # latest fork lookup
            _ScalarResult(now + timedelta(seconds=5)),  # last durable event timestamp
        ]
    )

    monkeypatch.setattr(worker_api.rbac, "get_user_role_in_profile", AsyncMock(return_value="owner"))
    monkeypatch.setattr(worker_api.settings, "LIVE_VIEW_ENABLED", False)

    response = await worker_api.get_execution_detail(
        task_id,
        db=db,
        current_user={"id": str(uuid4())},
    )

    sections_by_worker = {section.worker: section for section in response.worker_flows}
    assert "bookkeeper_worker" in sections_by_worker
    labels = [str(step.get("label", "")) for step in sections_by_worker["bookkeeper_worker"].flow_steps]
    assert any("Opened bank reconciliation workspace" in label for label in labels)
    assert all("model_output=AgentOutput" not in label for label in labels)
    milestone_labels = [str(step.get("label", "")) for step in response.customer_flow_steps]
    assert milestone_labels and milestone_labels[0] == "Bookkeeper started"
