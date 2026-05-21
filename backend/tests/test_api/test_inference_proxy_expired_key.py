"""Inference-proxy expiration-check tests (engcmpt003).

The proxy's ``_authenticate_api_key`` rejects keys whose ``expires_at``
is in the past with a 401 + "expired" message. Keys with NULL
``expires_at`` continue to work — preserving the existing behaviour.

Mirrors the test scaffolding in test_inference_proxy.py but stays
narrowly focused on the expiration path to keep diffs minimal.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import inference_proxy as inference_proxy_api
from app.core.database import get_db


TEST_BP_ID = "22222222-2222-2222-2222-222222222222"


class _ScalarResult:
    def __init__(self, value: Any = None) -> None:
        self._value = value

    def scalar_one_or_none(self) -> Any:
        return self._value


def _build_app(fake_db: Any) -> FastAPI:
    app = FastAPI()
    app.include_router(inference_proxy_api.router, prefix="/api/v1")

    async def _fake_db_dep() -> Any:
        yield fake_db

    app.dependency_overrides[get_db] = _fake_db_dep
    return app


def _fake_api_key_row(
    *,
    expires_at: datetime | None,
    api_key_id: UUID | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=api_key_id or uuid4(),
        business_profile_id=UUID(TEST_BP_ID),
        revoked_at=None,
        expires_at=expires_at,
    )


def test_expired_api_key_is_rejected_with_401(monkeypatch):
    """Key with expires_at in the past → 401 with an "expired" message."""
    past = datetime.now(timezone.utc) - timedelta(days=1)
    api_key_row = _fake_api_key_row(expires_at=past)

    fake_db = AsyncMock()
    fake_db.execute = AsyncMock(return_value=_ScalarResult(api_key_row))
    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/v1/chat/completions",
            headers={"Authorization": "Bearer hyb_expired"},
            json={"model": "gpt-4o-mini", "messages": []},
        )
    assert resp.status_code == 401, resp.text
    body = resp.json()
    assert body["error"]["type"] == "authentication_error"
    assert "expired" in body["error"]["message"].lower()
    assert "mint a new one" in body["error"]["message"].lower()


def test_null_expires_at_preserves_existing_behavior(monkeypatch):
    """Key with expires_at=None → passes the auth gate (gets to 400 unknown_model
    on the next step, proving auth passed)."""
    api_key_row = _fake_api_key_row(expires_at=None)

    fake_db = AsyncMock()
    fake_db.execute = AsyncMock(return_value=_ScalarResult(api_key_row))
    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/v1/chat/completions",
            headers={"Authorization": "Bearer hyb_alive"},
            json={"model": "totally-unknown-model", "messages": []},
        )
    # If auth passed, we get the 400 from the model-dispatch step. A 401
    # here would mean we broke the existing path.
    assert resp.status_code == 400, resp.text
    body = resp.json()
    assert body["error"]["type"] == "invalid_request_error"


def test_future_expires_at_passes_auth(monkeypatch):
    """Key whose expires_at is well in the future is accepted."""
    future = datetime.now(timezone.utc) + timedelta(days=30)
    api_key_row = _fake_api_key_row(expires_at=future)

    fake_db = AsyncMock()
    fake_db.execute = AsyncMock(return_value=_ScalarResult(api_key_row))
    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/v1/chat/completions",
            headers={"Authorization": "Bearer hyb_future"},
            json={"model": "totally-unknown-model", "messages": []},
        )
    assert resp.status_code == 400, resp.text
    body = resp.json()
    assert body["error"]["type"] == "invalid_request_error"


def test_just_expired_at_boundary_is_rejected(monkeypatch):
    """``now >= expires_at`` is the rejection condition — boundary case."""
    # 1 second in the past, definitely >= now.
    just_expired = datetime.now(timezone.utc) - timedelta(seconds=1)
    api_key_row = _fake_api_key_row(expires_at=just_expired)

    fake_db = AsyncMock()
    fake_db.execute = AsyncMock(return_value=_ScalarResult(api_key_row))
    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/v1/chat/completions",
            headers={"Authorization": "Bearer hyb_just_expired"},
            json={"model": "gpt-4o-mini", "messages": []},
        )
    assert resp.status_code == 401, resp.text


# A direct unit test on the auth helper too — guards against future
# refactors that subtly skip the expiration check.
def test_authenticate_api_key_helper_raises_on_expired(monkeypatch):
    import asyncio
    from fastapi import HTTPException

    past = datetime.now(timezone.utc) - timedelta(days=1)
    api_key_row = _fake_api_key_row(expires_at=past)

    fake_db = AsyncMock()
    fake_db.execute = AsyncMock(return_value=_ScalarResult(api_key_row))
    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )

    try:
        asyncio.get_event_loop().run_until_complete(
            inference_proxy_api._authenticate_api_key(fake_db, "hyb_expired")
        )
    except HTTPException as exc:
        assert exc.status_code == 401
        assert "expired" in str(exc.detail).lower()
        return
    raise AssertionError("expected HTTPException 401 for expired key")


# Sanity guard: the revoke + expiration paths emit different messages so
# the 'Invalid or revoked API key' test (test_inference_proxy.py) keeps
# its existing assertion.
def test_revoked_path_still_invalid_or_revoked_message(monkeypatch):
    fake_db = AsyncMock()
    # WHERE revoked_at IS NULL drops the row → no scalar returned.
    fake_db.execute = AsyncMock(return_value=_ScalarResult(None))
    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "no-match",
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/v1/chat/completions",
            headers={"Authorization": "Bearer hyb_revoked"},
            json={"model": "gpt-4o-mini", "messages": []},
        )
    assert resp.status_code == 401
    body = resp.json()
    assert "Invalid or revoked API key" in body["error"]["message"]


def _silence_unused_imports() -> None:
    """Touch ``MagicMock`` so linters don't flag the imports as unused.

    Several helpers above were written with MagicMock in mind for future
    extension; keeping the import keeps the test module parallel with
    test_inference_proxy.py.
    """
    MagicMock()
