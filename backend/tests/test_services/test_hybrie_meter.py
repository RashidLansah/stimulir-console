"""Tests for ``app.services.hybrie_meter``.

The helper is the bridge between ``usage_events`` rows and Autumn's
billing ``track_feature`` API. Tests cover:

- ``_emissions_for_event`` per-mode shapes (mi / byok / byoc) and the
  zero-value pair skip
- ``_voice_minutes_thousandths`` encoding (1.5 -> 1500, None/0 -> 0)
- ``_gbp_to_pence`` rounding via the cost_pence emission
- ``track_hybrie_usage`` idempotency on ``metered_at`` set, and the
  AutumnError -> False (no bubble) behaviour
- ``track_hybrie_batch`` returns the expected ``MeterResult`` shape and
  issues the correct UPDATE statements on the DB session
- ``build_customer_data`` honours both fields + trims/empties
"""
from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.services import hybrie_meter
from app.services.autumn import AutumnError


def _mi_event(**overrides):
    """Build a ``UsageEvent``-shaped SimpleNamespace for MI mode tests."""
    defaults = dict(
        id=uuid4(),
        business_profile_id=uuid4(),
        mode="mi",
        input_tokens=100,
        output_tokens=50,
        cached_tokens=25,
        minutes_voice=Decimal("1.5"),
        cost_gbp=Decimal("1.23"),
        metered_at=None,
        metered_error_at=None,
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _byok_event(**overrides):
    defaults = dict(
        id=uuid4(),
        business_profile_id=uuid4(),
        mode="byok",
        input_tokens=100,
        output_tokens=50,
        cached_tokens=0,
        minutes_voice=Decimal("0"),
        cost_gbp=Decimal("0"),
        metered_at=None,
        metered_error_at=None,
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _byoc_event(**overrides):
    defaults = dict(
        id=uuid4(),
        business_profile_id=uuid4(),
        mode="byoc",
        input_tokens=100,
        output_tokens=50,
        cached_tokens=0,
        minutes_voice=Decimal("0"),
        cost_gbp=Decimal("0"),
        metered_at=None,
        metered_error_at=None,
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


@pytest.fixture
def fake_track_feature(monkeypatch):
    """Stub ``autumn_service.track_feature`` with an AsyncMock so we can
    inspect per-feature payloads without touching the network.

    Patching the attribute on the singleton instance (not the import
    binding) means every code path that imports ``autumn_service``
    sees the mock.
    """
    mock = AsyncMock()
    monkeypatch.setattr(hybrie_meter.autumn_service, "track_feature", mock)
    return mock


# ── _emissions_for_event ──────────────────────────────────────────────


def test_emissions_for_event_mi_emits_six_pairs_with_cost_pence_rounding():
    """MI mode emits requests + 4 usage fields + cost_pence.

    ``Decimal('1.23')`` -> 123 pence via ``int(round(float(x) * 100))``.
    Float-binary repr of 1.23 is 1.2299999...; ``round`` saves us.
    """
    event = _mi_event()

    emissions = hybrie_meter._emissions_for_event(event)

    assert dict(emissions) == {
        hybrie_meter.FEATURE_REQUESTS_MI: 1,
        hybrie_meter.FEATURE_INPUT_TOKENS: 100,
        hybrie_meter.FEATURE_OUTPUT_TOKENS: 50,
        hybrie_meter.FEATURE_CACHED_TOKENS: 25,
        hybrie_meter.FEATURE_VOICE_MINUTES: 1500,  # 1.5 minutes * 1000
        hybrie_meter.FEATURE_COST_PENCE: 123,  # Decimal('1.23') -> 123
    }
    assert len(emissions) == 6


def test_emissions_for_event_byok_emits_only_request_counter():
    """BYOK never emits cost/tokens — customer pays the vendor direct.

    Only ``hybrie_byok_requests=1`` should fire per row.
    """
    event = _byok_event()

    emissions = hybrie_meter._emissions_for_event(event)

    assert emissions == [(hybrie_meter.FEATURE_REQUESTS_BYOK, 1)]


def test_emissions_for_event_byoc_emits_only_request_counter():
    """BYOC mirrors BYOK — pays the cloud vendor direct."""
    event = _byoc_event()

    emissions = hybrie_meter._emissions_for_event(event)

    assert emissions == [(hybrie_meter.FEATURE_REQUESTS_BYOC, 1)]


def test_emissions_for_event_skips_zero_value_pairs_in_mi():
    """A zero-value pair is dropped to save a no-op Autumn round-trip.

    Build an MI event with input_tokens=0 (everything else also zero)
    so only ``hybrie_mi_requests=1`` survives the filter.
    """
    event = _mi_event(
        input_tokens=0,
        output_tokens=0,
        cached_tokens=0,
        minutes_voice=Decimal("0"),
        cost_gbp=Decimal("0"),
    )

    emissions = hybrie_meter._emissions_for_event(event)

    assert emissions == [(hybrie_meter.FEATURE_REQUESTS_MI, 1)]


# ── _voice_minutes_thousandths ────────────────────────────────────────


def test_voice_minutes_thousandths_encodes_decimal_as_thousandths():
    """1.5 minutes -> 1500 thousandths; 0 and None -> 0."""
    assert hybrie_meter._voice_minutes_thousandths(1.5) == 1500
    assert hybrie_meter._voice_minutes_thousandths(0) == 0
    assert hybrie_meter._voice_minutes_thousandths(None) == 0
    # Decimal path used by the model column.
    assert hybrie_meter._voice_minutes_thousandths(Decimal("2.345")) == 2345


# ── track_hybrie_usage ────────────────────────────────────────────────


async def test_track_hybrie_usage_skips_already_metered_rows(fake_track_feature):
    """Idempotency: rows with ``metered_at`` set must never re-emit.

    The helper returns False without calling Autumn so the caller can
    aggregate skipped rows into the ``MeterResult.skipped_already_metered``
    counter.
    """
    import datetime as _dt

    event = _mi_event(metered_at=_dt.datetime.now(_dt.timezone.utc))

    ok = await hybrie_meter.track_hybrie_usage(event)

    assert ok is False
    assert fake_track_feature.await_count == 0


async def test_track_hybrie_usage_returns_false_on_autumn_error(fake_track_feature):
    """A 5xx from Autumn must not bubble — the SDK callback path is
    fire-and-forget. We log a warning and return False so the caller
    can stamp ``metered_error_at`` for retry.
    """
    fake_track_feature.side_effect = AutumnError("autumn down", status_code=503)

    event = _byok_event()  # single-emission path is enough to verify

    ok = await hybrie_meter.track_hybrie_usage(event)

    assert ok is False
    # The exception was caught; no further calls past the first failure.
    assert fake_track_feature.await_count == 1


async def test_track_hybrie_usage_invokes_one_call_per_emission(fake_track_feature):
    """MI mode emits 6 pairs -> 6 Autumn calls. Customer_id is the
    workspace UUID; the cost_pence payload value is the rounded GBP*100.
    """
    bp_id = uuid4()
    event = _mi_event(business_profile_id=bp_id)

    ok = await hybrie_meter.track_hybrie_usage(event)

    assert ok is True
    assert fake_track_feature.await_count == 6
    # All payloads share the same customer_id.
    customer_ids = {call.args[0]["customer_id"] for call in fake_track_feature.await_args_list}
    assert customer_ids == {str(bp_id)}
    # One of them is the cost_pence emission with value 123.
    payloads_by_feature = {
        call.args[0]["feature_id"]: call.args[0]
        for call in fake_track_feature.await_args_list
    }
    assert payloads_by_feature[hybrie_meter.FEATURE_COST_PENCE]["value"] == 123


# ── track_hybrie_batch ────────────────────────────────────────────────


async def test_track_hybrie_batch_aggregates_outcomes_and_persists_stamps(
    fake_track_feature,
):
    """Batch over 3 events: one already-metered (skip), one success,
    one failing AutumnError. Expect MeterResult counters to add up to
    attempted=3 and the helper to emit exactly two UPDATEs:

    1. UPDATE usage_events SET metered_at=now WHERE id IN (succeeded_ids)
    2. UPDATE usage_events SET metered_error_at=now WHERE id IN (failed_ids)

    The already-metered event never appears in either UPDATE.
    """
    import datetime as _dt

    already_metered = _mi_event(metered_at=_dt.datetime.now(_dt.timezone.utc))
    success_event = _byok_event()  # one emission only -> simple path
    fail_event = _byok_event()

    # Sequence of track_feature responses: success_event succeeds (1 call),
    # fail_event raises (1 call).
    call_results = [None, AutumnError("boom", status_code=502)]

    async def _track_side_effect(payload):
        result = call_results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    fake_track_feature.side_effect = _track_side_effect

    fake_db = AsyncMock()
    fake_db.execute = AsyncMock()

    result = await hybrie_meter.track_hybrie_batch(
        fake_db,
        [already_metered, success_event, fail_event],
    )

    assert result.attempted == 3
    assert result.metered == 1
    assert result.skipped_already_metered == 1
    assert result.failed == 1
    assert result.skipped_invalid == 0

    # Exactly two UPDATE statements went to the DB.
    assert fake_db.execute.await_count == 2
    sql_emitted = [str(call.args[0]) for call in fake_db.execute.await_args_list]
    # The two UPDATEs are issued in helper order: succeeded first, then failed.
    assert "UPDATE usage_events SET metered_at" in sql_emitted[0]
    assert "UPDATE usage_events SET metered_error_at" in sql_emitted[1]
    # Per-row attribute writes happened too (belt-and-braces).
    assert success_event.metered_at is not None
    assert success_event.metered_error_at is None
    assert fail_event.metered_at is None
    assert fail_event.metered_error_at is not None


async def test_track_hybrie_batch_skips_events_with_no_business_profile_id(
    fake_track_feature,
):
    """Rows with a NULL ``business_profile_id`` cannot be billed —
    Autumn customer_id is the workspace UUID. Helper increments
    ``skipped_invalid`` and never calls track_feature.
    """
    invalid_event = _mi_event(business_profile_id=None)

    fake_db = AsyncMock()
    fake_db.execute = AsyncMock()

    result = await hybrie_meter.track_hybrie_batch(fake_db, [invalid_event])

    assert result.attempted == 1
    assert result.skipped_invalid == 1
    assert result.metered == 0
    assert result.failed == 0
    # No track_feature calls, no UPDATEs — pure no-op DB path.
    assert fake_track_feature.await_count == 0
    assert fake_db.execute.await_count == 0


# ── build_customer_data ───────────────────────────────────────────────


def test_build_customer_data_includes_both_fields_when_present():
    out = hybrie_meter.build_customer_data(
        business_name="Acme",
        owner_email="a@b",
    )

    assert out == {"name": "Acme", "email": "a@b"}


def test_build_customer_data_returns_empty_dict_for_empty_inputs():
    assert hybrie_meter.build_customer_data() == {}
    assert hybrie_meter.build_customer_data(business_name="", owner_email="") == {}
    assert hybrie_meter.build_customer_data(business_name="  ", owner_email=None) == {}
    # Trims whitespace.
    assert hybrie_meter.build_customer_data(business_name=" Acme ") == {"name": "Acme"}
