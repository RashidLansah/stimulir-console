from __future__ import annotations

import os
from datetime import datetime, timedelta
from uuid import uuid4

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")

from app.models.capability_invocation import CapabilityInvocation
from app.services import pending_confirmation_resolution as resolver


class _Message:
    def __init__(self, *, role: str, content: str, created_at: datetime, sequence_number: int) -> None:
        self.role = role
        self.content = content
        self.created_at = created_at
        self.sequence_number = sequence_number


@pytest.mark.asyncio
async def test_classify_stale_pending_confirmation_completed_on_implicit_acceptance():
    created_at = datetime.utcnow()
    invocation = CapabilityInvocation(
        id=uuid4(),
        capability_key="send_via_email",
        scope={"sessionId": "chat-1"},
        args={},
        status="pending_confirmation",
        result={"cards": [{"cardId": "confirm:1", "type": "pending_confirmation", "status": "pending"}]},
        created_at=created_at,
        updated_at=created_at,
    )
    messages = [
        _Message(role="assistant", content="Drafted the email.", created_at=created_at, sequence_number=1),
        _Message(
            role="user",
            content="Thanks, that looks good.",
            created_at=created_at + timedelta(minutes=5),
            sequence_number=2,
        ),
    ]

    resolution = resolver.classify_stale_pending_confirmation(invocation=invocation, messages=messages)

    assert resolution.invocation_status == "completed"
    assert resolution.skill_outcome == "completed"
    assert resolution.card_status == "complete"
    assert resolution.classification == "implicit_acceptance"


@pytest.mark.asyncio
async def test_classify_stale_pending_confirmation_superseded_on_follow_up_request():
    created_at = datetime.utcnow()
    invocation = CapabilityInvocation(
        id=uuid4(),
        capability_key="approve_task",
        scope={"sessionId": "chat-2"},
        args={},
        status="pending_confirmation",
        result={"cards": [{"cardId": "confirm:2", "type": "pending_confirmation", "status": "pending"}]},
        created_at=created_at,
        updated_at=created_at,
    )
    messages = [
        _Message(role="assistant", content="Ready to approve the task.", created_at=created_at, sequence_number=1),
        _Message(
            role="user",
            content="Actually ignore that and show me the outstanding items instead.",
            created_at=created_at + timedelta(minutes=3),
            sequence_number=2,
        ),
    ]

    resolution = resolver.classify_stale_pending_confirmation(invocation=invocation, messages=messages)

    assert resolution.invocation_status == "superseded"
    assert resolution.skill_outcome == "superseded"
    assert resolution.card_status == "dismissed"
    assert resolution.classification == "context_shift"


@pytest.mark.asyncio
async def test_classify_stale_pending_confirmation_abandoned_without_follow_up():
    created_at = datetime.utcnow()
    invocation = CapabilityInvocation(
        id=uuid4(),
        capability_key="reject_task",
        scope={"sessionId": "chat-3"},
        args={},
        status="pending_confirmation",
        result={"cards": [{"cardId": "confirm:3", "type": "pending_confirmation", "status": "pending"}]},
        created_at=created_at,
        updated_at=created_at,
    )

    resolution = resolver.classify_stale_pending_confirmation(invocation=invocation, messages=[])

    assert resolution.invocation_status == "abandoned"
    assert resolution.skill_outcome == "abandoned"
    assert resolution.card_status == "dismissed"
    assert resolution.classification == "abandoned"


@pytest.mark.asyncio
async def test_apply_pending_confirmation_resolution_marks_terminal_state():
    created_at = datetime.utcnow()
    invocation = CapabilityInvocation(
        id=uuid4(),
        capability_key="send_via_email",
        scope={"sessionId": "chat-4"},
        args={},
        status="pending_confirmation",
        result={
            "success": False,
            "cards": [{"cardId": "confirm:4", "type": "pending_confirmation", "status": "pending"}],
        },
        created_at=created_at,
        updated_at=created_at,
    )
    resolution = resolver.PendingConfirmationResolution(
        invocation_status="superseded",
        skill_outcome="superseded",
        card_status="dismissed",
        classification="context_shift",
        reason="User moved on.",
        transcript_available=True,
        later_user_message_count=1,
        follow_up_snippets=["Actually ignore that."],
    )

    resolver.apply_pending_confirmation_resolution(invocation=invocation, resolution=resolution, now=created_at)

    assert invocation.status == "superseded"
    assert invocation.completed_at == created_at
    assert invocation.result["cards"][0]["status"] == "dismissed"
    assert invocation.result["cards"][0]["payload"]["resolvedWithoutExecution"] is True
    assert invocation.ui_state["resolution"]["classification"] == "context_shift"
