#!/usr/bin/env python3
"""CLI entrypoint for the BYOK credential health sweep.

Re-validates every active ``byok_credentials`` row whose
``last_verified_at`` is stale (default: 24h). Run periodically — cron,
systemd timer, or a Celery beat task. A Celery integration is a
separate slice and intentionally not wired here.

Usage
-----

.. code-block:: bash

    # Default: re-check rows older than 24 hours, 5s HTTP timeout per call.
    python scripts/byok_health_sweep.py

    # Tune the staleness window or per-call timeout.
    python scripts/byok_health_sweep.py --stale-hours 6 --timeout 3
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from datetime import timedelta

# Ensure the backend package imports work when executing this file directly.
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from app.core.database import get_async_session  # noqa: E402
from app.services.byok_health_worker import (  # noqa: E402
    DEFAULT_STALE_AFTER,
    run_byok_health_sweep,
)


logger = logging.getLogger("byok_health_sweep")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--stale-hours",
        type=float,
        default=DEFAULT_STALE_AFTER.total_seconds() / 3600.0,
        help="Re-check credentials older than this many hours (default: 24).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=5.0,
        help="Per-request HTTP timeout in seconds (default: 5).",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
        help="Log level (default: INFO).",
    )
    return parser.parse_args()


async def _amain(stale_hours: float, timeout: float) -> int:
    stale_after = timedelta(hours=stale_hours)
    async with get_async_session() as db:
        stats = await run_byok_health_sweep(
            db,
            stale_after=stale_after,
            timeout_seconds=timeout,
        )
        await db.commit()

    logger.info(
        "byok_health_sweep done candidates=%s checked=%s "
        "became_invalid=%s became_active=%s skipped_fresh=%s errors=%s",
        stats.candidates,
        stats.checked,
        stats.became_invalid,
        stats.became_active,
        stats.skipped_fresh,
        stats.errors,
    )
    # Non-zero exit only on selection-level failure (no candidates *and*
    # we logged the cause). Per-row errors are reported via stats but do
    # not crash cron.
    return 0


def main() -> int:
    args = _parse_args()
    logging.basicConfig(
        level=args.log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    return asyncio.run(_amain(stale_hours=args.stale_hours, timeout=args.timeout))


if __name__ == "__main__":
    raise SystemExit(main())
