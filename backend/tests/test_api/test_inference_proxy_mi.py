"""Tests for the Managed Inference (MI) provider router.

The MI router is the completing piece of usage-based billing for the
£50/mo + per-token MI tier (``HybrIE_Pricing_Analysis_v1.md`` §2.2). It
extends the existing inference proxy with:

- A mode-resolution helper (``_resolve_inference_mode``) that picks
  ``mi`` | ``byok`` | ``byoc`` from the ``X-Hybrie-Mode`` header or the
  workspace's active License.
- An MI provider handler (``_handle_mi``) that talks to the HybrIE
  engine, writes ``usage_events`` with ``mode='mi'`` (so the meter fires
  the billable ``FEATURE_COST_PENCE`` track-feature), and shapes the
  response back into OpenAI envelope form.

The tests below pin both surfaces. They reuse the same DB-fake pattern
as ``test_inference_proxy.py`` and stub the HybrIE client + meter at
the import site.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import inference_proxy as inference_proxy_api
from app.core.database import get_db
from app.services import hybrie_inference_client
from app.services.hybrie_inference_client import (
    HybrieCompletionResult,
    HybrieInferenceError,
)


TEST_BP_ID = "33333333-3333-3333-3333-333333333333"


# ---------------------------------------------------------------------------
# Tiny scalar-result shim — mirrors test_inference_proxy.py
# ---------------------------------------------------------------------------


class _ScalarResult:
    def __init__(self, value: Any = None) -> None:
        self._value = value

    def scalar_one_or_none(self) -> Any:
        return self._value


def _fake_api_key_row(api_key_id: UUID | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        id=api_key_id or uuid4(),
        business_profile_id=UUID(TEST_BP_ID),
        revoked_at=None,
    )


def _fake_license(inference_mode: str = "hybrie_cloud") -> SimpleNamespace:
    """License-shaped fake. ``inference_mode`` controls which route
    ``_resolve_inference_mode`` picks downstream.
    """
    return SimpleNamespace(
        id=uuid4(),
        business_profile_id=UUID(TEST_BP_ID),
        status="active",
        inference_mode=inference_mode,
        # Quota guard reads these
        monthly_request_quota=10_000,
        byok_overage_pct=5.0,
        free_tier_daily_requests=50,
        created_at=datetime.now(timezone.utc),
    )


def _build_app(fake_db: Any) -> FastAPI:
    app = FastAPI()
    app.include_router(inference_proxy_api.router, prefix="/api/v1")

    async def _fake_db_dep() -> Any:
        yield fake_db

    app.dependency_overrides[get_db] = _fake_db_dep
    return app


def _build_mi_fake_db(
    api_key_row: SimpleNamespace,
    license_row: SimpleNamespace | None,
) -> AsyncMock:
    """DB fake for MI flows. Matches the BYOK fake but the license SELECT
    returns a row with ``inference_mode='hybrie_cloud'`` so the mode
    resolver picks MI.

    Sequence the proxy issues:
      1. SELECT api_keys (auth)
      2. SELECT licenses (mode resolution — pre-loaded for quota guard)
      3. SELECT licenses (quota guard, redundant if we passed pre-loaded — but
         the mock returns the same row either way)
      4. SELECT count(usage_events) (quota count)
      5. SELECT sum(usage_events.cost_gbp) (per-key credit; skipped if no limit)
      6. UPDATE api_keys (last_used_at) — fires after handler success
    """
    fake_db = AsyncMock()
    fake_db.add = MagicMock()
    fake_db.flush = AsyncMock()
    fake_db.commit = AsyncMock()

    async def _fake_execute(stmt):
        sql = str(stmt).lower()
        if "update api_keys" in sql:
            return MagicMock()
        if "from licenses" in sql:
            return _ScalarResult(license_row)
        if "count(" in sql and "usage_events" in sql:
            return _ScalarResult(0)
        if "sum(" in sql and "usage_events" in sql:
            return _ScalarResult(0)
        if "from api_keys" in sql:
            return _ScalarResult(api_key_row)
        return _ScalarResult(None)

    fake_db.execute = _fake_execute
    return fake_db


def _stub_meter(monkeypatch) -> AsyncMock:
    mock = AsyncMock(return_value=SimpleNamespace(failed=0, metered=1))
    monkeypatch.setattr(
        inference_proxy_api.hybrie_meter,
        "track_hybrie_batch",
        mock,
    )
    return mock


def _stub_hybrie_client(
    monkeypatch,
    *,
    result: HybrieCompletionResult | None = None,
    raise_error: Exception | None = None,
) -> AsyncMock:
    """Replace the HybrIE engine client factory with one that returns a
    deterministic completion result (or raises).
    """
    completion_mock = AsyncMock()
    if raise_error is not None:
        completion_mock.side_effect = raise_error
    else:
        # Use realistic token counts so the resulting cost_gbp rounds to
        # at least 1 pence — sub-penny costs are dropped by the meter
        # (see hybrie_meter._emissions_for_event: drops zero-value pairs).
        # 5000+2500 tokens on hybrie-mid → £0.01422 → 1 pence → billable.
        completion_mock.return_value = result or HybrieCompletionResult(
            response_id="chatcmpl-mi-stub",
            content="hi from mi stub",
            input_tokens=5000,
            output_tokens=2500,
            latency_ms=42,
            finish_reason="stop",
            raw={
                "id": "chatcmpl-mi-stub",
                "object": "chat.completion",
                "model": "hybrie-mid",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "hi from mi stub"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 5000,
                    "completion_tokens": 2500,
                    "total_tokens": 7500,
                },
            },
        )

    fake_client = SimpleNamespace(complete=completion_mock)
    monkeypatch.setattr(
        inference_proxy_api,
        "_get_hybrie_inference_client",
        lambda: fake_client,
    )
    return completion_mock


# ===========================================================================
# Mode resolution unit tests
# ===========================================================================


def test_resolve_inference_mode_returns_mi_for_hybrie_cloud_license():
    """License.inference_mode='hybrie_cloud' → MI."""
    license = _fake_license("hybrie_cloud")
    request = SimpleNamespace(headers={})
    assert (
        inference_proxy_api._resolve_inference_mode(request=request, license=license)
        == "mi"
    )


def test_resolve_inference_mode_returns_byok_for_byo_keys_license():
    """License.inference_mode='byo_keys' → BYOK."""
    license = _fake_license("byo_keys")
    request = SimpleNamespace(headers={})
    assert (
        inference_proxy_api._resolve_inference_mode(request=request, license=license)
        == "byok"
    )


def test_resolve_inference_mode_returns_byoc_for_byo_cloud_license():
    """License.inference_mode='byo_cloud' → BYOC (handler will 501)."""
    license = _fake_license("byo_cloud")
    request = SimpleNamespace(headers={})
    assert (
        inference_proxy_api._resolve_inference_mode(request=request, license=license)
        == "byoc"
    )


def test_resolve_inference_mode_defaults_to_byok_without_license():
    """No license attached → BYOK (legacy proxy behaviour)."""
    request = SimpleNamespace(headers={})
    assert (
        inference_proxy_api._resolve_inference_mode(request=request, license=None)
        == "byok"
    )


def test_resolve_inference_mode_header_overrides_license_mi_to_byok():
    """X-Hybrie-Mode: byok overrides License.inference_mode='hybrie_cloud'."""
    license = _fake_license("hybrie_cloud")
    request = SimpleNamespace(headers={"X-Hybrie-Mode": "byok"})
    assert (
        inference_proxy_api._resolve_inference_mode(request=request, license=license)
        == "byok"
    )


def test_resolve_inference_mode_header_overrides_license_byok_to_mi():
    """X-Hybrie-Mode: mi overrides License.inference_mode='byo_keys'."""
    license = _fake_license("byo_keys")
    request = SimpleNamespace(headers={"X-Hybrie-Mode": "mi"})
    assert (
        inference_proxy_api._resolve_inference_mode(request=request, license=license)
        == "mi"
    )


def test_resolve_inference_mode_invalid_header_falls_through_to_license():
    """Unknown header value → ignore + fall through to license."""
    license = _fake_license("hybrie_cloud")
    request = SimpleNamespace(headers={"X-Hybrie-Mode": "garbage"})
    assert (
        inference_proxy_api._resolve_inference_mode(request=request, license=license)
        == "mi"
    )


# ===========================================================================
# Integration — MI happy path
# ===========================================================================


def test_mi_non_streaming_happy_path_writes_billable_usage_event(monkeypatch):
    """Customer's License.inference_mode='hybrie_cloud' → MI handler →
    usage_event has mode='mi', cost_gbp > 0, and the meter is dispatched
    so Autumn receives the billable hybrie_cost_pence feature.
    """
    api_key_row = _fake_api_key_row()
    license = _fake_license("hybrie_cloud")
    fake_db = _build_mi_fake_db(api_key_row, license)

    captured: dict[str, Any] = {}
    fake_db.add.side_effect = lambda row: captured.setdefault("usage_event", row)

    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )
    meter_mock = _stub_meter(monkeypatch)
    client_mock = _stub_hybrie_client(monkeypatch)

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/v1/chat/completions",
            headers={"Authorization": "Bearer hyb_test"},
            json={
                "model": "hybrie-mid",
                "messages": [{"role": "user", "content": "hi"}],
                "max_tokens": 512,
                "temperature": 0.3,
            },
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["object"] == "chat.completion"
    assert body["choices"][0]["message"]["content"] == "hi from mi stub"
    assert body["usage"]["prompt_tokens"] == 5000
    assert body["usage"]["completion_tokens"] == 2500

    # Usage event written with mode="mi" — this is the billing signal
    usage_event = captured["usage_event"]
    assert usage_event.mode == "mi", "MI handler must tag usage_event with mode='mi'"
    assert usage_event.provider == "hybrie_mi"
    assert usage_event.model == "hybrie-mid"
    assert int(usage_event.input_tokens) == 5000
    assert int(usage_event.output_tokens) == 2500
    assert usage_event.status == "success"
    # Cost must be positive — emissions list in hybrie_meter._emissions_for_event
    # only emits FEATURE_COST_PENCE when cost > 0 + mode == 'mi'.
    cost = Decimal(str(usage_event.cost_gbp))
    assert cost > Decimal("0"), f"MI usage_event must compute a positive cost; got {cost}"

    # End-to-end billing assertion: run the same usage_event through
    # hybrie_meter._emissions_for_event and verify the billable feature
    # ``FEATURE_COST_PENCE`` is emitted. This is the actual revenue
    # signal that Autumn invoices on — without this emission MI traffic
    # is dark, regardless of mode tagging.
    from app.services.hybrie_meter import (
        FEATURE_COST_PENCE,
        _emissions_for_event,
    )

    emissions = _emissions_for_event(usage_event)
    feature_ids = {fid for fid, _ in emissions}
    assert (
        FEATURE_COST_PENCE in feature_ids
    ), f"MI flow must emit billable hybrie_cost_pence; got {sorted(feature_ids)}"

    # Hybrie client was called with the body the customer sent — but the
    # customer-visible MI size bucket (``hybrie-mid``) is translated to the
    # actual upstream model name before forwarding to Nebius (or whichever
    # provider is configured in platform_inference_config). Customers send
    # our public abstraction; the upstream sees its own native namespace.
    #
    # ``hybrie-mid`` must route to ``MiniMaxAI/MiniMax-M2.5`` — the
    # canonical text LLM across the whole Stimulir stack
    # (CODE_RUNTIME_DEFAULT_MODEL, AGENT_OS_RUNTIME_MODEL,
    # DEFAULT_AGENT_MODEL, BOOKKEEPER_AGENT_*_MODEL all default to this).
    # If MI ever diverges from those defaults, the customer's local-dev
    # tools and their MI API calls will silently disagree on outputs —
    # exactly the kind of silent breakage this assertion is here to
    # prevent. Update both this assertion and the broader defaults
    # together if you ever swap the canonical text LLM.
    assert client_mock.await_count == 1
    call_kwargs = client_mock.await_args.kwargs
    assert call_kwargs["model"] == "MiniMaxAI/MiniMax-M2.5"
    assert call_kwargs["max_tokens"] == 512
    assert call_kwargs["temperature"] == 0.3
    assert call_kwargs["stream"] is False

    # Meter dispatched exactly once (one usage_event → one batch)
    assert meter_mock.await_count == 1


def test_mi_handler_overrides_provider_to_hybrie_mi_for_vendor_model_name(monkeypatch):
    """Customer uses a familiar vendor model name (``gpt-4o``). When
    License.inference_mode='hybrie_cloud', the proxy overrides the
    derived provider to ``hybrie_mi`` so MI rate-card + meter fire.
    """
    api_key_row = _fake_api_key_row()
    license = _fake_license("hybrie_cloud")
    fake_db = _build_mi_fake_db(api_key_row, license)

    captured: dict[str, Any] = {}
    fake_db.add.side_effect = lambda row: captured.setdefault("usage_event", row)

    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )
    _stub_meter(monkeypatch)
    _stub_hybrie_client(monkeypatch)

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/v1/chat/completions",
            headers={"Authorization": "Bearer hyb_test"},
            json={
                "model": "gpt-4o",  # vendor name; MI handles internally
                "messages": [{"role": "user", "content": "hi"}],
            },
        )

    assert resp.status_code == 200, resp.text
    usage_event = captured["usage_event"]
    # Provider must be hybrie_mi regardless of model name
    assert usage_event.provider == "hybrie_mi"
    assert usage_event.model == "gpt-4o"
    assert usage_event.mode == "mi"


# ===========================================================================
# Integration — MI failure paths
# ===========================================================================


def test_mi_engine_unreachable_returns_502_and_persists_error_event(monkeypatch):
    """STUB_MODE: HybrIE engine refuses the connection. The handler
    returns 502 + persists an error usage_event so quota counts include
    the failed request.
    """
    api_key_row = _fake_api_key_row()
    license = _fake_license("hybrie_cloud")
    fake_db = _build_mi_fake_db(api_key_row, license)

    captured: dict[str, Any] = {}
    fake_db.add.side_effect = lambda row: captured.setdefault("usage_event", row)

    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )
    _stub_meter(monkeypatch)
    _stub_hybrie_client(
        monkeypatch,
        raise_error=HybrieInferenceError(
            "HybrIE inference engine unreachable (STUB_MODE).",
            status_code=None,
        ),
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/v1/chat/completions",
            headers={"Authorization": "Bearer hyb_test"},
            json={
                "model": "hybrie-mid",
                "messages": [{"role": "user", "content": "hi"}],
            },
        )

    assert resp.status_code == 502, resp.text
    body = resp.json()
    assert body["error"]["type"] == "upstream_error"

    # Error usage_event still written — quota counts must include this
    usage_event = captured["usage_event"]
    assert usage_event.mode == "mi"
    assert usage_event.status == "error"
    assert int(usage_event.input_tokens) == 0
    assert int(usage_event.output_tokens) == 0
    assert Decimal(str(usage_event.cost_gbp)) == Decimal("0")


def test_mi_streaming_returns_503_when_no_managed_credential(monkeypatch):
    """MI streaming is now implemented (it forwards to Nebius's
    OpenAI-compatible SSE). But it still depends on a configured
    ``platform_inference_config.nebius`` row. When the resolver returns
    None (no active row, decrypt failed, etc.) the streaming entrypoint
    must short-circuit with a clear 503 rather than open an HTTP stream
    against an empty URL — that would loop / 502 from the upstream.

    Pins:
      - 200 → would mean we opened a real upstream stream (escapes the test sandbox)
      - 501 → would mean we re-introduced the old "MI streaming not implemented"
      - 503 → the new contract: "no active credential, fix Overlord"
    """
    api_key_row = _fake_api_key_row()
    license = _fake_license("hybrie_cloud")
    fake_db = _build_mi_fake_db(api_key_row, license)

    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )
    _stub_meter(monkeypatch)
    _stub_hybrie_client(monkeypatch)
    # Stub the resolver to return None — simulates the "no active nebius
    # row" failure mode that we want to surface as 503.
    from app.api.v1 import inference_proxy as _ip
    async def _no_credential(*_args, **_kwargs):
        return None
    monkeypatch.setattr(_ip, "get_managed_inference_credential", _no_credential)

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/v1/chat/completions",
            headers={"Authorization": "Bearer hyb_test"},
            json={
                "model": "hybrie-mid",
                "messages": [{"role": "user", "content": "hi"}],
                "stream": True,
            },
        )

    assert resp.status_code == 503, resp.text
    body = resp.json()
    assert body["error"]["type"] == "server_error"
    msg = body["error"]["message"].lower()
    # Operator-actionable wording — should name the table to fix and
    # where to go in the UI.
    assert "managed inference" in msg
    assert "platform_inference_config" in msg or "overlord" in msg


def test_byoc_license_short_circuits_to_501(monkeypatch):
    """License.inference_mode='byo_cloud' → proxy returns 501 with a
    clear message. The customer runs the runtime in their own cloud and
    Stimulir does not proxy that traffic.
    """
    api_key_row = _fake_api_key_row()
    license = _fake_license("byo_cloud")
    fake_db = _build_mi_fake_db(api_key_row, license)

    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/v1/chat/completions",
            headers={"Authorization": "Bearer hyb_test"},
            json={
                "model": "gpt-4o-mini",
                "messages": [{"role": "user", "content": "hi"}],
            },
        )

    assert resp.status_code == 501, resp.text
    body = resp.json()
    assert body["error"]["type"] == "server_error"
    msg = body["error"]["message"].lower()
    assert "byoc" in msg
    assert "runtime" in msg


# ===========================================================================
# Header-based override at integration level
# ===========================================================================


def test_byok_header_override_uses_byok_path_despite_hybrie_cloud_license(monkeypatch):
    """License says MI, header says BYOK → BYOK path is taken. This is the
    ops/testing escape hatch documented in the platform plan.
    """
    api_key_row = _fake_api_key_row()
    license = _fake_license("hybrie_cloud")  # would normally route to MI
    byok_row = SimpleNamespace(
        id=uuid4(),
        business_profile_id=UUID(TEST_BP_ID),
        provider="openai",
        status="active",
        encrypted_secret="enc::openai",
        created_at=datetime.now(timezone.utc),
    )

    # Build a fake db that returns the license + a byok credential for openai
    fake_db = AsyncMock()
    fake_db.add = MagicMock()
    fake_db.flush = AsyncMock()
    fake_db.commit = AsyncMock()

    async def _fake_execute(stmt):
        sql = str(stmt).lower()
        if "update api_keys" in sql:
            return MagicMock()
        if "from licenses" in sql:
            return _ScalarResult(license)
        if "count(" in sql and "usage_events" in sql:
            return _ScalarResult(0)
        if "sum(" in sql and "usage_events" in sql:
            return _ScalarResult(0)
        if "from api_keys" in sql:
            return _ScalarResult(api_key_row)
        if "from byok_credentials" in sql:
            return _ScalarResult(byok_row)
        return _ScalarResult(None)

    fake_db.execute = _fake_execute

    captured: dict[str, Any] = {}
    fake_db.add.side_effect = lambda row: captured.setdefault("usage_event", row)

    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )
    monkeypatch.setattr(
        inference_proxy_api,
        "decrypt_secret",
        lambda enc: "sk-real-vendor-key",
    )
    _stub_meter(monkeypatch)

    import httpx

    async def _fake_post(body, headers):
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-byok",
                "object": "chat.completion",
                "model": "gpt-4o-mini",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "byok response"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 5, "completion_tokens": 7, "total_tokens": 12},
            },
        )

    monkeypatch.setattr(inference_proxy_api, "_post_openai_chat", _fake_post)

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/v1/chat/completions",
            headers={
                "Authorization": "Bearer hyb_test",
                "X-Hybrie-Mode": "byok",
            },
            json={
                "model": "gpt-4o-mini",
                "messages": [{"role": "user", "content": "hi"}],
            },
        )

    assert resp.status_code == 200, resp.text
    usage_event = captured["usage_event"]
    # The override took effect: BYOK path used, mode='byok', provider='openai'
    assert usage_event.mode == "byok"
    assert usage_event.provider == "openai"


# ===========================================================================
# Rate-card sanity check — MI tier
# ===========================================================================


def test_mi_rate_card_present_for_billing_path():
    """The MI tier rates land under the ``hybrie_mi`` key so
    ``_compute_cost_gbp`` produces a non-zero result for the billable
    flow. Without these the meter would skip ``FEATURE_COST_PENCE``."""
    rates = inference_proxy_api.MODEL_RATES.get(inference_proxy_api.MI_PROVIDER_SLUG)
    assert rates is not None
    assert "hybrie-small" in rates
    assert "hybrie-mid" in rates
    assert "hybrie-large" in rates
    for model_id, rate in rates.items():
        assert rate["input_per_1m_usd"] > 0, model_id
        assert rate["output_per_1m_usd"] > 0, model_id


def test_compute_cost_gbp_mi_mid_known_tokens():
    """1000 input + 500 output on hybrie-mid:
    cost_usd = (1000/1e6 * 1.20) + (500/1e6 * 4.80) = 0.0012 + 0.0024 = 0.0036 USD
    cost_gbp = 0.0036 * 0.79 = 0.002844 GBP
    """
    cost = inference_proxy_api._compute_cost_gbp(
        inference_proxy_api.MI_PROVIDER_SLUG, "hybrie-mid", 1000, 500
    )
    expected_usd = (1000 / 1e6 * 1.20) + (500 / 1e6 * 4.80)
    expected = Decimal(str(round(expected_usd * 0.79, 6)))
    assert cost == expected


# Keep this in tests for parity with the byok module — quiet imports.
_ = hybrie_inference_client
