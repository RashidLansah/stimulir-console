"""Unit tests for ``reconcile_license_from_products``.

The function is the core of the Autumn webhook auto-mint flow. We mock
the ``AsyncSession`` so we can assert what the function tried to do
without spinning up a real database.

Five db.execute calls happen in the worst case:
  1. ``_find_active_license`` -> existing License or None
  2. ``_find_owner_user_id`` -> owner UUID or None (mint path only)

Plus ``db.add(...)`` calls for new License + LicenseEvent rows.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest

from app.models.license import LicenseStatus
from app.services import license_provisioning as lp


# ---------------------------------------------------------------------------
# Test helpers
# ---------------------------------------------------------------------------


class _ScalarResult:
    """Stand-in for ``await db.execute(...)`` returning a single value."""

    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


def _make_db(*, side_effects: list) -> MagicMock:
    """Build a mock AsyncSession with a counter-driven ``execute``.

    ``side_effects`` is a list of values to return per ``execute`` call,
    in order. Each value will be wrapped in ``_ScalarResult``.
    """
    session = MagicMock()
    session.add = MagicMock()
    counter = {"n": 0}

    async def _execute(_stmt):
        idx = counter["n"]
        counter["n"] += 1
        if idx >= len(side_effects):
            raise AssertionError(f"unexpected db.execute call #{idx + 1}")
        return _ScalarResult(side_effects[idx])

    async def _flush():
        # Simulate Postgres assigning an id on flush. We patch this in tests
        # that need to capture the new row's id.
        return None

    session.execute = AsyncMock(side_effect=_execute)
    session.flush = AsyncMock(side_effect=_flush)
    return session


def _make_existing_license(
    *,
    license_id: UUID | None = None,
    tier: str = "starter",
    inference_mode: str = "hybrie_cloud",
    monthly_request_quota: int | None = None,
    status: str = LicenseStatus.ACTIVE.value,
):
    """Return a SimpleNamespace mimicking the License row attributes the
    function reads + writes.
    """
    return SimpleNamespace(
        id=license_id or uuid4(),
        tier=tier,
        inference_mode=inference_mode,
        monthly_request_quota=monthly_request_quota,
        status=status,
        revoked_at=None,
    )


# ---------------------------------------------------------------------------
# Cancellation / empty product set
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_reconcile_revokes_when_no_active_products():
    """Empty product list + active License -> revoke + LicenseEvent."""
    bp_id = uuid4()
    existing = _make_existing_license()

    db = _make_db(side_effects=[existing])

    result = await lp.reconcile_license_from_products(
        db, business_profile_id=bp_id, active_product_ids=[]
    )

    assert result.action == "revoked"
    assert result.license_id == existing.id
    assert existing.status == LicenseStatus.REVOKED.value
    assert existing.revoked_at is not None

    # LicenseEvent inserted with type='revoked'.
    added = [call.args[0] for call in db.add.call_args_list]
    assert len(added) == 1
    event = added[0]
    assert event.event_type == "revoked"
    assert event.payload["reason"] == "no_active_products"


@pytest.mark.asyncio
async def test_reconcile_noop_when_empty_products_and_no_active_license():
    """Cancellation event for a workspace that never had a License -> noop."""
    bp_id = uuid4()
    db = _make_db(side_effects=[None])  # no active license

    result = await lp.reconcile_license_from_products(
        db, business_profile_id=bp_id, active_product_ids=[]
    )

    assert result.action == "noop"
    assert result.license_id is None
    db.add.assert_not_called()


# ---------------------------------------------------------------------------
# Mint path
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_reconcile_mints_new_license_when_hybrie_product_attached(monkeypatch):
    """No existing License + HybrIE product in active set -> mint."""
    bp_id = uuid4()
    owner_id = uuid4()

    db = _make_db(side_effects=[None, owner_id])

    # Make sure hybrie-mi-metered is in the map (sanity).
    assert "hybrie-mi-metered" in lp.PRODUCT_ID_TO_TIER

    result = await lp.reconcile_license_from_products(
        db,
        business_profile_id=bp_id,
        active_product_ids=["hybrie-mi-metered"],
    )

    assert result.action == "minted"
    assert result.tier == "starter"
    # Two adds: License + LicenseEvent.
    assert db.add.call_count == 2

    new_license = db.add.call_args_list[0].args[0]
    event = db.add.call_args_list[1].args[0]

    assert new_license.business_profile_id == bp_id
    assert new_license.customer_user_id == owner_id
    assert new_license.tier == "starter"
    assert new_license.inference_mode == "hybrie_cloud"
    assert new_license.status == LicenseStatus.ACTIVE.value
    assert new_license.jwt == ""
    assert new_license.api_key_hash == ""
    assert new_license.expires_at is not None
    assert new_license.approved_at is not None
    assert str(new_license.customer_billing_id) == str(bp_id)

    assert event.event_type == "approved"
    assert "hybrie-mi-metered" in event.payload["product_ids"]
    assert event.payload["source"] == "webhook"


@pytest.mark.asyncio
async def test_reconcile_skips_when_no_owner_found():
    """Mint requires an owner; no owner -> skipped_no_owner + nothing added."""
    bp_id = uuid4()
    db = _make_db(side_effects=[None, None])  # no license, no owner

    result = await lp.reconcile_license_from_products(
        db,
        business_profile_id=bp_id,
        active_product_ids=["hybrie-mi-metered"],
    )

    assert result.action == "skipped_no_owner"
    assert result.license_id is None
    db.add.assert_not_called()


@pytest.mark.asyncio
async def test_reconcile_picks_highest_tier_among_multiple_hybrie_products():
    """When several HybrIE products attach at once, pick the highest tier."""
    bp_id = uuid4()
    owner_id = uuid4()

    # Inject extra products for the duration of this test only.
    overrides = {
        "hybrie-starter-test": ("starter", "hybrie_cloud", 1000),
        "hybrie-pro-test": ("pro", "hybrie_cloud", 100_000),
        "hybrie-enterprise-test": ("enterprise", "hybrie_cloud", None),
    }
    original = dict(lp.PRODUCT_ID_TO_TIER)
    lp.PRODUCT_ID_TO_TIER.update(overrides)

    try:
        db = _make_db(side_effects=[None, owner_id])
        result = await lp.reconcile_license_from_products(
            db,
            business_profile_id=bp_id,
            active_product_ids=[
                "hybrie-starter-test",
                "hybrie-pro-test",
                "hybrie-enterprise-test",
            ],
        )
    finally:
        lp.PRODUCT_ID_TO_TIER.clear()
        lp.PRODUCT_ID_TO_TIER.update(original)

    assert result.action == "minted"
    assert result.tier == "enterprise"

    new_license = db.add.call_args_list[0].args[0]
    assert new_license.tier == "enterprise"


@pytest.mark.asyncio
async def test_reconcile_skipped_no_match_when_only_non_hybrie_products():
    """Active products with no HybrIE entry -> noop on License but flagged
    as skipped_no_match so callers can distinguish from a true noop.
    """
    bp_id = uuid4()
    db = _make_db(side_effects=[None])

    result = await lp.reconcile_license_from_products(
        db,
        business_profile_id=bp_id,
        active_product_ids=["free", "pro", "pro-annual"],
    )

    assert result.action == "skipped_no_match"
    db.add.assert_not_called()


# ---------------------------------------------------------------------------
# Update path
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_reconcile_updates_tier_when_higher():
    """Existing starter License + pro product attached -> update tier."""
    bp_id = uuid4()
    existing = _make_existing_license(tier="starter", inference_mode="hybrie_cloud")
    overrides = {"hybrie-pro-test": ("pro", "hybrie_cloud", 100_000)}
    original = dict(lp.PRODUCT_ID_TO_TIER)
    lp.PRODUCT_ID_TO_TIER.update(overrides)

    try:
        db = _make_db(side_effects=[existing])
        result = await lp.reconcile_license_from_products(
            db,
            business_profile_id=bp_id,
            active_product_ids=["hybrie-pro-test"],
        )
    finally:
        lp.PRODUCT_ID_TO_TIER.clear()
        lp.PRODUCT_ID_TO_TIER.update(original)

    assert result.action == "updated"
    assert result.tier == "pro"
    assert existing.tier == "pro"
    assert existing.monthly_request_quota == 100_000

    added = [call.args[0] for call in db.add.call_args_list]
    assert len(added) == 1
    assert added[0].event_type == "approved"
    assert added[0].payload["reason"] == "tier_or_mode_change"


@pytest.mark.asyncio
async def test_reconcile_noop_when_same_tier_and_mode():
    """Same product on a fresh webhook -> nothing changes -> noop."""
    bp_id = uuid4()
    existing = _make_existing_license(
        tier="starter",
        inference_mode="hybrie_cloud",
        monthly_request_quota=None,
    )

    db = _make_db(side_effects=[existing])

    result = await lp.reconcile_license_from_products(
        db,
        business_profile_id=bp_id,
        active_product_ids=["hybrie-mi-metered"],
    )

    assert result.action == "noop"
    assert result.license_id == existing.id
    db.add.assert_not_called()


@pytest.mark.asyncio
async def test_reconcile_does_not_downgrade_silently():
    """A pro License with starter products on the webhook -> noop (downgrade
    requires the operator to revoke + re-mint manually).
    """
    bp_id = uuid4()
    existing = _make_existing_license(tier="pro", inference_mode="hybrie_cloud")

    db = _make_db(side_effects=[existing])

    result = await lp.reconcile_license_from_products(
        db,
        business_profile_id=bp_id,
        active_product_ids=["hybrie-mi-metered"],  # starter tier
    )

    assert result.action == "noop"
    assert existing.tier == "pro"  # unchanged
    db.add.assert_not_called()


@pytest.mark.asyncio
async def test_reconcile_updates_when_inference_mode_changes():
    """Mode change at the same tier -> update."""
    bp_id = uuid4()
    existing = _make_existing_license(
        tier="starter", inference_mode="byo_keys"
    )

    db = _make_db(side_effects=[existing])
    result = await lp.reconcile_license_from_products(
        db,
        business_profile_id=bp_id,
        active_product_ids=["hybrie-mi-metered"],  # tier=starter, mode=hybrie_cloud
    )

    assert result.action == "updated"
    assert existing.inference_mode == "hybrie_cloud"


# ---------------------------------------------------------------------------
# Input validation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_reconcile_rejects_non_uuid_business_profile_id():
    db = _make_db(side_effects=[])

    with pytest.raises(TypeError):
        await lp.reconcile_license_from_products(
            db,
            business_profile_id="not-a-uuid",  # type: ignore[arg-type]
            active_product_ids=["hybrie-mi-metered"],
        )


@pytest.mark.asyncio
async def test_reconcile_dedupes_and_lowercases_product_ids():
    """Spaces, casing, and dupes from Autumn shouldn't trip the matcher."""
    bp_id = uuid4()
    owner_id = uuid4()

    db = _make_db(side_effects=[None, owner_id])

    result = await lp.reconcile_license_from_products(
        db,
        business_profile_id=bp_id,
        active_product_ids=[
            "Hybrie-Mi-Metered",
            "hybrie-mi-metered",
            "  HYBRIE-MI-METERED  ",
            "",
        ],
    )

    assert result.action == "minted"
    new_license = db.add.call_args_list[0].args[0]
    assert new_license.tier == "starter"
