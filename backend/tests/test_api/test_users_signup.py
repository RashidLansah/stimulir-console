import sys
import types
from contextlib import nullcontext
from uuid import UUID, uuid4

from unittest.mock import AsyncMock
from fastapi import FastAPI
from fastapi.testclient import TestClient

from datetime import datetime


if "supabase" not in sys.modules:
    supabase_stub = types.ModuleType("supabase")
    supabase_stub.create_client = lambda *args, **kwargs: None
    supabase_stub.Client = object
    sys.modules["supabase"] = supabase_stub

if "posthog" not in sys.modules:
    posthog_stub = types.ModuleType("posthog")
    posthog_stub.Posthog = object
    posthog_stub.new_context = lambda *args, **kwargs: nullcontext()
    posthog_stub.identify_context = lambda *args, **kwargs: None
    sys.modules["posthog"] = posthog_stub

from app.api import deps
from app.api.v1 import users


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


def _build_users_app(fake_db, current_user):
    app = FastAPI()
    app.include_router(users.router, prefix="/api/v1/users")

    async def _fake_db():
        yield fake_db

    async def _fake_current_user():
        return current_user

    app.dependency_overrides[users.get_db] = _fake_db
    app.dependency_overrides[deps.get_current_user] = _fake_current_user
    return app


def test_sync_new_user_persists_signup_metadata():
    user_id = uuid4()
    created_user = {
        "id": str(user_id),
        "email": "founder@example.com",
        "is_superadmin": False,
        "last_sign_in_at": "2026-03-30T09:15:00Z",
        "auth_created_at": "2026-03-01T08:00:00Z",
        "metadata": {
            "signup_business_name": "Acme Holdings",
            "signup_industry": "SaaS",
            "signup_job_role": "Founder",
        },
    }

    fake_db = types.SimpleNamespace()
    fake_db.add = lambda *_args, **_kwargs: None
    fake_db.commit = AsyncMock()
    def _refresh(entity):
        now = datetime.utcnow()
        entity.created_at = now
        entity.updated_at = now
    fake_db.refresh = AsyncMock(side_effect=_refresh)
    fake_db.execute = AsyncMock(
        side_effect=[
            _QueryResult(scalar_one_or_none=None),  # by auth id
            _QueryResult(scalar_one_or_none=None),  # by email
            _QueryResult(scalar=1),  # user count
            _QueryResult(scalars_rows=[]),  # superadmins for admin review queue
        ]
    )

    original_claim_invites = users._claim_pending_profile_invites
    original_ensure_profile = users._ensure_default_profile_for_user
    users._claim_pending_profile_invites = AsyncMock(return_value=0)
    ensure_profile_mock = AsyncMock(return_value=None)
    users._ensure_default_profile_for_user = ensure_profile_mock

    try:
        app = _build_users_app(fake_db, created_user)
        with TestClient(app) as client:
            response = client.post("/api/v1/users/sync")
    finally:
        users._claim_pending_profile_invites = original_claim_invites
        users._ensure_default_profile_for_user = original_ensure_profile

    assert response.status_code == 200
    data = response.json()
    assert data["email"] == created_user["email"]
    assert data["signup_status"] == "approved"
    assert data["signup_business_name"] == "Acme Holdings"
    assert data["signup_industry"] == "SaaS"
    assert data["signup_job_role"] == "Founder"
    assert UUID(data["id"]) == user_id
    assert data["signup_requested_at"] is None
    assert data["last_sign_in_at"].startswith("2026-03-30T09:15:00")
    assert data["auth_created_at"].startswith("2026-03-01T08:00:00")


def test_sync_updates_existing_user_from_metadata():
    from app.models.user import User

    user_id = uuid4()
    now = datetime.utcnow()
    existing_user = User(
        id=user_id,
        email="builder@example.com",
        full_name="Builder",
        is_superadmin=False,
        signup_status="approved",
        signup_business_name="Old",
        signup_industry="Old industry",
        signup_job_role="Analyst",
        signup_requested_at=datetime(2024, 1, 1, 12, 0, 0),
        created_at=now,
        updated_at=now,
    )

    current_user = {
        "id": str(user_id),
        "email": "builder@example.com",
        "is_superadmin": False,
        "last_sign_in_at": "2026-03-28T11:45:00Z",
        "auth_created_at": "2026-02-20T10:30:00Z",
        "metadata": {
            "signup_business_name": "Builder Co.",
            "signup_industry": "Fintech",
            "signup_job_role": "Founder",
            "full_name": "Builder Two",
        },
    }

    fake_db = types.SimpleNamespace()
    fake_db.add = lambda *_args, **_kwargs: None
    fake_db.commit = AsyncMock()
    def _refresh(entity):
        entity.created_at = datetime.utcnow()
        entity.updated_at = datetime.utcnow()
    fake_db.refresh = AsyncMock(side_effect=_refresh)
    fake_db.execute = AsyncMock(
        return_value=_QueryResult(scalar_one_or_none=existing_user),
    )

    original_claim_invites = users._claim_pending_profile_invites
    original_ensure_profile = users._ensure_default_profile_for_user
    users._claim_pending_profile_invites = AsyncMock(return_value=0)
    ensure_profile_mock = AsyncMock(return_value=None)
    users._ensure_default_profile_for_user = ensure_profile_mock

    try:
        app = _build_users_app(fake_db, current_user)
        with TestClient(app) as client:
            response = client.post("/api/v1/users/sync")
    finally:
        users._claim_pending_profile_invites = original_claim_invites
        users._ensure_default_profile_for_user = original_ensure_profile

    assert response.status_code == 200
    data = response.json()
    assert data["signup_status"] == "approved"
    assert data["signup_business_name"] == "Builder Co."
    assert data["signup_industry"] == "Fintech"
    assert data["signup_job_role"] == "Founder"
    assert data["signup_requested_at"] is None
    assert data["last_sign_in_at"].startswith("2026-03-28T11:45:00")
    assert data["auth_created_at"].startswith("2026-02-20T10:30:00")


def test_sync_auto_approves_user_when_invites_are_claimed():
    from app.models.user import User

    user_id = uuid4()
    now = datetime.utcnow()
    current_user = {
        "id": str(user_id),
        "email": "invitee@example.com",
        "is_superadmin": False,
        "metadata": {
            "full_name": "Invitee",
        },
    }

    fake_db = types.SimpleNamespace()
    fake_db.add = lambda *_args, **_kwargs: None
    fake_db.commit = AsyncMock()
    def _refresh(entity):
        entity.created_at = datetime.utcnow()
        entity.updated_at = datetime.utcnow()
    fake_db.refresh = AsyncMock(side_effect=_refresh)
    fake_db.execute = AsyncMock(
        side_effect=[
            _QueryResult(scalar_one_or_none=None),  # by auth id
            _QueryResult(scalar_one_or_none=None),  # by email
            _QueryResult(scalar=5),  # user count
        ]
    )

    async def _mock_claim_invites(_db, synced_user: User):
        synced_user.signup_status = "approved"
        synced_user.approved_at = now
        synced_user.approval_notes = "Approved via business profile invite"
        return 1

    original_claim_invites = users._claim_pending_profile_invites
    original_ensure_profile = users._ensure_default_profile_for_user
    users._claim_pending_profile_invites = AsyncMock(side_effect=_mock_claim_invites)
    users._ensure_default_profile_for_user = AsyncMock(return_value=None)

    try:
        app = _build_users_app(fake_db, current_user)
        with TestClient(app) as client:
            response = client.post("/api/v1/users/sync")
    finally:
        users._claim_pending_profile_invites = original_claim_invites
        users._ensure_default_profile_for_user = original_ensure_profile

    assert response.status_code == 200
    data = response.json()
    assert data["signup_status"] == "approved"
    assert data["approved_at"] is not None


def test_sync_auto_provisions_default_profile_when_user_has_no_membership():
    user_id = uuid4()
    current_user = {
        "id": str(user_id),
        "email": "owner@example.com",
        "is_superadmin": False,
        "metadata": {"full_name": "Owner One"},
    }

    fake_db = types.SimpleNamespace()
    fake_db.add = lambda *_args, **_kwargs: None
    fake_db.commit = AsyncMock()
    fake_db.refresh = AsyncMock(side_effect=lambda entity: setattr(entity, 'created_at', datetime.utcnow()) or setattr(entity, 'updated_at', datetime.utcnow()))
    fake_db.execute = AsyncMock(side_effect=[
        _QueryResult(scalar_one_or_none=None),
        _QueryResult(scalar_one_or_none=None),
        _QueryResult(scalar=2),
    ])

    original_claim_invites = users._claim_pending_profile_invites
    original_ensure_profile = users._ensure_default_profile_for_user
    users._claim_pending_profile_invites = AsyncMock(return_value=0)
    ensure_profile_mock = AsyncMock(return_value=None)
    users._ensure_default_profile_for_user = ensure_profile_mock

    try:
        app = _build_users_app(fake_db, current_user)
        with TestClient(app) as client:
            response = client.post('/api/v1/users/sync')
    finally:
        users._claim_pending_profile_invites = original_claim_invites
        users._ensure_default_profile_for_user = original_ensure_profile

    assert response.status_code == 200
    ensure_profile_mock.assert_awaited()
