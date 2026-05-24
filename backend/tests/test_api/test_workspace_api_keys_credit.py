"""Tests for engcmpt003 — credit limit + expiry on workspace API keys.

Covers:
- POST creates a key with credit_limit_pence + reset + expires_in_days
  and the row carries all three fields, with expires_at ~ now + days.
- PATCH clears the credit limit (null) — column reset, credit_period_start
  cleared too.
- POST with expires_in_days > 3650 is rejected with 422.
- PATCH on a newly-budgeted key (limit was NULL, now set) populates
  credit_period_start.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import deps
from app.api.v1 import workspace_api_keys as workspace_api_keys_api
from app.core.database import get_db


TEST_USER_ID = "11111111-1111-1111-1111-111111111111"
TEST_BP_ID = "22222222-2222-2222-2222-222222222222"


def _fake_user() -> dict:
    return {"id": TEST_USER_ID, "email": "test@example.com", "is_superadmin": False}


def _scope_for_test(bp_id: str = TEST_BP_ID) -> SimpleNamespace:
    return SimpleNamespace(business_profile_id=UUID(bp_id), profile=None)


class _ScalarResult:
    def __init__(self, value=None):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


def _build_app(fake_db) -> FastAPI:
    app = FastAPI()
    app.include_router(workspace_api_keys_api.router, prefix="/api/v1")

    async def _fake_db_dep():
        yield fake_db

    app.dependency_overrides[get_db] = _fake_db_dep
    app.dependency_overrides[deps.get_current_user] = _fake_user
    return app


def _make_create_db(captured: dict) -> AsyncMock:
    fake_db = AsyncMock()
    fake_db.add = MagicMock(side_effect=lambda row: captured.setdefault("row", row))
    fake_db.flush = AsyncMock()
    fake_db.commit = AsyncMock()

    async def _fake_refresh(row):
        if not row.id:
            row.id = uuid4()
        if not row.created_at:
            row.created_at = datetime.now(timezone.utc)

    fake_db.refresh.side_effect = _fake_refresh
    return fake_db


def test_create_api_key_sets_credit_limit_reset_and_expiry(monkeypatch):
    captured: dict = {}
    fake_db = _make_create_db(captured)
    monkeypatch.setattr(
        workspace_api_keys_api,
        "resolve_authorized_business_scope",
        AsyncMock(return_value=_scope_for_test()),
    )

    before = datetime.now(timezone.utc)
    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/workspace/api-keys/",
            headers={
                "Authorization": "Bearer test",
                "X-Business-Profile-Id": TEST_BP_ID,
            },
            json={
                "name": "credit-key",
                "env": "prod",
                "ip_allowlist": [],
                "credit_limit_pence": 10_000,
                "credit_limit_reset_period": "monthly",
                "expires_in_days": 30,
            },
        )
    after = datetime.now(timezone.utc)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["credit_limit_pence"] == 10_000
    assert body["credit_limit_reset_period"] == "monthly"
    # expires_at = now + 30 days, within a small skew window.
    expires_at = datetime.fromisoformat(body["expires_at"])
    expected_min = before + timedelta(days=30) - timedelta(seconds=5)
    expected_max = after + timedelta(days=30) + timedelta(seconds=5)
    assert expected_min <= expires_at <= expected_max
    # credit_period_start is populated to mirror created_at.
    assert body["credit_period_start"] is not None

    row = captured["row"]
    assert row.credit_limit_pence == 10_000
    assert row.credit_limit_reset_period == "monthly"
    assert row.expires_at == expires_at
    assert row.credit_period_start is not None


def test_create_api_key_omits_credit_period_start_when_no_limit(monkeypatch):
    captured: dict = {}
    fake_db = _make_create_db(captured)
    monkeypatch.setattr(
        workspace_api_keys_api,
        "resolve_authorized_business_scope",
        AsyncMock(return_value=_scope_for_test()),
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/workspace/api-keys/",
            headers={
                "Authorization": "Bearer test",
                "X-Business-Profile-Id": TEST_BP_ID,
            },
            json={"name": "unlimited", "env": "prod"},
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["credit_limit_pence"] is None
    assert body["credit_period_start"] is None
    assert body["expires_at"] is None

    row = captured["row"]
    assert row.credit_limit_pence is None
    assert row.credit_period_start is None
    assert row.expires_at is None


def test_create_api_key_rejects_expires_in_days_over_max(monkeypatch):
    fake_db = AsyncMock()
    monkeypatch.setattr(
        workspace_api_keys_api,
        "resolve_authorized_business_scope",
        AsyncMock(return_value=_scope_for_test()),
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/workspace/api-keys/",
            headers={
                "Authorization": "Bearer test",
                "X-Business-Profile-Id": TEST_BP_ID,
            },
            json={"name": "too-long", "expires_in_days": 9999},
        )

    assert resp.status_code == 422, resp.text


def test_create_api_key_rejects_zero_expires_in_days(monkeypatch):
    fake_db = AsyncMock()
    monkeypatch.setattr(
        workspace_api_keys_api,
        "resolve_authorized_business_scope",
        AsyncMock(return_value=_scope_for_test()),
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/workspace/api-keys/",
            headers={
                "Authorization": "Bearer test",
                "X-Business-Profile-Id": TEST_BP_ID,
            },
            json={"name": "zero", "expires_in_days": 0},
        )

    assert resp.status_code == 422, resp.text


def test_patch_api_key_clears_credit_limit(monkeypatch):
    """PATCH with credit_limit_pence=null clears the limit and the
    credit_period_start anchor."""
    api_key_id = uuid4()
    now = datetime.now(timezone.utc)
    row = SimpleNamespace(
        id=api_key_id,
        business_profile_id=UUID(TEST_BP_ID),
        name="credit-key",
        env="prod",
        prefix="hyb_abcdef",
        ip_allowlist=[],
        credit_limit_pence=10_000,
        credit_limit_reset_period="monthly",
        credit_period_start=now - timedelta(days=1),
        expires_at=None,
        revoked_at=None,
        created_at=now - timedelta(days=2),
        last_used_at=None,
    )

    fake_db = AsyncMock()
    fake_db.flush = AsyncMock()
    fake_db.commit = AsyncMock()
    fake_db.refresh = AsyncMock()
    fake_db.execute = AsyncMock(return_value=_ScalarResult(row))

    monkeypatch.setattr(
        workspace_api_keys_api,
        "resolve_authorized_business_scope",
        AsyncMock(return_value=_scope_for_test()),
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.patch(
            f"/api/v1/workspace/api-keys/{api_key_id}",
            headers={
                "Authorization": "Bearer test",
                "X-Business-Profile-Id": TEST_BP_ID,
            },
            json={"credit_limit_pence": None},
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["credit_limit_pence"] is None
    assert body["credit_period_start"] is None
    # The reset period itself wasn't touched — only credit_limit_pence
    # was sent in the patch body.
    assert body["credit_limit_reset_period"] == "monthly"
    assert row.credit_limit_pence is None
    assert row.credit_period_start is None


def test_patch_api_key_setting_limit_populates_period_start(monkeypatch):
    """PATCH that *adds* a credit limit to a previously-unlimited key
    populates credit_period_start to now."""
    api_key_id = uuid4()
    now = datetime.now(timezone.utc)
    row = SimpleNamespace(
        id=api_key_id,
        business_profile_id=UUID(TEST_BP_ID),
        name="going-budgeted",
        env="prod",
        prefix="hyb_abcdef",
        ip_allowlist=[],
        credit_limit_pence=None,
        credit_limit_reset_period=None,
        credit_period_start=None,
        expires_at=None,
        revoked_at=None,
        created_at=now - timedelta(days=3),
        last_used_at=None,
    )

    fake_db = AsyncMock()
    fake_db.flush = AsyncMock()
    fake_db.commit = AsyncMock()
    fake_db.refresh = AsyncMock()
    fake_db.execute = AsyncMock(return_value=_ScalarResult(row))

    monkeypatch.setattr(
        workspace_api_keys_api,
        "resolve_authorized_business_scope",
        AsyncMock(return_value=_scope_for_test()),
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.patch(
            f"/api/v1/workspace/api-keys/{api_key_id}",
            headers={
                "Authorization": "Bearer test",
                "X-Business-Profile-Id": TEST_BP_ID,
            },
            json={
                "credit_limit_pence": 5_000,
                "credit_limit_reset_period": "weekly",
            },
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["credit_limit_pence"] == 5_000
    assert body["credit_limit_reset_period"] == "weekly"
    assert body["credit_period_start"] is not None


def test_patch_api_key_404_for_unknown(monkeypatch):
    fake_db = AsyncMock()
    fake_db.execute = AsyncMock(return_value=_ScalarResult(None))
    monkeypatch.setattr(
        workspace_api_keys_api,
        "resolve_authorized_business_scope",
        AsyncMock(return_value=_scope_for_test()),
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.patch(
            f"/api/v1/workspace/api-keys/{uuid4()}",
            headers={
                "Authorization": "Bearer test",
                "X-Business-Profile-Id": TEST_BP_ID,
            },
            json={"credit_limit_pence": 1000},
        )

    assert resp.status_code == 404
    assert "not found" in resp.text.lower()
