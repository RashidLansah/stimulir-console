"""Periodic re-validation of BYOK provider credentials.

Selects every active ``byok_credentials`` row whose ``last_verified_at``
is either NULL or older than the configured freshness window (default
24 hours), then calls
``app.services.byok_validator.validate_byok_key`` on each. Persists the
outcome back to ``status`` / ``last_verified_at`` / ``last_error``.

A single failing credential never propagates — the worker catches
broadly per-row so the rest of the batch still completes. The intended
runtime is the CLI entrypoint ``backend/scripts/byok_health_sweep.py``;
a Celery beat schedule is a separate slice and not wired here.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.engineering_compute import ByokCredential
from app.services.byok_validator import validate_byok_key
from app.services.integration_crypto import decrypt_secret

logger = logging.getLogger(__name__)


DEFAULT_STALE_AFTER = timedelta(hours=24)


@dataclass(slots=True)
class SweepStats:
    """Counters returned from ``run_byok_health_sweep`` for observability.

    A long-lived process can wire this into Prometheus / CloudWatch
    without depending on log scraping.
    """

    candidates: int = 0
    checked: int = 0
    became_invalid: int = 0
    became_active: int = 0
    skipped_fresh: int = 0
    errors: int = 0
    error_credentials: list[str] = field(default_factory=list)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


async def _select_candidates(
    db: AsyncSession, *, stale_after: timedelta, now: datetime
) -> list[ByokCredential]:
    """Active credentials whose health check has expired (or never ran)."""
    threshold = now - stale_after
    statement = (
        select(ByokCredential)
        .where(ByokCredential.status == "active")
        .where(
            (ByokCredential.last_verified_at.is_(None))
            | (ByokCredential.last_verified_at < threshold)
        )
        .order_by(ByokCredential.last_verified_at.asc().nullsfirst())
    )
    result = await db.execute(statement)
    return list(result.scalars().all())


async def _check_one(
    db: AsyncSession,
    row: ByokCredential,
    *,
    stale_after: timedelta,
    now: datetime,
    timeout_seconds: float,
    stats: SweepStats,
) -> None:
    """Validate a single row and persist the outcome.

    Race guard: re-checks ``last_verified_at`` against ``stale_after`` so
    that two overlapping sweeps don't double-ping the same key. If the
    row got refreshed by another worker since the candidate query, we
    skip it.
    """
    threshold = now - stale_after
    if (
        row.last_verified_at is not None
        and row.last_verified_at >= threshold
    ):
        stats.skipped_fresh += 1
        logger.debug(
            "byok_health_sweep skipping fresh credential_id=%s last_verified_at=%s",
            row.id,
            row.last_verified_at,
            stacklevel=2,
        )
        return

    try:
        plaintext = decrypt_secret(row.encrypted_secret)
    except Exception as exc:  # noqa: BLE001 - bad ciphertext is per-row
        stats.errors += 1
        stats.error_credentials.append(str(row.id))
        logger.warning(
            "byok_health_sweep decrypt failed credential_id=%s provider=%s err=%s",
            row.id,
            row.provider,
            exc,
            stacklevel=2,
        )
        return

    try:
        result = await validate_byok_key(
            provider=row.provider,
            plaintext_secret=plaintext,
            timeout_seconds=timeout_seconds,
        )
    finally:
        del plaintext
    stats.checked += 1

    previous_status = row.status
    if result.valid:
        row.status = "active"
        row.last_error = None
        if previous_status != "active":
            stats.became_active += 1
    else:
        row.status = "invalid"
        row.last_error = result.detail
        if previous_status != "invalid":
            stats.became_invalid += 1
    row.last_verified_at = result.checked_at
    row.updated_at = result.checked_at

    logger.info(
        "byok_health_sweep credential_id=%s provider=%s valid=%s previous=%s detail=%s",
        row.id,
        row.provider,
        result.valid,
        previous_status,
        result.detail,
        stacklevel=2,
    )


async def run_byok_health_sweep(
    db: AsyncSession,
    *,
    stale_after: timedelta = DEFAULT_STALE_AFTER,
    timeout_seconds: float = 5.0,
    now: Optional[datetime] = None,
) -> SweepStats:
    """Top-level sweep entrypoint.

    Parameters
    ----------
    db:
        An async SQLAlchemy session scoped to this run. The caller is
        responsible for transaction boundaries (the CLI entrypoint
        commits at the end of the sweep).
    stale_after:
        How old ``last_verified_at`` is allowed to be before a re-check.
    timeout_seconds:
        Per-request HTTP timeout passed to ``validate_byok_key``.
    now:
        Test hook; defaults to ``datetime.now(timezone.utc)``.

    Returns
    -------
    SweepStats
        Counts of what changed; never raises.
    """
    sweep_now = now or _now_utc()
    stats = SweepStats()

    try:
        candidates = await _select_candidates(
            db, stale_after=stale_after, now=sweep_now
        )
    except Exception as exc:  # noqa: BLE001 - protect process
        logger.exception(
            "byok_health_sweep candidate selection failed: %s", exc, stacklevel=2
        )
        return stats

    stats.candidates = len(candidates)
    logger.info(
        "byok_health_sweep starting candidates=%s stale_after=%s",
        stats.candidates,
        stale_after,
        stacklevel=2,
    )

    for row in candidates:
        try:
            await _check_one(
                db,
                row,
                stale_after=stale_after,
                now=sweep_now,
                timeout_seconds=timeout_seconds,
                stats=stats,
            )
        except Exception as exc:  # noqa: BLE001 - keep the loop running
            stats.errors += 1
            stats.error_credentials.append(str(row.id))
            logger.warning(
                "byok_health_sweep row failed credential_id=%s err=%s",
                row.id,
                exc,
                stacklevel=2,
            )

    return stats


__all__ = [
    "DEFAULT_STALE_AFTER",
    "SweepStats",
    "run_byok_health_sweep",
]
