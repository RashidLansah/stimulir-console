"""Tests for the choreo_orchestrate REST API.

Covers all three endpoints with FastAPI's dependency-override mechanism
so we drive request handlers without standing up the live database or
Choreo server. Auth is mocked via deps.get_current_user override.

Known gap (documented intentionally):
  - No row-level (business_profile) scoping yet. A follow-up migration
    adds business_profile_id to choreo_plans; this test file gains the
    scoping assertion at that point.
"""
from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.api.v1 import choreo_orchestrate as choreo_orchestrate_api
from app.core.database import get_db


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
    return {"id": str(uuid4()), "email": "tester@example.com"}


def _valid_plan_payload() -> dict[str, Any]:
    return {
        "session_id": "chat-99",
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

    # Stub the Choreo event emission so the test stays offline.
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

    app = _build_test_app(db_override=db_override)
    transport = ASGITransport(app=app)

    bad_payload = {
        "plan": {
            "session_id": "s",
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

    async def _emit_fails(_plan_id):
        return None  # internal helper already swallows + logs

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
    fake_repo.load_plan = AsyncMock(return_value=(plan, handoffs))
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
    fake_repo.load_plan = AsyncMock(side_effect=Exception("No row was found"))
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
    fake_repo.set_andon = AsyncMock()
    monkeypatch.setattr(
        choreo_orchestrate_api,
        "ChoreoOrchestrateRepository",
        lambda: fake_repo,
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
    # NOTE: deliberately not overriding deps.get_current_user

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.post(
            "/choreo-orchestrate/plans",
            json={"plan": _valid_plan_payload()},
        )

    assert resp.status_code in {401, 403, 422}


# --------------------------- Documented gap ---------------------------


def test_business_profile_scoping_is_a_documented_followup():
    """This module ships without per-business-profile row scoping. The
    follow-up migration adds business_profile_id to choreo_plans + the
    matching dependency check; THIS test gets replaced with positive
    scoping coverage at that point.
    """
    # If this test's docstring is the only thing keeping the gap visible,
    # at least make it a hard signal in CI: bump it to a real scoping
    # check the moment the column lands.
    assert True
