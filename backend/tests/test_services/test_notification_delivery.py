from datetime import datetime
import sys
from types import SimpleNamespace
import types
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

if "supabase" not in sys.modules:
    supabase_stub = types.ModuleType("supabase")
    supabase_stub.create_client = lambda *args, **kwargs: None
    supabase_stub.Client = object
    sys.modules["supabase"] = supabase_stub

from app.models.notification import Notification
from app.models.notification import NotificationType
from app.models.notification_delivery import NotificationChannel, NotificationEndpoint, NotificationOutbox, NotificationPreference
from app.services.notification_delivery import enqueue_notification_for_delivery
from app.core.config import settings


class _ScalarResult:
    def __init__(self, one=None, many=None):
        self._one = one
        self._many = many or []

    def scalar_one_or_none(self):
        return self._one

    def scalars(self):
        return SimpleNamespace(all=lambda: self._many)


def _make_notification() -> Notification:
    n = Notification(
        user_id=uuid4(),
        type="agent_needs_input",
        title="Agent needs help",
        message="Please provide context",
        priority="high",
        data={"source": "test"},
    )
    n.id = uuid4()
    n.created_at = datetime.utcnow()
    return n


async def test_enqueue_notification_for_delivery_falls_back_to_email_when_no_endpoints():
    notification = _make_notification()
    original_email_fallback = settings.NOTIFICATION_DISPATCHER_ENABLE_EMAIL_FALLBACK
    settings.NOTIFICATION_DISPATCHER_ENABLE_EMAIL_FALLBACK = True

    try:
        db = AsyncMock()
        db.add = MagicMock()
        db.flush = AsyncMock()
        db.execute = AsyncMock(
            side_effect=[
                _ScalarResult(one=None),    # preference lookup
                _ScalarResult(many=[]),     # active endpoint lookup
                _ScalarResult(one=None),    # dedupe lookup
            ]
        )

        created = await enqueue_notification_for_delivery(db, notification)

        assert created == 1
        added_models = [call.args[0] for call in db.add.call_args_list]
        assert any(isinstance(item, NotificationPreference) for item in added_models)

        outbox_items = [item for item in added_models if isinstance(item, NotificationOutbox)]
        assert len(outbox_items) == 1
        assert outbox_items[0].channel == NotificationChannel.EMAIL.value
    finally:
        settings.NOTIFICATION_DISPATCHER_ENABLE_EMAIL_FALLBACK = original_email_fallback


async def test_enqueue_notification_for_delivery_skips_email_when_fallback_disabled():
    notification = _make_notification()
    original_email_fallback = settings.NOTIFICATION_DISPATCHER_ENABLE_EMAIL_FALLBACK
    settings.NOTIFICATION_DISPATCHER_ENABLE_EMAIL_FALLBACK = False

    try:
        db = AsyncMock()
        db.add = MagicMock()
        db.flush = AsyncMock()
        db.execute = AsyncMock(
            side_effect=[
                _ScalarResult(one=None),    # preference lookup
                _ScalarResult(many=[]),     # active endpoint lookup
            ]
        )

        created = await enqueue_notification_for_delivery(db, notification)

        assert created == 0
        outbox_items = [
            call.args[0]
            for call in db.add.call_args_list
            if isinstance(call.args[0], NotificationOutbox)
        ]
        assert len(outbox_items) == 0
    finally:
        settings.NOTIFICATION_DISPATCHER_ENABLE_EMAIL_FALLBACK = original_email_fallback


async def test_enqueue_notification_for_delivery_prefers_apns_endpoint():
    notification = _make_notification()
    preference = NotificationPreference(
        user_id=notification.user_id,
        push_enabled=True,
        email_fallback_enabled=True,
    )
    endpoint = NotificationEndpoint(
        id=uuid4(),
        user_id=notification.user_id,
        platform="ios",
        channel=NotificationChannel.APNS.value,
        token="token",
        environment="production",
        is_active=True,
    )

    db = AsyncMock()
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.execute = AsyncMock(
        side_effect=[
            _ScalarResult(one=preference),      # preference lookup
            _ScalarResult(many=[endpoint]),     # active endpoint lookup
            _ScalarResult(one=None),            # dedupe lookup for endpoint
        ]
    )

    created = await enqueue_notification_for_delivery(db, notification)

    assert created == 1
    outbox_items = [
        call.args[0]
        for call in db.add.call_args_list
        if isinstance(call.args[0], NotificationOutbox)
    ]
    assert len(outbox_items) == 1
    assert outbox_items[0].channel == NotificationChannel.APNS.value
    assert outbox_items[0].endpoint_id == endpoint.id


async def test_enqueue_signup_review_notification_always_includes_email():
    notification = _make_notification()
    notification.type = NotificationType.USER_SIGNUP_APPROVAL_REQUESTED.value

    preference = NotificationPreference(
        user_id=notification.user_id,
        push_enabled=True,
        email_fallback_enabled=False,
    )
    endpoint = NotificationEndpoint(
        id=uuid4(),
        user_id=notification.user_id,
        platform="ios",
        channel=NotificationChannel.APNS.value,
        token="token",
        environment="production",
        is_active=True,
    )

    db = AsyncMock()
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.execute = AsyncMock(
        side_effect=[
            _ScalarResult(one=preference),      # preference lookup
            _ScalarResult(many=[endpoint]),     # active endpoint lookup
            _ScalarResult(one=None),            # dedupe lookup for endpoint
            _ScalarResult(one=None),            # dedupe lookup for mandatory email
        ]
    )

    created = await enqueue_notification_for_delivery(db, notification)

    assert created == 2
    outbox_items = [
        call.args[0]
        for call in db.add.call_args_list
        if isinstance(call.args[0], NotificationOutbox)
    ]
    channels = {item.channel for item in outbox_items}
    assert channels == {NotificationChannel.APNS.value, NotificationChannel.EMAIL.value}
