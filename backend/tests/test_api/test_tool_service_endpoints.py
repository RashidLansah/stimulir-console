from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import deps
from app.core.database import get_db

TEST_USER_ID = "11111111-1111-1111-1111-111111111111"
TEST_BP_ID = "22222222-2222-2222-2222-222222222222"


class _FakeResponse:
    def __init__(self, payload: Any, status_code: int = 200):
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("error", request=None, response=None)  # type: ignore[arg-type]

    def json(self) -> Any:
        return self._payload

    @property
    def text(self) -> str:
        return str(self._payload)


class _FakeAsyncClient:
    def __init__(self, expected: list[tuple[str, str]], responses: dict[tuple[str, str], Any]):
        self._expected = expected
        self._responses = responses

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def post(self, url: str, **kwargs):
        assert self._expected, f"Unexpected POST to {url}"
        method, expected_url = self._expected.pop(0)
        assert method == "POST"
        assert url == expected_url
        payload, status = self._responses[(method, url)]
        return _FakeResponse(payload, status_code=status)

    async def get(self, url: str, **kwargs):
        assert self._expected, f"Unexpected GET to {url}"
        method, expected_url = self._expected.pop(0)
        assert method == "GET"
        assert url == expected_url
        payload, status = self._responses[(method, url)]
        return _FakeResponse(payload, status_code=status)


def _fake_user() -> dict:
    return {"id": TEST_USER_ID, "email": "test@example.com", "is_superadmin": False}


def _scope_for_test(bp_id: str = TEST_BP_ID) -> SimpleNamespace:
    return SimpleNamespace(business_profile_id=UUID(bp_id), profile=None)


def _internal_media_app(module, fake_db: AsyncMock | None = None) -> FastAPI:
    app = FastAPI()
    app.include_router(module.router, prefix="/api/v1/internal/media")

    async def _fake_db():
        yield fake_db or AsyncMock()

    app.dependency_overrides[get_db] = _fake_db
    return app


def test_internal_media_upload_requires_internal_key(monkeypatch):
    from app.api.v1 import internal_media

    # Configure at least one tool key.
    monkeypatch.setattr(internal_media.settings, "MAILCLI_INTERNAL_API_KEY", "tool-key")
    monkeypatch.setattr(internal_media.settings, "ACCOUNTINGCLI_INTERNAL_API_KEY", "")
    monkeypatch.setattr(internal_media.settings, "DOCCLI_INTERNAL_API_KEY", "")

    # Stub storage upload.
    monkeypatch.setattr(
        internal_media.supabase_storage_service,
        "upload_generic",
        AsyncMock(return_value="https://example.com/file"),
    )

    app = _internal_media_app(internal_media)

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/internal/media/upload",
            headers={"X-Internal-API-Key": "wrong"},
            files={"file": ("x.txt", b"hello", "text/plain")},
            data={"business_profile_id": "bp-1", "provider": "mailcli"},
        )
        assert resp.status_code == 401

        resp = client.post(
            "/api/v1/internal/media/upload",
            headers={"X-Internal-API-Key": "tool-key"},
            files={"file": ("x.txt", b"hello", "text/plain")},
            data={"business_profile_id": "bp-1", "provider": "mailcli"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["url"] == "https://example.com/file"
        assert body["business_profile_id"] == "bp-1"
        assert body["document_id"] is None

    app.dependency_overrides.clear()


def test_internal_media_upload_allows_doccli_without_key(monkeypatch):
    from app.api.v1 import internal_media

    monkeypatch.setattr(internal_media.settings, "MAILCLI_INTERNAL_API_KEY", "mail-key")
    monkeypatch.setattr(internal_media.settings, "ACCOUNTINGCLI_INTERNAL_API_KEY", "acc-key")
    monkeypatch.setattr(internal_media.settings, "DOCCLI_INTERNAL_API_KEY", "")
    monkeypatch.setattr(
        internal_media.supabase_storage_service,
        "upload_generic",
        AsyncMock(return_value="https://example.com/doc"),
    )

    app = _internal_media_app(internal_media)

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/internal/media/upload",
            files={"file": ("statement.csv", b"csv", "text/csv")},
            data={"business_profile_id": "bp-1", "provider": "doccli"},
        )
        assert resp.status_code == 200
        assert resp.json()["url"] == "https://example.com/doc"
        assert resp.json()["document_id"] is None

    app.dependency_overrides.clear()


def test_internal_media_upload_allows_mailcli_without_key(monkeypatch):
    from app.api.v1 import internal_media

    monkeypatch.setattr(internal_media.settings, "MAILCLI_INTERNAL_API_KEY", "")
    monkeypatch.setattr(internal_media.settings, "ACCOUNTINGCLI_INTERNAL_API_KEY", "acc-key")
    monkeypatch.setattr(internal_media.settings, "DOCCLI_INTERNAL_API_KEY", "")
    monkeypatch.setattr(
        internal_media.supabase_storage_service,
        "upload_generic",
        AsyncMock(return_value="https://example.com/mail"),
    )

    app = _internal_media_app(internal_media)

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/internal/media/upload",
            files={"file": ("invoice.pdf", b"pdf", "application/pdf")},
            data={"business_profile_id": "bp-1", "provider": "mailcli"},
        )
        assert resp.status_code == 200
        assert resp.json()["url"] == "https://example.com/mail"
        assert resp.json()["document_id"] is None

    app.dependency_overrides.clear()


def test_internal_media_upload_persists_document_id_for_valid_profile(monkeypatch):
    from app.api.v1 import internal_media

    fake_db = AsyncMock()
    fake_doc = SimpleNamespace(id=UUID("33333333-3333-3333-3333-333333333333"))

    monkeypatch.setattr(internal_media.settings, "MAILCLI_INTERNAL_API_KEY", "tool-key")
    monkeypatch.setattr(internal_media.settings, "ACCOUNTINGCLI_INTERNAL_API_KEY", "")
    monkeypatch.setattr(internal_media.settings, "DOCCLI_INTERNAL_API_KEY", "")
    monkeypatch.setattr(
        internal_media.supabase_storage_service,
        "upload_generic",
        AsyncMock(return_value="https://example.com/file"),
    )
    create_doc = AsyncMock(return_value=fake_doc)
    monkeypatch.setattr(internal_media, "create_finance_document", create_doc)

    app = _internal_media_app(internal_media, fake_db=fake_db)

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/internal/media/upload",
            headers={"X-Internal-API-Key": "tool-key"},
            files={"file": ("x.txt", b"hello", "text/plain")},
            data={
                "business_profile_id": "22222222-2222-2222-2222-222222222222",
                "provider": "mailcli",
                "metadata_json": "{\"document_kind\":\"bank_statement_output_json\"}",
            },
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["document_id"] == "33333333-3333-3333-3333-333333333333"
    assert fake_db.commit.await_count == 1
    args, _ = create_doc.await_args
    inp = args[1]
    assert inp.storage_key.startswith(
        "tool-artifacts/22222222-2222-2222-2222-222222222222/mailcli/"
    )
    assert inp.storage_key.endswith("_x.txt")
    assert inp.document_kind == "bank_statement_output_json"

    app.dependency_overrides.clear()


def test_tool_mail_authorize_url_proxies(monkeypatch):
    from app.api.v1 import tool_mail

    monkeypatch.setattr(tool_mail.settings, "MAILCLI_URL", "http://mailcli:8000")
    monkeypatch.setattr(tool_mail.settings, "MAILCLI_INTERNAL_API_KEY", "mail-key")
    monkeypatch.setattr(tool_mail, "resolve_authorized_business_scope", AsyncMock(return_value=_scope_for_test()))
    monkeypatch.setattr(tool_mail, "_assert_mail_provider_access", AsyncMock(return_value=None))

    expected = [("POST", "http://mailcli:8000/internal/oauth/gmail/authorize-url")]
    responses = {
        ("POST", "http://mailcli:8000/internal/oauth/gmail/authorize-url"): ({"authorize_url": "ok"}, 200)
    }

    def _fake_ctor(*args, **kwargs):
        return _FakeAsyncClient(expected=expected.copy(), responses=responses.copy())

    monkeypatch.setattr(httpx, "AsyncClient", _fake_ctor)

    app = FastAPI()
    app.dependency_overrides[deps.get_current_user] = _fake_user
    app.include_router(tool_mail.router, prefix="/api/v1/tool-mail")

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/tool-mail/oauth/gmail/authorize-url",
            headers={"Authorization": "Bearer test"},
            json={"business_profile_id": TEST_BP_ID, "referrer_url": "http://x"},
        )
        assert resp.status_code == 200
        assert resp.json()["authorize_url"] == "ok"

    app.dependency_overrides.clear()


def test_tool_mail_oauth_status_returns_connected_for_current_user_owner(monkeypatch):
    from app.api.v1 import tool_mail

    monkeypatch.setattr(tool_mail, "resolve_authorized_business_scope", AsyncMock(return_value=_scope_for_test()))
    monkeypatch.setattr(tool_mail, "_assert_mail_provider_access", AsyncMock(return_value=None))
    monkeypatch.setattr(
        tool_mail,
        "_mailcli_get",
        AsyncMock(
            return_value={
                "status": "connected",
                "connected_email": "owner@example.com",
                "owner_user_id": TEST_USER_ID,
                "owner_email": "owner@example.com",
                "ownership_scope": "user",
            }
        ),
    )

    app = FastAPI()
    app.dependency_overrides[deps.get_current_user] = _fake_user
    app.include_router(tool_mail.router, prefix="/api/v1/tool-mail")

    with TestClient(app) as client:
        resp = client.get(
            "/api/v1/tool-mail/oauth/gmail/status",
            headers={"Authorization": "Bearer test"},
            params={"business_profile_id": TEST_BP_ID},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "connected"
        assert body["connected_email"] == "owner@example.com"
        assert body["owner_user_id"] == TEST_USER_ID
        assert body["ownership_scope"] == "user"

    app.dependency_overrides.clear()


def test_tool_mail_oauth_status_falls_back_to_current_user_when_owner_missing_and_probe_leaks(monkeypatch):
    from app.api.v1 import tool_mail

    monkeypatch.setattr(tool_mail, "resolve_authorized_business_scope", AsyncMock(return_value=_scope_for_test()))
    monkeypatch.setattr(tool_mail, "_assert_mail_provider_access", AsyncMock(return_value=None))
    mailcli_get = AsyncMock(
        side_effect=[
            {
                "status": "connected",
                "connected_email": "shared@example.com",
            },
            {
                "status": "connected",
                "connected_email": "shared@example.com",
            },
        ]
    )
    monkeypatch.setattr(tool_mail, "_mailcli_get", mailcli_get)

    app = FastAPI()
    app.dependency_overrides[deps.get_current_user] = _fake_user
    app.include_router(tool_mail.router, prefix="/api/v1/tool-mail")

    with TestClient(app) as client:
        resp = client.get(
            "/api/v1/tool-mail/oauth/gmail/status",
            headers={"Authorization": "Bearer test"},
            params={"business_profile_id": TEST_BP_ID},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "connected"
        assert body["connected_email"] == "shared@example.com"
        assert body["owner_user_id"] == TEST_USER_ID
        assert body["ownership_scope"] == "user"
        assert mailcli_get.await_count == 2

    app.dependency_overrides.clear()


def test_tool_mail_oauth_status_treats_connected_without_owner_as_user_when_probe_clean(monkeypatch):
    from app.api.v1 import tool_mail

    monkeypatch.setattr(tool_mail, "resolve_authorized_business_scope", AsyncMock(return_value=_scope_for_test()))
    monkeypatch.setattr(tool_mail, "_assert_mail_provider_access", AsyncMock(return_value=None))
    mailcli_get = AsyncMock(
        side_effect=[
            {
                "status": "connected",
                "connected_email": "mine@example.com",
            },
            {
                "status": "not_connected",
            },
        ]
    )
    monkeypatch.setattr(tool_mail, "_mailcli_get", mailcli_get)

    app = FastAPI()
    app.dependency_overrides[deps.get_current_user] = _fake_user
    app.include_router(tool_mail.router, prefix="/api/v1/tool-mail")

    with TestClient(app) as client:
        resp = client.get(
            "/api/v1/tool-mail/oauth/gmail/status",
            headers={"Authorization": "Bearer test"},
            params={"business_profile_id": TEST_BP_ID},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "connected"
        assert body["connected_email"] == "mine@example.com"
        assert body["owner_user_id"] == TEST_USER_ID
        assert body["ownership_scope"] == "user"
        assert mailcli_get.await_count == 2

    app.dependency_overrides.clear()


def test_tool_accounting_authorize_url_proxies(monkeypatch):
    from app.api.v1 import tool_accounting

    monkeypatch.setattr(tool_accounting.settings, "ACCOUNTINGCLI_URL", "http://accountingcli:8000")
    monkeypatch.setattr(tool_accounting.settings, "ACCOUNTINGCLI_INTERNAL_API_KEY", "acc-key")
    monkeypatch.setattr(tool_accounting, "resolve_authorized_business_scope", AsyncMock(return_value=_scope_for_test()))
    monkeypatch.setattr(tool_accounting, "_assert_accounting_provider_access", AsyncMock(return_value=None))

    expected = [("POST", "http://accountingcli:8000/internal/oauth/xero/authorize-url")]
    responses = {
        ("POST", "http://accountingcli:8000/internal/oauth/xero/authorize-url"): ({"authorize_url": "ok"}, 200)
    }

    def _fake_ctor(*args, **kwargs):
        return _FakeAsyncClient(expected=expected.copy(), responses=responses.copy())

    monkeypatch.setattr(httpx, "AsyncClient", _fake_ctor)

    async def _fake_db():
        yield object()

    app = FastAPI()
    app.dependency_overrides[deps.get_current_user] = _fake_user
    app.dependency_overrides[tool_accounting.get_db] = _fake_db
    app.include_router(tool_accounting.router, prefix="/api/v1/tool-accounting")

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/tool-accounting/oauth/xero/authorize-url",
            headers={"Authorization": "Bearer test"},
            json={"business_profile_id": TEST_BP_ID, "referrer_url": "http://x"},
        )
        assert resp.status_code == 200
        assert resp.json()["authorize_url"] == "ok"

    app.dependency_overrides.clear()


def test_tool_accounting_publish_proxies(monkeypatch):
    from app.api.v1 import tool_accounting

    monkeypatch.setattr(tool_accounting.settings, "ACCOUNTINGCLI_URL", "http://accountingcli:8000")
    monkeypatch.setattr(tool_accounting.settings, "ACCOUNTINGCLI_INTERNAL_API_KEY", "acc-key")
    monkeypatch.setattr(tool_accounting, "resolve_authorized_business_scope", AsyncMock(return_value=_scope_for_test()))
    monkeypatch.setattr(tool_accounting, "_assert_accounting_provider_access", AsyncMock(return_value=None))

    expected = [("POST", "http://accountingcli:8000/internal/publish/xero")]
    responses = {
        ("POST", "http://accountingcli:8000/internal/publish/xero"): (
            {"published": True, "provider_record_id": "inv-123"},
            200,
        )
    }

    def _fake_ctor(*args, **kwargs):
        return _FakeAsyncClient(expected=expected.copy(), responses=responses.copy())

    monkeypatch.setattr(httpx, "AsyncClient", _fake_ctor)

    async def _fake_db():
        yield object()

    app = FastAPI()
    app.dependency_overrides[deps.get_current_user] = _fake_user
    app.dependency_overrides[tool_accounting.get_db] = _fake_db
    app.include_router(tool_accounting.router, prefix="/api/v1/tool-accounting")

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/tool-accounting/publish/xero",
            headers={"Authorization": "Bearer test"},
            json={
                "business_profile_id": TEST_BP_ID,
                "payload": {"vendor": "Acme Ltd", "amount": 18.56, "currency": "GBP"},
                "idempotency_key": "task:123",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["published"] is True
        assert body["provider_record_id"] == "inv-123"

    app.dependency_overrides.clear()


def test_quickbooks_webhook_proxies_to_accountingcli(monkeypatch):
    from app.api.v1 import webhooks

    monkeypatch.setattr(webhooks.settings, "ACCOUNTINGCLI_URL", "http://accountingcli:8000")
    monkeypatch.setattr(webhooks.settings, "ACCOUNTINGCLI_INTERNAL_API_KEY", "acc-key")

    captured: dict[str, Any] = {}

    class _WebhookAsyncClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url: str, **kwargs):
            captured["url"] = url
            captured["headers"] = kwargs.get("headers") or {}
            captured["content"] = kwargs.get("content")
            return _FakeResponse({"status": "accepted", "forwarded": 2}, status_code=200)

    monkeypatch.setattr(httpx, "AsyncClient", lambda *args, **kwargs: _WebhookAsyncClient())

    app = FastAPI()
    app.include_router(webhooks.router, prefix="/api/v1/webhooks")

    payload = {
        "eventNotifications": [
            {
                "realmId": "realm-123",
                "dataChangeEvent": {
                    "entities": [{"name": "Bill", "id": "42", "operation": "Update"}]
                },
            }
        ]
    }

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/webhooks/quickbooks",
            headers={"intuit-signature": "sig"},
            json=payload,
        )

    assert resp.status_code == 200
    assert resp.json() == {"status": "accepted", "forwarded": 2}
    assert captured["url"] == "http://accountingcli:8000/webhooks/quickbooks"
    assert captured["headers"]["intuit-signature"] == "sig"
    assert captured["headers"]["X-Internal-API-Key"] == "acc-key"
    assert b'"realmId":"realm-123"' in captured["content"]


def test_quickbooks_webhook_propagates_accountingcli_signature_failure(monkeypatch):
    from app.api.v1 import webhooks

    monkeypatch.setattr(webhooks.settings, "ACCOUNTINGCLI_URL", "http://accountingcli:8000")
    monkeypatch.setattr(webhooks.settings, "ACCOUNTINGCLI_INTERNAL_API_KEY", "acc-key")

    class _WebhookAsyncClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url: str, **kwargs):
            return _FakeResponse({"detail": "Invalid QuickBooks webhook signature"}, status_code=401)

    monkeypatch.setattr(httpx, "AsyncClient", lambda *args, **kwargs: _WebhookAsyncClient())

    app = FastAPI()
    app.include_router(webhooks.router, prefix="/api/v1/webhooks")

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/webhooks/quickbooks",
            headers={"intuit-signature": "bad"},
            json={"eventNotifications": [{"realmId": "realm-123"}]},
        )

    assert resp.status_code == 401
    assert "QuickBooks webhook forward failed" in resp.json()["detail"]


def test_tool_doc_create_job_proxies(monkeypatch):
    from app.api.v1 import tool_doc

    monkeypatch.setattr(tool_doc.settings, "DOCCLI_URL", "http://doccli:8000")
    monkeypatch.setattr(tool_doc.settings, "DOCCLI_INTERNAL_API_KEY", "doc-key")

    expected = [("POST", "http://doccli:8000/internal/bank-statement/jobs")]
    responses = {
        ("POST", "http://doccli:8000/internal/bank-statement/jobs"): ({"job_id": "j1"}, 200)
    }

    def _fake_ctor(*args, **kwargs):
        return _FakeAsyncClient(expected=expected.copy(), responses=responses.copy())

    monkeypatch.setattr(httpx, "AsyncClient", _fake_ctor)

    app = FastAPI()
    app.dependency_overrides[deps.get_current_user] = _fake_user
    app.include_router(tool_doc.router, prefix="/api/v1/tool-doc")

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/tool-doc/bank-statement/jobs",
            headers={"Authorization": "Bearer test"},
            json={"business_profile_id": "bp-1", "input_file_url": "https://example.com/in.pdf"},
        )
        assert resp.status_code == 200
        assert resp.json()["job_id"] == "j1"

    app.dependency_overrides.clear()


def test_tool_mail_allows_empty_internal_key(monkeypatch):
    from app.api.v1 import tool_mail

    monkeypatch.setattr(tool_mail.settings, "MAILCLI_URL", "http://mailcli:8000")
    monkeypatch.setattr(tool_mail.settings, "MAILCLI_INTERNAL_API_KEY", "")
    monkeypatch.setattr(tool_mail, "resolve_authorized_business_scope", AsyncMock(return_value=_scope_for_test()))
    monkeypatch.setattr(tool_mail, "_assert_mail_provider_access", AsyncMock(return_value=None))

    expected = [("POST", "http://mailcli:8000/internal/oauth/gmail/authorize-url")]
    responses = {
        ("POST", "http://mailcli:8000/internal/oauth/gmail/authorize-url"): ({"authorize_url": "ok"}, 200)
    }

    def _fake_ctor(*args, **kwargs):
        return _FakeAsyncClient(expected=expected.copy(), responses=responses.copy())

    monkeypatch.setattr(httpx, "AsyncClient", _fake_ctor)

    app = FastAPI()
    app.dependency_overrides[deps.get_current_user] = _fake_user
    app.include_router(tool_mail.router, prefix="/api/v1/tool-mail")

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/tool-mail/oauth/gmail/authorize-url",
            headers={"Authorization": "Bearer test"},
            json={"business_profile_id": TEST_BP_ID},
        )
        assert resp.status_code == 200
        assert resp.json()["authorize_url"] == "ok"

    app.dependency_overrides.clear()


def test_tool_mail_gmail_callback_redirects_to_integrations_callback(monkeypatch):
    from app.api.v1 import tool_mail

    monkeypatch.setattr(tool_mail.settings, "CONSOLE_PUBLIC_ORIGIN", "https://console.stimulir.com")
    monkeypatch.setattr(tool_mail.settings, "BACKEND_PUBLIC_ORIGIN", "https://api.stimulir.com")
    calls: list[tuple[str, dict[str, Any]]] = []

    async def _fake_mailcli_post(path: str, *, json_body: dict[str, Any], params: dict[str, Any] | None = None) -> dict[str, Any]:
        calls.append((path, json_body))
        return {
            "connected": True,
            "business_profile_id": TEST_BP_ID,
            "connection_id": "mail-conn-123",
        }

    monkeypatch.setattr(tool_mail, "_mailcli_post", _fake_mailcli_post)

    app = FastAPI()
    app.include_router(tool_mail.router, prefix="/api/v1/tool-mail")

    with TestClient(app) as client:
        resp = client.get(
            "/api/v1/tool-mail/oauth/callback/gmail?code=abc&state=xyz",
            follow_redirects=False,
        )
        assert resp.status_code == 302
        assert resp.headers["location"] == (
            "https://console.stimulir.com/integrations/callback"
            "?provider=gmail&status=success&source=tool_mail"
            f"&business_profile_id={TEST_BP_ID}&connection_id=mail-conn-123"
        )
        assert calls == [
            (
                "/internal/oauth/gmail/exchange",
                {
                    "callback_url": "https://api.stimulir.com/api/v1/tool-mail/oauth/callback/gmail?code=abc&state=xyz",
                },
            )
        ]


def test_tool_accounting_callback_uses_backend_public_origin_for_exchange(monkeypatch):
    from app.api.v1 import tool_accounting

    monkeypatch.setattr(tool_accounting.settings, "CONSOLE_PUBLIC_ORIGIN", "https://console.stimulir.com")
    monkeypatch.setattr(tool_accounting.settings, "BACKEND_PUBLIC_ORIGIN", "https://api.stimulir.com")
    fake_invocation = SimpleNamespace(id="inv-123")
    find_invocation = AsyncMock(return_value=fake_invocation)
    finalize_invocation = AsyncMock(return_value=None)
    calls: list[tuple[str, dict[str, Any]]] = []

    async def _fake_accountingcli_post(
        path: str,
        *,
        json_body: dict[str, Any],
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        calls.append((path, json_body))
        return {
            "connected": True,
            "business_profile_id": TEST_BP_ID,
            "connection_id": "acc-conn-123",
        }

    monkeypatch.setattr(tool_accounting, "_accountingcli_post", _fake_accountingcli_post)
    monkeypatch.setattr(tool_accounting, "_find_pending_invocation_by_oauth_state", find_invocation)
    monkeypatch.setattr(tool_accounting, "_finalize_invocation_from_oauth_callback", finalize_invocation)

    class _FakeDb:
        async def commit(self) -> None:
            return None

        async def rollback(self) -> None:
            return None

    async def _fake_db():
        yield _FakeDb()

    app = FastAPI()
    app.dependency_overrides[tool_accounting.get_db] = _fake_db
    app.include_router(tool_accounting.router, prefix="/api/v1/tool-accounting")

    with TestClient(app) as client:
        resp = client.get(
            "/api/v1/tool-accounting/oauth/callback/xero?code=abc&state=xyz",
            follow_redirects=False,
        )
        assert resp.status_code == 302
        assert resp.headers["location"] == (
            "https://console.stimulir.com/integrations/callback"
            "?provider=xero&status=success&source=tool_accounting"
            f"&business_profile_id={TEST_BP_ID}&connection_id=acc-conn-123"
        )
        assert calls == [
            (
                "/internal/oauth/xero/exchange",
                {
                    "callback_url": "https://api.stimulir.com/api/v1/tool-accounting/oauth/callback/xero?code=abc&state=xyz",
                },
            )
        ]
        find_invocation.assert_awaited_once()
        assert find_invocation.await_args.kwargs["provider"] == "xero"
        assert find_invocation.await_args.kwargs["oauth_state"] == "xyz"
        finalize_invocation.assert_awaited_once()
        assert finalize_invocation.await_args.kwargs["invocation"] is fake_invocation
        assert finalize_invocation.await_args.kwargs["provider"] == "xero"
        assert finalize_invocation.await_args.kwargs["success"] is True
        assert finalize_invocation.await_args.kwargs["business_profile_id"] == TEST_BP_ID
        assert finalize_invocation.await_args.kwargs["connection_id"] == "acc-conn-123"


def test_tool_mail_gmail_callback_redirects_error_to_integrations_callback(monkeypatch):
    from app.api.v1 import tool_mail

    monkeypatch.setattr(tool_mail.settings, "CONSOLE_PUBLIC_ORIGIN", "https://console.stimulir.com")
    monkeypatch.setattr(
        tool_mail,
        "_mailcli_post",
        AsyncMock(side_effect=RuntimeError("exchange failed")),
    )

    app = FastAPI()
    app.include_router(tool_mail.router, prefix="/api/v1/tool-mail")

    with TestClient(app) as client:
        resp = client.get(
            "/api/v1/tool-mail/oauth/callback/gmail?code=abc&state=xyz",
            follow_redirects=False,
        )
        assert resp.status_code == 302
        location = resp.headers["location"]
        assert location.startswith("https://console.stimulir.com/integrations/callback?")
        assert "provider=gmail" in location
        assert "status=error" in location


def test_tool_mail_artifact_send_proxies_to_mailcli(monkeypatch):
    from app.api.v1 import tool_mail

    monkeypatch.setattr(tool_mail.settings, "MAILCLI_URL", "http://mailcli:8000")
    monkeypatch.setattr(tool_mail.settings, "MAILCLI_INTERNAL_API_KEY", "mail-key")
    monkeypatch.setattr(tool_mail, "resolve_authorized_business_scope", AsyncMock(return_value=_scope_for_test()))
    monkeypatch.setattr(
        tool_mail,
        "is_business_ai_feature_accessible",
        AsyncMock(return_value=True),
    )

    expected = [("POST", "http://mailcli:8000/internal/mail/send")]
    responses = {
        ("POST", "http://mailcli:8000/internal/mail/send"): (
            {"provider": "gmail", "status": "sent", "provider_message_id": "msg-123"},
            200,
        ),
    }

    def _fake_ctor(*args, **kwargs):
        return _FakeAsyncClient(expected=expected, responses=responses.copy())

    async def _fake_db():
        yield object()

    monkeypatch.setattr(httpx, "AsyncClient", _fake_ctor)

    app = FastAPI()
    app.dependency_overrides[deps.get_current_user] = _fake_user
    app.dependency_overrides[tool_mail.get_db] = _fake_db
    app.include_router(tool_mail.router, prefix="/api/v1/tool-mail")

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/tool-mail/artifacts/send",
            headers={"Authorization": "Bearer test"},
            json={
                "business_profile_id": "11111111-1111-1111-1111-111111111111",
                "to_email": "recipient@example.com",
                "subject": "Artifact",
                "artifact_title": "Daily summary",
                "artifact_type": "text/markdown",
                "artifact_content": "# Heading\nBody",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["success"] is True
        assert body["provider"] == "gmail"
        assert body["provider_message_id"] == "msg-123"

    assert expected == []
    app.dependency_overrides.clear()


def test_tool_mail_artifact_send_forwards_user_scoped_identity(monkeypatch):
    from app.api.v1 import tool_mail

    monkeypatch.setattr(tool_mail, "resolve_authorized_business_scope", AsyncMock(return_value=_scope_for_test()))
    monkeypatch.setattr(
        tool_mail,
        "is_business_ai_feature_accessible",
        AsyncMock(return_value=True),
    )
    captured: dict[str, Any] = {}

    async def _fake_mailcli_post(path: str, *, json_body: dict[str, Any], params: dict[str, Any] | None = None):
        captured["path"] = path
        captured["json_body"] = dict(json_body)
        captured["params"] = params
        return {"provider": "gmail", "status": "sent", "provider_message_id": "msg-123"}

    monkeypatch.setattr(tool_mail, "_mailcli_post", _fake_mailcli_post)

    async def _fake_db():
        yield object()

    app = FastAPI()
    app.dependency_overrides[deps.get_current_user] = _fake_user
    app.dependency_overrides[tool_mail.get_db] = _fake_db
    app.include_router(tool_mail.router, prefix="/api/v1/tool-mail")

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/tool-mail/artifacts/send",
            headers={"Authorization": "Bearer test"},
            json={
                "business_profile_id": "11111111-1111-1111-1111-111111111111",
                "to_email": "recipient@example.com",
                "subject": "Artifact",
                "artifact_title": "Daily summary",
                "artifact_type": "text/markdown",
                "artifact_content": "# Heading\nBody",
            },
        )
        assert resp.status_code == 200
        assert resp.json()["success"] is True

    assert captured["path"] == "/internal/mail/send"
    assert captured["json_body"]["user_id"] == TEST_USER_ID
    assert captured["json_body"]["ownership_scope"] == "user"
    app.dependency_overrides.clear()


def test_tool_mail_artifact_send_returns_not_connected_error_code(monkeypatch):
    from app.api.v1 import tool_mail

    monkeypatch.setattr(tool_mail.settings, "MAILCLI_URL", "http://mailcli:8000")
    monkeypatch.setattr(tool_mail.settings, "MAILCLI_INTERNAL_API_KEY", "mail-key")
    monkeypatch.setattr(tool_mail, "resolve_authorized_business_scope", AsyncMock(return_value=_scope_for_test()))
    monkeypatch.setattr(
        tool_mail,
        "is_business_ai_feature_accessible",
        AsyncMock(return_value=True),
    )
    monkeypatch.setattr(
        tool_mail,
        "_mailcli_error_detail",
        lambda exc: "No connected mail provider for business profile",
    )

    expected = [("POST", "http://mailcli:8000/internal/mail/send")]
    responses = {
        ("POST", "http://mailcli:8000/internal/mail/send"): (
            {"detail": "ignored by _mailcli_error_detail monkeypatch"},
            404,
        ),
    }

    def _fake_ctor(*args, **kwargs):
        return _FakeAsyncClient(expected=expected, responses=responses.copy())

    async def _fake_db():
        yield object()

    monkeypatch.setattr(httpx, "AsyncClient", _fake_ctor)

    app = FastAPI()
    app.dependency_overrides[deps.get_current_user] = _fake_user
    app.dependency_overrides[tool_mail.get_db] = _fake_db
    app.include_router(tool_mail.router, prefix="/api/v1/tool-mail")

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/tool-mail/artifacts/send",
            headers={"Authorization": "Bearer test"},
            json={
                "business_profile_id": "11111111-1111-1111-1111-111111111111",
                "to_email": "recipient@example.com",
                "subject": "Artifact",
                "artifact_title": "Daily summary",
                "artifact_type": "text/markdown",
                "artifact_content": "# Heading\nBody",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["success"] is False
        assert body["provider"] == "mailcli"
        assert body["error_code"] == "mail_provider_not_connected"
        assert "No connected mail provider" in body["error"]

    assert expected == []
    app.dependency_overrides.clear()


def test_tool_mail_artifact_send_returns_reauth_required_for_insufficient_gmail_scope(monkeypatch):
    from app.api.v1 import tool_mail

    monkeypatch.setattr(tool_mail, "resolve_authorized_business_scope", AsyncMock(return_value=_scope_for_test()))
    monkeypatch.setattr(
        tool_mail,
        "is_business_ai_feature_accessible",
        AsyncMock(return_value=True),
    )

    async def _fake_mailcli_post(path: str, *, json_body: dict[str, Any], params: dict[str, Any] | None = None):
        raise tool_mail.HTTPException(
            status_code=502,
            detail="gmail send failed: {'code': 403, 'message': 'Request had insufficient authentication scopes.'}",
        )

    monkeypatch.setattr(tool_mail, "_mailcli_post", _fake_mailcli_post)

    async def _fake_db():
        yield object()

    app = FastAPI()
    app.dependency_overrides[deps.get_current_user] = _fake_user
    app.dependency_overrides[tool_mail.get_db] = _fake_db
    app.include_router(tool_mail.router, prefix="/api/v1/tool-mail")

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/tool-mail/artifacts/send",
            headers={"Authorization": "Bearer test"},
            json={
                "business_profile_id": "11111111-1111-1111-1111-111111111111",
                "to_email": "recipient@example.com",
                "subject": "Artifact",
                "artifact_title": "Daily summary",
                "artifact_type": "text/markdown",
                "artifact_content": "# Heading\nBody",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["success"] is False
        assert body["error_code"] == "mail_provider_reauth_required"
        assert "Reconnect Gmail" in body["error"]

    app.dependency_overrides.clear()


def test_tool_mail_artifact_send_forbidden_when_feature_disabled(monkeypatch):
    from app.api.v1 import tool_mail

    monkeypatch.setattr(tool_mail, "resolve_authorized_business_scope", AsyncMock(return_value=_scope_for_test()))
    monkeypatch.setattr(
        tool_mail,
        "is_business_ai_feature_accessible",
        AsyncMock(return_value=False),
    )

    async def _fake_db():
        yield object()

    app = FastAPI()
    app.dependency_overrides[deps.get_current_user] = _fake_user
    app.dependency_overrides[tool_mail.get_db] = _fake_db
    app.include_router(tool_mail.router, prefix="/api/v1/tool-mail")

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/tool-mail/artifacts/send",
            headers={"Authorization": "Bearer test"},
            json={
                "business_profile_id": "11111111-1111-1111-1111-111111111111",
                "to_email": "recipient@example.com",
                "subject": "Artifact",
                "artifact_title": "Daily summary",
                "artifact_type": "text/markdown",
                "artifact_content": "# Heading\nBody",
            },
        )
        assert resp.status_code == 403
        assert "disabled" in str(resp.json().get("detail", "")).lower()

    app.dependency_overrides.clear()


def test_tool_mail_prefers_rendered_snapshot_over_raw_markdown():
    from app.api.v1 import tool_mail

    text = tool_mail._artifact_to_text(
        "text/markdown",
        "# Raw heading\nRaw body",
        artifact_rendered_text="Rendered heading\nRendered body",
    )
    html = tool_mail._artifact_to_html(
        "text/markdown",
        "# Raw heading\nRaw body",
        artifact_rendered_html="<h1>Rendered heading</h1><p>Rendered body</p>",
    )

    assert text == "Rendered heading\nRendered body"
    assert "Rendered heading" in html
    assert "<h1>Rendered heading</h1>" in html


@pytest.mark.parametrize(
    "module_path,attr",
    [
        ("app.api.v1.tool_accounting", "ACCOUNTINGCLI_INTERNAL_API_KEY"),
    ],
)
def test_tool_endpoints_500_when_not_configured(monkeypatch, module_path: str, attr: str):
    module = __import__(module_path, fromlist=["router", "settings"])
    # Empty key should force a 500 from _internal_headers.
    monkeypatch.setattr(module.settings, attr, "")
    if module_path.endswith("tool_accounting"):
        monkeypatch.setattr(module, "resolve_authorized_business_scope", AsyncMock(return_value=_scope_for_test()))
        monkeypatch.setattr(module, "_assert_accounting_provider_access", AsyncMock(return_value=None))

    app = FastAPI()
    app.dependency_overrides[deps.get_current_user] = _fake_user
    if module_path.endswith("tool_accounting"):
        async def _fake_db():
            yield object()
        app.dependency_overrides[module.get_db] = _fake_db
    app.include_router(module.router, prefix="/api/v1/test")

    with TestClient(app) as client:
        # Use a simple POST route that exists across these modules.
        if module_path.endswith("tool_doc"):
            resp = client.post(
                "/api/v1/test/bank-statement/jobs",
                headers={"Authorization": "Bearer test"},
                json={"business_profile_id": "bp-1", "input_file_url": "x"},
            )
        else:
            resp = client.post(
                "/api/v1/test/oauth/xero/authorize-url" if module_path.endswith("tool_accounting") else "/api/v1/test/oauth/gmail/authorize-url",
                headers={"Authorization": "Bearer test"},
                json={"business_profile_id": TEST_BP_ID},
            )

        assert resp.status_code == 500

    app.dependency_overrides.clear()


def test_tool_doc_allows_empty_internal_key(monkeypatch):
    from app.api.v1 import tool_doc

    monkeypatch.setattr(tool_doc.settings, "DOCCLI_URL", "http://doccli:8000")
    monkeypatch.setattr(tool_doc.settings, "DOCCLI_INTERNAL_API_KEY", "")

    expected = [("POST", "http://doccli:8000/internal/bank-statement/jobs")]
    responses = {
        ("POST", "http://doccli:8000/internal/bank-statement/jobs"): ({"job_id": "j1"}, 200)
    }

    def _fake_ctor(*args, **kwargs):
        return _FakeAsyncClient(expected=expected.copy(), responses=responses.copy())

    monkeypatch.setattr(httpx, "AsyncClient", _fake_ctor)

    app = FastAPI()
    app.dependency_overrides[deps.get_current_user] = _fake_user
    app.include_router(tool_doc.router, prefix="/api/v1/tool-doc")

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/tool-doc/bank-statement/jobs",
            headers={"Authorization": "Bearer test"},
            json={"business_profile_id": "bp-1", "input_file_url": "https://example.com/in.pdf"},
        )
        assert resp.status_code == 200
        assert resp.json()["job_id"] == "j1"

    app.dependency_overrides.clear()
