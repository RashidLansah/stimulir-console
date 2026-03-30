import sys
import types
from datetime import datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

if "supabase" not in sys.modules:
    supabase_stub = types.ModuleType("supabase")
    supabase_stub.create_client = lambda *args, **kwargs: None
    supabase_stub.Client = object
    sys.modules["supabase"] = supabase_stub

from app.api.v1 import admin
from app.models.notification import NotificationType
from app.models.user import SignupStatus, User, UserRole
from app.models.user import ProfileMember


class _Scalars:
    def __init__(self, rows=None):
        self._rows = rows or []

    def all(self):
        return self._rows


class _QueryResult:
    def __init__(
        self,
        *,
        scalar=None,
        scalar_one_or_none=None,
        scalars_rows=None,
        all_rows=None,
    ):
        self._scalar = scalar
        self._scalar_one_or_none = scalar_one_or_none
        self._scalars_rows = scalars_rows
        self._all_rows = all_rows

    def scalar(self):
        return self._scalar

    def scalar_one_or_none(self):
        return self._scalar_one_or_none

    def all(self):
        return self._all_rows if self._all_rows is not None else []

    def scalars(self):
        return _Scalars(self._scalars_rows)


def _build_admin_app(fake_db, superadmin_user):
    app = FastAPI()
    app.include_router(admin.router, prefix="/api/v1/admin")

    async def _fake_db():
        yield fake_db

    async def _fake_superadmin():
        return superadmin_user

    app.dependency_overrides[admin.superadmin_only] = _fake_superadmin
    app.dependency_overrides[admin.get_db] = _fake_db
    return app


def test_list_console_users_includes_memberships_and_approver_email():
    superadmin_id = uuid4()
    superadmin_user = User(id=superadmin_id, email="admin@example.com", is_superadmin=True)

    owner_id = uuid4()
    approver_id = superadmin_id
    profile_id = uuid4()
    now = datetime.utcnow()
    user = User(
        id=owner_id,
        email="owner@example.com",
        is_superadmin=False,
        signup_status=SignupStatus.PENDING_APPROVAL.value,
        signup_business_name="Acme",
        signup_industry="SaaS",
        signup_job_role="Founder",
        approval_requested_at=datetime.utcnow(),
        approved_by=approver_id,
        last_sign_in_at=datetime(2026, 3, 29, 8, 30, 0),
        auth_created_at=datetime(2026, 3, 10, 9, 0, 0),
        created_at=now,
        updated_at=now,
    )
    approved_user = User(
        id=uuid4(),
        email="approved@example.com",
        is_superadmin=False,
        signup_status=SignupStatus.APPROVED.value,
        approved_at=datetime.utcnow(),
        approved_by=approver_id,
        signup_requested_at=datetime.utcnow(),
        created_at=now,
        updated_at=now,
    )

    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock(
        side_effect=[
            _QueryResult(scalars_rows=[user, approved_user]),
            _QueryResult(
                scalars_rows=[
                    (owner_id, profile_id, UserRole.OWNER.value, datetime.utcnow(), "Acme"),
                ],
                all_rows=[
                    (owner_id, profile_id, UserRole.OWNER.value, datetime.utcnow(), "Acme"),
                ],
            ),
            _QueryResult(
                scalars_rows=[(approver_id, "admin@example.com")],
                all_rows=[(approver_id, "admin@example.com")],
            ),
        ]
    )
    fake_db.commit = AsyncMock()

    app = _build_admin_app(fake_db, superadmin_user)
    with TestClient(app) as client:
        response = client.get("/api/v1/admin/console-users")

    assert response.status_code == 200
    users = response.json()
    assert len(users) == 2

    pending = next(u for u in users if u["email"] == "owner@example.com")
    assert pending["signup_status"] == "pending_approval"
    assert pending["memberships"] == [
        {
            "profile_id": str(profile_id),
            "profile_name": "Acme",
            "role": UserRole.OWNER.value,
            "joined_at": pending["memberships"][0]["joined_at"],
        }
    ]
    assert pending["approved_by_email"] == "admin@example.com"
    assert pending["last_sign_in_at"].startswith("2026-03-29T08:30:00")
    assert pending["auth_created_at"].startswith("2026-03-10T09:00:00")


def test_approve_signup_request_moves_user_to_approved_and_grants_owner_membership():
    superadmin_id = uuid4()
    superadmin_user = User(id=superadmin_id, email="admin@example.com", is_superadmin=True)

    candidate_id = uuid4()
    candidate = User(
        id=candidate_id,
        email="candidate@example.com",
        signup_status=SignupStatus.PENDING_APPROVAL.value,
        signup_business_name="NewCo",
        signup_industry="Healthcare",
        signup_job_role="COO",
        signup_requested_at=datetime.utcnow(),
    )

    added_entities: list[Any] = []

    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock(return_value=_QueryResult(scalar_one_or_none=candidate))
    fake_db.commit = AsyncMock()
    fake_db.flush = AsyncMock()
    fake_db.add = lambda entity: added_entities.append(entity)

    app = _build_admin_app(fake_db, superadmin_user)
    notification_mock = AsyncMock()
    admin.create_notification = notification_mock

    with TestClient(app) as client:
        response = client.post(
            f"/api/v1/admin/signup-requests/{candidate_id}/approve",
            json={"approval_notes": "Looks good."},
        )

    assert response.status_code == 200
    assert response.json()["status"] == "approved"
    assert candidate.signup_status == SignupStatus.APPROVED.value
    assert candidate.approved_by == superadmin_id
    assert candidate.approved_at is not None
    assert candidate.approval_notes == "Looks good."
    assert candidate.approved_by == superadmin_id
    assert candidate.signup_status == SignupStatus.APPROVED.value
    assert any(isinstance(entity, ProfileMember) for entity in added_entities)
    notification_mock.assert_awaited_once()
    assert notification_mock.await_args.kwargs["user_id"] == candidate.id
    assert notification_mock.await_args.kwargs["notification_type"] == NotificationType.USER_SIGNUP_APPROVED.value


def test_reject_signup_request_marks_rejected():
    superadmin_id = uuid4()
    superadmin_user = User(id=superadmin_id, email="admin@example.com", is_superadmin=True)

    candidate_id = uuid4()
    candidate = User(
        id=candidate_id,
        email="candidate@example.com",
        signup_status=SignupStatus.PENDING_APPROVAL.value,
        signup_business_name="NoGo",
    )

    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock(return_value=_QueryResult(scalar_one_or_none=candidate))
    fake_db.commit = AsyncMock()
    fake_db.add = lambda entity: None

    app = _build_admin_app(fake_db, superadmin_user)
    notification_mock = AsyncMock()
    admin.create_notification = notification_mock

    with TestClient(app) as client:
        response = client.post(
            f"/api/v1/admin/signup-requests/{candidate_id}/reject",
            json={"approval_notes": "Invalid information"},
        )

    assert response.status_code == 200
    assert response.json()["status"] == "rejected"
    assert candidate.signup_status == SignupStatus.REJECTED.value
    assert candidate.approval_notes == "Invalid information"
    assert candidate.approved_by == superadmin_id
    assert candidate.approved_at is not None
    notification_mock.assert_awaited_once()
    assert notification_mock.await_args.kwargs["user_id"] == candidate.id
    assert notification_mock.await_args.kwargs["notification_type"] == NotificationType.USER_SIGNUP_REJECTED.value


def test_nudge_signup_request_sends_user_details_reminder_when_details_missing():
    superadmin_id = uuid4()
    superadmin_user = User(id=superadmin_id, email="admin@example.com", is_superadmin=True)

    candidate_id = uuid4()
    candidate = User(
        id=candidate_id,
        email="candidate@example.com",
        signup_status=SignupStatus.PENDING_APPROVAL.value,
    )

    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock(return_value=_QueryResult(scalar_one_or_none=candidate))
    fake_db.commit = AsyncMock()

    app = _build_admin_app(fake_db, superadmin_user)
    original_user_reminder = admin.queue_signup_details_reminder
    original_admin_nudge = admin.queue_admin_signup_review_notifications
    user_reminder_mock = AsyncMock(return_value=True)
    admin_nudge_mock = AsyncMock(return_value=0)
    admin.queue_signup_details_reminder = user_reminder_mock
    admin.queue_admin_signup_review_notifications = admin_nudge_mock

    try:
        with TestClient(app) as client:
            response = client.post(f"/api/v1/admin/signup-requests/{candidate_id}/nudge")
    finally:
        admin.queue_signup_details_reminder = original_user_reminder
        admin.queue_admin_signup_review_notifications = original_admin_nudge

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "nudge_sent"
    assert payload["nudge_target"] == "missing_details"
    assert payload["notifications_queued"] == 1
    user_reminder_mock.assert_awaited_once_with(fake_db, candidate)
    admin_nudge_mock.assert_not_awaited()
    fake_db.commit.assert_awaited_once()


def test_nudge_signup_request_sends_admin_review_reminder_when_details_complete():
    superadmin_id = uuid4()
    superadmin_user = User(id=superadmin_id, email="admin@example.com", is_superadmin=True)

    candidate_id = uuid4()
    candidate = User(
        id=candidate_id,
        email="candidate@example.com",
        signup_status=SignupStatus.PENDING_APPROVAL.value,
        signup_business_name="Acme",
        signup_industry="Agency",
        signup_job_role="Founder / Operator",
    )

    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock(return_value=_QueryResult(scalar_one_or_none=candidate))
    fake_db.commit = AsyncMock()

    app = _build_admin_app(fake_db, superadmin_user)
    original_user_reminder = admin.queue_signup_details_reminder
    original_admin_nudge = admin.queue_admin_signup_review_notifications
    user_reminder_mock = AsyncMock(return_value=False)
    admin_nudge_mock = AsyncMock(return_value=2)
    admin.queue_signup_details_reminder = user_reminder_mock
    admin.queue_admin_signup_review_notifications = admin_nudge_mock

    try:
        with TestClient(app) as client:
            response = client.post(f"/api/v1/admin/signup-requests/{candidate_id}/nudge")
    finally:
        admin.queue_signup_details_reminder = original_user_reminder
        admin.queue_admin_signup_review_notifications = original_admin_nudge

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "nudge_sent"
    assert payload["nudge_target"] == "admin_review"
    assert payload["notifications_queued"] == 2
    admin_nudge_mock.assert_awaited_once_with(fake_db, candidate, reminder=True)
    user_reminder_mock.assert_not_awaited()
    fake_db.commit.assert_awaited_once()


def test_nudge_signup_request_rejects_non_pending_status():
    superadmin_id = uuid4()
    superadmin_user = User(id=superadmin_id, email="admin@example.com", is_superadmin=True)

    candidate_id = uuid4()
    candidate = User(
        id=candidate_id,
        email="candidate@example.com",
        signup_status=SignupStatus.APPROVED.value,
    )

    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock(return_value=_QueryResult(scalar_one_or_none=candidate))
    fake_db.commit = AsyncMock()

    app = _build_admin_app(fake_db, superadmin_user)
    with TestClient(app) as client:
        response = client.post(f"/api/v1/admin/signup-requests/{candidate_id}/nudge")

    assert response.status_code == 400
    assert "pending signup requests" in response.json()["detail"]
    fake_db.commit.assert_not_called()


def test_delete_console_user_pending_request():
    superadmin_id = uuid4()
    superadmin_user = User(id=superadmin_id, email="admin@example.com", is_superadmin=True)

    candidate_id = uuid4()
    candidate = User(
        id=candidate_id,
        email="candidate@example.com",
        signup_status=SignupStatus.PENDING_APPROVAL.value,
        is_superadmin=False,
    )

    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock(
        side_effect=[
            _QueryResult(scalar_one_or_none=candidate),  # user lookup
            _QueryResult(scalar=0),  # memberships count
            _QueryResult(scalar=0),  # integration refs count
            _QueryResult(),  # clear approved_by references
            _QueryResult(),  # delete notification preferences
            _QueryResult(),  # delete notification endpoints
            _QueryResult(all_rows=[]),  # notification ids
            _QueryResult(all_rows=[]),  # outbox ids
            _QueryResult(),  # delete outbox by user
            _QueryResult(),  # delete notifications by user
            _QueryResult(),  # delete user
        ]
    )
    fake_db.commit = AsyncMock()
    fake_db.rollback = AsyncMock()

    app = _build_admin_app(fake_db, superadmin_user)
    with TestClient(app) as client:
        response = client.delete(f"/api/v1/admin/console-users/{candidate_id}")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "deleted"
    assert payload["user_id"] == str(candidate_id)
    fake_db.commit.assert_awaited_once()


def test_delete_console_user_allows_non_approved_superadmin():
    superadmin_id = uuid4()
    superadmin_user = User(id=superadmin_id, email="admin@example.com", is_superadmin=True)

    candidate_id = uuid4()
    candidate = User(
        id=candidate_id,
        email="rejected-superadmin@example.com",
        signup_status=SignupStatus.REJECTED.value,
        is_superadmin=True,
    )

    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock(
        side_effect=[
            _QueryResult(scalar_one_or_none=candidate),  # user lookup
            _QueryResult(scalar=0),  # memberships count
            _QueryResult(scalar=0),  # integration refs count
            _QueryResult(),  # clear approved_by references
            _QueryResult(),  # delete notification preferences
            _QueryResult(),  # delete notification endpoints
            _QueryResult(all_rows=[]),  # notification ids
            _QueryResult(all_rows=[]),  # outbox ids
            _QueryResult(),  # delete outbox by user
            _QueryResult(),  # delete notifications by user
            _QueryResult(),  # delete user
        ]
    )
    fake_db.commit = AsyncMock()
    fake_db.rollback = AsyncMock()

    app = _build_admin_app(fake_db, superadmin_user)
    with TestClient(app) as client:
        response = client.delete(f"/api/v1/admin/console-users/{candidate_id}")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "deleted"
    assert payload["user_id"] == str(candidate_id)
    fake_db.commit.assert_awaited_once()


def test_delete_console_user_rejects_approved_user():
    superadmin_id = uuid4()
    superadmin_user = User(id=superadmin_id, email="admin@example.com", is_superadmin=True)

    candidate_id = uuid4()
    candidate = User(
        id=candidate_id,
        email="approved-user@example.com",
        signup_status=SignupStatus.APPROVED.value,
        is_superadmin=False,
    )

    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock(return_value=_QueryResult(scalar_one_or_none=candidate))
    fake_db.commit = AsyncMock()
    fake_db.rollback = AsyncMock()

    app = _build_admin_app(fake_db, superadmin_user)
    with TestClient(app) as client:
        response = client.delete(f"/api/v1/admin/console-users/{candidate_id}")

    assert response.status_code == 400
    assert "Approved users" in response.json()["detail"]
    fake_db.commit.assert_not_called()


def test_signup_action_link_rejects_invalid_action():
    superadmin_id = uuid4()
    superadmin_user = User(id=superadmin_id, email="admin@example.com", is_superadmin=True)

    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock()
    fake_db.commit = AsyncMock()
    fake_db.rollback = AsyncMock()

    app = _build_admin_app(fake_db, superadmin_user)
    with TestClient(app) as client:
        response = client.get("/api/v1/admin/signup-actions/demo-token/not-a-real-action")

    assert response.status_code == 400
    assert "Invalid action" in response.text


def test_signup_action_link_reports_token_error():
    superadmin_id = uuid4()
    superadmin_user = User(id=superadmin_id, email="admin@example.com", is_superadmin=True)

    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock()
    fake_db.commit = AsyncMock()
    fake_db.rollback = AsyncMock()

    app = _build_admin_app(fake_db, superadmin_user)
    original_consume = admin.consume_signup_action_token
    admin.consume_signup_action_token = AsyncMock(return_value=(None, "token_expired"))

    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/admin/signup-actions/demo-token/approve")
    finally:
        admin.consume_signup_action_token = original_consume

    assert response.status_code == 400
    assert "expired" in response.text.lower()


def test_signup_action_link_approves_user_when_token_valid():
    superadmin_id = uuid4()
    superadmin_user = User(id=superadmin_id, email="admin@example.com", is_superadmin=True)

    candidate_id = uuid4()
    candidate = User(
        id=candidate_id,
        email="candidate@example.com",
        signup_status=SignupStatus.PENDING_APPROVAL.value,
        signup_business_name="Acme",
        signup_industry="Agency",
        signup_job_role="Founder / Operator",
    )

    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock(
        side_effect=[
            _QueryResult(scalar_one_or_none=candidate),  # lookup signup user
            _QueryResult(scalar_one_or_none=superadmin_user),  # lookup actor
        ]
    )
    fake_db.commit = AsyncMock()
    fake_db.rollback = AsyncMock()

    app = _build_admin_app(fake_db, superadmin_user)
    original_consume = admin.consume_signup_action_token
    original_apply = admin._apply_signup_approval
    admin.consume_signup_action_token = AsyncMock(
        return_value=(
            SimpleNamespace(
                signup_user_id=candidate_id,
                admin_user_id=superadmin_id,
            ),
            None,
        )
    )
    admin._apply_signup_approval = AsyncMock(return_value={"status": "approved"})

    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/admin/signup-actions/demo-token/approve")
    finally:
        admin.consume_signup_action_token = original_consume
        admin._apply_signup_approval = original_apply

    assert response.status_code == 200
    assert "Signup approved" in response.text


def test_update_console_user_superadmin_promotes_and_auto_approves_pending_user():
    superadmin_id = uuid4()
    superadmin_user = User(id=superadmin_id, email="admin@example.com", is_superadmin=True)

    candidate_id = uuid4()
    candidate = User(
        id=candidate_id,
        email="candidate@example.com",
        is_superadmin=False,
        signup_status=SignupStatus.PENDING_APPROVAL.value,
    )

    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock(return_value=_QueryResult(scalar_one_or_none=candidate))
    fake_db.commit = AsyncMock()

    app = _build_admin_app(fake_db, superadmin_user)
    with TestClient(app) as client:
        response = client.patch(
            f"/api/v1/admin/console-users/{candidate_id}/superadmin",
            json={"is_superadmin": True},
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "updated"
    assert payload["is_superadmin"] is True
    assert payload["signup_status"] == SignupStatus.APPROVED.value
    assert candidate.is_superadmin is True
    assert candidate.signup_status == SignupStatus.APPROVED.value
    assert candidate.approved_by == superadmin_id
    assert candidate.approved_at is not None
    fake_db.commit.assert_awaited_once()


def test_update_console_user_superadmin_rejects_demoting_last_superadmin():
    superadmin_id = uuid4()
    superadmin_user = User(id=superadmin_id, email="admin@example.com", is_superadmin=True)

    candidate_id = uuid4()
    candidate = User(
        id=candidate_id,
        email="candidate@example.com",
        is_superadmin=True,
        signup_status=SignupStatus.APPROVED.value,
    )

    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock(
        side_effect=[
            _QueryResult(scalar_one_or_none=candidate),  # user lookup
            _QueryResult(scalar=0),  # remaining superadmins
        ]
    )
    fake_db.commit = AsyncMock()

    app = _build_admin_app(fake_db, superadmin_user)
    with TestClient(app) as client:
        response = client.patch(
            f"/api/v1/admin/console-users/{candidate_id}/superadmin",
            json={"is_superadmin": False},
        )

    assert response.status_code == 400
    assert "At least one superadmin must remain" in response.json()["detail"]
    fake_db.commit.assert_not_called()


def test_update_console_user_superadmin_allows_demotion_when_another_superadmin_exists():
    superadmin_id = uuid4()
    superadmin_user = User(id=superadmin_id, email="admin@example.com", is_superadmin=True)

    candidate_id = uuid4()
    candidate = User(
        id=candidate_id,
        email="candidate@example.com",
        is_superadmin=True,
        signup_status=SignupStatus.APPROVED.value,
    )

    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock(
        side_effect=[
            _QueryResult(scalar_one_or_none=candidate),  # user lookup
            _QueryResult(scalar=1),  # remaining superadmins
        ]
    )
    fake_db.commit = AsyncMock()

    app = _build_admin_app(fake_db, superadmin_user)
    with TestClient(app) as client:
        response = client.patch(
            f"/api/v1/admin/console-users/{candidate_id}/superadmin",
            json={"is_superadmin": False},
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "updated"
    assert payload["is_superadmin"] is False
    assert candidate.is_superadmin is False
    fake_db.commit.assert_awaited_once()


def test_update_console_user_superadmin_rejects_self_demotion():
    superadmin_id = uuid4()
    superadmin_user = User(id=superadmin_id, email="admin@example.com", is_superadmin=True)

    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock()
    fake_db.commit = AsyncMock()

    app = _build_admin_app(fake_db, superadmin_user)
    with TestClient(app) as client:
        response = client.patch(
            f"/api/v1/admin/console-users/{superadmin_id}/superadmin",
            json={"is_superadmin": False},
        )

    assert response.status_code == 400
    assert "cannot remove your own superadmin access" in response.json()["detail"].lower()
    fake_db.execute.assert_not_called()
    fake_db.commit.assert_not_called()
