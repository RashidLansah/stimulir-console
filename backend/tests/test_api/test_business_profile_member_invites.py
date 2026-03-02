import sys
import types
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

if "supabase" not in sys.modules:
    supabase_stub = types.ModuleType("supabase")
    supabase_stub.create_client = lambda *args, **kwargs: None
    supabase_stub.Client = object
    sys.modules["supabase"] = supabase_stub

from app.api import deps
from app.api.v1 import business_profiles
from app.models.profile_invite import ProfileInvite, ProfileInviteStatus
from app.models.user import ProfileMember, SignupStatus, User


class _Scalars:
    def __init__(self, rows=None):
        self._rows = rows or []

    def all(self):
        return self._rows

    def first(self):
        return self._rows[0] if self._rows else None


class _QueryResult:
    def __init__(
        self,
        *,
        scalar=None,
        scalar_one_or_none=None,
        scalars_rows=None,
    ):
        self._scalar = scalar
        self._scalar_one_or_none = scalar_one_or_none
        self._scalars_rows = scalars_rows

    def scalar(self):
        return self._scalar

    def scalar_one_or_none(self):
        return self._scalar_one_or_none

    def scalars(self):
        return _Scalars(self._scalars_rows)


def _build_app(fake_db, current_user):
    app = FastAPI()
    app.include_router(business_profiles.router, prefix="/api/v1/business-profiles")

    async def _fake_db():
        yield fake_db

    async def _fake_current_user():
        return current_user

    app.dependency_overrides[business_profiles.get_db] = _fake_db
    app.dependency_overrides[deps.get_current_user] = _fake_current_user
    return app


def test_add_profile_member_creates_pending_invite_for_unknown_email():
    inviter_id = uuid4()
    profile_id = uuid4()
    current_user = {"id": str(inviter_id), "email": "owner@example.com"}
    inviter = User(id=inviter_id, email="owner@example.com", full_name="Owner")

    added_entities = []
    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock(
        side_effect=[
            _QueryResult(scalar_one_or_none=inviter_id),  # resolve current user id
            _QueryResult(scalar_one_or_none=inviter),  # inviter lookup
            _QueryResult(scalar_one_or_none=None),  # target user by email
            _QueryResult(scalar_one_or_none=None),  # existing pending invite
            _QueryResult(scalar_one_or_none=SimpleNamespace(name="Acme")),  # profile lookup
        ]
    )
    fake_db.add = lambda entity: added_entities.append(entity)
    fake_db.flush = AsyncMock()
    fake_db.commit = AsyncMock()
    fake_db.refresh = AsyncMock()

    app = _build_app(fake_db, current_user)

    original_role_lookup = business_profiles.rbac.get_user_role_in_profile
    original_send_invite_email = business_profiles.send_profile_invite_email
    business_profiles.rbac.get_user_role_in_profile = AsyncMock(return_value="owner")
    business_profiles.send_profile_invite_email = AsyncMock(return_value=False)

    try:
        with TestClient(app) as client:
            response = client.post(
                f"/api/v1/business-profiles/{profile_id}/members",
                json={"email": "new.user@example.com", "role": "staff"},
            )
    finally:
        business_profiles.rbac.get_user_role_in_profile = original_role_lookup
        business_profiles.send_profile_invite_email = original_send_invite_email

    assert response.status_code == 201
    payload = response.json()
    assert payload["email_sent"] is False
    assert "auto-added after they sign up" in payload["message"]
    assert any(isinstance(entity, ProfileInvite) for entity in added_entities)
    invite = next(entity for entity in added_entities if isinstance(entity, ProfileInvite))
    assert invite.email == "new.user@example.com"
    assert invite.status == ProfileInviteStatus.PENDING.value
    fake_db.commit.assert_awaited_once()


def test_add_profile_member_existing_user_approves_pending_account():
    inviter_id = uuid4()
    profile_id = uuid4()
    current_user = {"id": str(inviter_id), "email": "owner@example.com"}
    inviter = User(id=inviter_id, email="owner@example.com", full_name="Owner")
    target_user = User(
        id=uuid4(),
        email="member@example.com",
        signup_status=SignupStatus.PENDING_APPROVAL.value,
        is_superadmin=False,
    )

    added_entities = []
    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock(
        side_effect=[
            _QueryResult(scalar_one_or_none=inviter_id),  # resolve current user id
            _QueryResult(scalar_one_or_none=inviter),  # inviter lookup
            _QueryResult(scalar_one_or_none=target_user),  # target user by email
            _QueryResult(scalar_one_or_none=None),  # existing membership
            _QueryResult(scalars_rows=[]),  # pending invite lookup
            _QueryResult(scalar_one_or_none="Acme"),  # profile name lookup
        ]
    )
    fake_db.add = lambda entity: added_entities.append(entity)
    fake_db.flush = AsyncMock()
    fake_db.commit = AsyncMock()
    fake_db.refresh = AsyncMock()

    app = _build_app(fake_db, current_user)

    original_role_lookup = business_profiles.rbac.get_user_role_in_profile
    business_profiles.rbac.get_user_role_in_profile = AsyncMock(return_value="owner")

    try:
        with TestClient(app) as client:
            response = client.post(
                f"/api/v1/business-profiles/{profile_id}/members",
                json={"email": "member@example.com", "role": "accountant"},
            )
    finally:
        business_profiles.rbac.get_user_role_in_profile = original_role_lookup

    assert response.status_code == 201
    payload = response.json()
    assert "added as accountant" in payload["message"]
    assert any(isinstance(entity, ProfileMember) for entity in added_entities)
    assert target_user.signup_status == SignupStatus.APPROVED.value
    assert target_user.approved_by == inviter_id
    assert target_user.approved_at is not None
    fake_db.commit.assert_awaited_once()
