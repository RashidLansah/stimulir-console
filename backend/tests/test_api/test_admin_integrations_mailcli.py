from __future__ import annotations

from uuid import uuid4

import httpx
import pytest

from app.api.v1 import admin
from app.models.integration import ConnectionStatus


class _FakeResponse:
    def __init__(self, payload, status_code: int = 200):
        self._payload = payload
        self.status_code = status_code
        self.request = httpx.Request("GET", "https://mailcli.test")

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("error", request=self.request, response=httpx.Response(self.status_code))

    def json(self):
        return self._payload


class _FakeAsyncClient:
    def __init__(self, responses: dict[tuple[str, str], tuple[dict, int]], calls: list[tuple[str, dict]]):
        self._responses = responses
        self._calls = calls

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def get(self, url: str, **kwargs):
        self._calls.append((url, kwargs))
        business_id = str((kwargs.get("params") or {}).get("business_profile_id") or "")
        payload, status = self._responses.get((url, business_id), ({"status": "not_connected"}, 200))
        return _FakeResponse(payload, status_code=status)


@pytest.mark.parametrize(
    "raw_status,expected",
    [
        ("connected", ConnectionStatus.ACTIVE.value),
        ("active", ConnectionStatus.ACTIVE.value),
        ("expired", ConnectionStatus.EXPIRED.value),
        ("token_expired", ConnectionStatus.EXPIRED.value),
        ("error", ConnectionStatus.ERROR.value),
        ("failed", ConnectionStatus.ERROR.value),
        ("not_connected", ConnectionStatus.DISCONNECTED.value),
        (None, ConnectionStatus.DISCONNECTED.value),
    ],
)
def test_map_mailcli_status_to_connection_status(raw_status, expected):
    assert admin._map_mailcli_status_to_connection_status(raw_status) == expected


@pytest.mark.asyncio
async def test_fetch_mailcli_connection_snapshots_only_returns_connected_like(monkeypatch):
    monkeypatch.setattr(admin.settings, "MAILCLI_URL", "http://mailcli:8000")
    monkeypatch.setattr(admin.settings, "MAILCLI_INTERNAL_API_KEY", "mail-key")

    business_id = uuid4()
    base = "http://mailcli:8000"
    calls: list[tuple[str, dict]] = []
    responses = {
        (f"{base}/internal/oauth/gmail/status", str(business_id)): (
            {
                "status": "connected",
                "connected_email": "finance@example.com",
                "connected_at": "2026-03-03T12:00:00Z",
            },
            200,
        ),
        (f"{base}/internal/oauth/outlook/status", str(business_id)): (
            {"status": "not_connected"},
            200,
        ),
    }

    def _fake_ctor(*args, **kwargs):
        return _FakeAsyncClient(responses=responses, calls=calls)

    monkeypatch.setattr(httpx, "AsyncClient", _fake_ctor)

    snapshots = await admin._fetch_mailcli_connection_snapshots(
        business_ids=[business_id],
        providers=["gmail", "outlook"],
    )

    assert len(snapshots) == 1
    row = snapshots[0]
    assert row["provider"] == "gmail"
    assert row["business_profile_id"] == business_id
    assert row["status"] == ConnectionStatus.ACTIVE.value
    assert row["connected_email"] == "finance@example.com"
    assert row["connected_at"] is not None

    assert len(calls) == 2
    for _, kwargs in calls:
        assert kwargs.get("headers") == {"X-Internal-API-Key": "mail-key"}


@pytest.mark.asyncio
async def test_fetch_mailcli_connection_snapshots_skips_http_errors(monkeypatch):
    monkeypatch.setattr(admin.settings, "MAILCLI_URL", "http://mailcli:8000")
    monkeypatch.setattr(admin.settings, "MAILCLI_INTERNAL_API_KEY", "")

    business_id = uuid4()
    base = "http://mailcli:8000"
    calls: list[tuple[str, dict]] = []
    responses = {
        (f"{base}/internal/oauth/gmail/status", str(business_id)): ({"detail": "boom"}, 500),
    }

    def _fake_ctor(*args, **kwargs):
        return _FakeAsyncClient(responses=responses, calls=calls)

    monkeypatch.setattr(httpx, "AsyncClient", _fake_ctor)

    snapshots = await admin._fetch_mailcli_connection_snapshots(
        business_ids=[business_id],
        providers=["gmail"],
    )

    assert snapshots == []
    assert len(calls) == 1
