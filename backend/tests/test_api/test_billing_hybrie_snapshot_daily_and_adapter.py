"""Pin the P1 "last-mile" snapshot extensions:

1. ``mtd.daily`` — daily time-series for the Usage-over-time chart.
2. ``mtd.adapter_coverage`` — MI tier distribution for the headline KPI.

These plug the placeholder gaps that shipped in P0.6 ("Detailed time-series
chart coming in P1" and "Lands in P1 once MI adapter telemetry is wired").
The frontend ``HybrieUsagePanel`` reads both directly — these tests pin
the wire shape so a future refactor of the snapshot query can't silently
drop either field.
"""
from __future__ import annotations

import os
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")

from fastapi.testclient import TestClient

from app.api.v1 import billing as billing_api  # noqa: E402

from tests.test_api.test_billing_hybrie_snapshot import (  # noqa: E402
    _AllResult,
    _OneResult,
    _ScalarOneResult,
    _build_app,
)


TEST_BP_ID = "44444444-4444-4444-4444-444444444444"


def _fake_totals(requests: int = 0, cost_gbp: float = 0.0):
    return SimpleNamespace(
        input_tokens=0,
        output_tokens=0,
        cached_tokens=0,
        voice_minutes=0,
        cost_gbp=cost_gbp,
        requests=requests,
    )


def _patch_resolver(monkeypatch):
    async def _resolve(*args: Any, **kwargs: Any) -> tuple[str, dict[str, Any]]:
        return TEST_BP_ID, {"id": TEST_BP_ID, "customer_billing_id": TEST_BP_ID}

    monkeypatch.setattr(billing_api, "_resolve_customer_context", _resolve)


def _patch_no_autumn_events(monkeypatch):
    """The snapshot endpoint reconciles against Autumn via
    ``autumn_service.list_events`` — irrelevant for these tests. Stub it
    to return an empty event list so the test focuses on the DB shapes
    and never reaches out to a real Autumn account."""
    async def _list_events_noop(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return {"events": [], "total": 0}

    monkeypatch.setattr(
        billing_api.autumn_service, "list_events", _list_events_noop
    )


def _execute_seq(rows_by_call: list[Any]):
    """Walk the snapshot's exact 7-call sequence with one row-pack per call."""
    counter = {"n": 0}

    async def _execute(_stmt):
        n = counter["n"]
        counter["n"] += 1
        return rows_by_call[n]

    return _execute


# ───────────────────────────────────────────────────────────────────────────
# Tests
# ───────────────────────────────────────────────────────────────────────────


def test_snapshot_returns_daily_breakdown_in_iso_order(monkeypatch):
    """Each row from the GROUP BY date query lands as one entry in
    ``mtd.daily`` with ISO ``YYYY-MM-DD`` dates and per-day totals."""
    _patch_resolver(monkeypatch)
    _patch_no_autumn_events(monkeypatch)

    daily_rows = [
        SimpleNamespace(day="2026-05-01", requests=3, input_tokens=300, output_tokens=60, cost_gbp=0.012),
        SimpleNamespace(day="2026-05-02", requests=7, input_tokens=700, output_tokens=140, cost_gbp=0.028),
        SimpleNamespace(day="2026-05-04", requests=1, input_tokens=100, output_tokens=20, cost_gbp=0.004),
    ]

    fake_db = AsyncMock()
    fake_db.execute = AsyncMock(side_effect=_execute_seq([
        _OneResult(_fake_totals(requests=11, cost_gbp=0.044)),
        _AllResult([]),                  # by_mode
        _AllResult([]),                  # by_provider
        _ScalarOneResult(0),             # unmetered
        _AllResult(daily_rows),          # daily — the focus of this test
        _AllResult([]),                  # mi models
        _ScalarOneResult(None),          # license
    ]))

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.get(
            "/api/v1/billing/hybrie/snapshot",
            params={"business_profile_id": TEST_BP_ID},
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    daily = body["mtd"]["daily"]
    assert len(daily) == 3
    # ISO order preserved.
    assert [d["date"] for d in daily] == ["2026-05-01", "2026-05-02", "2026-05-04"]
    # Per-day cost rounds GBP → pence correctly (0.028 GBP = 3 pence; rounded).
    assert daily[0]["cost_pence"] == 1
    assert daily[1]["cost_pence"] == 3
    assert daily[2]["requests"] == 1


def test_snapshot_adapter_coverage_dominant_tier_and_pct_sum(monkeypatch):
    """MI rows grouped by model resolve to size-bucket percentages. The
    dominant tier is the highest-share bucket; percentages sum to 100."""
    _patch_resolver(monkeypatch)
    _patch_no_autumn_events(monkeypatch)

    mi_model_rows = [
        # 70 mid-tier requests (canonical MiniMax)
        SimpleNamespace(model="MiniMaxAI/MiniMax-M2.5", requests=70),
        # 20 small-tier (Qwen3-4B)
        SimpleNamespace(model="hybrie-small", requests=20),
        # 10 vision-tier (Qwen2.5-VL)
        SimpleNamespace(model="Qwen/Qwen2.5-VL-72B-Instruct", requests=10),
    ]

    fake_db = AsyncMock()
    fake_db.execute = AsyncMock(side_effect=_execute_seq([
        _OneResult(_fake_totals(requests=100, cost_gbp=1.0)),
        _AllResult([]),
        _AllResult([]),
        _ScalarOneResult(0),
        _AllResult([]),                  # daily
        _AllResult(mi_model_rows),       # mi models — focus
        _ScalarOneResult(None),
    ]))

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.get(
            "/api/v1/billing/hybrie/snapshot",
            params={"business_profile_id": TEST_BP_ID},
        )

    assert resp.status_code == 200, resp.text
    coverage = resp.json()["mtd"]["adapter_coverage"]
    assert coverage["total_mi_requests"] == 100
    assert coverage["dominant_tier"] == "mid"
    # Percentages add up to 100.
    pct_sum = (
        coverage["small_pct"]
        + coverage["mid_pct"]
        + coverage["large_pct"]
        + coverage["vision_pct"]
    )
    assert abs(pct_sum - 100.0) < 0.5, f"pct sum drifted: {pct_sum}"
    assert coverage["mid_pct"] == 70.0
    assert coverage["small_pct"] == 20.0
    assert coverage["vision_pct"] == 10.0


def test_snapshot_adapter_coverage_zero_when_no_mi_usage(monkeypatch):
    """No MI rows → adapter_coverage is the zero/null shape, not a fake
    25/25/25/25 default. The frontend uses this signal to keep the KPI
    in its "—" empty-state."""
    _patch_resolver(monkeypatch)
    _patch_no_autumn_events(monkeypatch)

    fake_db = AsyncMock()
    fake_db.execute = AsyncMock(side_effect=_execute_seq([
        _OneResult(_fake_totals()),
        _AllResult([]),
        _AllResult([]),
        _ScalarOneResult(0),
        _AllResult([]),
        _AllResult([]),                  # ← no MI rows
        _ScalarOneResult(None),
    ]))

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.get(
            "/api/v1/billing/hybrie/snapshot",
            params={"business_profile_id": TEST_BP_ID},
        )

    assert resp.status_code == 200, resp.text
    coverage = resp.json()["mtd"]["adapter_coverage"]
    assert coverage["total_mi_requests"] == 0
    assert coverage["dominant_tier"] is None
    assert coverage["small_pct"] == 0.0
    assert coverage["mid_pct"] == 0.0


def test_snapshot_adapter_coverage_treats_unknown_model_as_mid(monkeypatch):
    """If usage_events has a model string we don't recognise (e.g. a future
    Nebius SKU we haven't mapped yet), it falls into the ``mid`` tier so
    the customer's MI requests still surface in the headline KPI rather
    than being silently dropped."""
    _patch_resolver(monkeypatch)
    _patch_no_autumn_events(monkeypatch)

    mi_model_rows = [
        SimpleNamespace(model="acme/Future-LLM-99B", requests=42),
    ]

    fake_db = AsyncMock()
    fake_db.execute = AsyncMock(side_effect=_execute_seq([
        _OneResult(_fake_totals(requests=42)),
        _AllResult([]),
        _AllResult([]),
        _ScalarOneResult(0),
        _AllResult([]),
        _AllResult(mi_model_rows),
        _ScalarOneResult(None),
    ]))

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.get(
            "/api/v1/billing/hybrie/snapshot",
            params={"business_profile_id": TEST_BP_ID},
        )

    coverage = resp.json()["mtd"]["adapter_coverage"]
    assert coverage["dominant_tier"] == "mid"
    assert coverage["mid_pct"] == 100.0


def test_snapshot_returns_empty_daily_list_when_no_usage(monkeypatch):
    """Empty period → daily is `[]`. The frontend chart fills in zero-points
    between period_start and period_end using its own gap logic."""
    _patch_resolver(monkeypatch)
    _patch_no_autumn_events(monkeypatch)

    fake_db = AsyncMock()
    fake_db.execute = AsyncMock(side_effect=_execute_seq([
        _OneResult(_fake_totals()),
        _AllResult([]),
        _AllResult([]),
        _ScalarOneResult(0),
        _AllResult([]),                  # no daily rows
        _AllResult([]),
        _ScalarOneResult(None),
    ]))

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.get(
            "/api/v1/billing/hybrie/snapshot",
            params={"business_profile_id": TEST_BP_ID},
        )

    assert resp.json()["mtd"]["daily"] == []
