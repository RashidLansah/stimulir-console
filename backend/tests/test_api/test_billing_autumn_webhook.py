"""Tests for the Autumn webhook endpoint.

``POST /api/v1/billing/webhooks/autumn`` is a Svix-signed inbound that
mints/updates/revokes Licenses based on ``customer.products.updated``
events. All tests bypass the real Svix verifier by monkey-patching
``verify_and_parse``, except for one integration-style test that signs a
payload end-to-end to prove the verifier path is wired correctly.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.api.v1 import billing as billing_api
from app.core.database import get_db
from app.services import autumn_webhook_verifier
from app.services import license_provisioning as lp


# ---------------------------------------------------------------------------
# Test app builder + fixtures
# ---------------------------------------------------------------------------


def _build_app(fake_db) -> FastAPI:
    app = FastAPI()
    app.include_router(billing_api.router, prefix="/api/v1/billing")

    async def _fake_db_dep():
        yield fake_db

    app.dependency_overrides[get_db] = _fake_db_dep
    return app


def _fake_db():
    """Mock AsyncSession good enough for the webhook handler.

    The handler calls:
      - ``db.execute(...)``  (delegated to reconcile_license_from_products, mocked out)
      - ``db.commit()``      (after successful reconcile)
      - ``db.rollback()``    (on reconcile failure)
    We use AsyncMock for commit/rollback and let the reconcile mock control
    the side effect.
    """
    db = AsyncMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()
    return db


def test_webhook_insecure_override_rejected_in_production(monkeypatch):
    from app.core.config import settings as live_settings

    monkeypatch.setattr(live_settings, "ENVIRONMENT", "production")
    monkeypatch.setenv(autumn_webhook_verifier._INSECURE_ENV, "1")

    with pytest.raises(RuntimeError, match="STIMULIR_AUTUMN_WEBHOOK_INSECURE"):
        autumn_webhook_verifier.assert_secure_webhook_configuration()


def test_webhook_insecure_override_allowed_outside_production(monkeypatch):
    from app.core.config import settings as live_settings

    monkeypatch.setattr(live_settings, "ENVIRONMENT", "development")
    monkeypatch.setenv(autumn_webhook_verifier._INSECURE_ENV, "1")

    autumn_webhook_verifier.assert_secure_webhook_configuration()


@pytest.fixture
def patched_verify(monkeypatch):
    """Default: verifier returns whatever we put in fake_payload_var."""

    payload_holder: dict = {}

    def _set_payload(payload: dict) -> None:
        payload_holder["value"] = payload

    async def _fake_verify(*, headers, raw_body):
        if "value" not in payload_holder:
            raise AssertionError("test forgot to set the fake payload")
        return payload_holder["value"]

    monkeypatch.setattr(billing_api, "verify_and_parse", _fake_verify)
    return _set_payload


# ---------------------------------------------------------------------------
# 401 paths
# ---------------------------------------------------------------------------


def test_webhook_returns_401_on_missing_headers(monkeypatch):
    """No svix headers -> verifier raises -> 401."""
    db = _fake_db()
    app = _build_app(db)

    async def _raise_missing(*, headers, raw_body):
        raise autumn_webhook_verifier.WebhookVerificationError("missing svix headers")

    monkeypatch.setattr(billing_api, "verify_and_parse", _raise_missing)

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/billing/webhooks/autumn",
            content=b'{"type":"customer.products.updated"}',
            headers={"Content-Type": "application/json"},
        )

    assert resp.status_code == 401, resp.text
    body = resp.json()
    assert "invalid webhook signature" in str(body)


def test_webhook_returns_401_on_bad_signature(monkeypatch):
    """Verifier raises on signature mismatch -> 401."""
    db = _fake_db()
    app = _build_app(db)

    async def _raise_bad_sig(*, headers, raw_body):
        raise autumn_webhook_verifier.WebhookVerificationError("invalid signature")

    monkeypatch.setattr(billing_api, "verify_and_parse", _raise_bad_sig)

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/billing/webhooks/autumn",
            content=b'{"type":"customer.products.updated"}',
            headers={
                "svix-id": "msg_test",
                "svix-timestamp": "1700000000",
                "svix-signature": "v1,deadbeef",
                "Content-Type": "application/json",
            },
        )

    assert resp.status_code == 401, resp.text


# ---------------------------------------------------------------------------
# Unknown event types -> 200, handled=False
# ---------------------------------------------------------------------------


def test_webhook_acks_unknown_event_type(patched_verify, monkeypatch):
    """Some other Autumn event type -> ack with handled=False, no DB writes."""
    db = _fake_db()
    app = _build_app(db)

    patched_verify({"type": "customer.created", "data": {"customer": {}}})

    # Spy on reconcile to make sure we never call it.
    reconcile_spy = AsyncMock()
    monkeypatch.setattr(billing_api, "reconcile_license_from_products", reconcile_spy)

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/billing/webhooks/autumn",
            content=b'{"ignored":"by_test"}',
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True
    assert body["handled"] is False
    assert body["event"] == "customer.created"
    reconcile_spy.assert_not_called()


# ---------------------------------------------------------------------------
# Reconciliation outcomes
# ---------------------------------------------------------------------------


def _make_customer_payload(*, customer_id: str, product_ids: list[str]) -> dict:
    return {
        "type": "customer.products.updated",
        "data": {
            "customer": {
                "id": customer_id,
                "products": [
                    {"id": pid, "status": "active"} for pid in product_ids
                ],
            }
        },
    }


def test_webhook_mints_license_for_hybrie_product(patched_verify, monkeypatch):
    """customer.products.updated with HybrIE product -> reconcile + 200."""
    db = _fake_db()
    app = _build_app(db)

    bp_id = uuid4()
    new_license_id = uuid4()
    patched_verify(
        _make_customer_payload(
            customer_id=str(bp_id), product_ids=["hybrie-mi-metered"]
        )
    )

    reconcile_mock = AsyncMock(
        return_value=lp.LicenseReconciliationResult(
            action="minted",
            license_id=new_license_id,
            tier="starter",
        )
    )
    monkeypatch.setattr(billing_api, "reconcile_license_from_products", reconcile_mock)

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/billing/webhooks/autumn",
            content=b'{"ignored":"by_test"}',
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True
    assert body["handled"] is True
    assert body["action"] == "minted"
    assert body["license_id"] == str(new_license_id)
    assert body["tier"] == "starter"
    db.commit.assert_awaited_once()

    reconcile_mock.assert_awaited_once()
    call_kwargs = reconcile_mock.await_args.kwargs
    assert call_kwargs["business_profile_id"] == bp_id
    assert call_kwargs["active_product_ids"] == ["hybrie-mi-metered"]


def test_webhook_updates_license_on_tier_change(patched_verify, monkeypatch):
    """Existing License + tier change -> action='updated'."""
    db = _fake_db()
    app = _build_app(db)

    bp_id = uuid4()
    license_id = uuid4()
    patched_verify(
        _make_customer_payload(
            customer_id=str(bp_id), product_ids=["hybrie-mi-metered"]
        )
    )

    monkeypatch.setattr(
        billing_api,
        "reconcile_license_from_products",
        AsyncMock(
            return_value=lp.LicenseReconciliationResult(
                action="updated",
                license_id=license_id,
                tier="pro",
            )
        ),
    )

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/billing/webhooks/autumn",
            content=b'{"ignored":"by_test"}',
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["action"] == "updated"
    assert body["tier"] == "pro"
    assert body["license_id"] == str(license_id)


def test_webhook_revokes_license_when_products_empty(patched_verify, monkeypatch):
    """Customer cancelled all products -> reconcile returns 'revoked'."""
    db = _fake_db()
    app = _build_app(db)

    bp_id = uuid4()
    license_id = uuid4()
    patched_verify(
        _make_customer_payload(customer_id=str(bp_id), product_ids=[])
    )

    monkeypatch.setattr(
        billing_api,
        "reconcile_license_from_products",
        AsyncMock(
            return_value=lp.LicenseReconciliationResult(
                action="revoked",
                license_id=license_id,
                tier="starter",
            )
        ),
    )

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/billing/webhooks/autumn",
            content=b'{"ignored":"by_test"}',
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["action"] == "revoked"
    assert body["license_id"] == str(license_id)


def test_webhook_idempotent_noop_on_duplicate_event(patched_verify, monkeypatch):
    """Same product set arriving twice -> reconcile returns 'noop'."""
    db = _fake_db()
    app = _build_app(db)

    bp_id = uuid4()
    license_id = uuid4()
    patched_verify(
        _make_customer_payload(
            customer_id=str(bp_id), product_ids=["hybrie-mi-metered"]
        )
    )

    monkeypatch.setattr(
        billing_api,
        "reconcile_license_from_products",
        AsyncMock(
            return_value=lp.LicenseReconciliationResult(
                action="noop",
                license_id=license_id,
                tier="starter",
            )
        ),
    )

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/billing/webhooks/autumn",
            content=b'{"ignored":"by_test"}',
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["action"] == "noop"
    assert body["license_id"] == str(license_id)


def test_webhook_skipped_no_owner(patched_verify, monkeypatch):
    """Workspace has no owner row -> reconcile returns skipped_no_owner."""
    db = _fake_db()
    app = _build_app(db)

    bp_id = uuid4()
    patched_verify(
        _make_customer_payload(
            customer_id=str(bp_id), product_ids=["hybrie-mi-metered"]
        )
    )

    monkeypatch.setattr(
        billing_api,
        "reconcile_license_from_products",
        AsyncMock(
            return_value=lp.LicenseReconciliationResult(
                action="skipped_no_owner",
            )
        ),
    )

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/billing/webhooks/autumn",
            content=b'{"ignored":"by_test"}',
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["action"] == "skipped_no_owner"
    assert body["license_id"] is None


# ---------------------------------------------------------------------------
# Defensive parsing
# ---------------------------------------------------------------------------


def test_webhook_skips_non_uuid_customer_id(patched_verify, monkeypatch):
    """A customer id that isn't a UUID (e.g. an Autumn-internal sandbox id)
    is acknowledged but not reconciled."""
    db = _fake_db()
    app = _build_app(db)

    patched_verify(
        _make_customer_payload(
            customer_id="cus_test_sandbox",
            product_ids=["hybrie-mi-metered"],
        )
    )

    reconcile_spy = AsyncMock()
    monkeypatch.setattr(billing_api, "reconcile_license_from_products", reconcile_spy)

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/billing/webhooks/autumn",
            content=b'{"ignored":"by_test"}',
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["handled"] is False
    assert body["reason"] == "non_uuid_customer"
    reconcile_spy.assert_not_called()


def test_webhook_skips_when_customer_object_missing(patched_verify, monkeypatch):
    """payload.data has no customer + no products field -> ack handled=False."""
    db = _fake_db()
    app = _build_app(db)

    patched_verify({"type": "customer.products.updated", "data": {"other": "stuff"}})

    reconcile_spy = AsyncMock()
    monkeypatch.setattr(billing_api, "reconcile_license_from_products", reconcile_spy)

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/billing/webhooks/autumn",
            content=b'{"ignored":"by_test"}',
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["handled"] is False
    assert body["reason"] == "no_customer_object"
    reconcile_spy.assert_not_called()


# ---------------------------------------------------------------------------
# Integration test: real Svix sign + verify round-trip
# ---------------------------------------------------------------------------


def test_webhook_verifies_real_svix_signature(monkeypatch):
    """Use the real ``svix.webhooks.Webhook`` to sign a payload, then prove
    the verifier accepts it end-to-end. This is the only test that exercises
    the actual signature path; everything else mocks ``verify_and_parse``.
    """
    from svix.webhooks import Webhook

    # Svix sample secret format: whsec_<base64>. We generate a fresh one
    # so we don't share secrets between tests.
    import base64
    import os as _os

    secret_bytes = _os.urandom(24)
    secret = "whsec_" + base64.b64encode(secret_bytes).decode("ascii")

    # Point the verifier at our test secret.
    from app.core.config import settings as live_settings
    monkeypatch.setattr(live_settings, "AUTUMN_WEBHOOK_SECRET", SecretStr(secret))
    # Force the insecure override OFF so we exercise the real signature path.
    monkeypatch.delenv(autumn_webhook_verifier._INSECURE_ENV, raising=False)

    bp_id = uuid4()
    payload_obj = _make_customer_payload(
        customer_id=str(bp_id), product_ids=["hybrie-mi-metered"]
    )
    body_bytes = json.dumps(payload_obj).encode("utf-8")
    msg_id = "msg_" + uuid4().hex
    # Sign + advertise the SAME timestamp. ``Webhook.sign`` floors the
    # datetime to seconds internally; we mirror that in the header.
    now_dt = datetime.now(timezone.utc)
    now_ts = str(int(now_dt.timestamp()))

    # Pass the decoded body string to sign() so the signature matches the
    # one ``verify`` computes after decoding the inbound bytes.
    signer = Webhook(secret)
    signature = signer.sign(msg_id, now_dt, body_bytes.decode("utf-8"))

    db = _fake_db()
    app = _build_app(db)

    # Stub reconcile so we only test the verifier wiring.
    new_license_id = uuid4()
    monkeypatch.setattr(
        billing_api,
        "reconcile_license_from_products",
        AsyncMock(
            return_value=lp.LicenseReconciliationResult(
                action="minted",
                license_id=new_license_id,
                tier="starter",
            )
        ),
    )

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/billing/webhooks/autumn",
            content=body_bytes,
            headers={
                "svix-id": msg_id,
                "svix-timestamp": now_ts,
                "svix-signature": signature,
                "Content-Type": "application/json",
            },
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["action"] == "minted"
    assert body["license_id"] == str(new_license_id)


def test_webhook_real_svix_rejects_bad_signature(monkeypatch):
    """End-to-end: signing with one secret + verifying with another -> 401."""
    from svix.webhooks import Webhook
    import base64
    import os as _os

    real_secret = "whsec_" + base64.b64encode(_os.urandom(24)).decode("ascii")
    wrong_secret = "whsec_" + base64.b64encode(_os.urandom(24)).decode("ascii")

    from app.core.config import settings as live_settings
    monkeypatch.setattr(
        live_settings, "AUTUMN_WEBHOOK_SECRET", SecretStr(wrong_secret)
    )
    monkeypatch.delenv(autumn_webhook_verifier._INSECURE_ENV, raising=False)

    bp_id = uuid4()
    body_bytes = json.dumps(
        _make_customer_payload(
            customer_id=str(bp_id), product_ids=["hybrie-mi-metered"]
        )
    ).encode("utf-8")
    msg_id = "msg_" + uuid4().hex
    now_dt = datetime.now(timezone.utc)
    now_ts = str(int(now_dt.timestamp()))

    # Sign with real_secret, but the server only knows wrong_secret -> reject.
    signature = Webhook(real_secret).sign(msg_id, now_dt, body_bytes.decode("utf-8"))

    db = _fake_db()
    app = _build_app(db)

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/billing/webhooks/autumn",
            content=body_bytes,
            headers={
                "svix-id": msg_id,
                "svix-timestamp": now_ts,
                "svix-signature": signature,
                "Content-Type": "application/json",
            },
        )

    assert resp.status_code == 401, resp.text
