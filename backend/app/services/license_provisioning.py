"""Auto-mint Licenses from Autumn subscription state.

The Autumn webhook handler (``backend/app/api/v1/billing.py::autumn_webhook``)
fires ``reconcile_license_from_products`` whenever a customer's product
attachments change. We translate the active HybrIE products into a License
row, status-active, with empty ``jwt`` and ``api_key_hash``. The operator
mints the secrets separately via the existing license-mint admin UI.

Single source of truth for product -> tier mapping lives in
:data:`PRODUCT_ID_TO_TIER`. To onboard a new HybrIE product, publish it
in Autumn (see ``scripts/autumn_provision_hybrie.py``) then add a row to
the map below.

Empty active-product list = the customer cancelled everything. Existing
active License rows for that workspace are marked ``status='revoked'``
with a matching ``LicenseEvent``.

This module is intentionally framework-free (no FastAPI imports at module
load) so workers and the webhook endpoint can both call it.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.license import (
    License,
    LicenseEvent,
    LicenseEventType,
    LicenseStatus,
)
from app.models.user import ProfileMember, UserRole

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Product map
# ---------------------------------------------------------------------------

# Tuple per product: (tier, inference_mode, monthly_request_quota)
#
# - tier            -> ``License.tier`` (``starter``/``pro``/``enterprise``)
# - inference_mode  -> ``License.inference_mode`` (``hybrie_cloud`` for MI,
#                      ``byo_keys`` for BYOK plans, ``byo_cloud`` for BYOC)
# - monthly_quota   -> ``License.monthly_request_quota`` (``None`` = unlimited)
#
# Keys MUST be lowercase — ``_extract_active_product_ids`` lowercases on the
# way out, so any uppercase key here will silently never match.
HYBRIE_MANAGED_INFERENCE_PRODUCT_ID = "hybrie-mi-metered"

PRODUCT_ID_TO_TIER: dict[str, tuple[str, str, int | None]] = {
    # Provisioned by scripts/autumn_provision_hybrie.py — the priced
    # ``hybrie-mi-metered`` add-on. Customers attach this to unlock
    # Managed Inference. Quota is None (metered/pay-as-you-go on
    # hybrie_cost_pence).
    HYBRIE_MANAGED_INFERENCE_PRODUCT_ID: ("starter", "hybrie_cloud", None),
    # Future products would slot in here. Examples (commented):
    # "hybrie-mi-pro":        ("pro",        "hybrie_cloud", 1_000_000),
    # "hybrie-byok":          ("starter",    "byo_keys",     None),
    # "hybrie-enterprise":    ("enterprise", "hybrie_cloud", None),
}


# License rows minted by the webhook expire 1 year out. Real expiry policy
# is enforced by the active subscription on the Autumn side — a cancellation
# webhook flips ``status='revoked'`` before this expiry ever fires. The
# expiry is just a safety net so a forgotten License row doesn't sit
# active forever if the webhook stream stops.
_AUTOMINT_LICENSE_DURATION = timedelta(days=365)

# Tier priority for highest-tier selection when a customer attaches
# multiple HybrIE products at once.
_TIER_PRIORITY = {
    "enterprise": 3,
    "pro": 2,
    "starter": 1,
}


# ---------------------------------------------------------------------------
# Result envelope
# ---------------------------------------------------------------------------


ReconcileAction = Literal[
    "minted",
    "updated",
    "revoked",
    "noop",
    "skipped_no_owner",
    "skipped_no_match",
]


@dataclass(slots=True)
class LicenseReconciliationResult:
    action: ReconcileAction
    license_id: UUID | None = None
    tier: str | None = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _tier_priority(tier: str) -> int:
    return _TIER_PRIORITY.get(tier.lower(), 0)


def _pick_highest_tier_product(
    matched_products: Sequence[str],
) -> tuple[str, tuple[str, str, int | None]]:
    """Pick the highest-tier product among matched HybrIE products.

    Ties broken by quota size (higher quota first, then ``None``/unlimited
    as the strongest). Returns ``(product_id, (tier, mode, quota))``.
    """
    best_product = matched_products[0]
    best_spec = PRODUCT_ID_TO_TIER[best_product]
    best_priority = _tier_priority(best_spec[0])

    for candidate_id in matched_products[1:]:
        spec = PRODUCT_ID_TO_TIER[candidate_id]
        priority = _tier_priority(spec[0])
        if priority > best_priority:
            best_product, best_spec, best_priority = candidate_id, spec, priority
            continue
        if priority < best_priority:
            continue
        # Equal tier priority -> prefer unlimited quota, else higher quota
        current_quota = best_spec[2]
        candidate_quota = spec[2]
        if current_quota is None:
            continue
        if candidate_quota is None or candidate_quota > current_quota:
            best_product, best_spec = candidate_id, spec

    return best_product, best_spec


async def _find_owner_user_id(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
) -> UUID | None:
    """Resolve the first owner of ``business_profile_id`` (oldest joined).

    Auto-mint needs a ``customer_user_id`` (FK is NOT NULL). The owner of
    the workspace is the natural billing subject; if there's no owner
    row we skip with a warning so the operator can promote a member.
    """
    result = await db.execute(
        select(ProfileMember.user_id)
        .where(
            ProfileMember.profile_id == business_profile_id,
            ProfileMember.role == UserRole.OWNER.value,
        )
        .order_by(ProfileMember.joined_at.asc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def _find_active_license(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
) -> License | None:
    """Return the newest active License for the workspace (or None)."""
    result = await db.execute(
        select(License)
        .where(
            License.business_profile_id == business_profile_id,
            License.status == LicenseStatus.ACTIVE.value,
        )
        .order_by(License.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


def _record_event(
    db: AsyncSession,
    *,
    license_id: UUID,
    event_type: LicenseEventType,
    payload: dict[str, Any] | None = None,
) -> None:
    db.add(
        LicenseEvent(
            license_id=license_id,
            event_type=event_type.value,
            payload=payload or {},
        )
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


async def reconcile_license_from_products(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    active_product_ids: Sequence[str],
) -> LicenseReconciliationResult:
    """Bring the License row in sync with the customer's active products.

    Behaviour:

    - **Empty product list** -> revoke any active License for the workspace.
      Returns ``action='revoked'`` (or ``noop`` if nothing was active).
    - **At least one HybrIE product** -> mint or update the License.
      * No active License: mint a new row (``status='active'``, jwt/api_key
        empty; the operator mints those via the admin UI). Picks the
        highest-tier product when several attach at once.
      * Active License exists: update tier/mode/quota only when the
        active subscription's tier is higher OR the inference_mode
        differs. Same tier + same mode -> ``noop``. Lower tier -> ``noop``
        (the next ``customer.products.updated`` will follow when the
        downgrade actually completes).
    - **No HybrIE products in the active list** (e.g. customer attached
      only ``free``/``pro``) -> ``noop`` for the License; the core
      subscription is handled elsewhere.

    The caller is responsible for ``await db.commit()``. We only flush
    so the new License id is available for the LicenseEvent insert.
    """
    if not isinstance(business_profile_id, UUID):
        raise TypeError("business_profile_id must be a UUID")

    # Lowercase + dedupe for safety. _extract_active_product_ids already
    # lowercases but the function may be called from other entry points.
    normalized_ids: list[str] = []
    seen: set[str] = set()
    for raw in active_product_ids:
        pid = str(raw or "").strip().lower()
        if not pid or pid in seen:
            continue
        seen.add(pid)
        normalized_ids.append(pid)

    matched = [pid for pid in normalized_ids if pid in PRODUCT_ID_TO_TIER]
    existing = await _find_active_license(db, business_profile_id=business_profile_id)

    # ── Cancellation path ───────────────────────────────────────────────
    if not normalized_ids:
        if existing is None:
            return LicenseReconciliationResult(action="noop")
        existing.status = LicenseStatus.REVOKED.value
        existing.revoked_at = _now_utc()
        _record_event(
            db,
            license_id=existing.id,
            event_type=LicenseEventType.REVOKED,
            payload={"reason": "no_active_products", "source": "webhook"},
        )
        await db.flush()
        logger.info(
            "license_provisioning: revoked License %s (business_profile_id=%s) - no active products",
            existing.id,
            business_profile_id,
        )
        return LicenseReconciliationResult(
            action="revoked",
            license_id=existing.id,
            tier=str(existing.tier),
        )

    # Active products, but none are HybrIE products we care about ->
    # leave any existing License alone (it may be a manually-minted row).
    if not matched:
        return LicenseReconciliationResult(action="skipped_no_match")

    chosen_product, (tier, inference_mode, quota) = _pick_highest_tier_product(matched)

    # ── Update path ─────────────────────────────────────────────────────
    if existing is not None:
        new_priority = _tier_priority(tier)
        current_priority = _tier_priority(str(existing.tier))
        mode_changed = str(existing.inference_mode) != inference_mode
        tier_increased = new_priority > current_priority
        quota_changed = existing.monthly_request_quota != quota and (
            new_priority >= current_priority
        )

        if tier_increased or mode_changed or quota_changed:
            existing.tier = tier
            existing.inference_mode = inference_mode
            existing.monthly_request_quota = quota
            _record_event(
                db,
                license_id=existing.id,
                event_type=LicenseEventType.APPROVED,
                payload={
                    "product_ids": matched,
                    "chosen_product": chosen_product,
                    "tier": tier,
                    "inference_mode": inference_mode,
                    "source": "webhook",
                    "reason": "tier_or_mode_change",
                },
            )
            await db.flush()
            logger.info(
                "license_provisioning: updated License %s (business_profile_id=%s) tier=%s mode=%s",
                existing.id,
                business_profile_id,
                tier,
                inference_mode,
            )
            return LicenseReconciliationResult(
                action="updated",
                license_id=existing.id,
                tier=tier,
            )

        return LicenseReconciliationResult(
            action="noop",
            license_id=existing.id,
            tier=str(existing.tier),
        )

    # ── Mint path ───────────────────────────────────────────────────────
    owner_user_id = await _find_owner_user_id(
        db, business_profile_id=business_profile_id
    )
    if owner_user_id is None:
        logger.warning(
            "license_provisioning: no owner found for business_profile_id=%s; "
            "skipping auto-mint (chosen_product=%s)",
            business_profile_id,
            chosen_product,
        )
        return LicenseReconciliationResult(action="skipped_no_owner")

    now = _now_utc()
    new_license = License(
        business_profile_id=business_profile_id,
        customer_user_id=owner_user_id,
        jwt="",
        api_key_hash="",
        status=LicenseStatus.ACTIVE.value,
        inference_mode=inference_mode,
        inference_config={},
        features=[],
        tier=tier,
        monthly_request_quota=quota,
        # NOTE on byok_overage_pct/free_tier_daily_requests: model defaults
        # already give 5% overage + 50 free-tier daily requests. Leaving
        # them unset uses the SQLAlchemy default.
        customer_billing_id=str(business_profile_id),
        expires_at=now + _AUTOMINT_LICENSE_DURATION,
        approved_at=now,
    )
    db.add(new_license)
    await db.flush()

    _record_event(
        db,
        license_id=new_license.id,
        event_type=LicenseEventType.APPROVED,
        payload={
            "product_ids": matched,
            "chosen_product": chosen_product,
            "tier": tier,
            "inference_mode": inference_mode,
            "source": "webhook",
            "reason": "initial_mint",
        },
    )
    await db.flush()

    logger.info(
        "license_provisioning: minted License %s (business_profile_id=%s) tier=%s mode=%s",
        new_license.id,
        business_profile_id,
        tier,
        inference_mode,
    )
    return LicenseReconciliationResult(
        action="minted",
        license_id=new_license.id,
        tier=tier,
    )
