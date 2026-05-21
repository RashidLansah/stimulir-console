#!/usr/bin/env python3
"""CLI entrypoint for the per-API-key credit-period rollover (engcmpt003).

Advances ``api_keys.credit_period_start`` for every key whose current
period (daily | weekly | monthly) has ended. The on-the-fly SUM query in
``quota_guard.check_api_key_credit_limit`` already handles the math
without this column — the rollover keeps the column accurate so the
Settings UI can show "next reset: ..." correctly.

Usage
-----

.. code-block:: bash

    python scripts/api_key_credit_rollover.py
    python scripts/api_key_credit_rollover.py --log-level DEBUG
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys

# Ensure the backend package imports work when executing this file directly.
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from app.core.database import get_async_session  # noqa: E402
from app.services.api_key_credit_rollover import (  # noqa: E402
    rollover_credit_periods,
)


logger = logging.getLogger("api_key_credit_rollover")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
        help="Log level (default: INFO).",
    )
    return parser.parse_args()


async def _amain() -> int:
    async with get_async_session() as db:
        result = await rollover_credit_periods(db, commit=True)
    logger.info(
        "api_key_credit_rollover done scanned=%s advanced=%s skipped=%s",
        result.scanned,
        result.advanced,
        result.skipped,
    )
    return 0


def main() -> int:
    args = _parse_args()
    logging.basicConfig(
        level=args.log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    return asyncio.run(_amain())


if __name__ == "__main__":
    raise SystemExit(main())
