#!/usr/bin/env python3
"""
One-time backfill:
- Convert tasks.status == 'needs_human' -> 'needs_context'

Rationale: we unified all human intervention under needs_context (auth takeover is a context request).
No schema migration is required because status is stored as a string.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from typing import Optional

from sqlalchemy import select, func, update

# Ensure backend package imports work when executing this file directly.
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from app.core.database import get_async_session
from app.models.task import Task


async def count_candidates() -> int:
    async with get_async_session() as db:
        result = await db.execute(
            select(func.count(Task.id)).where(
                Task.deleted_at.is_(None),
                Task.status == "needs_human",
            )
        )
        return int(result.scalar() or 0)


async def apply_backfill(limit: Optional[int]) -> int:
    async with get_async_session() as db:
        # Update in one statement; optionally cap the number of rows (for safety).
        stmt = (
            update(Task)
            .where(
                Task.deleted_at.is_(None),
                Task.status == "needs_human",
            )
            .values(status="needs_context")
        )
        if limit is not None:
            # Use a subquery to limit updates deterministically.
            subq = (
                select(Task.id)
                .where(Task.deleted_at.is_(None), Task.status == "needs_human")
                .order_by(Task.created_at.desc())
                .limit(limit)
            ).subquery()
            stmt = (
                update(Task)
                .where(Task.id.in_(select(subq.c.id)))
                .values(status="needs_context")
            )

        result = await db.execute(stmt)
        await db.commit()
        return int(result.rowcount or 0)


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Apply changes (default is dry-run)")
    parser.add_argument("--limit", type=int, default=None, help="Optional limit for updated rows")
    args = parser.parse_args()

    candidates = await count_candidates()
    print(f"candidates(needs_human): {candidates}")

    if not args.apply:
        print("dry-run: no changes applied (pass --apply)")
        return

    updated = await apply_backfill(args.limit)
    print(f"updated: {updated}")


if __name__ == "__main__":
    asyncio.run(main())
