"""Create a test bookkeeping task for validation"""
import asyncio
import sys
sys.path.insert(0, '/app')

from app.core.database import get_async_session
from app.models.task import Task, TaskType, TaskStatus
from sqlalchemy import select
import uuid
from datetime import datetime

async def create_test_task():
    async with get_async_session() as db:
        test_task_id = uuid.UUID('11111111-1111-1111-1111-111111111111')
        
        # Check if test task already exists
        result = await db.execute(
            select(Task).where(Task.id == test_task_id)
        )
        existing = result.scalar_one_or_none()
        if existing:
            print(f"Test task already exists with status: {existing.status}")
            return
        
        # Create new test task
        task = Task(
            id=test_task_id,
            business_profile_id=uuid.UUID('24c7a1f8-485e-4053-ad69-5adacc95e6d1'),
            summary="Test reconciliation task - validation",
            task_type=TaskType.BOOKKEEPING.value,
            status=TaskStatus.BOOKKEEPING.value,
            extracted_data={
                "amount": 100.00,
                "currency": "GBP",
                "vendor_name": "Test Vendor",
                "transaction_date": "2024-02-08",
                "description": "Test transaction",
                "category": "Software"
            },
            attempt_count=0,
            max_attempts=3,
        )
        
        db.add(task)
        await db.commit()
        print(f"Created test task: {task.id}")
        
        # Emit event to Choreo
        from app.core.config import settings
        if settings.CHOREO_ENABLED:
            try:
                from app.services.bookkeeper_worker import emit_bookkeeping_event
                await emit_bookkeeping_event(str(task.id), str(task.business_profile_id))
                print("Emitted bookkeeping event")
            except Exception as e:
                print(f"Failed to emit event: {e}")

if __name__ == "__main__":
    asyncio.run(create_test_task())
