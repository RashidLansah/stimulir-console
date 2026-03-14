#!/usr/bin/env python3
"""
Test script to manually trigger bank transaction → task creation.

Usage:
    cd backend
    python scripts/test_bank_task_creation.py

Requires an active Xero connection in the database.
"""

import asyncio
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

# Import from our app
import sys
sys.path.insert(0, '.')

from app.core.config import settings
from app.models.integration import IntegrationConnection
from app.api.v1.webhooks import create_tasks_from_bank_transactions


async def main():
    print("=" * 60)
    print("BANK TRANSACTION → TASK CREATION TEST")
    print("=" * 60)

    # Create async engine
    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    AsyncSessionLocal = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with AsyncSessionLocal() as db:
        # Find active Xero connections
        from sqlalchemy import select
        result = await db.execute(
            select(IntegrationConnection).where(
                IntegrationConnection.provider == "xero",
                IntegrationConnection.status == "active"
            )
        )
        connections = result.scalars().all()

        if not connections:
            print("\n❌ No active Xero connections found!")
            print("   Please reconnect Xero in the Console first.")

            # Show all connections
            result = await db.execute(select(IntegrationConnection))
            all_conns = result.scalars().all()
            if all_conns:
                print("\n   Existing connections:")
                for c in all_conns:
                    print(f"   - {c.provider}: {c.status} (ID: {c.connection_id})")
            return

        print(f"\n✓ Found {len(connections)} active Xero connection(s)")

        for conn in connections:
            print(f"\nProcessing connection: {conn.connection_id}")
            print(f"  Business Profile: {conn.business_profile_id}")

            # Call the task creation function
            tasks_created = await create_tasks_from_bank_transactions(db, conn)

            if tasks_created > 0:
                print(f"\n✅ Created {tasks_created} new tasks from bank transactions!")
                await db.commit()
            else:
                print(f"\n⚠️  No new tasks created (may already exist or no transactions)")

        # Show recent tasks
        from app.models.task import Task
        result = await db.execute(
            select(Task)
            .where(Task.task_type == "bank_transaction")
            .order_by(Task.created_at.desc())
            .limit(5)
        )
        recent_tasks = result.scalars().all()

        if recent_tasks:
            print("\n" + "=" * 60)
            print("RECENT BANK TRANSACTION TASKS:")
            print("=" * 60)
            for task in recent_tasks:
                print(f"\n  [{task.status}] {task.summary}")
                print(f"    Confidence: {task.confidence_score}")
                print(f"    Created: {task.created_at}")
                data = task.extracted_data or {}
                print(f"    Xero ID: {data.get('xero_transaction_id', 'N/A')}")
                print(f"    Amount: {data.get('currency', '')} {data.get('amount', 0):.2f}")


if __name__ == "__main__":
    asyncio.run(main())
