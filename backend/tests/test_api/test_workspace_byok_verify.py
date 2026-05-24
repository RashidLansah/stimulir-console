"""End-to-end tests for the workspace BYOK ``/verify`` route and the
validator-aware create flow.

Both routes share the ``_apply_validation_result`` helper, which we
exercise via the public HTTP surface. We avoid real network calls by
monkeypatching ``workspace_byok.validate_byok_key`` in the same way the
existing engineering-compute platform tests do.
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import deps
from app.api.v1 import workspace_byok as workspace_byok_api
from app.core.database import get_db
from app.services.byok_validator import ValidationResult


TEST_USER_ID = "11111111-1111-1111-1111-111111111111"
TEST_BP_ID = "22222222-2222-2222-2222-222222222222"


def _fake_user() -> dict:
    return {"id": TEST_USER_ID, "email": "test@example.com", "is_superadmin": False}


def _scope_for_test() -> SimpleNamespace:
    return SimpleNamespace(business_profile_id=UUID(TEST_BP_ID), profile=None)


class _ScalarResult:
    def __init__(self, value=None):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


def _build_app(fake_db) -> FastAPI:
    app = FastAPI()
    app.include_router(workspace_byok_api.router, prefix="/api/v1")

    async def _fake_db_dep():
        yield fake_db

    app.dependency_overrides[get_db] = _fake_db_dep
    app.dependency_overrides[deps.get_current_user] = _fake_user
    return app


def _stub_encrypt(monkeypatch) -> None:
    monkeypatch.setattr(
        workspace_byok_api,
        "encrypt_secret",
        lambda plaintext: SimpleNamespace(value=f"enc::{plaintext[:6]}"),
    )


def _stub_decrypt(monkeypatch, plaintext: str) -> None:
    monkeypatch.setattr(
        workspace_byok_api,
        "decrypt_secret",
        lambda blob: plaintext,
    )


# ---------------------------------------------------------------------------
# Create with valid key, then re-verify against a flipped validator
# ---------------------------------------------------------------------------


def test_create_then_verify_flips_status_to_invalid(monkeypatch):
    fake_db = AsyncMock()
    fake_db.add = MagicMock()
    fake_db.flush = AsyncMock()
    fake_db.commit = AsyncMock()
    fake_db.refresh = AsyncMock()

    persisted: dict = {}
    fake_db.add.side_effect = lambda row: persisted.setdefault("row", row)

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
    _stub_encrypt(monkeypatch)
    _stub_decrypt(monkeypatch, "sk-real-secret")

    # The validator's behaviour flips between the create and the verify
    # call. First time: valid. Second time: invalid.
    call_log: list[str] = []

    async def _fake_validate(*, provider, plaintext_secret, timeout_seconds=5.0):
        call_log.append(plaintext_secret)
        if len(call_log) == 1:
            return ValidationResult(
                valid=True, detail=None, checked_at=datetime.now(timezone.utc)
            )
        return ValidationResult(
            valid=False,
            detail="401 Unauthorized",
            checked_at=datetime.now(timezone.utc),
        )

    monkeypatch.setattr(workspace_byok_api, "validate_byok_key", _fake_validate)

    app = _build_app(fake_db)
    with TestClient(app) as client:
        # 1) Create — validator returns valid → status active.
        create_resp = client.post(
            "/api/v1/workspace/byok/",
            headers={
                "Authorization": "Bearer test",
                "X-Business-Profile-Id": TEST_BP_ID,
            },
            json={
                "provider": "openai",
                "label": "team",
                "secret": "sk-real-secret",
            },
        )
        assert create_resp.status_code == 200, create_resp.text
        created = create_resp.json()
        assert created["status"] == "active"
        assert created["last_verified_at"] is not None
        assert created["last_error"] is None
        credential_id = created["id"]

        # Wire the row up for the verify-lookup SELECT.
        stored_row = persisted["row"]
        stored_row.id = UUID(credential_id)
        fake_db.execute = AsyncMock(return_value=_ScalarResult(stored_row))

        # 2) Verify — validator now reports 401 → status invalid.
        verify_resp = client.post(
            f"/api/v1/workspace/byok/{credential_id}/verify",
            headers={
                "Authorization": "Bearer test",
                "X-Business-Profile-Id": TEST_BP_ID,
            },
        )
        assert verify_resp.status_code == 200, verify_resp.text
        verified = verify_resp.json()

    assert verified["id"] == credential_id
    assert verified["status"] == "invalid"
    assert verified["last_error"] == "401 Unauthorized"
    assert verified["last_verified_at"] is not None
    # Validator was called exactly twice: once on create, once on verify.
    assert len(call_log) == 2


def test_verify_returns_404_when_credential_missing(monkeypatch):
    fake_db = AsyncMock()
    fake_db.execute = AsyncMock(return_value=_ScalarResult(None))

    monkeypatch.setattr(
        workspace_byok_api,
        "resolve_authorized_business_scope",
        AsyncMock(return_value=_scope_for_test()),
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            f"/api/v1/workspace/byok/{uuid4()}/verify",
            headers={
                "Authorization": "Bearer test",
                "X-Business-Profile-Id": TEST_BP_ID,
            },
        )

    assert resp.status_code == 404
    assert "BYOK credential not found" in resp.text


def test_verify_marks_invalid_when_decrypt_fails(monkeypatch):
    """A corrupt ciphertext column should not 500 — flip to invalid and
    let the operator decide."""
    fake_db = AsyncMock()
    fake_db.commit = AsyncMock()
    fake_db.refresh = AsyncMock()

    row = SimpleNamespace(
        id=uuid4(),
        provider="openai",
        label="team",
        encrypted_secret="totally::garbage",
        status="active",
        last_verified_at=None,
        last_error=None,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    fake_db.execute = AsyncMock(return_value=_ScalarResult(row))

    monkeypatch.setattr(
        workspace_byok_api,
        "resolve_authorized_business_scope",
        AsyncMock(return_value=_scope_for_test()),
    )

    def _boom(blob: str) -> str:
        raise ValueError("bad ciphertext")

    monkeypatch.setattr(workspace_byok_api, "decrypt_secret", _boom)

    # The validator must NOT be called if decrypt blew up.
    validator_calls: list[str] = []

    async def _fake_validate(*, provider, plaintext_secret, timeout_seconds=5.0):
        validator_calls.append(plaintext_secret)
        return ValidationResult(
            valid=True, detail=None, checked_at=datetime.now(timezone.utc)
        )

    monkeypatch.setattr(workspace_byok_api, "validate_byok_key", _fake_validate)

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            f"/api/v1/workspace/byok/{row.id}/verify",
            headers={
                "Authorization": "Bearer test",
                "X-Business-Profile-Id": TEST_BP_ID,
            },
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "invalid"
    assert "decrypt failed" in (body["last_error"] or "")
    assert validator_calls == []


def test_create_with_failing_validator_persists_invalid_status(monkeypatch):
    """The customer should still see the row even if the upfront check
    fails — they can rotate via the provider's dashboard and re-verify."""
    fake_db = AsyncMock()
    fake_db.add = MagicMock()
    fake_db.flush = AsyncMock()
    fake_db.commit = AsyncMock()
    fake_db.refresh = AsyncMock()

    persisted: dict = {}
    fake_db.add.side_effect = lambda row: persisted.setdefault("row", row)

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
    _stub_encrypt(monkeypatch)

    async def _fake_validate(*, provider, plaintext_secret, timeout_seconds=5.0):
        return ValidationResult(
            valid=False,
            detail="401 Unauthorized",
            checked_at=datetime.now(timezone.utc),
        )

    monkeypatch.setattr(workspace_byok_api, "validate_byok_key", _fake_validate)

    app = _build_app(fake_db)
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
                "secret": "sk-fake-bad-key",
            },
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    # The row is still created — the customer just sees status=invalid.
    assert body["status"] == "invalid"
    assert body["last_error"] == "401 Unauthorized"
    assert body["last_verified_at"] is not None

    # And the encrypted secret was persisted regardless.
    stored = persisted["row"]
    assert stored.encrypted_secret.startswith("enc::")
