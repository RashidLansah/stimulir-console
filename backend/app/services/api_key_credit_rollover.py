"""Per-API-key credit-period rollover worker (engcmpt003).

The on-the-fly SUM query in ``quota_guard.check_api_key_credit_limit`` is
already correct without any column-level bookkeeping: it just sums
``cost_gbp`` over ``ts >= window_start``. This worker is cosmetic — it
advances ``api_keys.credit_period_start`` to the most recent period
boundary so the Settings UI can render ``"next reset: ..."`` accurately
without needing to recompute the window on every read.

Run nightly (cron) via ``backend/scripts/api_key_credit_rollover.py``.
The job is idempotent: re-running on the same UTC day after it
completes leaves rows unchanged.

Algorithm (per key with a non-NULL ``credit_limit_reset_period``):

    new_start = current_period_start(now, reset_period)

If the row's ``credit_period_start`` is older than ``new_start``, update
it. Otherwise leave it alone. Keys with no ``credit_limit_pence`` set are
skipped — there's no budget to track.

Concurrency: a single nightly run is sufficient. We don't take a row
lock — the SUM query is read-only and is unaffected by stale
``credit_period_start`` values during a rollover transaction.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.engineering_compute import ApiKey
from app.services.quota_guard import credit_period_bounds

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class RolloverResult:
    scanned: int = 0
    advanced: int = 0
    skipped: int = 0


async def rollover_credit_periods(
    db: AsyncSession,
    *,
    now: datetime | None = None,
    commit: bool = True,
) -> RolloverResult:
    """Advance ``credit_period_start`` for every key whose period has ended.

    Args:
        db: Async session — caller owns the transaction unless commit=True.
        now: Optional override for the current time (testing).
        commit: When True, ``db.commit()`` is called once after all
            updates. Defaults to True to suit the CLI runner; set False
            from inside a larger transactional context.

    Returns:
        ``RolloverResult`` with the scan + advance counts.
    """
    now = now or datetime.now(timezone.utc)
    result = await db.execute(
        select(ApiKey).where(
            ApiKey.revoked_at.is_(None),
            ApiKey.credit_limit_pence.isnot(None),
            ApiKey.credit_limit_reset_period.isnot(None),
        )
    )
    rows = list(result.scalars().all())

    out = RolloverResult(scanned=len(rows))

    for row in rows:
        new_start, _ = credit_period_bounds(
            row.credit_limit_reset_period,
            credit_period_start=row.credit_period_start,
            now=now,
        )
        if new_start is None:
            out.skipped += 1
            continue
        current_start = row.credit_period_start
        if current_start is None or current_start < new_start:
            row.credit_period_start = new_start
            out.advanced += 1
        else:
            out.skipped += 1

    if commit and out.advanced > 0:
        await db.flush()
        await db.commit()

    logger.info(
        "api_key_credit_rollover scanned=%s advanced=%s skipped=%s",
        out.scanned,
        out.advanced,
        out.skipped,
    )
    return out
