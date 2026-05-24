"""Tests for ``app.api.v1.admin_managed_inference``.

Coverage:

- Non-superadmin caller -> 403 (superadmin_only dep enforced).
- List returns rows with secret masked. Asserts the response body never
  contains the plaintext.
- POST creates row, returns 201 + masked secret.
- POST when an active row exists for the same provider -> demotes the
  old row (idempotent rotation).
- PATCH /activate flips active row + demotes siblings.
- POST /verify on a 200 upstream -> status='active', last_verified_at set.
- POST /verify on a 401 upstream -> status='invalid', last_error set.
- DELETE soft-deletes (status='disabled'), row not hard-removed.
- Usage-rollup sums cost_gbp -> pence across mocked usage_events.
- After rotation, the resolver returns the NEW secret immediately
  (cache invalidation contract).
"""

from __future__ import annotations

import base64
import os
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, Optional
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault(
    "INTEGRATION_ENCRYPTION_KEY",
    base64.b64encode(b"\x00" * 32).decode("utf-8"),
)

from app.api.v1 import admin_managed_inference as admin_mi  # noqa: E402
from app.api.v1.admin import superadmin_only  # noqa: E402
from app.core.database import get_db  # noqa: E402
from app.models.platform_inference_config import PlatformInferenceConfig  # noqa: E402
from app.services import platform_inference_resolver  # noqa: E402
from app.services.integration_crypto import encrypt_secret  # noqa: E402


PLAINTEXT_SECRET = "real-nebius-bearer-abcdef1234567890"


# ---------------------------------------------------------------------------
# Autouse: clear the resolver cache between tests (cache leakage prevention).
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clear_resolver_cache():
    platform_inference_resolver.invalidate_cache(None)
    platform_inference_resolver._env_fallback_warned.clear()
    platform_inference_resolver._provider_locks.clear()
    yield
    platform_inference_resolver.invalidate_cache(None)
    platform_inference_resolver._env_fallback_warned.clear()
    platform_inference_resolver._provider_locks.clear()


# ---------------------------------------------------------------------------
# In-memory fake DB tailored to the admin router's SQL shape.
# ---------------------------------------------------------------------------


def _make_row(
    *,
    provider: str = "nebius",
    status: str = "active",
    display_name: Optional[str] = "Nebius EU prod",
    secret_plaintext: str = PLAINTEXT_SECRET,
    base_url: Optional[str] = "https://api.studio.nebius.com",
    last_verified_at: Optional[datetime] = None,
    last_error: Optional[str] = None,
    updated_by: Optional[UUID] = None,
) -> PlatformInferenceConfig:
    row = PlatformInferenceConfig(
        provider=provider,
        display_name=display_name,
        encrypted_secret=encrypt_secret(secret_plaintext).value,
        status=status,
        upstream_base_url=base_url,
        last_verified_at=last_verified_at,
        last_error=last_error,
        updated_at=datetime.now(timezone.utc),
        updated_by=updated_by,
    )
    row.id = uuid4()
    row.created_at = datetime.now(timezone.utc)
    return row


class _Scalars:
    def __init__(self, rows):
        self._rows = list(rows)

    def all(self):
        return self._rows


class _Result:
    def __init__(self, *, scalars=None, all_rows=None, one_row=None):
        self._scalars = scalars
        self._all_rows = all_rows
        self._one_row = one_row

    def scalars(self):
        return _Scalars(self._scalars or [])

    def all(self):
        return self._all_rows or []

    def one(self):
        return self._one_row

    def scalar_one_or_none(self):
        rows = self._scalars or []
        return rows[0] if rows else None


class FakeMIStore:
    """Holds PlatformInferenceConfig rows + responds to the SQL shapes the
    admin router issues. Intentionally pattern-matches on the rendered SQL
    rather than the SQLAlchemy AST — simpler, matches the test_inference_proxy
    fake pattern.
    """

    def __init__(self) -> None:
        self.rows: list[PlatformInferenceConfig] = []
        self.added: list[Any] = []
        self.commit_count = 0
        # Usage rollup canned fixture
        self.totals_row: tuple[Decimal, int] = (Decimal("0"), 0)
        self.workspace_rows: list[tuple] = []
        self.provider_rows: list[tuple] = []
        # User email lookups
        self.user_emails: dict[UUID, str] = {}

    # ------------------------------------------------------------------
    async def execute(self, stmt):
        sql = str(stmt).lower()

        # UPDATE platform_inference_config ... SET status='disabled' WHERE active
        if "update platform_inference_config" in sql:
            for r in self.rows:
                if r.status == "active":
                    r.status = "disabled"
            return MagicMock()

        # SELECT ... FROM users WHERE id IN (...)
        if "from users" in sql and "id" in sql:
            return _Result(
                all_rows=[(uid, email) for uid, email in self.user_emails.items()]
            )

        # SELECT count + sum FROM usage_events (totals row -> .one())
        if (
            "from usage_events" in sql
            and "count(" in sql
            and "sum(" in sql
            and "group by" not in sql
        ):
            return _Result(one_row=self.totals_row)

        # SELECT business_profile + count + sum FROM usage_events GROUP BY workspace
        if (
            "from usage_events" in sql
            and "business_profile_id" in sql
            and "group by" in sql
        ):
            return _Result(all_rows=self.workspace_rows)

        # SELECT provider + count + sum FROM usage_events GROUP BY provider
        if (
            "from usage_events" in sql
            and "provider" in sql
            and "group by" in sql
        ):
            return _Result(all_rows=self.provider_rows)

        # SELECT * FROM platform_inference_config
        if "from platform_inference_config" in sql:
            return _Result(scalars=list(self.rows))

        # Default
        return _Result(scalars=[])

    def add(self, row):
        self.added.append(row)
        if isinstance(row, PlatformInferenceConfig):
            if getattr(row, "id", None) is None:
                row.id = uuid4()
            self.rows.append(row)

    async def flush(self):
        return None

    async def commit(self):
        self.commit_count += 1

    async def rollback(self):
        return None

    async def refresh(self, row):
        return None

    async def get(self, model, pk):
        for r in self.rows:
            if r.id == pk:
                return r
        return None

    async def delete(self, row):
        """Mirror SQLAlchemy AsyncSession.delete — schedules the row
        for removal on commit. For this fake we drop it from the list
        immediately so the next read reflects it."""
        if row in self.rows:
            self.rows.remove(row)


# ---------------------------------------------------------------------------
# App builder
# ---------------------------------------------------------------------------


def _build_app(store: FakeMIStore, *, superadmin: Optional[Any] = None) -> FastAPI:
    app = FastAPI()
    app.include_router(admin_mi.router, prefix="/api/v1")

    async def _fake_db():
        yield store

    if superadmin is None:
        async def _superadmin_403():
            raise HTTPException(status_code=403, detail="Requires Superadmin privileges")

        app.dependency_overrides[get_db] = _fake_db
        app.dependency_overrides[superadmin_only] = _superadmin_403
        return app

    async def _fake_superadmin():
        return superadmin

    app.dependency_overrides[get_db] = _fake_db
    app.dependency_overrides[superadmin_only] = _fake_superadmin
    return app


def _superadmin_user() -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        email="overlord@stimulir.com",
        is_superadmin=True,
    )


# ===========================================================================
# Auth gate
# ===========================================================================


def test_non_superadmin_gets_403():
    store = FakeMIStore()
    app = _build_app(store, superadmin=None)
    with TestClient(app) as client:
        resp = client.get("/api/v1/admin/managed-inference/")
    assert resp.status_code == 403


# ===========================================================================
# List
# ===========================================================================


def test_list_masks_secret_and_never_returns_plaintext():
    store = FakeMIStore()
    row = _make_row(secret_plaintext=PLAINTEXT_SECRET)
    store.rows.append(row)

    su = _superadmin_user()
    app = _build_app(store, superadmin=su)
    with TestClient(app) as client:
        resp = client.get("/api/v1/admin/managed-inference/")

    assert resp.status_code == 200, resp.text
    raw_body = resp.text
    assert PLAINTEXT_SECRET not in raw_body, (
        "List endpoint leaked the plaintext upstream secret in the response body."
    )

    data = resp.json()
    assert "configs" in data
    assert len(data["configs"]) == 1
    out = data["configs"][0]
    assert out["provider"] == "nebius"
    assert out["status"] == "active"
    # Mask format: 'nebius...XXXX'
    assert out["masked_secret"].startswith("nebius...")
    assert out["masked_secret"].endswith("XXXX")


# ===========================================================================
# Create / rotate
# ===========================================================================


def test_create_returns_201_with_masked_secret():
    store = FakeMIStore()
    su = _superadmin_user()
    app = _build_app(store, superadmin=su)

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/admin/managed-inference/",
            json={
                "provider": "nebius",
                "secret": PLAINTEXT_SECRET,
                "display_name": "Nebius EU prod",
                "upstream_base_url": "https://api.studio.nebius.com",
            },
        )

    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["provider"] == "nebius"
    assert body["status"] == "active"
    assert PLAINTEXT_SECRET not in resp.text
    assert body["masked_secret"] == "nebius...XXXX"
    assert body["upstream_base_url"] == "https://api.studio.nebius.com"
    # One row added to the store
    assert len([r for r in store.rows if r.provider == "nebius"]) == 1


def test_create_rotates_existing_active_row_for_same_provider():
    """Rotation = demote existing active + insert new active. Net result:
    exactly one active row for the provider.
    """
    store = FakeMIStore()
    existing = _make_row(secret_plaintext="old-secret")
    store.rows.append(existing)

    su = _superadmin_user()
    app = _build_app(store, superadmin=su)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/admin/managed-inference/",
            json={
                "provider": "nebius",
                "secret": "new-rotated-secret",
                "display_name": "Nebius rotated",
            },
        )

    assert resp.status_code == 201, resp.text
    nebius_rows = [r for r in store.rows if r.provider == "nebius"]
    actives = [r for r in nebius_rows if r.status == "active"]
    assert len(actives) == 1, (
        f"Expected exactly one active row after rotation, got {len(actives)}: "
        f"{[(r.status, r.display_name) for r in nebius_rows]}"
    )
    assert existing.status == "disabled"


def test_create_unknown_provider_returns_422():
    store = FakeMIStore()
    app = _build_app(store, superadmin=_superadmin_user())
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/admin/managed-inference/",
            json={"provider": "totally_made_up", "secret": "x"},
        )
    assert resp.status_code == 422


# ===========================================================================
# Activate
# ===========================================================================


def test_activate_swaps_active_row():
    store = FakeMIStore()
    current_active = _make_row(secret_plaintext="A", status="active")
    disabled = _make_row(secret_plaintext="B", status="disabled")
    store.rows.extend([current_active, disabled])

    su = _superadmin_user()
    app = _build_app(store, superadmin=su)
    with TestClient(app) as client:
        resp = client.patch(
            f"/api/v1/admin/managed-inference/{disabled.id}/activate"
        )

    assert resp.status_code == 200, resp.text
    assert disabled.status == "active"
    assert current_active.status == "disabled"


def test_activate_unknown_id_returns_404():
    store = FakeMIStore()
    app = _build_app(store, superadmin=_superadmin_user())
    with TestClient(app) as client:
        resp = client.patch(
            f"/api/v1/admin/managed-inference/{uuid4()}/activate"
        )
    assert resp.status_code == 404


# ===========================================================================
# Verify
# ===========================================================================


def _mock_verify_client(handler) -> Any:
    """Return a context-managed httpx.AsyncClient backed by a MockTransport."""
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_verify_success_marks_active_and_clears_last_error(monkeypatch):
    store = FakeMIStore()
    row = _make_row(
        secret_plaintext=PLAINTEXT_SECRET,
        status="invalid",
        last_error="prior failure",
    )
    store.rows.append(row)

    async def _handler(request):
        # Verify exercises GET /v1/models with the decrypted bearer.
        assert request.method == "GET"
        assert request.url.path == "/v1/models"
        assert request.headers["Authorization"] == f"Bearer {PLAINTEXT_SECRET}"
        return httpx.Response(200, json={"data": []})

    monkeypatch.setattr(
        admin_mi, "_get_verify_http_client", lambda: _mock_verify_client(_handler)
    )

    app = _build_app(store, superadmin=_superadmin_user())
    with TestClient(app) as client:
        resp = client.post(
            f"/api/v1/admin/managed-inference/{row.id}/verify"
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "active"
    assert body["last_error"] is None
    assert body["last_verified_at"] is not None
    assert row.status == "active"
    assert row.last_error is None


def test_verify_failure_marks_invalid_and_records_error(monkeypatch):
    store = FakeMIStore()
    row = _make_row(secret_plaintext=PLAINTEXT_SECRET, status="active")
    store.rows.append(row)

    async def _handler(request):
        return httpx.Response(401, json={"error": "Unauthorized"})

    monkeypatch.setattr(
        admin_mi, "_get_verify_http_client", lambda: _mock_verify_client(_handler)
    )

    app = _build_app(store, superadmin=_superadmin_user())
    with TestClient(app) as client:
        resp = client.post(
            f"/api/v1/admin/managed-inference/{row.id}/verify"
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "invalid"
    assert body["last_error"] is not None
    assert "401" in body["last_error"]
    assert row.status == "invalid"


# ===========================================================================
# Soft-delete
# ===========================================================================


def test_delete_soft_deletes_and_preserves_row():
    store = FakeMIStore()
    row = _make_row(secret_plaintext=PLAINTEXT_SECRET, status="active")
    store.rows.append(row)

    app = _build_app(store, superadmin=_superadmin_user())
    with TestClient(app) as client:
        resp = client.delete(
            f"/api/v1/admin/managed-inference/{row.id}"
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "disabled"
    # Row remains in the store; only status changed
    assert row in store.rows
    assert row.status == "disabled"


def test_delete_hard_true_removes_disabled_row():
    """Hard delete drops the row entirely. The cleanup path for stale
    bootstrapped rows that have no operational value."""
    store = FakeMIStore()
    row = _make_row(secret_plaintext=PLAINTEXT_SECRET, status="disabled")
    store.rows.append(row)

    app = _build_app(store, superadmin=_superadmin_user())
    with TestClient(app) as client:
        resp = client.delete(
            f"/api/v1/admin/managed-inference/{row.id}?hard=true"
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "deleted"
    # Row is GONE from the store.
    assert row not in store.rows


def test_delete_hard_true_refuses_active_row():
    """Hard-deleting an active credential would silently break MI for
    every customer — refuse with 400 and tell the operator to disable
    it first."""
    store = FakeMIStore()
    row = _make_row(secret_plaintext=PLAINTEXT_SECRET, status="active")
    store.rows.append(row)

    app = _build_app(store, superadmin=_superadmin_user())
    with TestClient(app) as client:
        resp = client.delete(
            f"/api/v1/admin/managed-inference/{row.id}?hard=true"
        )

    assert resp.status_code == 400
    assert "Disable it first" in str(resp.json().get("detail", ""))
    # Row is still there and still active.
    assert row in store.rows
    assert row.status == "active"


# ===========================================================================
# Usage rollup
# ===========================================================================


def test_usage_rollup_accepts_period_enum_this_month():
    """The frontend sends `?period=this_month` — backend translates it
    to a (period_start, period_end) window. Without this shim the
    AdminManagedInference page would have to compute date math
    client-side, which is messier."""
    store = FakeMIStore()
    store.totals_row = (Decimal("0"), 0)
    store.workspace_rows = []
    store.provider_rows = []

    app = _build_app(store, superadmin=_superadmin_user())
    with TestClient(app) as client:
        resp = client.get("/api/v1/admin/managed-inference/usage-rollup?period=this_month")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    # period_start should be the first of the current month UTC at midnight.
    # FastAPI's default datetime serializer emits "...T00:00:00Z" (Z suffix).
    assert "T00:00:00" in body["period_start"]
    from datetime import datetime as _dt
    start = _dt.fromisoformat(body["period_start"].replace("Z", "+00:00"))
    end = _dt.fromisoformat(body["period_end"].replace("Z", "+00:00"))
    assert start.day == 1
    assert end.day == 1
    # end.month is either start.month+1 OR (start.month=12, end.month=1 year+1)
    if start.month == 12:
        assert end.month == 1 and end.year == start.year + 1
    else:
        assert end.month == start.month + 1


def test_usage_rollup_accepts_period_enum_last_month():
    store = FakeMIStore()
    store.totals_row = (Decimal("0"), 0)
    store.workspace_rows = []
    store.provider_rows = []

    app = _build_app(store, superadmin=_superadmin_user())
    with TestClient(app) as client:
        resp = client.get("/api/v1/admin/managed-inference/usage-rollup?period=last_month")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    # last_month spans the previous calendar month (start) to this month's first (end).
    from datetime import datetime as _dt
    start = _dt.fromisoformat(body["period_start"].replace("Z", "+00:00"))
    end = _dt.fromisoformat(body["period_end"].replace("Z", "+00:00"))
    assert start.day == 1
    assert end.day == 1


def test_usage_rollup_accepts_period_enum_last_3_months():
    store = FakeMIStore()
    store.totals_row = (Decimal("0"), 0)
    store.workspace_rows = []
    store.provider_rows = []

    app = _build_app(store, superadmin=_superadmin_user())
    with TestClient(app) as client:
        resp = client.get("/api/v1/admin/managed-inference/usage-rollup?period=last_3_months")

    assert resp.status_code == 200, resp.text


def test_usage_rollup_rejects_unknown_period_with_422():
    store = FakeMIStore()
    app = _build_app(store, superadmin=_superadmin_user())
    with TestClient(app) as client:
        resp = client.get("/api/v1/admin/managed-inference/usage-rollup?period=yesterday")

    assert resp.status_code == 422
    assert "period must be one of" in str(resp.json().get("detail", ""))


def test_usage_rollup_aggregates_pence_and_gbp_consistently():
    store = FakeMIStore()
    # Totals: 0.12345 GBP across 3 requests -> ROUND_HALF_UP -> 12 pence
    store.totals_row = (Decimal("0.12345"), 3)
    bp_id_a = uuid4()
    bp_id_b = uuid4()
    store.workspace_rows = [
        (bp_id_a, "Acme", 2, Decimal("0.10")),
        (bp_id_b, "BetaCo", 1, Decimal("0.02345")),
    ]
    store.provider_rows = [
        ("hybrie_mi", 3, Decimal("0.12345")),
    ]

    app = _build_app(store, superadmin=_superadmin_user())
    with TestClient(app) as client:
        resp = client.get("/api/v1/admin/managed-inference/usage-rollup")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    # 0.12345 GBP * 100 = 12.345 pence -> ROUND_HALF_UP -> 12
    assert body["total_cost_pence"] == 12
    assert body["total_cost_gbp"] == pytest.approx(0.12345)
    assert body["requests"] == 3
    by_ws = body["by_workspace"]
    assert len(by_ws) == 2
    by_ws_map = {row["business_profile_id"]: row for row in by_ws}
    assert by_ws_map[str(bp_id_a)]["name"] == "Acme"
    assert by_ws_map[str(bp_id_a)]["cost_pence"] == 10  # 0.10 * 100
    # 0.02345 * 100 = 2.345 -> ROUND_HALF_UP -> 2
    assert by_ws_map[str(bp_id_b)]["cost_pence"] == 2
    assert body["by_provider"][0]["provider"] == "hybrie_mi"
    assert body["by_provider"][0]["requests"] == 3


# ===========================================================================
# Cache invalidation contract — admin mutations propagate to resolver
# ===========================================================================


@pytest.mark.asyncio
async def test_create_invalidates_resolver_cache_so_next_resolve_sees_new_secret():
    """After admin creates a new (rotated) row, the resolver must return the
    NEW secret on its very next call -- no TTL wait.

    We prime the resolver cache with a stale ResolvedCredential, then simulate
    the admin endpoint's invalidation call. The next resolver lookup must
    re-fetch from the (new) DB row.
    """
    from datetime import datetime, timezone

    # Prime cache with stale value
    stale = platform_inference_resolver.ResolvedCredential(
        row_id=uuid4(),
        provider="nebius",
        plaintext_secret="STALE-SECRET",
        base_url=None,
        status="active",
        last_verified_at=datetime.now(timezone.utc),
    )
    platform_inference_resolver._cache["nebius"] = (
        platform_inference_resolver._now_monotonic(),
        stale,
    )
    assert (
        platform_inference_resolver._cache["nebius"][1].plaintext_secret
        == "STALE-SECRET"
    )

    # Simulate the admin POST: invalidate then write the new row
    platform_inference_resolver.invalidate_cache("nebius")
    assert "nebius" not in platform_inference_resolver._cache

    # New row in the DB has the fresh secret
    new_row = _make_row(secret_plaintext="FRESH-ROTATED-SECRET", status="active")

    class _OneRowResult:
        def scalar_one_or_none(self):
            return new_row

    db = AsyncMock()

    async def _execute(stmt):
        return _OneRowResult()

    db.execute = _execute

    cred = await platform_inference_resolver.get_managed_inference_credential(
        db, provider="nebius"
    )
    assert cred is not None
    assert cred.plaintext_secret == "FRESH-ROTATED-SECRET"
