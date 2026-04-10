import sys
import types
from datetime import datetime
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
from app.models.task import BusinessProfile


class _QueryResult:
    def __init__(self, *, scalar_one_or_none=None):
        self._scalar_one_or_none = scalar_one_or_none

    def scalar_one_or_none(self):
        return self._scalar_one_or_none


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


def test_record_onboarding_complete_notifies_customer_success_once():
    profile_id = uuid4()
    profile = BusinessProfile(
        id=profile_id,
        name="Acme",
        industry="Healthcare",
        metadata_={"setup_draft": False, "onboarding_status": "confirmed"},
        version=1.0,
    )
    current_user = {
        "id": str(uuid4()),
        "email": "owner@example.com",
        "metadata": {"full_name": "Owner Example", "signup_job_role": "COO"},
    }

    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock(return_value=_QueryResult(scalar_one_or_none=profile))
    fake_db.commit = AsyncMock()
    fake_db.refresh = AsyncMock()

    app = _build_app(fake_db, current_user)

    original_role_lookup = business_profiles.rbac.get_user_role_in_profile
    original_notify = business_profiles.notify_new_business_onboarded
    business_profiles.rbac.get_user_role_in_profile = AsyncMock(return_value="owner")
    business_profiles.notify_new_business_onboarded = AsyncMock(return_value=True)

    try:
        with TestClient(app) as client:
            response = client.post(
                f"/api/v1/business-profiles/{profile_id}/onboarding-complete",
                json={"source": "chat_first_onboarding", "default_ops_domain": "finance"},
            )
    finally:
        business_profiles.rbac.get_user_role_in_profile = original_role_lookup
        business_profiles.notify_new_business_onboarded = original_notify

    assert response.status_code == 200
    assert response.json() == {
        "status": "notified",
        "business_profile_id": str(profile_id),
        "notified": True,
    }
    assert profile.metadata_["stimulir_onboarding_completed_at"]
    assert profile.metadata_["stimulir_onboarding_completion_source"] == "chat_first_onboarding"
    assert profile.metadata_["stimulir_onboarding_default_ops_domain"] == "finance"
    assert profile.metadata_["customer_success_onboarded_notified_at"]
    assert profile.metadata_["customer_success_onboarded_source"] == "chat_first_onboarding"
    assert profile.metadata_["customer_success_onboarded_default_ops_domain"] == "finance"
    fake_db.commit.assert_awaited_once()


def test_record_onboarding_complete_skips_draft_profiles():
    profile_id = uuid4()
    profile = BusinessProfile(
        id=profile_id,
        name="DraftCo",
        industry="Healthcare",
        metadata_={"setup_draft": True, "onboarding_status": "draft"},
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
        version=1.0,
    )
    current_user = {
        "id": str(uuid4()),
        "email": "owner@example.com",
        "metadata": {"full_name": "Owner Example", "signup_job_role": "COO"},
    }

    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock(return_value=_QueryResult(scalar_one_or_none=profile))
    fake_db.commit = AsyncMock()
    fake_db.refresh = AsyncMock()

    app = _build_app(fake_db, current_user)

    original_role_lookup = business_profiles.rbac.get_user_role_in_profile
    original_notify = business_profiles.notify_new_business_onboarded
    business_profiles.rbac.get_user_role_in_profile = AsyncMock(return_value="owner")
    business_profiles.notify_new_business_onboarded = AsyncMock(return_value=True)

    try:
        with TestClient(app) as client:
            response = client.post(
                f"/api/v1/business-profiles/{profile_id}/onboarding-complete",
                json={"source": "chat_first_onboarding", "default_ops_domain": "finance"},
            )
    finally:
        business_profiles.rbac.get_user_role_in_profile = original_role_lookup
        business_profiles.notify_new_business_onboarded = original_notify

    assert response.status_code == 200
    assert response.json() == {
        "status": "not_ready",
        "business_profile_id": str(profile_id),
        "notified": False,
    }
    fake_db.commit.assert_not_awaited()


def test_update_business_profile_confirmed_transition_notifies_customer_success():
    profile_id = uuid4()
    profile = BusinessProfile(
        id=profile_id,
        name="DraftCo",
        industry="Healthcare",
        metadata_={"setup_draft": True, "onboarding_status": "draft"},
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
        version=1.0,
    )
    current_user = {
        "id": str(uuid4()),
        "email": "owner@example.com",
        "metadata": {"full_name": "Owner Example", "signup_job_role": "COO"},
    }

    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock(return_value=_QueryResult(scalar_one_or_none=profile))
    fake_db.commit = AsyncMock()
    fake_db.refresh = AsyncMock()

    app = _build_app(fake_db, current_user)

    original_role_lookup = business_profiles.rbac.get_user_role_in_profile
    original_notify = business_profiles.notify_new_business_onboarded
    business_profiles.rbac.get_user_role_in_profile = AsyncMock(return_value="owner")
    business_profiles.notify_new_business_onboarded = AsyncMock(return_value=True)

    try:
        with TestClient(app) as client:
            response = client.put(
                f"/api/v1/business-profiles/{profile_id}",
                json={
                    "name": "Pribodunke Hair",
                    "industry": "Accounting",
                    "metadata": {
                        "setup_draft": False,
                        "onboarding_status": "confirmed",
                    },
                },
            )
    finally:
        business_profiles.rbac.get_user_role_in_profile = original_role_lookup
        business_profiles.notify_new_business_onboarded = original_notify

    assert response.status_code == 200
    assert profile.name == "Pribodunke Hair"
    assert profile.industry == "Accounting"
    assert profile.metadata_["setup_draft"] is False
    assert profile.metadata_["onboarding_status"] == "confirmed"
    assert profile.metadata_["stimulir_onboarding_completed_at"]
    assert profile.metadata_["stimulir_onboarding_completion_source"] == "business_profile_updated"
    assert profile.metadata_["customer_success_onboarded_notified_at"]
    assert profile.metadata_["customer_success_onboarded_source"] == "business_profile_updated"
    assert fake_db.commit.await_count == 2


def test_update_business_profile_draft_state_does_not_notify_customer_success():
    profile_id = uuid4()
    profile = BusinessProfile(
        id=profile_id,
        name="DraftCo",
        industry="Healthcare",
        metadata_={"setup_draft": True, "onboarding_status": "draft"},
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
        version=1.0,
    )
    current_user = {
        "id": str(uuid4()),
        "email": "owner@example.com",
        "metadata": {"full_name": "Owner Example", "signup_job_role": "COO"},
    }

    fake_db = SimpleNamespace()
    fake_db.execute = AsyncMock(return_value=_QueryResult(scalar_one_or_none=profile))
    fake_db.commit = AsyncMock()
    fake_db.refresh = AsyncMock()

    app = _build_app(fake_db, current_user)

    original_role_lookup = business_profiles.rbac.get_user_role_in_profile
    original_notify = business_profiles.notify_new_business_onboarded
    notify_mock = AsyncMock(return_value=True)
    business_profiles.rbac.get_user_role_in_profile = AsyncMock(return_value="owner")
    business_profiles.notify_new_business_onboarded = notify_mock

    try:
        with TestClient(app) as client:
            response = client.put(
                f"/api/v1/business-profiles/{profile_id}",
                json={
                    "name": "DraftCo",
                    "industry": "Healthcare",
                    "metadata": {
                        "setup_draft": True,
                        "onboarding_status": "draft",
                    },
                },
            )
    finally:
        business_profiles.rbac.get_user_role_in_profile = original_role_lookup
        business_profiles.notify_new_business_onboarded = original_notify

    assert response.status_code == 200
    notify_mock.assert_not_awaited()
    assert "stimulir_onboarding_completed_at" not in profile.metadata_
    assert "customer_success_onboarded_notified_at" not in profile.metadata_
    assert fake_db.commit.await_count == 1
