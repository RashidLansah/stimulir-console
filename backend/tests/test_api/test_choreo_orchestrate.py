"""Tests for the choreo_orchestrate REST API.

Covers all three endpoints with FastAPI's dependency-override mechanism
so we drive request handlers without standing up the live database or
Choreo server. Auth is mocked via deps.get_current_user override.

Multi-tenancy
- Existing happy-path tests stub the membership check so they focus on
  the endpoint contract.
- A separate test group exercises the real _assert_user_in_profile
  helper against a fake DB that returns / withholds ProfileMember rows,
  covering: 400 (no business_profile_id), 403 (non-member POST), 404
  (cross-tenant GET / andon).
"""
from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.api.v1 import choreo_orchestrate as choreo_orchestrate_api
from app.core.database import get_db


_FIXED_USER_ID = "11111111-1111-1111-1111-111111111111"
_FIXED_BP_ID = "22222222-2222-2222-2222-222222222222"


def _build_test_app(
    *,
    db_override,
    user_override=None,
) -> FastAPI:
    app = FastAPI()
    app.include_router(choreo_orchestrate_api.router, prefix="/choreo-orchestrate")
    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[deps.get_current_user] = user_override or _fake_user
    return app


async def _fake_user():
    return {"id": _FIXED_USER_ID, "email": "tester@example.com"}


def _valid_plan_payload() -> dict[str, Any]:
    return {
        "session_id": "chat-99",
        "business_profile_id": _FIXED_BP_ID,
        "root_slug": "legal-review-msa",
        "goal": "review the MSA",
        "tasks": [
            {
                "name": "contract-review",
                "type": "worker",
                "scoped_goal": "run the review",
            },
            {
                "name": "verify-contract-review",
                "type": "verifier",
                "scoped_goal": "verify the review",
                "verifies": "contract-review",
            },
        ],
    }


async def _noop_member_assert(_db, *, business_profile_id, user_id, not_found_status=None):
    """Stub: caller is always a member."""
    return None


# --------------------------- POST /plans ---------------------------


@pytest.mark.asyncio
async def test_publish_plan_success(monkeypatch):
    fake_plan_id = uuid4()

    fake_db = AsyncMock()
    fake_db.commit = AsyncMock()
    fake_db.rollback = AsyncMock()

    async def db_override():
        return fake_db

    fake_repo = MagicMock()
    fake_repo.create_plan = AsyncMock(return_value=fake_plan_id)
    monkeypatch.setattr(
        choreo_orchestrate_api,
        "ChoreoOrchestrateRepository",
        lambda: fake_repo,
    )
    monkeypatch.setattr(
        choreo_orchestrate_api,
        "_assert_user_in_profile",
        _noop_member_assert,
    )

    async def _emit(plan_id):
        return "evt-123"

    monkeypatch.setattr(
        choreo_orchestrate_api, "_emit_published_event", _emit
    )

    app = _build_test_app(db_override=db_override)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.post(
            "/choreo-orchestrate/plans",
            json={"plan": _valid_plan_payload()},
        )

    assert resp.status_code == 201
    body = resp.json()
    assert body["plan_id"] == str(fake_plan_id)
    assert body["event_id"] == "evt-123"
    fake_repo.create_plan.assert_awaited_once()
    fake_db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_publish_plan_400_on_invalid_plan(monkeypatch):
    fake_db = AsyncMock()
    fake_db.rollback = AsyncMock()

    async def db_override():
        return fake_db

    monkeypatch.setattr(
        choreo_orchestrate_api,
        "ChoreoOrchestrateRepository",
        lambda: MagicMock(),
    )
    monkeypatch.setattr(
        choreo_orchestrate_api,
        "_assert_user_in_profile",
        _noop_member_assert,
    )

    app = _build_test_app(db_override=db_override)
    transport = ASGITransport(app=app)

    bad_payload = {
        "plan": {
            "session_id": "s",
            "business_profile_id": _FIXED_BP_ID,
            "root_slug": "x",
            "goal": "g",
            "tasks": [
                {"name": "a", "type": "worker", "scoped_goal": "g",
                 "depends_on": ["ghost"]},
            ],
        }
    }

    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.post("/choreo-orchestrate/plans", json=bad_payload)

    assert resp.status_code == 400
    assert "depends on unknown task" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_publish_plan_400_when_business_profile_id_missing(monkeypatch):
    """Closing the multi-tenancy gap: no business_profile_id, no plan."""
    fake_db = AsyncMock()

    async def db_override():
        return fake_db

    monkeypatch.setattr(
        choreo_orchestrate_api,
        "ChoreoOrchestrateRepository",
        lambda: MagicMock(),
    )

    payload = _valid_plan_payload()
    payload.pop("business_profile_id")

    app = _build_test_app(db_override=db_override)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.post(
            "/choreo-orchestrate/plans",
            json={"plan": payload},
        )

    assert resp.status_code == 400
    assert "business_profile_id" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_publish_plan_400_when_business_profile_id_not_uuid(monkeypatch):
    fake_db = AsyncMock()

    async def db_override():
        return fake_db

    monkeypatch.setattr(
        choreo_orchestrate_api,
        "ChoreoOrchestrateRepository",
        lambda: MagicMock(),
    )

    payload = _valid_plan_payload()
    payload["business_profile_id"] = "not-a-uuid"

    app = _build_test_app(db_override=db_override)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.post(
            "/choreo-orchestrate/plans",
            json={"plan": payload},
        )

    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_publish_plan_403_when_user_not_member_of_business_profile(monkeypatch):
    """Real _assert_user_in_profile against a fake db where ProfileMember
    SELECT returns no row → 403."""
    fake_db = MagicMock()
    fake_result = MagicMock()
    fake_result.scalar_one_or_none = MagicMock(return_value=None)
    fake_db.execute = AsyncMock(return_value=fake_result)

    async def db_override():
        return fake_db

    monkeypatch.setattr(
        choreo_orchestrate_api,
        "ChoreoOrchestrateRepository",
        lambda: MagicMock(create_plan=AsyncMock(return_value=uuid4())),
    )

    app = _build_test_app(db_override=db_override)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.post(
            "/choreo-orchestrate/plans",
            json={"plan": _valid_plan_payload()},
        )

    assert resp.status_code == 403
    assert "not a member" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_publish_plan_emits_event_with_idempotency_key(monkeypatch):
    """The Choreo event emission MUST include an idempotency_key keyed
    on the plan_id so a duplicate publish doesn't double-trigger the
    durable function."""
    fake_plan_id = uuid4()

    fake_db = AsyncMock()
    fake_db.commit = AsyncMock()
    fake_db.rollback = AsyncMock()

    async def db_override():
        return fake_db

    fake_repo = MagicMock()
    fake_repo.create_plan = AsyncMock(return_value=fake_plan_id)
    monkeypatch.setattr(
        choreo_orchestrate_api,
        "ChoreoOrchestrateRepository",
        lambda: fake_repo,
    )
    monkeypatch.setattr(
        choreo_orchestrate_api,
        "_assert_user_in_profile",
        _noop_member_assert,
    )

    captured: dict[str, Any] = {}

    fake_choreo = MagicMock()

    async def fake_send_event(name, data, idempotency_key=None):
        captured["name"] = name
        captured["data"] = data
        captured["idempotency_key"] = idempotency_key
        return {"id": "evt-7"}

    fake_choreo.send_event = fake_send_event

    monkeypatch.setattr(
        "app.services.choreo_runtime.choreo",
        fake_choreo,
        raising=False,
    )

    app = _build_test_app(db_override=db_override)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.post(
            "/choreo-orchestrate/plans",
            json={"plan": _valid_plan_payload()},
        )

    assert resp.status_code == 201
    assert captured["name"] == "choreo_orchestrate.plan_published"
    assert captured["data"] == {"plan_id": str(fake_plan_id)}
    assert captured["idempotency_key"] == f"choreo_orchestrate:{fake_plan_id}"


@pytest.mark.asyncio
async def test_publish_plan_returns_201_when_event_emission_fails(monkeypatch):
    """A Choreo outage must not block plan persistence — Cursor's
    'correctness unchanged when Slack is down' invariant, applied to the
    event bus."""
    fake_plan_id = uuid4()
    fake_db = AsyncMock()
    fake_db.commit = AsyncMock()
    fake_db.rollback = AsyncMock()

    async def db_override():
        return fake_db

    fake_repo = MagicMock()
    fake_repo.create_plan = AsyncMock(return_value=fake_plan_id)
    monkeypatch.setattr(
        choreo_orchestrate_api,
        "ChoreoOrchestrateRepository",
        lambda: fake_repo,
    )
    monkeypatch.setattr(
        choreo_orchestrate_api,
        "_assert_user_in_profile",
        _noop_member_assert,
    )

    async def _emit_fails(_plan_id):
        return None

    monkeypatch.setattr(
        choreo_orchestrate_api, "_emit_published_event", _emit_fails
    )

    app = _build_test_app(db_override=db_override)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.post(
            "/choreo-orchestrate/plans",
            json={"plan": _valid_plan_payload()},
        )

    assert resp.status_code == 201
    assert resp.json()["plan_id"] == str(fake_plan_id)
    assert resp.json()["event_id"] is None


# --------------------------- GET /plans/{id} ---------------------------


@pytest.mark.asyncio
async def test_get_plan_returns_plan_and_handoffs(monkeypatch):
    plan_id = uuid4()

    from app.services.choreo_orchestrate import (
        Handoff,
        HandoffStatus,
        Plan,
        Task,
        TaskType,
        VerifierVerdict,
    )

    plan = Plan(
        session_id="chat-99",
        business_profile_id=_FIXED_BP_ID,
        root_slug="legal-review-msa",
        goal="review the MSA",
        tasks=[
            Task(name="contract-review", type=TaskType.WORKER, scoped_goal="x"),
            Task(
                name="verify-contract-review",
                type=TaskType.VERIFIER,
                scoped_goal="verify",
                verifies="contract-review",
            ),
        ],
    )
    handoffs = [
        Handoff(
            session_id="chat-99",
            target="contract-review",
            attempt=1,
            status=HandoffStatus.SUCCESS,
            summary="reviewed",
            evidence={"clauses_reviewed": 12},
        ),
        Handoff(
            session_id="chat-99",
            target="verify-contract-review",
            attempt=1,
            status=HandoffStatus.SUCCESS,
            verdict=VerifierVerdict.LIVE_UI_VERIFIED,
            evidence={"spot_checks": 3},
        ),
    ]

    fake_repo = MagicMock()
    fake_repo.get_plan_business_profile_id = AsyncMock(return_value=UUID(_FIXED_BP_ID))
    fake_repo.load_plan = AsyncMock(return_value=(plan, handoffs))
    monkeypatch.setattr(
        choreo_orchestrate_api,
        "ChoreoOrchestrateRepository",
        lambda: fake_repo,
    )
    monkeypatch.setattr(
        choreo_orchestrate_api,
        "_assert_user_in_profile",
        _noop_member_assert,
    )

    fake_db = AsyncMock()

    async def db_override():
        return fake_db

    app = _build_test_app(db_override=db_override)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.get(f"/choreo-orchestrate/plans/{plan_id}")

    assert resp.status_code == 200
    body = resp.json()
    assert body["plan_id"] == str(plan_id)
    assert body["session_id"] == "chat-99"
    assert body["statuses"] == {
        "contract-review": "success",
        "verify-contract-review": "success",
    }
    assert len(body["handoffs"]) == 2
    verifier_out = body["handoffs"][1]
    assert verifier_out["verdict"] == "live-ui-verified"
    assert verifier_out["evidence"] == {"spot_checks": 3}


@pytest.mark.asyncio
async def test_get_plan_returns_404_when_missing(monkeypatch):
    fake_repo = MagicMock()
    fake_repo.get_plan_business_profile_id = AsyncMock(
        side_effect=Exception("No row was found"),
    )
    monkeypatch.setattr(
        choreo_orchestrate_api,
        "ChoreoOrchestrateRepository",
        lambda: fake_repo,
    )

    fake_db = AsyncMock()

    async def db_override():
        return fake_db

    app = _build_test_app(db_override=db_override)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.get(f"/choreo-orchestrate/plans/{uuid4()}")

    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_get_plan_returns_404_for_cross_tenant_access(monkeypatch):
    """Plan exists but caller is not a member of its profile.
    404 (not 403) avoids leaking existence across tenants."""
    plan_id = uuid4()
    other_bp_id = UUID("99999999-9999-9999-9999-999999999999")

    fake_repo = MagicMock()
    fake_repo.get_plan_business_profile_id = AsyncMock(return_value=other_bp_id)
    monkeypatch.setattr(
        choreo_orchestrate_api,
        "ChoreoOrchestrateRepository",
        lambda: fake_repo,
    )

    # Real _assert_user_in_profile against a fake_db whose ProfileMember
    # SELECT returns nothing.
    fake_result = MagicMock()
    fake_result.scalar_one_or_none = MagicMock(return_value=None)
    fake_db = MagicMock()
    fake_db.execute = AsyncMock(return_value=fake_result)

    async def db_override():
        return fake_db

    app = _build_test_app(db_override=db_override)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.get(f"/choreo-orchestrate/plans/{plan_id}")

    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_get_plan_returns_404_for_legacy_plan_with_no_business_profile(monkeypatch):
    """Pre-multi-tenancy plan (business_profile_id IS NULL) is hidden
    rather than surfaced — fail closed when scoping evidence is absent."""
    fake_repo = MagicMock()
    fake_repo.get_plan_business_profile_id = AsyncMock(return_value=None)
    monkeypatch.setattr(
        choreo_orchestrate_api,
        "ChoreoOrchestrateRepository",
        lambda: fake_repo,
    )

    fake_db = AsyncMock()

    async def db_override():
        return fake_db

    app = _build_test_app(db_override=db_override)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.get(f"/choreo-orchestrate/plans/{uuid4()}")

    assert resp.status_code == 404


# --------------------------- POST /plans/{id}/andon ---------------------------


@pytest.mark.asyncio
async def test_toggle_andon_returns_new_value(monkeypatch):
    fake_repo = MagicMock()
    fake_repo.get_plan_business_profile_id = AsyncMock(return_value=UUID(_FIXED_BP_ID))
    fake_repo.set_andon = AsyncMock()
    monkeypatch.setattr(
        choreo_orchestrate_api,
        "ChoreoOrchestrateRepository",
        lambda: fake_repo,
    )
    monkeypatch.setattr(
        choreo_orchestrate_api,
        "_assert_user_in_profile",
        _noop_member_assert,
    )

    fake_db = AsyncMock()
    fake_db.commit = AsyncMock()
    fake_db.rollback = AsyncMock()

    async def db_override():
        return fake_db

    app = _build_test_app(db_override=db_override)
    transport = ASGITransport(app=app)
    plan_id = uuid4()
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.post(
            f"/choreo-orchestrate/plans/{plan_id}/andon",
            json={"andon": True},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["plan_id"] == str(plan_id)
    assert body["andon"] is True
    fake_repo.set_andon.assert_awaited_once()
    fake_db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_toggle_andon_returns_404_for_cross_tenant(monkeypatch):
    fake_repo = MagicMock()
    fake_repo.get_plan_business_profile_id = AsyncMock(
        return_value=UUID("99999999-9999-9999-9999-999999999999"),
    )
    monkeypatch.setattr(
        choreo_orchestrate_api,
        "ChoreoOrchestrateRepository",
        lambda: fake_repo,
    )

    fake_result = MagicMock()
    fake_result.scalar_one_or_none = MagicMock(return_value=None)
    fake_db = MagicMock()
    fake_db.execute = AsyncMock(return_value=fake_result)

    async def db_override():
        return fake_db

    app = _build_test_app(db_override=db_override)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.post(
            f"/choreo-orchestrate/plans/{uuid4()}/andon",
            json={"andon": True},
        )

    assert resp.status_code == 404


# --------------------------- Auth gate ---------------------------


@pytest.mark.asyncio
async def test_publish_plan_requires_authentication():
    """When no current_user override is provided, the auth dependency
    rejects the request (401/403/422 depending on dep impl). This test
    pins the gate; the exact code may change but unauth must be denied."""
    app = FastAPI()
    app.include_router(choreo_orchestrate_api.router, prefix="/choreo-orchestrate")

    fake_db = AsyncMock()

    async def db_override():
        return fake_db

    app.dependency_overrides[get_db] = db_override

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.post(
            "/choreo-orchestrate/plans",
            json={"plan": _valid_plan_payload()},
        )

    assert resp.status_code in {401, 403, 422}
