#!/usr/bin/env python3
"""
Normalize tasks.confidence_score values stored in fractional form (0-1) to percent (0-100).

Usage:
  cd backend
  source venv/bin/activate
  python scripts/normalize_task_confidence_units.py           # dry-run
  python scripts/normalize_task_confidence_units.py --apply   # execute update
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from sqlalchemy import text

# Ensure backend package import works when invoked as a script.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.database import AsyncSessionLocal


DRY_RUN_SQL = text(
    """
    select
      count(*) as row_count
    from tasks
    where confidence_score is not null
      and confidence_score > 0
      and confidence_score <= 1
    """
)


APPLY_SQL = text(
    """
    update tasks
    set confidence_score = round((confidence_score * 100)::numeric, 2)
    where confidence_score is not null
      and confidence_score > 0
      and confidence_score <= 1
    """
)


SAMPLE_SQL = text(
    """
    select id::text as id, task_type, status, confidence_score, created_at
    from tasks
    where confidence_score is not null
      and confidence_score > 0
      and confidence_score <= 1
    order by created_at desc
    limit 25
    """
)


async def main(apply_changes: bool) -> None:
    async with AsyncSessionLocal() as db:
        dry = await db.execute(DRY_RUN_SQL)
        row_count = int(dry.scalar() or 0)
        print(f"Rows requiring normalization: {row_count}")

        sample = (await db.execute(SAMPLE_SQL)).mappings().all()
        if sample:
            print("Sample rows:")
            for row in sample:
                print(
                    f"- {row['id']} type={row['task_type']} status={row['status']} "
                    f"confidence={row['confidence_score']} created_at={row['created_at']}"
                )

        if not apply_changes:
            print("Dry-run only. Pass --apply to normalize rows.")
            await db.rollback()
            return

        result = await db.execute(APPLY_SQL)
        await db.commit()
        print(f"Updated rows: {result.rowcount or 0}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Apply updates")
    args = parser.parse_args()
    asyncio.run(main(apply_changes=args.apply))
