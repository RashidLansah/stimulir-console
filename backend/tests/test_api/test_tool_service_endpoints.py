from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import deps


class _FakeResponse:
    def __init__(self, payload: Any, status_code: int = 200):
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("error", request=None, response=None)  # type: ignore[arg-type]

    def json(self) -> Any:
        return self._payload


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
    return {"id": "user-1", "email": "test@example.com", "is_superadmin": False}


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

    app = FastAPI()
    app.include_router(internal_media.router, prefix="/api/v1/internal/media")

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

    app = FastAPI()
    app.include_router(internal_media.router, prefix="/api/v1/internal/media")

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/internal/media/upload",
            files={"file": ("statement.csv", b"csv", "text/csv")},
            data={"business_profile_id": "bp-1", "provider": "doccli"},
        )
        assert resp.status_code == 200
        assert resp.json()["url"] == "https://example.com/doc"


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

    app = FastAPI()
    app.include_router(internal_media.router, prefix="/api/v1/internal/media")

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/internal/media/upload",
            files={"file": ("invoice.pdf", b"pdf", "application/pdf")},
            data={"business_profile_id": "bp-1", "provider": "mailcli"},
        )
        assert resp.status_code == 200
        assert resp.json()["url"] == "https://example.com/mail"


def test_tool_mail_authorize_url_proxies(monkeypatch):
    from app.api.v1 import tool_mail

    monkeypatch.setattr(tool_mail.settings, "MAILCLI_URL", "http://mailcli:8000")
    monkeypatch.setattr(tool_mail.settings, "MAILCLI_INTERNAL_API_KEY", "mail-key")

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
            json={"business_profile_id": "bp-1", "referrer_url": "http://x"},
        )
        assert resp.status_code == 200
        assert resp.json()["authorize_url"] == "ok"

    app.dependency_overrides.clear()


def test_tool_accounting_authorize_url_proxies(monkeypatch):
    from app.api.v1 import tool_accounting

    monkeypatch.setattr(tool_accounting.settings, "ACCOUNTINGCLI_URL", "http://accountingcli:8000")
    monkeypatch.setattr(tool_accounting.settings, "ACCOUNTINGCLI_INTERNAL_API_KEY", "acc-key")

    expected = [("POST", "http://accountingcli:8000/internal/oauth/xero/authorize-url")]
    responses = {
        ("POST", "http://accountingcli:8000/internal/oauth/xero/authorize-url"): ({"authorize_url": "ok"}, 200)
    }

    def _fake_ctor(*args, **kwargs):
        return _FakeAsyncClient(expected=expected.copy(), responses=responses.copy())

    monkeypatch.setattr(httpx, "AsyncClient", _fake_ctor)

    app = FastAPI()
    app.dependency_overrides[deps.get_current_user] = _fake_user
    app.include_router(tool_accounting.router, prefix="/api/v1/tool-accounting")

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/tool-accounting/oauth/xero/authorize-url",
            headers={"Authorization": "Bearer test"},
            json={"business_profile_id": "bp-1", "referrer_url": "http://x"},
        )
        assert resp.status_code == 200
        assert resp.json()["authorize_url"] == "ok"

    app.dependency_overrides.clear()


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
            json={"business_profile_id": "bp-1"},
        )
        assert resp.status_code == 200
        assert resp.json()["authorize_url"] == "ok"

    app.dependency_overrides.clear()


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

    app = FastAPI()
    app.dependency_overrides[deps.get_current_user] = _fake_user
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
                json={"business_profile_id": "bp-1"},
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
