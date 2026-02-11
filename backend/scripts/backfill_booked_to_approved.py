#!/usr/bin/env python3
"""Backfill legacy bookkeeping terminal state to approved reconciliation.

Usage:
    cd backend
    python scripts/backfill_booked_to_approved.py          # dry-run
    python scripts/backfill_booked_to_approved.py --apply  # execute updates
"""

import argparse
import asyncio
import os
import sys
from typing import Dict, Tuple

from sqlalchemy import and_, select

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.core.database import get_async_session  # noqa: E402
from app.models.task import Task, TaskStatus, TaskType  # noqa: E402


def resolve_task_type(extracted_data: Dict[str, object]) -> Tuple[str, str]:
    """Return target task type and resolution strategy."""
    original_task_type = extracted_data.get("original_task_type")
    if (
        isinstance(original_task_type, str)
        and original_task_type
        and original_task_type != TaskType.BOOKKEEPING.value
    ):
        return original_task_type, "original_task_type"
    return TaskType.RECONCILIATION.value, "fallback_reconciliation"


async def run(apply: bool) -> None:
    async with get_async_session() as db:
        result = await db.execute(
            select(Task).where(
                and_(
                    Task.task_type == TaskType.BOOKKEEPING.value,
                    Task.status == TaskStatus.BOOKED.value,
                    Task.deleted_at.is_(None),
                )
            )
        )
        tasks = result.scalars().all()

        print(f"Found {len(tasks)} legacy bookkeeping/booked task(s).")
        if not tasks:
            return

        updated = 0
        for task in tasks:
            extracted_data = task.extracted_data if isinstance(task.extracted_data, dict) else {}
            target_task_type, reason = resolve_task_type(extracted_data)

            print(
                f"- task={task.id} status={task.status} type={task.task_type} "
                f"-> status=approved type={target_task_type} ({reason})"
            )

            if not apply:
                continue

            new_data = dict(extracted_data)
            new_data["bookkeeper_terminal_state"] = "approved_reconciliation"
            new_data["bookkeeper_success"] = True

            task.status = TaskStatus.APPROVED.value
            task.task_type = target_task_type
            task.extracted_data = new_data
            updated += 1

        if apply:
            await db.commit()
            print(f"Applied updates to {updated} task(s).")
        else:
            print("Dry-run only. Re-run with --apply to persist.")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Persist updates. Omit for dry-run.",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    asyncio.run(run(apply=args.apply))
