"""Tests for the license-mint service.

These tests focus on three layers:

1. **Pure-function** tests for the signing + api-key + byok crypto modules
   that don't touch the DB or HTTP at all.
2. **Router** tests using a `TestClient` with the DB and `get_current_user`
   dependencies overridden by ``AsyncMock``-based fakes (matches the rest
   of this codebase's `tests/test_api/...` patterns — sqlite in tests
   doesn't support JSONB / ARRAY(Text), so we don't exercise the real ORM
   here).
3. **Round-trip** test for the JWT shape (header + claims + signature).
"""
from __future__ import annotations

import base64
import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa
from cryptography.hazmat.primitives import hashes as crypto_hashes
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import deps
from app.api.v1 import licenses as licenses_router_module
from app.core.database import get_db
from app.services.api_key_factory import (
    API_KEY_PREFIX,
    constant_time_equals,
    generate_api_key,
    hash_algorithm,
    hash_api_key,
)
from app.services.byok_storage import (
    EncryptedDbByokStorage,
    retrieve_provider_keys,
    reset_byok_storage_cache,
    store_provider_keys,
)
from app.services.license_signing import (
    EnvLicenseSigner,
    decode_unverified_claims,
    jwt_fingerprint,
    reset_license_signer_cache,
)


# ---------------------------------------------------------------------------
# Test-time signing key (Ed25519)
# ---------------------------------------------------------------------------


def _ed25519_pem_b64() -> str:
    private = ed25519.Ed25519PrivateKey.generate()
    pem = private.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return base64.b64encode(pem).decode("ascii")


def _rsa_pem_b64() -> str:
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return base64.b64encode(pem).decode("ascii")


@pytest.fixture
def env_signer_ed25519():
    os.environ["LICENSE_SIGNING_BACKEND"] = "env"
    os.environ["LICENSE_SIGNING_ALG"] = "EdDSA"
    os.environ["LICENSE_SIGNING_KEY"] = _ed25519_pem_b64()
    reset_license_signer_cache()
    yield EnvLicenseSigner.from_env()
    reset_license_signer_cache()


@pytest.fixture
def env_signer_rs256():
    os.environ["LICENSE_SIGNING_BACKEND"] = "env"
    os.environ["LICENSE_SIGNING_ALG"] = "RS256"
    os.environ["LICENSE_SIGNING_KEY"] = _rsa_pem_b64()
    reset_license_signer_cache()
    yield EnvLicenseSigner.from_env()
    reset_license_signer_cache()


# ---------------------------------------------------------------------------
# api_key_factory
# ---------------------------------------------------------------------------


def test_generate_api_key_format():
    key = generate_api_key()
    assert key.startswith(API_KEY_PREFIX)
    body = key[len(API_KEY_PREFIX):]
    assert body == body.lower()
    # 32 raw bytes -> 52 chars un-padded base32
    assert len(body) == 52


def test_hash_api_key_is_deterministic_and_hex():
    key = generate_api_key()
    h1 = hash_api_key(key)
    h2 = hash_api_key(key)
    assert h1 == h2
    int(h1, 16)  # must be hex
    # blake3 -> 64 hex chars; blake2b-256 fallback -> also 64 hex chars
    assert len(h1) == 64


def test_constant_time_equals():
    a = "abc123"
    assert constant_time_equals(a, a)
    assert not constant_time_equals(a, "abc124")


def test_hash_algorithm_known():
    assert hash_algorithm() in ("blake3", "blake2b-256")


# ---------------------------------------------------------------------------
# license_signing — JWT round-trip
# ---------------------------------------------------------------------------


def _verify_jwt_eddsa(token: str, public_pem: bytes) -> dict[str, Any]:
    h, p, s = token.split(".")
    public_key = serialization.load_pem_public_key(public_pem)
    assert isinstance(public_key, ed25519.Ed25519PublicKey)
    sig = base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
    public_key.verify(sig, f"{h}.{p}".encode("ascii"))
    return json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)))


def _verify_jwt_rs256(token: str, public_pem: bytes) -> dict[str, Any]:
    h, p, s = token.split(".")
    public_key = serialization.load_pem_public_key(public_pem)
    assert isinstance(public_key, rsa.RSAPublicKey)
    sig = base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
    public_key.verify(
        sig,
        f"{h}.{p}".encode("ascii"),
        padding.PKCS1v15(),
        crypto_hashes.SHA256(),
    )
    return json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)))


def _sample_claims() -> dict[str, Any]:
    return {
        "iss": "stimulir-console",
        "sub": str(uuid4()),
        "business_profile_id": str(uuid4()),
        "user_id": str(uuid4()),
        "exp": int((datetime.now(timezone.utc) + timedelta(days=30)).timestamp()),
        "nbf": int(datetime.now(timezone.utc).timestamp()),
        "grace_period_s": 3600,
        "api_key_hash": "a" * 64,
        "features": ["heartbeat", "byok"],
        "tier": "pro",
        "max_qps": 100,
        "inference_mode": "byo_keys",
        "inference": {"allowed_providers": ["openai", "anthropic"]},
        "heartbeat": {
            "enabled": True,
            "url": "https://license.hybrie.io/checkin",
            "interval_s": 3600,
            "grace_attempts": 3,
        },
        "billing": {
            "customer_billing_id": "cus_test",
            "monthly_request_quota": 10000,
            "byok_overage_pct": 5.0,
            "free_tier_daily_requests": 50,
        },
    }


def test_jwt_round_trip_eddsa(env_signer_ed25519):
    claims = _sample_claims()
    token = env_signer_ed25519.sign(claims)
    assert token.count(".") == 2

    decoded = _verify_jwt_eddsa(token, env_signer_ed25519.public_key_pem())
    assert decoded == claims


def test_jwt_round_trip_rs256(env_signer_rs256):
    claims = _sample_claims()
    token = env_signer_rs256.sign(claims)
    assert token.count(".") == 2
    decoded = _verify_jwt_rs256(token, env_signer_rs256.public_key_pem())
    assert decoded == claims


def test_jwt_header_alg_advertised(env_signer_ed25519):
    token = env_signer_ed25519.sign(_sample_claims())
    h = token.split(".")[0]
    header = json.loads(base64.urlsafe_b64decode(h + "=" * (-len(h) % 4)))
    assert header["alg"] == "EdDSA"
    assert header["typ"] == "JWT"


def test_decode_unverified_claims_extracts_sub(env_signer_ed25519):
    claims = _sample_claims()
    token = env_signer_ed25519.sign(claims)
    decoded = decode_unverified_claims(token)
    assert decoded["sub"] == claims["sub"]
    # Garbage in, empty dict out (no exception):
    assert decode_unverified_claims("not.a.jwt") == {}


def test_jwt_fingerprint_is_stable_and_short(env_signer_ed25519):
    token = env_signer_ed25519.sign(_sample_claims())
    fp1 = jwt_fingerprint(token)
    fp2 = jwt_fingerprint(token)
    assert fp1 == fp2
    assert len(fp1) == 16  # blake2b digest_size=8 -> 16 hex chars


# ---------------------------------------------------------------------------
# byok_storage
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _reset_byok():
    reset_byok_storage_cache()
    yield
    reset_byok_storage_cache()


def test_encrypted_db_byok_round_trip():
    license_id = str(uuid4())
    storage = EncryptedDbByokStorage()

    arn = storage.store(license_id, {"openai": "sk-test-1", "anthropic": "ak-test-2"})
    assert arn.startswith("encdb-v1:")

    decrypted = storage.retrieve_with_license_id(license_id, arn)
    assert decrypted == {"openai": "sk-test-1", "anthropic": "ak-test-2"}


def test_encrypted_db_byok_aad_binding_prevents_swap():
    storage = EncryptedDbByokStorage()
    license_a = str(uuid4())
    license_b = str(uuid4())
    arn_a = storage.store(license_a, {"openai": "sk-a"})

    # Decrypting under a different license_id must fail.
    out = storage.retrieve_with_license_id(license_b, arn_a)
    assert out == {}


def test_store_provider_keys_returns_self_contained_arn(monkeypatch):
    monkeypatch.setenv("BYOK_STORAGE_BACKEND", "encrypted_db")
    reset_byok_storage_cache()

    license_id = str(uuid4())
    arn = store_provider_keys(license_id, {"openai": "sk-test"})
    assert arn.startswith("encdb-v1:")
    # The license_id must be embedded between the prefix and the ciphertext
    body = arn[len("encdb-v1:"):]
    assert body.startswith(license_id + ":")


def test_retrieve_provider_keys_reads_self_contained_encrypted_arn(monkeypatch):
    monkeypatch.setenv("BYOK_STORAGE_BACKEND", "encrypted_db")
    reset_byok_storage_cache()

    license_id = str(uuid4())
    arn = store_provider_keys(license_id, {"openai": "sk-test"})

    assert retrieve_provider_keys(license_id, arn) == {"openai": "sk-test"}


def test_store_provider_keys_rejects_empty_payload():
    with pytest.raises(ValueError):
        store_provider_keys(str(uuid4()), {"openai": ""})


# ---------------------------------------------------------------------------
# Router-level tests (DB and auth mocked)
# ---------------------------------------------------------------------------


def _build_app(fake_db: AsyncMock, current_user: dict) -> FastAPI:
    app = FastAPI()
    app.include_router(licenses_router_module.router, prefix="/api/v1")

    async def _fake_db():
        yield fake_db

    async def _fake_user():
        return current_user

    app.dependency_overrides[get_db] = _fake_db
    app.dependency_overrides[deps.get_current_user] = _fake_user
    return app


def _make_fake_db() -> AsyncMock:
    db = AsyncMock()
    db.execute = AsyncMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()

    # Mimic SQLAlchemy populating Python column defaults at flush time.
    # In a mocked session those defaults never fire, but the router
    # depends on row.id and row.created_at being non-None when serialising
    # the response, so we paint them on whatever the route hands us.
    def _populate_defaults(row):
        from datetime import datetime as _dt, timezone as _tz
        from uuid import uuid4 as _uuid4
        if getattr(row, "id", None) is None:
            row.id = _uuid4()
        if getattr(row, "created_at", None) is None:
            row.created_at = _dt.now(_tz.utc)
        if getattr(row, "updated_at", None) is None:
            row.updated_at = row.created_at

    def _add(row):
        _populate_defaults(row)

    async def _flush(*args, **kwargs):
        return None

    async def _refresh(row):
        _populate_defaults(row)

    db.add = MagicMock(side_effect=_add)
    db.flush = AsyncMock(side_effect=_flush)
    db.refresh = AsyncMock(side_effect=_refresh)
    return db


class _ExecuteResult:
    def __init__(self, *, one=None, items=None):
        self._one = one
        self._items = list(items or [])

    def scalar_one_or_none(self):
        return self._one

    def scalars(self):
        items = self._items

        class _Seq:
            def all(self_inner):
                return list(items)

        return _Seq()


def _fake_license_row(**overrides) -> Any:
    """Build a stand-in for a License ORM row."""
    base = dict(
        id=uuid4(),
        business_profile_id=uuid4(),
        customer_user_id=uuid4(),
        jwt="",
        api_key_hash="",
        status="pending",
        inference_mode="byo_keys",
        inference_config={"allowed_providers": ["openai"]},
        features=["heartbeat"],
        tier="pro",
        max_qps=100,
        grace_period_s=3600,
        expires_at=datetime.now(timezone.utc) + timedelta(days=30),
        byok_secret_arn=None,
        customer_billing_id="cus_test",
        monthly_request_quota=10000,
        byok_overage_pct=5.0,
        free_tier_daily_requests=50,
        created_at=datetime.now(timezone.utc),
        approved_at=None,
        revoked_at=None,
        last_used_at=None,
        last_heartbeat_at=None,
    )
    base.update(overrides)
    obj = MagicMock()
    for k, v in base.items():
        setattr(obj, k, v)
    return obj


@pytest.fixture
def admin_user():
    return {
        "id": str(uuid4()),
        "email": "admin@example.com",
        "is_superadmin": True,
    }


@pytest.fixture
def regular_user():
    return {
        "id": str(uuid4()),
        "email": "user@example.com",
        "is_superadmin": False,
    }


def test_create_license_requires_business_profile_id(admin_user, env_signer_ed25519):
    fake_db = _make_fake_db()
    fake_db.execute.return_value = _ExecuteResult(one=MagicMock())  # profile lookup
    app = _build_app(fake_db, admin_user)
    with TestClient(app) as client:
        # Missing business_profile_id -> 422 from pydantic
        response = client.post(
            "/api/v1/licenses",
            json={"tier": "pro", "inference_mode": "byo_keys", "duration_days": 30},
        )
    assert response.status_code == 422


def test_create_license_byo_keys_persists_allowed_providers(
    admin_user, env_signer_ed25519
):
    fake_db = _make_fake_db()
    business_profile_id = uuid4()
    fake_db.execute.return_value = _ExecuteResult(one=MagicMock())  # profile lookup
    app = _build_app(fake_db, admin_user)

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/licenses",
            json={
                "business_profile_id": str(business_profile_id),
                "tier": "starter",
                "inference_mode": "byo_keys",
                "allowed_providers": ["openai", "anthropic"],
                "duration_days": 30,
                "billing_id": "cus_demo",
            },
        )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "pending"
    assert body["inference_mode"] == "byo_keys"
    assert body["inference_config"] == {"allowed_providers": ["openai", "anthropic"]}
    assert body["tier"] == "starter"
    assert body["customer_billing_id"] == "cus_demo"
    fake_db.add.assert_called()
    fake_db.commit.assert_awaited()


def test_create_license_rejects_providers_for_non_byo_keys(admin_user):
    fake_db = _make_fake_db()
    fake_db.execute.return_value = _ExecuteResult(one=MagicMock())
    app = _build_app(fake_db, admin_user)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/licenses",
            json={
                "business_profile_id": str(uuid4()),
                "tier": "pro",
                "inference_mode": "byo_cloud",
                "allowed_providers": ["openai"],
                "duration_days": 30,
            },
        )
    assert response.status_code == 422


def test_create_license_hybrie_cloud_uses_default_markups(admin_user, env_signer_ed25519):
    fake_db = _make_fake_db()
    fake_db.execute.return_value = _ExecuteResult(one=MagicMock())
    app = _build_app(fake_db, admin_user)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/licenses",
            json={
                "business_profile_id": str(uuid4()),
                "tier": "enterprise",
                "inference_mode": "hybrie_cloud",
                "duration_days": 30,
            },
        )
    assert response.status_code == 201, response.text
    cfg = response.json()["inference_config"]
    assert cfg["cloud_endpoint"]
    assert "markup_input_pct" in cfg
    assert "markup_output_pct" in cfg


def test_approve_license_returns_api_key_and_jwt_once(admin_user, env_signer_ed25519):
    license_id = uuid4()
    pending = _fake_license_row(id=license_id, status="pending", api_key_hash="")

    fake_db = _make_fake_db()
    fake_db.execute.return_value = _ExecuteResult(one=pending)
    app = _build_app(fake_db, admin_user)

    with TestClient(app) as client:
        response = client.post(f"/api/v1/licenses/{license_id}/approve")

    assert response.status_code == 200, response.text
    body = response.json()
    assert "api_key" in body
    assert body["api_key"].startswith("hyb_")
    assert body["jwt"].count(".") == 2
    assert body["license"]["status"] == "active"
    # api_key plaintext is not echoed inside the license sub-object
    assert "api_key" not in body["license"]
    # The hash in the JWT must match what got persisted on the row.
    decoded = decode_unverified_claims(body["jwt"])
    assert decoded["api_key_hash"] == hash_api_key(body["api_key"])
    assert decoded["sub"] == str(license_id)
    assert decoded["inference_mode"] == "byo_keys"


def test_approve_license_only_works_on_pending(admin_user, env_signer_ed25519):
    license_id = uuid4()
    already_active = _fake_license_row(
        id=license_id, status="active", api_key_hash="x" * 64
    )
    fake_db = _make_fake_db()
    fake_db.execute.return_value = _ExecuteResult(one=already_active)
    app = _build_app(fake_db, admin_user)
    with TestClient(app) as client:
        response = client.post(f"/api/v1/licenses/{license_id}/approve")
    assert response.status_code == 409


def test_approve_license_requires_admin(regular_user, env_signer_ed25519):
    fake_db = _make_fake_db()
    app = _build_app(fake_db, regular_user)
    with TestClient(app) as client:
        response = client.post(f"/api/v1/licenses/{uuid4()}/approve")
    assert response.status_code == 403


def test_revoke_then_heartbeat_is_unauthorized(admin_user, env_signer_ed25519):
    license_id = uuid4()

    # State: a license that already has a JWT issued.
    signer = env_signer_ed25519
    row = _fake_license_row(id=license_id, status="active", api_key_hash="x" * 64)
    claims = {
        "iss": "stimulir-console",
        "sub": str(license_id),
        "business_profile_id": str(row.business_profile_id),
        "user_id": str(row.customer_user_id),
        "exp": int((datetime.now(timezone.utc) + timedelta(days=30)).timestamp()),
    }
    token = signer.sign(claims)
    row.jwt = token

    fake_db = _make_fake_db()
    fake_db.execute.return_value = _ExecuteResult(one=row)

    # 1) Revoke (admin)
    app = _build_app(fake_db, admin_user)
    with TestClient(app) as client:
        revoke_resp = client.post(f"/api/v1/licenses/{license_id}/revoke")
    assert revoke_resp.status_code == 200
    # The fake_license_row has its `status` set as a plain attribute the
    # router mutates; assert the handler did set it to revoked.
    assert row.status == "revoked"

    # 2) Heartbeat hits the same row (still the only thing the fake DB returns)
    #    -> the handler should refuse because status != active.
    fake_db_2 = _make_fake_db()
    fake_db_2.execute.return_value = _ExecuteResult(one=row)
    app2 = _build_app(fake_db_2, admin_user)  # heartbeat is public, but we still mount
    with TestClient(app2) as client:
        hb = client.post(
            "/api/v1/licenses/heartbeat",
            json={"license_jwt": token},
        )
    assert hb.status_code == 401
    # No body leaks beyond the bare status.
    assert "license_id" not in (hb.text or "")


def test_heartbeat_succeeds_for_active_license(admin_user, env_signer_ed25519):
    license_id = uuid4()
    row = _fake_license_row(id=license_id, status="active", api_key_hash="x" * 64)
    claims = {
        "iss": "stimulir-console",
        "sub": str(license_id),
        "business_profile_id": str(row.business_profile_id),
        "user_id": str(row.customer_user_id),
        "exp": int((datetime.now(timezone.utc) + timedelta(days=30)).timestamp()),
    }
    token = env_signer_ed25519.sign(claims)
    row.jwt = token

    fake_db = _make_fake_db()
    fake_db.execute.return_value = _ExecuteResult(one=row)
    app = _build_app(fake_db, admin_user)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/licenses/heartbeat",
            json={"license_jwt": token},
        )
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "license_id": str(license_id)}


def test_heartbeat_rejects_jwt_mismatch(admin_user, env_signer_ed25519):
    license_id = uuid4()
    row = _fake_license_row(id=license_id, status="active", api_key_hash="x" * 64)
    # Stored JWT is the *new* one
    new_claims = {"iss": "stimulir-console", "sub": str(license_id), "exp": 0}
    row.jwt = env_signer_ed25519.sign(new_claims)

    # Caller presents the *old* one (different claims -> different signature)
    old_claims = {"iss": "stimulir-console", "sub": str(license_id), "exp": 1}
    old_token = env_signer_ed25519.sign(old_claims)

    fake_db = _make_fake_db()
    fake_db.execute.return_value = _ExecuteResult(one=row)
    app = _build_app(fake_db, admin_user)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/licenses/heartbeat",
            json={"license_jwt": old_token},
        )
    assert response.status_code == 401


def test_heartbeat_rejects_malformed_jwt(admin_user):
    fake_db = _make_fake_db()
    app = _build_app(fake_db, admin_user)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/licenses/heartbeat",
            json={"license_jwt": "not-a-real-jwt"},
        )
    assert response.status_code == 401


def test_byok_endpoint_persists_secret_arn(admin_user, env_signer_ed25519):
    license_id = uuid4()
    row = _fake_license_row(
        id=license_id,
        status="active",
        inference_mode="byo_keys",
        api_key_hash="x" * 64,
        byok_secret_arn=None,
    )

    fake_db = _make_fake_db()
    fake_db.execute.return_value = _ExecuteResult(one=row)
    app = _build_app(fake_db, admin_user)
    with TestClient(app) as client:
        response = client.post(
            f"/api/v1/licenses/{license_id}/byok",
            json={"openai": "sk-test", "anthropic": "ak-test"},
        )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["secret_arn"].startswith("encdb-v1:")
    assert body["providers_set"] == ["anthropic", "openai"]
    assert row.byok_secret_arn == body["secret_arn"]


def test_byok_metadata_endpoint_returns_safe_provider_metadata(admin_user, env_signer_ed25519):
    license_id = uuid4()
    secret_arn = store_provider_keys(str(license_id), {"openai": "sk-test-1234"})
    row = _fake_license_row(
        id=license_id,
        status="active",
        inference_mode="byo_keys",
        api_key_hash="x" * 64,
        byok_secret_arn=secret_arn,
    )

    fake_db = _make_fake_db()
    fake_db.execute.return_value = _ExecuteResult(one=row)
    app = _build_app(fake_db, admin_user)
    with TestClient(app) as client:
        response = client.get(f"/api/v1/licenses/{license_id}/byok")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["has_secret"] is True
    assert body["providers"] == [
        {
            "provider": "openai",
            "configured": True,
            "key_hint": "...1234",
            "fingerprint": body["providers"][0]["fingerprint"],
        }
    ]
    assert body["providers"][0]["fingerprint"]
    assert "sk-test" not in response.text


def test_byok_delete_provider_removes_key(admin_user, env_signer_ed25519):
    license_id = uuid4()
    secret_arn = store_provider_keys(
        str(license_id),
        {"openai": "sk-test-1234", "anthropic": "ak-test-5678"},
    )
    row = _fake_license_row(
        id=license_id,
        status="active",
        inference_mode="byo_keys",
        api_key_hash="x" * 64,
        byok_secret_arn=secret_arn,
    )

    fake_db = _make_fake_db()
    fake_db.execute.return_value = _ExecuteResult(one=row)
    app = _build_app(fake_db, admin_user)
    with TestClient(app) as client:
        response = client.delete(f"/api/v1/licenses/{license_id}/byok/openai")

    assert response.status_code == 200, response.text
    body = response.json()
    assert [provider["provider"] for provider in body["providers"]] == ["anthropic"]
    assert row.byok_secret_arn
    assert retrieve_provider_keys(str(license_id), row.byok_secret_arn) == {"anthropic": "ak-test-5678"}
    fake_db.commit.assert_awaited()


def test_byok_endpoint_rejects_non_byo_keys_modes(admin_user, env_signer_ed25519):
    license_id = uuid4()
    row = _fake_license_row(
        id=license_id, status="active", inference_mode="hybrie_cloud"
    )
    fake_db = _make_fake_db()
    fake_db.execute.return_value = _ExecuteResult(one=row)
    app = _build_app(fake_db, admin_user)
    with TestClient(app) as client:
        response = client.post(
            f"/api/v1/licenses/{license_id}/byok",
            json={"openai": "sk-test"},
        )
    assert response.status_code == 409


def test_rotate_key_issues_new_credentials(admin_user, env_signer_ed25519):
    license_id = uuid4()
    row = _fake_license_row(
        id=license_id,
        status="active",
        api_key_hash="oldhash",
    )
    row.jwt = env_signer_ed25519.sign(
        {"iss": "stimulir-console", "sub": str(license_id), "exp": 0}
    )
    old_jwt = row.jwt

    fake_db = _make_fake_db()
    fake_db.execute.return_value = _ExecuteResult(one=row)
    app = _build_app(fake_db, admin_user)
    with TestClient(app) as client:
        response = client.post(f"/api/v1/licenses/{license_id}/rotate-key")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["api_key"].startswith("hyb_")
    assert body["jwt"] != old_jwt
    decoded = decode_unverified_claims(body["jwt"])
    assert decoded["api_key_hash"] == hash_api_key(body["api_key"])


def test_admin_enable_managed_inference_does_not_mint_secret(
    admin_user,
    monkeypatch,
):
    business_profile_id = uuid4()
    license_id = uuid4()
    row = _fake_license_row(
        id=license_id,
        business_profile_id=business_profile_id,
        status="active",
        inference_mode="byo_keys",
        inference_config={"allowed_providers": ["openai"]},
        features=[],
        api_key_hash="",
        jwt="",
    )

    ensure_customer = AsyncMock(return_value={"id": str(business_profile_id), "products": []})
    monkeypatch.setattr(licenses_router_module, "ensure_customer_default_plan", ensure_customer)

    autumn = MagicMock()
    autumn.attach = AsyncMock(return_value={"ok": True})
    monkeypatch.setattr(licenses_router_module, "autumn_service", autumn)

    reconcile = AsyncMock(
        return_value=MagicMock(action="updated", license_id=license_id, tier="starter")
    )
    monkeypatch.setattr(licenses_router_module, "reconcile_license_from_products", reconcile)

    fake_db = _make_fake_db()
    fake_db.execute.return_value = _ExecuteResult(one=row)
    app = _build_app(fake_db, admin_user)

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/licenses/admin/managed-inference/enable",
            json={
                "business_profile_id": str(business_profile_id),
                "customer_id": str(business_profile_id),
            },
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == str(license_id)
    assert body["inference_mode"] == "hybrie_cloud"
    assert body["api_key_hash"] == ""
    assert row.jwt == ""
    autumn.attach.assert_awaited_once()
    reconcile.assert_awaited_once()


def test_each_inference_mode_round_trip_through_create(
    admin_user, env_signer_ed25519
):
    cases = [
        (
            "byo_keys",
            {"allowed_providers": ["openai", "gemini"]},
            {"allowed_providers": ["openai", "gemini"]},
        ),
        ("byo_cloud", {}, {}),
        (
            "hybrie_cloud",
            {
                "cloud_endpoint": "https://cloud.hybrie.io",
                "markup_input_pct": 9.5,
                "markup_output_pct": 14.0,
                "rate_card_version": "2026-05-10",
            },
            None,  # asserted by-key below
        ),
    ]
    for inference_mode, payload_extra, expected_cfg in cases:
        fake_db = _make_fake_db()
        fake_db.execute.return_value = _ExecuteResult(one=MagicMock())
        app = _build_app(fake_db, admin_user)
        body = {
            "business_profile_id": str(uuid4()),
            "tier": "pro",
            "inference_mode": inference_mode,
            "duration_days": 30,
        }
        body.update(payload_extra)
        with TestClient(app) as client:
            response = client.post("/api/v1/licenses", json=body)
        assert response.status_code == 201, response.text
        cfg = response.json()["inference_config"]
        if expected_cfg is not None:
            assert cfg == expected_cfg
        else:  # hybrie_cloud — assert essential keys are present
            for k in (
                "cloud_endpoint",
                "rate_card_version",
                "markup_input_pct",
                "markup_output_pct",
            ):
                assert k in cfg
            assert cfg["markup_input_pct"] == 9.5
            assert cfg["markup_output_pct"] == 14.0
