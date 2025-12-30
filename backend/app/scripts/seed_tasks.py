"""
Seed script to populate the database with sample tasks for testing.
Run with: python -m app.scripts.seed_tasks [user_email]
"""
import asyncio
import uuid
import sys
from datetime import datetime, timedelta
import random

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.core.database import AsyncSessionLocal
from app.models.task import Task, BusinessProfile
from app.models.user import User, ProfileMember, UserRole

SAMPLE_TASKS = [
    {
        "task_type": "invoice",
        "summary": "Invoice from Booking.com - Hotel stay London",
        "status": "pending",
        "confidence_score": 92.5,
        "extracted_data": {
            "vendor": "Booking.com",
            "amount": 250.00,
            "currency": "GBP",
            "date": "2024-01-15",
            "category": "Travel",
            "description": "Hotel accommodation for client meeting"
        }
    },
    {
        "task_type": "expense",
        "summary": "Uber ride to Heathrow Airport",
        "status": "pending",
        "confidence_score": 78.0,
        "extracted_data": {
            "vendor": "Uber",
            "amount": 45.50,
            "currency": "GBP",
            "date": "2024-01-16",
            "category": "Travel",
            "description": "Airport transfer"
        }
    },
    {
        "task_type": "invoice",
        "summary": "Adobe Creative Cloud - Monthly subscription",
        "status": "pending",
        "confidence_score": 95.0,
        "extracted_data": {
            "vendor": "Adobe Inc.",
            "amount": 54.99,
            "currency": "USD",
            "date": "2024-01-01",
            "category": "Software",
            "description": "Creative Cloud subscription"
        }
    },
    {
        "task_type": "expense",
        "summary": "Client lunch at The Ivy",
        "status": "pending",
        "confidence_score": 65.0,
        "extracted_data": {
            "vendor": "The Ivy Restaurant",
            "amount": 189.00,
            "currency": "GBP",
            "date": "2024-01-18",
            "category": "Entertainment",
            "description": "Business lunch with potential client"
        }
    },
    {
        "task_type": "invoice",
        "summary": "AWS Monthly Bill - December 2023",
        "status": "pending",
        "confidence_score": 98.0,
        "extracted_data": {
            "vendor": "Amazon Web Services",
            "amount": 1247.83,
            "currency": "USD",
            "date": "2024-01-05",
            "category": "Infrastructure",
            "description": "Cloud hosting services"
        }
    },
    {
        "task_type": "reconciliation",
        "summary": "Bank statement mismatch - £500 difference",
        "status": "pending",
        "confidence_score": 45.0,
        "extracted_data": {
            "account": "Business Current Account",
            "expected": 15000.00,
            "actual": 14500.00,
            "difference": 500.00,
            "currency": "GBP",
            "period": "January 2024"
        }
    },
    {
        "task_type": "invoice",
        "summary": "Office supplies from Staples",
        "status": "pending",
        "confidence_score": 88.0,
        "extracted_data": {
            "vendor": "Staples",
            "amount": 156.20,
            "currency": "GBP",
            "date": "2024-01-20",
            "category": "Office Supplies",
            "description": "Printer paper, pens, notebooks"
        }
    },
    {
        "task_type": "expense",
        "summary": "Train ticket Manchester to London",
        "status": "pending",
        "confidence_score": 82.0,
        "extracted_data": {
            "vendor": "Trainline",
            "amount": 89.00,
            "currency": "GBP",
            "date": "2024-01-22",
            "category": "Travel",
            "description": "Business trip to London office"
        }
    },
]

async def seed_tasks(user_email: str = None):
    """Seed the database with sample tasks."""
    async with AsyncSessionLocal() as session:
        # First, create a sample business profile
        profile_id = uuid.uuid4()
        profile = BusinessProfile(
            id=profile_id,
            name="Acme Corporation",
            industry="Technology",
            metadata_={"size": "medium", "location": "London, UK"},
            vendor_patterns={"Booking.com": "travel", "Uber": "travel", "AWS": "infrastructure"},
            approval_workflows={"threshold": 1000, "requires_approval": True},
            entity_mappings={},
            context_patterns={}
        )
        session.add(profile)
        
        # If email provided, link them as OWNER
        if user_email:
            res = await session.execute(select(User).where(User.email == user_email))
            user = res.scalar_one_or_none()
            if user:
                membership = ProfileMember(
                    profile_id=profile_id,
                    user_id=user.id,
                    role=UserRole.OWNER.value
                )
                session.add(membership)
                print(f"🔗 Linked {user_email} as OWNER of Acme Corporation")

        await session.commit()
        await session.refresh(profile)
        
        print(f"Created business profile: {profile.name} ({profile.id})")
        
        # Add sample tasks
        for i, task_data in enumerate(SAMPLE_TASKS):
            task = Task(
                id=uuid.uuid4(),
                task_type=task_data["task_type"],
                summary=task_data["summary"],
                status=task_data["status"],
                confidence_score=task_data["confidence_score"],
                extracted_data=task_data["extracted_data"],
                business_profile_id=profile.id,
                created_at=datetime.utcnow() - timedelta(minutes=random.randint(5, 120))
            )
            session.add(task)
            print(f"  Added task: {task.summary}")
        
        await session.commit()
        print(f"\n✅ Seeded {len(SAMPLE_TASKS)} sample tasks!")

if __name__ == "__main__":
    email = sys.argv[1] if len(sys.argv) > 1 else None
    asyncio.run(seed_tasks(email))
