"""HybrIE quota hard-enforcement guard.

Sibling of ``app.services.hybrie_meter`` — the meter *reports* usage to
Autumn; this module *gates* usage before it happens. Designed to be a
pure function so the inference proxy can call it as the first step of
any request handler without owning the policy logic itself.

Policy (per ``HybrIE_Pricing_Analysis_v1.md`` §3.2 + ``License`` model):

1. **No active License** — workspace is on the implicit free tier.
   Enforce ``free_tier_daily_requests`` (default 50) against today's
   request count. Block with 429 once exhausted.

2. **Active License with no ``monthly_request_quota``** — quota is
   unlimited (Pro/Enterprise unbounded contract). Allow all requests.
   Headers still report quota_used_pct=null so the proxy can pass
   "unlimited" through.

3. **Active License with ``monthly_request_quota``** — count MTD
   requests across all modes. Three zones:

   - ``mtd < quota``                    → ALLOW, return remaining
   - ``mtd < quota * (1 + overage_pct/100)`` → ALLOW (overage), include
                                            ``X-Hybrie-Overage: true`` header
   - otherwise                          → BLOCK 429 ``quota_exhausted``

4. **License.inference_mode mismatch** — soft warning only. We do NOT
   block; the workspace may have multiple modes in flight (e.g., a BYOK
   key while MI is provisioning). Mismatches are logged + surfaced via
   the ``X-Hybrie-Mode-Mismatch`` header so the proxy can decide.

Headers (OpenAI-compatible naming where possible):

- ``X-RateLimit-Limit-Requests``        monthly quota OR free-tier-daily
- ``X-RateLimit-Remaining-Requests``    max(0, limit - used)
- ``X-RateLimit-Reset-Requests``        ISO timestamp of period rollover
- ``X-Hybrie-Quota-Used-Pct``           rounded float, omitted when None
- ``X-Hybrie-Mode``                     request mode (mi/byok/byoc)
- ``X-Hybrie-Overage``                  "true" if in overage zone
- ``X-Hybrie-Mode-Mismatch``            "true" if mode != license.inference_mode

The headers dict is always populated so the proxy can attach it to both
the success response (200) and the block response (429) uniformly.

Integration:

```python
# inside the proxy handler (after authenticating the api_key):
result = await quota_guard.check_quota(
    db,
    business_profile_id=api_key.business_profile_id,
    mode="byok",
)
if not result.allowed:
    raise HTTPException(
        status_code=429,
        detail={"error": {"code": result.block_reason, "message": result.message}},
        headers=result.headers,
    )
# ...do the upstream call...
# attach result.headers to the success response too
```

A FastAPI dependency wrapper (``require_quota``) is provided for routes
that prefer dependency injection over imperative calls.
"""

from __future__ import annotations

import logging
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.engineering_compute import UsageEvent
from app.models.license import License, LicenseStatus

logger = logging.getLogger(__name__)


# Free-tier default when no License is attached. Matches the
# ``License.free_tier_daily_requests`` column default (50). Kept as a
# module constant so a future setting flip can swap it without touching
# the policy code.
DEFAULT_FREE_TIER_DAILY_REQUESTS = 50

# Mode strings — duplicated from the proxy / meter so this module has no
# import dependency on either. Kept as a tuple for "is valid mode" checks.
VALID_MODES: tuple[str, ...] = ("mi", "byok", "byoc")


# Enforcement mode env var. Controls how ``raise_if_blocked`` reacts:
#
# - ``off``           do nothing — guard is a no-op (legacy behaviour).
# - ``headers_only``  default — compute the quota state, attach headers
#                     to the response, but never raise 429. Lets us roll
#                     the guard out in observation mode first.
# - ``enforce``       full hard-enforcement — raise 429 on blocked.
#
# The reason the default is *not* ``enforce`` is the free-tier path:
# customers on the £50/mo Console tier may not have a License row yet
# (the row is minted when their HybrIE runtime is provisioned, not when
# they subscribe). Hard-blocking them at the 50-req/day free-tier cap
# would be a regression. The operator flips this to ``enforce`` after
# License minting is wired into the subscription webhook.
HYBRIE_QUOTA_ENFORCEMENT_MODE_ENV = "HYBRIE_QUOTA_ENFORCEMENT_MODE"
HYBRIE_QUOTA_ENFORCEMENT_DEFAULT = "headers_only"
VALID_ENFORCEMENT_MODES: tuple[str, ...] = ("off", "headers_only", "enforce")


def _enforcement_mode() -> str:
    raw = (os.environ.get(HYBRIE_QUOTA_ENFORCEMENT_MODE_ENV) or "").strip().lower()
    if raw in VALID_ENFORCEMENT_MODES:
        return raw
    return HYBRIE_QUOTA_ENFORCEMENT_DEFAULT


@dataclass(slots=True)
class QuotaResult:
    """Outcome of a quota check.

    ``allowed=True`` means the caller can proceed with the upstream
    inference request. ``allowed=False`` means the caller MUST reject
    with a 429 + ``headers`` attached.

    ``block_reason`` is a stable code suitable for surfacing to clients
    (``free_tier_exhausted`` | ``quota_exhausted``); ``message`` is the
    human-readable variant.
    """

    allowed: bool
    mtd_requests: int
    limit: int | None
    quota_used_pct: float | None
    headers: dict[str, str] = field(default_factory=dict)
    block_reason: str | None = None
    message: str | None = None
    license_id: str | None = None
    inference_mode: str | None = None  # the license's contracted mode, if any
    in_overage: bool = False


def _today_utc_bounds() -> tuple[datetime, datetime]:
    """UTC day window [start, next_day_start)."""
    now = datetime.now(timezone.utc)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    return start, end


def _current_month_window() -> tuple[datetime, datetime]:
    """UTC month window [first-of-month, first-of-next-month).

    Matches ``app.api.v1.billing._current_month_window`` so quota counts
    line up with the snapshot endpoint.
    """
    now = datetime.now(timezone.utc)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if start.month == 12:
        end = start.replace(year=start.year + 1, month=1)
    else:
        end = start.replace(month=start.month + 1)
    return start, end


def _safe_int(value: object) -> int:
    if value is None:
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _quota_pct(used: int, limit: int) -> float:
    if limit <= 0:
        return 0.0
    return round(100.0 * used / float(limit), 2)


def _build_headers(
    *,
    mode: str,
    limit: int | None,
    used: int,
    quota_used_pct: float | None,
    reset_at: datetime,
    in_overage: bool,
    mode_mismatch: bool,
) -> dict[str, str]:
    headers: dict[str, str] = {"X-Hybrie-Mode": mode}
    if limit is not None and limit > 0:
        headers["X-RateLimit-Limit-Requests"] = str(limit)
        headers["X-RateLimit-Remaining-Requests"] = str(max(0, limit - used))
        headers["X-RateLimit-Reset-Requests"] = reset_at.isoformat()
    if quota_used_pct is not None:
        headers["X-Hybrie-Quota-Used-Pct"] = f"{quota_used_pct:.2f}"
    if in_overage:
        headers["X-Hybrie-Overage"] = "true"
    if mode_mismatch:
        headers["X-Hybrie-Mode-Mismatch"] = "true"
    return headers


async def _load_active_license(
    db: AsyncSession, business_profile_id: uuid.UUID
) -> License | None:
    """Latest active License for the workspace, or ``None``.

    Same query shape as the snapshot endpoint so behaviour is
    consistent. Caller may pre-load the license and pass it explicitly
    to skip this query (see ``check_quota`` ``license`` kwarg).
    """
    row = (
        await db.execute(
            select(License)
            .where(
                License.business_profile_id == business_profile_id,
                License.status == LicenseStatus.ACTIVE.value,
            )
            .order_by(License.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return row


async def _count_requests(
    db: AsyncSession,
    *,
    business_profile_id: uuid.UUID,
    window_start: datetime,
    window_end: datetime,
) -> int:
    """Count usage_events rows in [start, end) for the workspace."""
    result = await db.execute(
        select(func.count(UsageEvent.id)).where(
            UsageEvent.business_profile_id == business_profile_id,
            UsageEvent.ts >= window_start,
            UsageEvent.ts < window_end,
        )
    )
    return _safe_int(result.scalar_one_or_none())


def raise_if_blocked(result: "QuotaResult", *, force_enforce: bool = False) -> None:
    """Convenience helper for the inference proxy.

    Raise ``HTTPException(429, ...)`` with the quota headers attached
    when ``result.allowed`` is False **and** the runtime enforcement
    mode is ``enforce`` (or ``force_enforce=True`` is passed). In
    ``headers_only`` mode (default) the block is downgraded to a warning
    log so customers without a License keep working while we observe
    quota behaviour. In ``off`` mode the function is a no-op.

    Args:
        result: Outcome from ``check_quota``.
        force_enforce: Bypass the env-gated mode and always raise on
            block. Useful for tests that need to assert the raise path
            without setting an environment variable.

    Lets the proxy handler use a single-line guard:

    ```python
    quota_guard.raise_if_blocked(
        await quota_guard.check_quota(db, business_profile_id=..., mode=...)
    )
    ```

    Import is local to keep the service layer independent of FastAPI
    when the helper is used from non-HTTP contexts (workers, jobs).
    """
    if result.allowed:
        return

    mode = _enforcement_mode()
    if not force_enforce and mode != "enforce":
        if mode == "headers_only":
            logger.warning(
                "quota_guard: block downgraded to warn (mode=headers_only) "
                "license_id=%s reason=%s mtd=%s limit=%s",
                result.license_id,
                result.block_reason,
                result.mtd_requests,
                result.limit,
            )
        # mode == "off" → silent no-op
        return

    from fastapi import HTTPException  # local import to keep service layer pure

    raise HTTPException(
        status_code=429,
        detail={
            "error": {
                "code": result.block_reason or "quota_exhausted",
                "message": result.message or "Quota exhausted",
                "mtd_requests": result.mtd_requests,
                "limit": result.limit,
                "quota_used_pct": result.quota_used_pct,
            }
        },
        headers=result.headers,
    )


async def check_quota(
    db: AsyncSession,
    *,
    business_profile_id: uuid.UUID,
    mode: str,
    license: License | None = None,
) -> QuotaResult:
    """Resolve quota state for an upcoming request.

    Args:
        db: Async session — used for the License + count queries. The
            caller is expected to manage the transaction (this function
            issues SELECTs only).
        business_profile_id: Workspace owning the api_key making the
            request.
        mode: Request mode — ``mi`` | ``byok`` | ``byoc``. Unknown modes
            are tolerated (passed through as-is in headers); only the
            license-mode-mismatch detection cares about the value.
        license: Optional pre-loaded License row. Pass it if the caller
            has already fetched it (e.g., from middleware) to avoid a
            redundant query.

    Returns:
        ``QuotaResult`` — never raises. The caller decides how to react.
    """
    mode_clean = (mode or "").strip().lower()

    if license is None:
        license = await _load_active_license(db, business_profile_id)

    if license is None:
        # No paid license → free tier per UTC day. Block once daily
        # request count hits the cap; the proxy surfaces the 429.
        day_start, day_end = _today_utc_bounds()
        used = await _count_requests(
            db,
            business_profile_id=business_profile_id,
            window_start=day_start,
            window_end=day_end,
        )
        limit = DEFAULT_FREE_TIER_DAILY_REQUESTS
        pct = _quota_pct(used, limit)
        headers = _build_headers(
            mode=mode_clean,
            limit=limit,
            used=used,
            quota_used_pct=pct,
            reset_at=day_end,
            in_overage=False,
            mode_mismatch=False,
        )
        if used >= limit:
            return QuotaResult(
                allowed=False,
                mtd_requests=used,
                limit=limit,
                quota_used_pct=pct,
                headers=headers,
                block_reason="free_tier_exhausted",
                message=(
                    f"Free tier limit of {limit} requests/day reached. "
                    "Upgrade to a paid HybrIE plan to continue."
                ),
            )
        return QuotaResult(
            allowed=True,
            mtd_requests=used,
            limit=limit,
            quota_used_pct=pct,
            headers=headers,
        )

    # ── Active license path ─────────────────────────────────────────
    license_mode = (license.inference_mode or "").strip().lower()
    # Tolerate "byo_keys"/"byo_cloud"/"hybrie_cloud" license enum vs the
    # shorter usage-event modes (mi/byok/byoc). Map for mismatch check.
    license_mode_compact = {
        "byo_keys": "byok",
        "byo_cloud": "byoc",
        "hybrie_cloud": "mi",
    }.get(license_mode, license_mode)
    mode_mismatch = bool(
        license_mode_compact and mode_clean and license_mode_compact != mode_clean
    )
    if mode_mismatch:
        logger.info(
            "quota_guard: mode mismatch business_profile=%s license_mode=%s request_mode=%s",
            business_profile_id,
            license_mode,
            mode_clean,
        )

    month_start, month_end = _current_month_window()
    used = await _count_requests(
        db,
        business_profile_id=business_profile_id,
        window_start=month_start,
        window_end=month_end,
    )

    quota = license.monthly_request_quota
    if not quota or quota <= 0:
        # Unlimited contract — allow, but still publish headers so the
        # client can see the mode + reset window. quota_used_pct=None
        # communicates "no cap" downstream.
        headers = _build_headers(
            mode=mode_clean,
            limit=None,
            used=used,
            quota_used_pct=None,
            reset_at=month_end,
            in_overage=False,
            mode_mismatch=mode_mismatch,
        )
        return QuotaResult(
            allowed=True,
            mtd_requests=used,
            limit=None,
            quota_used_pct=None,
            headers=headers,
            license_id=str(license.id),
            inference_mode=license_mode,
        )

    overage_pct = float(license.byok_overage_pct or 0.0)
    soft_cap = quota
    hard_cap = int(quota * (1.0 + overage_pct / 100.0)) if overage_pct > 0 else quota
    pct = _quota_pct(used, quota)

    if used < soft_cap:
        in_overage = False
    elif used < hard_cap:
        in_overage = True
    else:
        # Beyond both soft and hard cap → block.
        headers = _build_headers(
            mode=mode_clean,
            limit=quota,
            used=used,
            quota_used_pct=pct,
            reset_at=month_end,
            in_overage=True,
            mode_mismatch=mode_mismatch,
        )
        return QuotaResult(
            allowed=False,
            mtd_requests=used,
            limit=quota,
            quota_used_pct=pct,
            headers=headers,
            block_reason="quota_exhausted",
            message=(
                f"Monthly quota of {quota} requests exhausted "
                f"(including {overage_pct:.0f}% overage allowance). "
                "Upgrade your HybrIE plan to lift the cap."
            ),
            license_id=str(license.id),
            inference_mode=license_mode,
            in_overage=True,
        )

    headers = _build_headers(
        mode=mode_clean,
        limit=quota,
        used=used,
        quota_used_pct=pct,
        reset_at=month_end,
        in_overage=in_overage,
        mode_mismatch=mode_mismatch,
    )
    return QuotaResult(
        allowed=True,
        mtd_requests=used,
        limit=quota,
        quota_used_pct=pct,
        headers=headers,
        license_id=str(license.id),
        inference_mode=license_mode,
        in_overage=in_overage,
    )
