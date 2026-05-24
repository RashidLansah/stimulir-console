"""Tests for ``scripts/autumn_provision_hybrie.py``.

The script lives at ``<repo>/scripts/`` (not inside the backend package),
so this module prepends that directory to ``sys.path`` before import.

Coverage:

- ``--dry-run`` lists the 8 features without importing/calling Autumn
- Idempotency: when ``GET /features`` already reports the 8 hybrie_* ids,
  the script creates 0 features and skips 8
- ``--create-plan`` triggers a single ``POST /plans.create`` with exactly
  8 items, and the priced one (``hybrie_cost_pence``) carries
  ``billing_method: usage_based``
- ``--create-plan`` is also a no-op when the plan already exists
- ``--env dev`` prefers ``AUTUMN_SECRET_KEY_DEV`` over ``AUTUMN_SECRET_KEY``
- Failed-feature creates do not abort the rest of the run
"""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

# ── sys.path bootstrap so we can import the operator script ──────────
# The script lives outside the backend package on purpose (it's a
# top-level CLI). Tests need to reach into the same location.
_REPO_ROOT = Path(__file__).resolve().parents[3]
_SCRIPTS_DIR = _REPO_ROOT / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import autumn_provision_hybrie as provisioner  # noqa: E402

from app.services import hybrie_meter  # noqa: E402  — for ALL_FEATURE_IDS source


# ── helpers ──────────────────────────────────────────────────────────
def _all_feature_ids() -> tuple[str, ...]:
    """Source-of-truth tuple, imported from the meter."""
    return tuple(hybrie_meter.ALL_FEATURE_IDS)


def _fake_request_factory(
    *,
    existing_features: list[str] | None = None,
    existing_plans: list[str] | None = None,
    feature_create_raises: dict[str, Exception] | None = None,
    plan_create_raises: Exception | None = None,
) -> tuple[AsyncMock, list[tuple[str, str, dict | None]]]:
    """Build an AsyncMock that emulates ``autumn_service._request``.

    Returns ``(mock, calls)`` — calls is a recorded list of
    ``(method, path, json_body)`` tuples so tests can assert what hit
    the wire and in what order.
    """
    existing_features = existing_features or []
    existing_plans = existing_plans or []
    feature_create_raises = feature_create_raises or {}
    calls: list[tuple[str, str, dict | None]] = []

    async def _request(method: str, path: str, *, json_body=None, params=None):
        calls.append((method, path, json_body))
        if method == "GET" and path == "/features":
            return {
                "list": [{"feature_id": fid, "name": fid} for fid in existing_features]
            }
        if method == "GET" and path == "/plans":
            return {
                "list": [{"plan_id": pid, "name": pid} for pid in existing_plans]
            }
        if method == "POST" and path == "/features.create":
            fid = (json_body or {}).get("feature_id")
            if isinstance(fid, str) and fid in feature_create_raises:
                raise feature_create_raises[fid]
            return {"data": {"feature_id": fid, "ok": True}}
        if method == "POST" and path == "/plans.create":
            if plan_create_raises is not None:
                raise plan_create_raises
            return {"data": {"plan_id": (json_body or {}).get("plan_id"), "ok": True}}
        raise AssertionError(f"unexpected request: {method} {path}")

    return AsyncMock(side_effect=_request), calls


@pytest.fixture
def patch_autumn_service(monkeypatch):
    """Apply a fake ``_request`` and a known secret so the live path runs."""

    def _apply(mock: AsyncMock) -> None:
        # Force the singleton through the configured-key check.
        monkeypatch.setattr(
            provisioner, "_resolve_secret_key",
            lambda *, env_arg=None: ("am_test_fixture_abcdef", "AUTUMN_SECRET_KEY"),
        )
        from app.services import autumn as autumn_module

        monkeypatch.setattr(autumn_module.autumn_service, "secret_key", "am_test_fixture_abcdef")
        monkeypatch.setattr(autumn_module.autumn_service, "_request", mock)

    return _apply


# ── tests ────────────────────────────────────────────────────────────


def test_dry_run_lists_all_eight_features_without_calling_autumn(monkeypatch, capsys):
    """``--dry-run`` must work without AUTUMN_SECRET_KEY and without
    importing ``autumn_service`` — verified by asserting the import is
    never resolved during the dry-run path.
    """
    # Booby-trap: any attempt to import autumn_service in dry-run path
    # would explode here. The script's dry-run branch must not call it.
    sentinel: list[str] = []

    def _trap(*args, **kwargs):
        sentinel.append("autumn_service was used in dry-run")
        raise AssertionError("dry-run path must not touch autumn_service")

    from app.services import autumn as autumn_module

    monkeypatch.setattr(autumn_module.autumn_service, "_request", _trap)

    exit_code = provisioner.main(["--dry-run", "--create-plan"])
    assert exit_code == 0
    assert sentinel == []  # autumn_service._request never called

    captured = capsys.readouterr()
    # Every one of the 8 feature ids should appear in the dry-run output.
    for fid in _all_feature_ids():
        assert fid in captured.out, f"dry-run missing feature {fid}"
    # Plan body should also be announced.
    assert "POST /plans.create" in captured.out
    assert "hybrie-mi-metered" in captured.out


def test_idempotency_when_all_eight_features_exist(patch_autumn_service, capsys):
    """If every hybrie_* feature is already in Autumn, the script must
    POST nothing to ``/features.create``, report 0 created, 8 skipped,
    and exit 0.
    """
    mock, calls = _fake_request_factory(
        existing_features=list(_all_feature_ids()),
    )
    patch_autumn_service(mock)

    exit_code = provisioner.main([])  # no --create-plan, no --dry-run
    assert exit_code == 0

    posts = [(m, p) for (m, p, _) in calls if m == "POST"]
    assert posts == [], f"expected no POSTs, got {posts}"

    captured = capsys.readouterr()
    assert "Features created   : 0" in captured.out
    assert "Features skipped   : 8" in captured.out


def test_create_plan_posts_eight_items_with_usage_based_pricing_on_cost_pence(
    patch_autumn_service, capsys
):
    """``--create-plan`` must POST a single ``/plans.create`` with 8
    items, and the priced item must be ``hybrie_cost_pence`` with
    ``billing_method: usage_based``.
    """
    mock, calls = _fake_request_factory(
        # Pretend Autumn is empty — features get created too.
        existing_features=[],
        existing_plans=[],
    )
    patch_autumn_service(mock)

    exit_code = provisioner.main(["--create-plan", "--pence-rate-per-unit", "0.015"])
    assert exit_code == 0

    # All 8 features should be created.
    create_feature_calls = [
        json_body for (m, p, json_body) in calls if (m, p) == ("POST", "/features.create")
    ]
    created_ids = {(j or {}).get("feature_id") for j in create_feature_calls}
    assert created_ids == set(_all_feature_ids())

    # Exactly one plan POST, with 8 items.
    plan_calls = [j for (m, p, j) in calls if (m, p) == ("POST", "/plans.create")]
    assert len(plan_calls) == 1
    plan_body = plan_calls[0] or {}
    assert plan_body.get("plan_id") == "hybrie-mi-metered"
    assert plan_body.get("group") == "hybrie"
    assert plan_body.get("add_on") is True
    items = plan_body.get("items") or []
    assert len(items) == 8

    # All 8 hybrie_* ids appear in items[]
    item_feature_ids = {item.get("feature_id") for item in items}
    assert item_feature_ids == set(_all_feature_ids())

    # Pricing only on hybrie_cost_pence
    priced_items = [item for item in items if "price" in item]
    assert len(priced_items) == 1
    priced = priced_items[0]
    assert priced["feature_id"] == "hybrie_cost_pence"
    price = priced["price"]
    assert price["billing_method"] == "usage_based"
    assert price["amount"] == pytest.approx(0.015)
    assert price["interval"] == "month"
    assert price["billing_units"] == 1

    # All telemetry items have a monthly reset and included=0.
    telemetry_items = [item for item in items if "price" not in item]
    assert len(telemetry_items) == 7
    for item in telemetry_items:
        assert item.get("included") == 0
        assert (item.get("reset") or {}).get("interval") == "month"


def test_create_plan_is_idempotent_when_plan_already_exists(
    patch_autumn_service, capsys
):
    """Re-running with --create-plan after a successful run is a no-op."""
    mock, calls = _fake_request_factory(
        existing_features=list(_all_feature_ids()),
        existing_plans=["hybrie-mi-metered"],
    )
    patch_autumn_service(mock)

    exit_code = provisioner.main(["--create-plan"])
    assert exit_code == 0

    # Zero POSTs because everything already exists.
    posts = [(m, p) for (m, p, _) in calls if m == "POST"]
    assert posts == []

    captured = capsys.readouterr()
    assert "already exists" in captured.out
    assert "Plan created       : no" in captured.out


def test_env_dev_prefers_dev_key_over_default(monkeypatch):
    """When ``--env dev`` is passed and ``AUTUMN_SECRET_KEY_DEV`` is in
    env, it must take precedence over ``AUTUMN_SECRET_KEY``.
    """
    monkeypatch.setenv("AUTUMN_SECRET_KEY", "am_default_should_not_pick")
    monkeypatch.setenv("AUTUMN_SECRET_KEY_DEV", "am_dev_correct")
    monkeypatch.delenv("AUTUMN_SECRET_KEY_LIVE", raising=False)

    key, source = provisioner._resolve_secret_key(env_arg="dev")
    assert key == "am_dev_correct"
    assert source == "AUTUMN_SECRET_KEY_DEV"

    # Without --env, falls back to AUTUMN_SECRET_KEY.
    key2, source2 = provisioner._resolve_secret_key(env_arg=None)
    assert key2 == "am_default_should_not_pick"
    assert source2 == "AUTUMN_SECRET_KEY"


def test_failed_feature_create_does_not_abort_remaining(patch_autumn_service, capsys):
    """One feature failing must not stop the rest of the run; the
    script exits non-zero so the operator notices.
    """
    failing_id = "hybrie_voice_minutes"
    mock, calls = _fake_request_factory(
        existing_features=[],
        feature_create_raises={failing_id: RuntimeError("simulated API failure")},
    )
    patch_autumn_service(mock)

    exit_code = provisioner.main([])
    assert exit_code == 1  # non-zero because of the failure

    # All 8 attempts were made (one failed, rest succeeded).
    create_feature_calls = [
        (json_body or {}).get("feature_id")
        for (m, p, json_body) in calls
        if (m, p) == ("POST", "/features.create")
    ]
    assert len(create_feature_calls) == 8
    assert set(create_feature_calls) == set(_all_feature_ids())

    captured = capsys.readouterr()
    assert "Features created   : 7" in captured.out
    assert "Features FAILED    : 1" in captured.out
    assert failing_id in captured.out
