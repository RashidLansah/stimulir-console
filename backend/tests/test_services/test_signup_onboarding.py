import sys
import types
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

if "supabase" not in sys.modules:
    supabase_stub = types.ModuleType("supabase")
    supabase_stub.create_client = lambda *args, **kwargs: None
    supabase_stub.Client = object
    sys.modules["supabase"] = supabase_stub

from app.models.signup_action_token import SignupActionType
from app.models.user import SignupStatus
from app.services import signup_onboarding


class _QueryResult:
    def __init__(self, scalar_one_or_none=None, scalars_rows=None):
        self._scalar_one_or_none = scalar_one_or_none
        self._scalars_rows = scalars_rows or []

    def scalar_one_or_none(self):
        return self._scalar_one_or_none

    def scalars(self):
        class _Scalars:
            def __init__(self, rows):
                self._rows = rows

            def all(self):
                return self._rows

        return _Scalars(self._scalars_rows)


def _build_user(**overrides):
    now = datetime.utcnow()
    base = {
        "id": uuid4(),
        "email": "user@example.com",
        "signup_status": SignupStatus.PENDING_APPROVAL.value,
        "signup_business_name": None,
        "signup_industry": None,
        "signup_job_role": None,
        "signup_requested_at": now - timedelta(days=3),
        "approval_requested_at": now - timedelta(days=3),
        "details_reminder_count": 0,
        "details_last_reminder_at": None,
        "admin_nudge_count": 0,
        "admin_last_nudged_at": None,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def test_details_reminder_due_when_missing_fields_after_first_window():
    user = _build_user(signup_requested_at=datetime.utcnow() - timedelta(days=3))
    assert signup_onboarding.details_reminder_due(user) is True


def test_details_reminder_not_due_after_second_reminder():
    user = _build_user(
        details_reminder_count=2,
        signup_requested_at=datetime.utcnow() - timedelta(days=10),
    )
    assert signup_onboarding.details_reminder_due(user) is False


def test_admin_review_nudge_due_after_initial_delay():
    user = _build_user(
        signup_business_name="Acme",
        signup_industry="SaaS",
        signup_job_role="Founder",
        approval_requested_at=datetime.utcnow() - timedelta(hours=60),
        admin_nudge_count=0,
    )
    assert signup_onboarding.admin_review_nudge_due(user) is True


def test_admin_review_nudge_not_due_after_max_count():
    user = _build_user(
        signup_business_name="Acme",
        signup_industry="SaaS",
        signup_job_role="Founder",
        admin_nudge_count=3,
    )
    assert signup_onboarding.admin_review_nudge_due(user) is False


async def test_consume_signup_action_token_marks_used():
    token = SimpleNamespace(
        action=SignupActionType.APPROVE.value,
        used_at=None,
        used_by_user_id=None,
        expires_at=datetime.utcnow() + timedelta(hours=2),
    )
    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock(return_value=_QueryResult(scalar_one_or_none=token))

    actor_user_id = uuid4()
    consumed, error = await signup_onboarding.consume_signup_action_token(
        fake_db,
        raw_token="raw-token-value",
        action=SignupActionType.APPROVE,
        actor_user_id=actor_user_id,
    )

    assert error is None
    assert consumed is token
    assert token.used_at is not None
    assert token.used_by_user_id == actor_user_id


async def test_consume_signup_action_token_rejects_expired_token():
    token = SimpleNamespace(
        action=SignupActionType.APPROVE.value,
        used_at=None,
        used_by_user_id=None,
        expires_at=datetime.utcnow() - timedelta(minutes=1),
    )
    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock(return_value=_QueryResult(scalar_one_or_none=token))

    consumed, error = await signup_onboarding.consume_signup_action_token(
        fake_db,
        raw_token="expired-token",
        action=SignupActionType.APPROVE,
    )

    assert consumed is None
    assert error == "token_expired"


async def test_queue_signup_details_reminder_increments_on_success():
    user = _build_user(details_reminder_count=0, details_last_reminder_at=None)
    fake_db = SimpleNamespace()

    original_create_notification = signup_onboarding.create_notification
    signup_onboarding.create_notification = AsyncMock(return_value=None)
    try:
        sent = await signup_onboarding.queue_signup_details_reminder(fake_db, user)
    finally:
        signup_onboarding.create_notification = original_create_notification

    assert sent is True
    assert user.details_reminder_count == 1
    assert user.details_last_reminder_at is not None


async def test_queue_signup_details_reminder_does_not_increment_on_failure():
    user = _build_user(details_reminder_count=0, details_last_reminder_at=None)
    fake_db = SimpleNamespace()

    original_create_notification = signup_onboarding.create_notification
    signup_onboarding.create_notification = AsyncMock(side_effect=Exception("enqueue failed"))
    try:
        sent = await signup_onboarding.queue_signup_details_reminder(fake_db, user)
    finally:
        signup_onboarding.create_notification = original_create_notification

    assert sent is False
    assert user.details_reminder_count == 0
    assert user.details_last_reminder_at is None


async def test_queue_admin_signup_review_notifications_sets_requested_at():
    now = datetime.utcnow()
    user = _build_user(
        signup_business_name="Acme",
        signup_industry="Agency",
        signup_job_role="Founder / Operator",
        approval_requested_at=None,
        signup_requested_at=now - timedelta(hours=4),
    )
    admin_user = SimpleNamespace(id=uuid4(), is_superadmin=True)

    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock(
        side_effect=[
            _QueryResult(scalars_rows=[admin_user]),  # superadmin query
            _QueryResult(scalars_rows=[]),           # email outbox query
        ]
    )
    fake_db.flush = AsyncMock()
    fake_db.add = lambda *_args, **_kwargs: None

    original_create_notification = signup_onboarding.create_notification
    original_process_outbox_item = signup_onboarding.process_outbox_item
    signup_onboarding.create_notification = AsyncMock(return_value=SimpleNamespace(id=uuid4()))
    signup_onboarding.process_outbox_item = AsyncMock(return_value=None)
    try:
        sent = await signup_onboarding.queue_admin_signup_review_notifications(
            fake_db,
            user,
            reminder=False,
        )
    finally:
        signup_onboarding.create_notification = original_create_notification
        signup_onboarding.process_outbox_item = original_process_outbox_item

    assert sent == 1
    assert user.approval_requested_at is not None


async def test_admin_nudge_count_increments_only_if_admin_notifications_sent():
    now = datetime.utcnow()
    user = _build_user(
        signup_business_name="Acme",
        signup_industry="Agency",
        signup_job_role="Founder / Operator",
        approval_requested_at=now - timedelta(days=2),
        admin_nudge_count=0,
        admin_last_nudged_at=None,
    )
    admin_user = SimpleNamespace(id=uuid4(), is_superadmin=True)

    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock(
        return_value=_QueryResult(scalars_rows=[admin_user])
    )
    fake_db.flush = AsyncMock()
    fake_db.add = lambda *_args, **_kwargs: None

    original_create_notification = signup_onboarding.create_notification
    signup_onboarding.create_notification = AsyncMock(side_effect=Exception("enqueue failed"))
    try:
        sent = await signup_onboarding.queue_admin_signup_review_notifications(
            fake_db,
            user,
            reminder=True,
        )
    finally:
        signup_onboarding.create_notification = original_create_notification

    assert sent == 0
    assert user.admin_nudge_count == 0
    assert user.admin_last_nudged_at is None


async def test_queue_admin_signup_review_notifications_processes_email_outbox_immediately():
    user = _build_user(
        signup_business_name="Acme",
        signup_industry="Agency",
        signup_job_role="Founder / Operator",
        approval_requested_at=None,
    )
    admin_user = SimpleNamespace(id=uuid4(), is_superadmin=True)
    outbox_id = uuid4()

    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock(
        side_effect=[
            _QueryResult(scalars_rows=[admin_user]),  # superadmin query
            _QueryResult(scalars_rows=[outbox_id]),   # email outbox query
        ]
    )
    fake_db.flush = AsyncMock()
    fake_db.add = lambda *_args, **_kwargs: None

    original_create_notification = signup_onboarding.create_notification
    original_process_outbox_item = signup_onboarding.process_outbox_item
    process_outbox_mock = AsyncMock(return_value=None)
    signup_onboarding.create_notification = AsyncMock(return_value=SimpleNamespace(id=uuid4()))
    signup_onboarding.process_outbox_item = process_outbox_mock
    try:
        sent = await signup_onboarding.queue_admin_signup_review_notifications(fake_db, user, reminder=False)
        process_outbox_mock.assert_awaited_once_with(outbox_id)
    finally:
        signup_onboarding.create_notification = original_create_notification
        signup_onboarding.process_outbox_item = original_process_outbox_item

    assert sent == 1
