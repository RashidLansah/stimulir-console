"""Tests for the engineering compute platform P0 HTTP endpoints.

Covers:
- workspace API key create reveals the key once + list never returns it
- list respects ``include_revoked``
- revoke is idempotent
- BYOK rejects unknown providers + encrypts the secret before persist
- usage /events authenticates by API key + dedupes on request_id
- usage /summary aggregates over the workspace
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import deps
from app.api.v1 import usage_events as usage_events_api
from app.api.v1 import workspace_api_keys as workspace_api_keys_api
from app.api.v1 import workspace_byok as workspace_byok_api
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


class _ListScalars:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _ListResult:
    def __init__(self, rows):
        self._rows = rows

    def scalars(self):
        return _ListScalars(self._rows)


class _MappingRow:
    def __init__(self, **kwargs):
        self._mapping = kwargs

    def one(self):
        return self

    def all(self):  # pragma: no cover - filled per test
        return []


def _build_app(
    fake_db,
    *,
    routers,
    include_user_dep: bool = True,
) -> FastAPI:
    app = FastAPI()
    for router in routers:
        app.include_router(router, prefix="/api/v1")

    async def _fake_db_dep():
        yield fake_db

    app.dependency_overrides[get_db] = _fake_db_dep
    if include_user_dep:
        app.dependency_overrides[deps.get_current_user] = _fake_user
    return app


# ===========================================================================
# Workspace API keys
# ===========================================================================


def test_create_api_key_reveals_plaintext_once(monkeypatch):
    fake_db = AsyncMock()
    fake_db.add = MagicMock()
    fake_db.flush = AsyncMock()
    fake_db.commit = AsyncMock()
    fake_db.refresh = AsyncMock()

    captured: dict = {}

    def _capture(row):
        # `db.add` receives the ORM row; capture it so the test can introspect.
        captured["row"] = row

    fake_db.add.side_effect = _capture

    async def _fake_refresh(row):
        # Mimic what the DB would have done.
        if not row.id:
            row.id = uuid4()
        if not row.created_at:
            row.created_at = datetime.now(timezone.utc)

    fake_db.refresh.side_effect = _fake_refresh

    monkeypatch.setattr(
        workspace_api_keys_api,
        "resolve_authorized_business_scope",
        AsyncMock(return_value=_scope_for_test()),
    )

    app = _build_app(fake_db, routers=[workspace_api_keys_api.router])
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/workspace/api-keys/",
            headers={
                "Authorization": "Bearer test",
                "X-Business-Profile-Id": TEST_BP_ID,
            },
            json={"name": "ci-key", "env": "prod", "ip_allowlist": []},
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["name"] == "ci-key"
    assert body["env"] == "prod"
    assert body["prefix"].startswith("hyb_")
    assert "key" in body
    assert body["key"].startswith("hyb_")
    # Reveal-once invariant: the row stored only the hash, not the plaintext.
    stored = captured["row"]
    assert stored.api_key_hash != body["key"]
    assert stored.hash_algorithm in {"blake3", "blake2b-256"}


def test_list_api_keys_excludes_plaintext_and_filters_revoked(monkeypatch):
    fake_db = AsyncMock()

    now = datetime.now(timezone.utc)
    active_row = SimpleNamespace(
        id=uuid4(),
        name="active",
        env="prod",
        prefix="hyb_aaaaaa",
        ip_allowlist=[],
        created_at=now,
        last_used_at=None,
        revoked_at=None,
    )
    revoked_row = SimpleNamespace(
        id=uuid4(),
        name="revoked",
        env="prod",
        prefix="hyb_bbbbbb",
        ip_allowlist=["10.0.0.1"],
        created_at=now - timedelta(days=1),
        last_used_at=None,
        revoked_at=now - timedelta(hours=1),
    )

    captured_filters: list = []

    async def _fake_execute(stmt):
        # Inspect the SQL to track whether the active-only filter applied.
        captured_filters.append(str(stmt))
        if "revoked_at IS NULL" in str(stmt):
            return _ListResult([active_row])
        return _ListResult([active_row, revoked_row])

    fake_db.execute = _fake_execute

    monkeypatch.setattr(
        workspace_api_keys_api,
        "resolve_authorized_business_scope",
        AsyncMock(return_value=_scope_for_test()),
    )

    app = _build_app(fake_db, routers=[workspace_api_keys_api.router])
    with TestClient(app) as client:
        active_only = client.get(
            "/api/v1/workspace/api-keys/",
            headers={
                "Authorization": "Bearer test",
                "X-Business-Profile-Id": TEST_BP_ID,
            },
        )
        with_revoked = client.get(
            "/api/v1/workspace/api-keys/?include_revoked=true",
            headers={
                "Authorization": "Bearer test",
                "X-Business-Profile-Id": TEST_BP_ID,
            },
        )

    assert active_only.status_code == 200, active_only.text
    active_body = active_only.json()
    assert len(active_body["api_keys"]) == 1
    # Subsequent reads MUST NOT include the plaintext key.
    assert "key" not in active_body["api_keys"][0]
    assert active_body["api_keys"][0]["status"] == "active"

    assert with_revoked.status_code == 200, with_revoked.text
    all_body = with_revoked.json()
    assert len(all_body["api_keys"]) == 2
    statuses = sorted(row["status"] for row in all_body["api_keys"])
    assert statuses == ["active", "revoked"]


def test_revoke_api_key_is_idempotent(monkeypatch):
    fake_db = AsyncMock()
    fake_db.flush = AsyncMock()
    fake_db.commit = AsyncMock()
    fake_db.refresh = AsyncMock()

    api_key_id = uuid4()
    already_revoked_at = datetime.now(timezone.utc) - timedelta(hours=1)
    row = SimpleNamespace(
        id=api_key_id,
        revoked_at=already_revoked_at,
        revoked_by=None,
    )

    fake_db.execute = AsyncMock(return_value=_ScalarResult(row))

    monkeypatch.setattr(
        workspace_api_keys_api,
        "resolve_authorized_business_scope",
        AsyncMock(return_value=_scope_for_test()),
    )

    app = _build_app(fake_db, routers=[workspace_api_keys_api.router])
    with TestClient(app) as client:
        resp = client.delete(
            f"/api/v1/workspace/api-keys/{api_key_id}",
            headers={
                "Authorization": "Bearer test",
                "X-Business-Profile-Id": TEST_BP_ID,
            },
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["success"] is True
    assert body["id"] == str(api_key_id)
    # No second-write happened — already revoked.
    assert fake_db.commit.await_count == 0


# ===========================================================================
# BYOK credentials
# ===========================================================================


def test_create_byok_rejects_unknown_provider(monkeypatch):
    fake_db = AsyncMock()
    monkeypatch.setattr(
        workspace_byok_api,
        "resolve_authorized_business_scope",
        AsyncMock(return_value=_scope_for_test()),
    )

    app = _build_app(fake_db, routers=[workspace_byok_api.router])
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/workspace/byok/",
            headers={
                "Authorization": "Bearer test",
                "X-Business-Profile-Id": TEST_BP_ID,
            },
            json={
                "provider": "not_a_real_vendor",
                "label": "team",
                "secret": "sk-test",
            },
        )

    assert resp.status_code == 422, resp.text
    assert "Unknown provider" in resp.text


def test_create_byok_encrypts_secret_and_never_returns_it(monkeypatch):
    fake_db = AsyncMock()
    fake_db.add = MagicMock()
    fake_db.flush = AsyncMock()
    fake_db.commit = AsyncMock()
    fake_db.refresh = AsyncMock()

    captured: dict = {}
    fake_db.add.side_effect = lambda row: captured.setdefault("row", row)

    async def _fake_refresh(row):
        if not row.id:
            row.id = uuid4()
        if not row.created_at:
            row.created_at = datetime.now(timezone.utc)

    fake_db.refresh.side_effect = _fake_refresh

    monkeypatch.setattr(
        workspace_byok_api,
        "resolve_authorized_business_scope",
        AsyncMock(return_value=_scope_for_test()),
    )
    # Dodge the INTEGRATION_ENCRYPTION_KEY env requirement by stubbing the
    # encryption boundary directly.
    monkeypatch.setattr(
        workspace_byok_api,
        "encrypt_secret",
        lambda plaintext: SimpleNamespace(value=f"enc::{plaintext[:6]}"),
    )
    # Stub the validator — otherwise the create endpoint would issue a
    # real HTTPS GET to api.openai.com and (with a junk secret) flip the
    # row's status to "invalid".
    async def _fake_validate(*, provider, plaintext_secret, timeout_seconds=5.0):
        from app.services.byok_validator import ValidationResult
        return ValidationResult(
            valid=True, detail=None, checked_at=datetime.now(timezone.utc)
        )
    monkeypatch.setattr(workspace_byok_api, "validate_byok_key", _fake_validate)

    app = _build_app(fake_db, routers=[workspace_byok_api.router])
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/workspace/byok/",
            headers={
                "Authorization": "Bearer test",
                "X-Business-Profile-Id": TEST_BP_ID,
            },
            json={
                "provider": "openai",
                "label": "team",
                "secret": "sk-real-secret-1234",
                "scopes": [],
                "metadata": {"note": "ci"},
            },
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    # The plaintext secret is never returned.
    assert "secret" not in body
    assert "encrypted_secret" not in body
    assert body["provider"] == "openai"
    assert body["status"] == "active"

    # And what got persisted is the ciphertext.
    stored = captured["row"]
    assert stored.encrypted_secret.startswith("enc::")
    assert "sk-real-secret-1234" not in stored.encrypted_secret


# ===========================================================================
# Usage events
# ===========================================================================


def test_ingest_usage_events_authenticates_by_api_key_and_dedupes(monkeypatch):
    fake_db = AsyncMock()
    fake_db.commit = AsyncMock()

    api_key_row = SimpleNamespace(
        id=uuid4(),
        business_profile_id=UUID(TEST_BP_ID),
        revoked_at=None,
    )

    # Pretend the partial unique index dropped the second event (duplicate
    # request_id). The first event keeps its id; the second is filtered out.
    first_id = uuid4()
    inserted_rows = [(first_id,)]

    class _ReturningResult:
        def fetchall(self):
            return inserted_rows

    select_call_count = {"n": 0}

    async def _fake_execute(stmt):
        sql = str(stmt)
        if "INSERT INTO usage_events" in sql:
            return _ReturningResult()
        if "UPDATE api_keys" in sql:
            return MagicMock()
        # SELECT api_keys: authenticate by hash.
        select_call_count["n"] += 1
        return _ScalarResult(api_key_row)

    fake_db.execute = _fake_execute

    # Mock the api_key_factory to make the test deterministic on the hash
    # check (we don't have a real key to hash).
    monkeypatch.setattr(
        usage_events_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash-value",
    )

    app = _build_app(
        fake_db,
        routers=[usage_events_api.router],
        include_user_dep=False,  # SDK callback: no human-user auth
    )
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/usage/events",
            headers={"Authorization": "Bearer hyb_fakekey"},
            json={
                "events": [
                    {
                        "request_id": "req-1",
                        "provider": "openai",
                        "model": "gpt-4o",
                        "mode": "byok",
                        "input_tokens": 100,
                        "output_tokens": 50,
                        "cost_gbp": 0.0015,
                    },
                    {
                        "request_id": "req-1",  # duplicate — should be deduped
                        "provider": "openai",
                        "model": "gpt-4o",
                        "mode": "byok",
                        "input_tokens": 100,
                        "output_tokens": 50,
                        "cost_gbp": 0.0015,
                    },
                ]
            },
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["accepted"] == 1
    assert body["deduplicated"] == 1


def test_ingest_usage_events_rejects_invalid_key(monkeypatch):
    fake_db = AsyncMock()
    fake_db.execute = AsyncMock(return_value=_ScalarResult(None))

    monkeypatch.setattr(
        usage_events_api.api_key_factory,
        "hash_api_key",
        lambda key: "no-match",
    )

    app = _build_app(
        fake_db,
        routers=[usage_events_api.router],
        include_user_dep=False,
    )
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/usage/events",
            headers={"Authorization": "Bearer hyb_wrongkey"},
            json={"events": []},
        )

    assert resp.status_code == 401
    assert "Invalid or revoked API key" in resp.text


def test_ingest_usage_events_requires_api_key():
    fake_db = AsyncMock()
    app = _build_app(
        fake_db,
        routers=[usage_events_api.router],
        include_user_dep=False,
    )
    with TestClient(app) as client:
        resp = client.post("/api/v1/usage/events", json={"events": []})

    assert resp.status_code == 401
    assert "API key required" in resp.text


def test_usage_summary_aggregates_for_workspace(monkeypatch):
    fake_db = AsyncMock()

    totals_row = _MappingRow(
        input_tokens=1000,
        output_tokens=500,
        cost_gbp=0.42,
        requests=3,
    )

    class _GroupRows:
        def all(self):
            return [
                _MappingRow(
                    bucket="openai",
                    input_tokens=600,
                    output_tokens=300,
                    cost_gbp=0.30,
                    requests=2,
                ),
                _MappingRow(
                    bucket="anthropic",
                    input_tokens=400,
                    output_tokens=200,
                    cost_gbp=0.12,
                    requests=1,
                ),
            ]

    call_counter = {"n": 0}

    async def _fake_execute(stmt):
        call_counter["n"] += 1
        if call_counter["n"] == 1:
            return totals_row
        return _GroupRows()

    fake_db.execute = _fake_execute

    monkeypatch.setattr(
        usage_events_api,
        "resolve_authorized_business_scope",
        AsyncMock(return_value=_scope_for_test()),
    )

    app = _build_app(fake_db, routers=[usage_events_api.router])
    with TestClient(app) as client:
        resp = client.get(
            "/api/v1/usage/summary?window=7d&group_by=provider",
            headers={
                "Authorization": "Bearer test",
                "X-Business-Profile-Id": TEST_BP_ID,
            },
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["totals"] == {
        "input_tokens": 1000,
        "output_tokens": 500,
        "cost_gbp": 0.42,
        "requests": 3,
    }
    assert {p["label"] for p in body["points"]} == {"openai", "anthropic"}
    assert body["meta"]["window"] == "7d"
    assert body["meta"]["group_by"] == "provider"
    # Contract: meta serializes "from" / "to" (not the python alias "from_").
    assert "from" in body["meta"]
    assert "to" in body["meta"]
    assert "from_" not in body["meta"]


def test_list_usage_events_paginates(monkeypatch):
    fake_db = AsyncMock()
    now = datetime.now(timezone.utc)

    rows = [
        SimpleNamespace(
            id=uuid4(),
            ts=now - timedelta(minutes=i),
            provider="openai",
            model="gpt-4o",
            mode="byok",
            input_tokens=10,
            output_tokens=5,
            cached_tokens=0,
            cost_gbp=0.001,
            latency_ms=120,
            status="success",
            route_decision=None,
            adapter_id=None,
        )
        for i in range(3)
    ]

    fake_db.execute = AsyncMock(return_value=_ListResult(rows))

    monkeypatch.setattr(
        usage_events_api,
        "resolve_authorized_business_scope",
        AsyncMock(return_value=_scope_for_test()),
    )

    app = _build_app(fake_db, routers=[usage_events_api.router])
    with TestClient(app) as client:
        resp = client.get(
            "/api/v1/usage/events?limit=2",
            headers={
                "Authorization": "Bearer test",
                "X-Business-Profile-Id": TEST_BP_ID,
            },
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    # We asked for limit=2 and got 3 back — pagination trims and emits cursor.
    assert len(body["events"]) == 2
    assert body["next_cursor"] is not None
