"""Tests for ``GET /api/v1/billing/hybrie/snapshot``.

The endpoint aggregates ``usage_events`` for the current month, joins
the active License (for tier + quota), and tries a best-effort
reconciliation against Autumn (a failure there must not fail the
endpoint).

Five DB execute calls run in this order in the handler (billing.py
``get_hybrie_snapshot``):

  1. totals (``.one()``)            — single row mapping
  2. by_mode (``.all()``)            — list of rows
  3. by_provider (``.all()``)        — list of rows
  4. unmetered_count (``.scalar_one()``)
  5. active License (``.scalar_one_or_none()``)

Each test substitutes ``db.execute`` with a counter-driven side-effect
so we can hand back exactly the right shape per step.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import deps
from app.api.v1 import billing as billing_api
from app.core.database import get_db


TEST_USER_ID = "11111111-1111-1111-1111-111111111111"
TEST_BP_ID = "22222222-2222-2222-2222-222222222222"


def _fake_user() -> dict:
    return {"id": TEST_USER_ID, "email": "test@example.com", "is_superadmin": False}


def _customer_data() -> dict:
    return {"name": "Acme", "email": "owner@acme.test"}


class _TotalsRow:
    """Stand-in for the totals row — the handler uses attribute access
    (``totals_row.input_tokens``), not the ``._mapping`` shape.
    """

    def __init__(
        self,
        *,
        input_tokens=0,
        output_tokens=0,
        cached_tokens=0,
        voice_minutes=0,
        cost_gbp=0,
        requests=0,
    ):
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.cached_tokens = cached_tokens
        self.voice_minutes = voice_minutes
        self.cost_gbp = cost_gbp
        self.requests = requests


class _OneResult:
    def __init__(self, row):
        self._row = row

    def one(self):
        return self._row


class _AllResult:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _ScalarOneResult:
    def __init__(self, value):
        self._value = value

    def scalar_one(self):
        return self._value

    def scalar_one_or_none(self):
        return self._value


def _build_app(fake_db) -> FastAPI:
    app = FastAPI()
    app.include_router(billing_api.router, prefix="/api/v1/billing")

    async def _fake_db_dep():
        yield fake_db

    app.dependency_overrides[get_db] = _fake_db_dep
    app.dependency_overrides[deps.get_current_user] = _fake_user
    return app


def _make_execute_seq(
    *,
    totals,
    by_mode,
    by_provider,
    unmetered_count,
    license_row,
    daily=None,
    mi_models=None,
):
    """Build a ``db.execute`` side-effect that walks the 7 calls the
    handler makes, returning each shape in turn.

    Sequence pinned by the snapshot endpoint
    (``app.api.v1.billing.get_hybrie_snapshot``):

      1. totals row              -> _OneResult (single row)
      2. by_mode rows            -> _AllResult
      3. by_provider rows        -> _AllResult
      4. unmetered count         -> _ScalarOneResult
      5. daily breakdown         -> _AllResult        (P1 — daily time-series)
      6. mi model breakdown      -> _AllResult        (P1 — adapter coverage)
      7. active license          -> _ScalarOneResult

    Tests that don't care about the new daily/mi-models data can omit
    those kwargs — they default to empty lists, which yields an empty
    chart and a zeroed adapter coverage card on the client.

    Using a counter (not a ``side_effect=[a, b, ...]`` list) because
    AsyncMock's side_effect=list semantics are awkward when the
    return values need to be the wrappers (``_OneResult`` / ``_AllResult``).
    """
    counter = {"n": 0}
    daily_rows = list(daily or [])
    mi_model_rows = list(mi_models or [])

    async def _execute(_stmt):
        counter["n"] += 1
        n = counter["n"]
        if n == 1:
            return _OneResult(totals)
        if n == 2:
            return _AllResult(by_mode)
        if n == 3:
            return _AllResult(by_provider)
        if n == 4:
            return _ScalarOneResult(unmetered_count)
        if n == 5:
            return _AllResult(daily_rows)
        if n == 6:
            return _AllResult(mi_model_rows)
        if n == 7:
            return _ScalarOneResult(license_row)
        raise AssertionError(f"unexpected db.execute call #{n}")

    return _execute


# ── 400 when business_profile_id is missing ───────────────────────────


def test_snapshot_returns_400_when_business_profile_id_missing(monkeypatch):
    """The endpoint defers to ``_resolve_customer_context`` which raises
    HTTPException(400) when the query param is absent.

    We do NOT mock the resolver here — that's the path under test.
    """
    fake_db = AsyncMock()

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.get(
            "/api/v1/billing/hybrie/snapshot",
            headers={"Authorization": "Bearer test"},
        )

    assert resp.status_code == 400, resp.text
    assert "business_profile_id is required" in resp.text


# ── 200 with empty snapshot when no usage_events ──────────────────────


def test_snapshot_returns_zeroed_mtd_when_no_events(monkeypatch):
    """No usage_events in the period -> totals all zero, by_mode/by_provider
    empty arrays, license null.
    """
    fake_db = AsyncMock()
    fake_db.execute = AsyncMock(
        side_effect=_make_execute_seq(
            totals=_TotalsRow(),
            by_mode=[],
            by_provider=[],
            unmetered_count=0,
            license_row=None,
        )
    )

    monkeypatch.setattr(
        billing_api,
        "_resolve_customer_context",
        AsyncMock(return_value=(TEST_BP_ID, _customer_data())),
    )
    # Autumn reconciliation: return empty list so we focus on the DB shape.
    monkeypatch.setattr(
        billing_api.autumn_service,
        "list_events",
        AsyncMock(return_value={"events": [], "total": 0}),
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.get(
            f"/api/v1/billing/hybrie/snapshot?business_profile_id={TEST_BP_ID}",
            headers={"Authorization": "Bearer test"},
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["customer_id"] == TEST_BP_ID
    assert body["mtd"]["input_tokens"] == 0
    assert body["mtd"]["output_tokens"] == 0
    assert body["mtd"]["cost_pence"] == 0
    assert body["mtd"]["cost_gbp"] == 0.0
    assert body["mtd"]["requests"] == 0
    assert body["mtd"]["by_mode"] == []
    assert body["mtd"]["by_provider"] == []
    assert body["license"] is None
    assert body["unmetered_event_count"] == 0
    assert body["autumn_events"] == []


# ── 200 populated MTD when events exist ───────────────────────────────


def test_snapshot_aggregates_mtd_totals_and_rounds_cost_pence(monkeypatch):
    """3 events seeded (mix of MI + BYOK). The handler sums tokens and
    converts cost_gbp -> cost_pence via ``int(round(cost_gbp * 100))``.

    £1.235 -> 124 pence (banker's rounding via ``round()`` on .5 of even
    is "round-half-to-even" but ``round(123.5)`` returns 124 because
    float repr of 1.235 is 1.2349999...; we assert the exact computed
    pence the handler would produce).
    """
    fake_db = AsyncMock()

    totals = _TotalsRow(
        input_tokens=2000,
        output_tokens=800,
        cached_tokens=300,
        voice_minutes=2,
        cost_gbp=1.235,
        requests=3,
    )
    by_mode = [
        SimpleNamespace(
            mode="mi",
            requests=2,
            input_tokens=1500,
            output_tokens=600,
            cost_gbp=1.235,
        ),
        SimpleNamespace(
            mode="byok",
            requests=1,
            input_tokens=500,
            output_tokens=200,
            cost_gbp=0,
        ),
    ]
    by_provider = [
        SimpleNamespace(
            provider="openai",
            requests=2,
            input_tokens=1500,
            output_tokens=600,
            cost_gbp=1.235,
        ),
        SimpleNamespace(
            provider="anthropic",
            requests=1,
            input_tokens=500,
            output_tokens=200,
            cost_gbp=0,
        ),
    ]
    fake_db.execute = AsyncMock(
        side_effect=_make_execute_seq(
            totals=totals,
            by_mode=by_mode,
            by_provider=by_provider,
            unmetered_count=0,
            license_row=None,
        )
    )

    monkeypatch.setattr(
        billing_api,
        "_resolve_customer_context",
        AsyncMock(return_value=(TEST_BP_ID, _customer_data())),
    )
    monkeypatch.setattr(
        billing_api.autumn_service,
        "list_events",
        AsyncMock(return_value={"events": [], "total": 0}),
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.get(
            f"/api/v1/billing/hybrie/snapshot?business_profile_id={TEST_BP_ID}",
            headers={"Authorization": "Bearer test"},
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["mtd"]["input_tokens"] == 2000
    assert body["mtd"]["output_tokens"] == 800
    assert body["mtd"]["cached_tokens"] == 300
    assert body["mtd"]["requests"] == 3
    # 1.235 -> 124 (round-half-up via int(round(x * 100)))
    assert body["mtd"]["cost_pence"] == int(round(1.235 * 100))
    assert body["mtd"]["cost_gbp"] == 1.235

    by_mode_payload = {row["mode"]: row for row in body["mtd"]["by_mode"]}
    assert by_mode_payload["mi"]["requests"] == 2
    assert by_mode_payload["mi"]["cost_pence"] == int(round(1.235 * 100))
    assert by_mode_payload["byok"]["requests"] == 1
    assert by_mode_payload["byok"]["cost_pence"] == 0

    by_provider_payload = {row["provider"]: row for row in body["mtd"]["by_provider"]}
    assert by_provider_payload["openai"]["requests"] == 2
    assert by_provider_payload["anthropic"]["cost_pence"] == 0


# ── License payload + quota_used_pct ──────────────────────────────────


def test_snapshot_includes_license_with_quota_used_pct(monkeypatch):
    """Active License row with monthly_request_quota -> the endpoint
    computes ``round(100 * mtd.requests / monthly_request_quota, 2)``.

    requests=350, quota=1000 -> 35.0%.
    """
    fake_db = AsyncMock()

    license_id = uuid4()
    license_row = SimpleNamespace(
        id=license_id,
        tier="pro",
        inference_mode="hybrie_cloud",
        monthly_request_quota=1000,
        byok_overage_pct=5.0,
        free_tier_daily_requests=50,
        status="active",
    )

    totals = _TotalsRow(requests=350, cost_gbp=0)
    fake_db.execute = AsyncMock(
        side_effect=_make_execute_seq(
            totals=totals,
            by_mode=[],
            by_provider=[],
            unmetered_count=0,
            license_row=license_row,
        )
    )

    monkeypatch.setattr(
        billing_api,
        "_resolve_customer_context",
        AsyncMock(return_value=(TEST_BP_ID, _customer_data())),
    )
    monkeypatch.setattr(
        billing_api.autumn_service,
        "list_events",
        AsyncMock(return_value={"events": [], "total": 0}),
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.get(
            f"/api/v1/billing/hybrie/snapshot?business_profile_id={TEST_BP_ID}",
            headers={"Authorization": "Bearer test"},
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["license"] is not None
    assert body["license"]["id"] == str(license_id)
    assert body["license"]["tier"] == "pro"
    assert body["license"]["inference_mode"] == "hybrie_cloud"
    assert body["license"]["monthly_request_quota"] == 1000
    assert body["license"]["mtd_request_count"] == 350
    assert body["license"]["quota_used_pct"] == 35.0
    assert body["license"]["byok_overage_pct"] == 5.0
    assert body["license"]["free_tier_daily_requests"] == 50


def test_snapshot_returns_license_null_when_no_active_license(monkeypatch):
    """No active license row -> ``license: null`` in the payload."""
    fake_db = AsyncMock()
    fake_db.execute = AsyncMock(
        side_effect=_make_execute_seq(
            totals=_TotalsRow(requests=5),
            by_mode=[],
            by_provider=[],
            unmetered_count=0,
            license_row=None,
        )
    )

    monkeypatch.setattr(
        billing_api,
        "_resolve_customer_context",
        AsyncMock(return_value=(TEST_BP_ID, _customer_data())),
    )
    monkeypatch.setattr(
        billing_api.autumn_service,
        "list_events",
        AsyncMock(return_value={"events": [], "total": 0}),
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.get(
            f"/api/v1/billing/hybrie/snapshot?business_profile_id={TEST_BP_ID}",
            headers={"Authorization": "Bearer test"},
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["license"] is None


# ── Autumn failure is non-fatal ───────────────────────────────────────


def test_snapshot_handles_autumn_list_events_failure_gracefully(monkeypatch):
    """Autumn reconciliation is best-effort — a 5xx from ``list_events``
    must not surface as a 5xx on this endpoint. The body should still
    return 200 with ``autumn_events: []``.
    """
    from app.services.autumn import AutumnError

    fake_db = AsyncMock()
    fake_db.execute = AsyncMock(
        side_effect=_make_execute_seq(
            totals=_TotalsRow(requests=2, cost_gbp=0.5),
            by_mode=[],
            by_provider=[],
            unmetered_count=0,
            license_row=None,
        )
    )

    monkeypatch.setattr(
        billing_api,
        "_resolve_customer_context",
        AsyncMock(return_value=(TEST_BP_ID, _customer_data())),
    )
    monkeypatch.setattr(
        billing_api.autumn_service,
        "list_events",
        AsyncMock(side_effect=AutumnError("autumn down", status_code=502)),
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.get(
            f"/api/v1/billing/hybrie/snapshot?business_profile_id={TEST_BP_ID}",
            headers={"Authorization": "Bearer test"},
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    # MTD payload still computed from the DB.
    assert body["mtd"]["requests"] == 2
    assert body["mtd"]["cost_pence"] == 50
    # Reconciliation degraded silently to empty.
    assert body["autumn_events"] == []


# ── unmetered_event_count ─────────────────────────────────────────────


def test_snapshot_surfaces_unmetered_event_count(monkeypatch):
    """``unmetered_event_count`` reflects the count of rows in the period
    with ``metered_at IS NULL``. The dashboard uses this to flag the
    backfill CLI as needed.
    """
    fake_db = AsyncMock()
    fake_db.execute = AsyncMock(
        side_effect=_make_execute_seq(
            totals=_TotalsRow(requests=42),
            by_mode=[],
            by_provider=[],
            unmetered_count=17,
            license_row=None,
        )
    )

    monkeypatch.setattr(
        billing_api,
        "_resolve_customer_context",
        AsyncMock(return_value=(TEST_BP_ID, _customer_data())),
    )
    monkeypatch.setattr(
        billing_api.autumn_service,
        "list_events",
        AsyncMock(return_value={"events": [], "total": 0}),
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.get(
            f"/api/v1/billing/hybrie/snapshot?business_profile_id={TEST_BP_ID}",
            headers={"Authorization": "Bearer test"},
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["unmetered_event_count"] == 17
    assert body["mtd"]["requests"] == 42
