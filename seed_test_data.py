#!/usr/bin/env python3
"""Seed test data for Lightpanda bookkeeper testing."""

import asyncio
import uuid
from datetime import datetime, timezone
from app.core.database import get_async_session
from app.models.task import Task
from app.models.business_profile import BusinessProfile

SUPABASE_URL = "https://obccniiozoncjzsvtbnj.supabase.co"
SUPABASE_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Im9iY2NuaWlvem9uY2p6c3Z0Ym5qIiwicm9sZSI6ImFub24iLCJpYXQiOjE3NjAyMDIyNTUsImV4cCI6MjA3NTc3ODI1NX0.CXhvdCiemm850qHdL6giRRxQezjE4_jIfFVNFzLlefo"


async def seed():
    async with get_async_session() as db:
        # Check if business profile exists
        bp_id = "24c7a1f8-485e-4053-ad69-5adacc95e6d1"

        bp = BusinessProfile(
            id=bp_id,
            user_id=str(uuid.uuid4()),
            name="Test Business",
            connection_status="active",
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        db.add(bp)
        await db.commit()
        print(f"Created business profile: {bp_id}")

        # Create a bookkeeping task
        task_id = str(uuid.uuid4())
        task = Task(
            id=task_id,
            business_profile_id=bp_id,
            task_type="bookkeeping",
            status="bookkeeping",
            title="Supabase - GBP 18.56 invoice",
            description="Reconcile Supabase invoice for GBP 18.56",
            confidence=95.0,
            attempt_count=0,
            extracted_data={
                "amount": 18.56,
                "currency": "GBP",
                "vendor": "Supabase",
                "invoice_date": "2026-02-08"
            },
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        db.add(task)
        await db.commit()
        print(f"Created task: {task_id}")
        print(f"Task status: {task.status}, Type: {task.task_type}")
        return task_id


if __name__ == "__main__":
    task_id = asyncio.run(seed())
    print(f"\nTest task ID: {task_id}")