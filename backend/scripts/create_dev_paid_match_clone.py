#!/usr/bin/env python3
"""Create a dev bookkeeping task that starts at the paid-match OK step.

This is for reproducing the Xero inline Match -> OK path locally without
re-running API publish/payment. It seeds a bookkeeping task in the exact
"published + paid, browser resume" state and emits the bookkeeping event.

Default fixture copies the Anthropic paid-match case that failed in prod.
"""

from __future__ import annotations

import asyncio
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402
from app.core.database import get_async_session  # noqa: E402
from app.models.integration import IntegrationConnection  # noqa: E402
from app.models.task import BusinessProfile, Task, TaskStatus, TaskType  # noqa: E402
from app.services.bookkeeper_worker import emit_bookkeeping_event  # noqa: E402


DEFAULT_BUSINESS_PROFILE_ID = "24c7a1f8-485e-4053-ad69-5adacc95e6d1"
DEFAULT_SOURCE_TASK_ID = "0f676d6d-9018-4733-9eae-41cb1d9224be"


def _build_extracted_data(*, connected_by: str | None) -> dict[str, Any]:
    return {
        "provider": "xero",
        "source": "dev_paid_match_clone",
        "manual_clone": True,
        "bookkeeping_mode": "browser",
        "bookkeeper_terminal_state": "published_api_pending_browser_reconciliation",
        "vendor_name": "Anthropic, PBC",
        "contact_name": "Anthropic, PBC",
        "amount": 90.0,
        "currency": "GBP",
        "transaction_date": "2025-12-25",
        "date": "2025-12-25",
        "description": "Claude.ai Subscription San Francisco Usa",
        "reference": "TEST-REF-2",
        "invoice_number": "2317-3913-2530",
        "category": "Software",
        "account_code": "463",
        "bank_account": "Mettle",
        "source_task_clone_id": DEFAULT_SOURCE_TASK_ID,
        "source_connection_user_id": connected_by,
        "source_connection_owner_user_id": connected_by,
        "line_items": [
            {
                "description": "Claude.ai Subscription San Francisco Usa",
                "account_code": "463",
                "amount": 90.0,
            }
        ],
        "matched_invoice": {
            "invoice_number": "2317-3913-2530",
            "account_code": "463",
            "contact_name": "Anthropic, PBC",
            "amount_due": 90.0,
        },
        "accounting_publish": {
            "status": "published",
            "provider": "xero",
            "provider_record_id": "8d4c9d54-8b5f-4d23-a9c6-2c0d45737505",
            "attachments_uploaded": 2,
            "attachments_failed": 0,
            "bank_account": "Mettle",
            "payment": {
                "status": "paid",
                "provider_record_id": "29cf9336-3cd9-4fca-993c-22128c042773",
                "bank_account": "Mettle",
            },
        },
    }


async def main() -> int:
    task_id = uuid.uuid4()

    async with get_async_session() as db:
        bp = await db.get(BusinessProfile, uuid.UUID(DEFAULT_BUSINESS_PROFILE_ID))
        if not bp:
            raise SystemExit(f"Business profile not found in dev DB: {DEFAULT_BUSINESS_PROFILE_ID}")

        source_task = await db.get(Task, uuid.UUID(DEFAULT_SOURCE_TASK_ID))

        conn_result = await db.execute(
            select(IntegrationConnection).where(
                IntegrationConnection.business_profile_id == bp.id,
                IntegrationConnection.provider == "xero",
                IntegrationConnection.status == "active",
            )
        )
        source_conn = conn_result.scalars().first()
        if not source_conn:
            raise SystemExit(
                f"No active local Xero connection found for business profile {bp.id}"
            )

        extracted_data = _build_extracted_data(
            connected_by=str(source_conn.connected_by) if source_conn.connected_by else None
        )
        extracted_data["bookkeeping_enqueue_seq"] = 0

        task = Task(
            id=task_id,
            business_profile_id=bp.id,
            source_connection_id=source_conn.id,
            source_task_id=source_task.id if source_task else None,
            origin_kind="dev_paid_match_clone",
            execution_mode="browser",
            task_type=TaskType.BOOKKEEPING.value,
            status=TaskStatus.BOOKKEEPING.value,
            summary="[Dev Clone] Review: Anthropic, PBC - GBP 90.0",
            confidence_score=100.0,
            attempt_count=0,
            max_attempts=int(getattr(settings, "BOOKKEEPER_TASK_MAX_ATTEMPTS", 6) or 6),
            extracted_data=extracted_data,
            tags=["dev_paid_match_clone", "anthropic", "paid_match_ok"],
            created_at=datetime.utcnow(),
        )

        db.add(task)
        await db.commit()

        await emit_bookkeeping_event(str(task.id), str(bp.id), db=db, enqueue_seq=0)

        print(f"created_task_id={task.id}")
        print(f"business_profile_id={bp.id}")
        print(f"source_connection_id={source_conn.id}")
        print(f"provider={source_conn.provider}")
        print(f"status={task.status}")
        print(f"task_type={task.task_type}")
        print("bookkeeper_terminal_state=published_api_pending_browser_reconciliation")
        print("payment_status=paid")
        print("publish_status=published")

    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
