"""
Reset a task back to reconciliation+pending for re-approval testing.

Usage (inside backend container is easiest, since DATABASE_URL is set there):
  python scripts/reset_task_to_reconciliation_pending.py --task-id <uuid> --apply
"""

import argparse
import asyncio
import os
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine


RESET_SQL = text(
    """
    UPDATE tasks
    SET
      task_type = 'reconciliation',
      status = 'pending',
      lease_id = NULL,
      leased_by = NULL,
      leased_at = NULL,
      lease_expires_at = NULL,
      completed_at = NULL,
      verified_at = NULL,
      verified_by = NULL,
      last_error = NULL,
      last_error_trace = NULL,
      last_error_at = NULL,
      last_error_run_id = NULL,
      last_error_step = NULL,
      attempt_count = 0,
      last_attempt_at = NULL
    WHERE id = CAST(:task_id AS uuid)
    RETURNING
      id::text,
      task_type,
      status,
      attempt_count,
      leased_by,
      leased_at,
      lease_expires_at,
      verified_at,
      completed_at,
      last_error
    """
)


SELECT_SQL = text(
    """
    SELECT
      id::text,
      task_type,
      status,
      attempt_count,
      leased_by,
      leased_at,
      lease_expires_at,
      verified_at,
      completed_at,
      last_error
    FROM tasks
    WHERE id = CAST(:task_id AS uuid)
    """
)


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--task-id", required=True, help="Task UUID")
    ap.add_argument("--apply", action="store_true", help="Apply changes (default is dry-run)")
    args = ap.parse_args()

    db_url = os.environ.get("DATABASE_URL", "").strip()
    if not db_url:
        raise SystemExit("DATABASE_URL is not set in the environment")

    # Avoid prepared statement caching issues (pgBouncer transaction pooling).
    engine = create_async_engine(
        db_url,
        connect_args={"statement_cache_size": 0},
        pool_pre_ping=True,
    )

    async with engine.begin() as conn:
        before = (await conn.execute(SELECT_SQL, {"task_id": args.task_id})).mappings().first()
        if not before:
            print(f"Task not found: {args.task_id}")
            return 2

        print("BEFORE:", dict(before))

        if not args.apply:
            print("Dry-run only. Re-run with --apply to reset this task.")
            return 0

        after = (
            await conn.execute(
                RESET_SQL,
                {"task_id": args.task_id, "now": datetime.utcnow()},
            )
        ).mappings().first()
        print("AFTER:", dict(after) if after else None)

    await engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
