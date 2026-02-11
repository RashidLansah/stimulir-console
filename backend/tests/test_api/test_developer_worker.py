from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import developer_worker
from app.services.sandbox_agent_service import SandboxAgentUnavailableError


@pytest.fixture
def developer_worker_client(monkeypatch):
    app = FastAPI()
    app.include_router(developer_worker.router, prefix="/api/v1/developer-worker")

    async def _fake_user_id():
        return "00000000-0000-0000-0000-000000000001"

    app.dependency_overrides[developer_worker._require_engineering_ops_user_id] = _fake_user_id
    monkeypatch.setattr(developer_worker.settings, "ENGINEERING_OPS_ENABLED", True)

    with TestClient(app) as client:
        yield client

    app.dependency_overrides.clear()


def test_create_session_returns_503_when_sandbox_agent_unavailable(developer_worker_client):
    with patch.object(
        developer_worker.sandbox_agent_service,
        "create_session",
        side_effect=SandboxAgentUnavailableError(
            "sandbox unavailable",
            error_code="UPSTREAM_UNREACHABLE",
            retryable=True,
        ),
    ):
        response = developer_worker_client.post(
            "/api/v1/developer-worker/sessions",
            json={
                "chatSessionId": "engineering-chat",
                "workingDirectory": "/workspace",
            },
        )

    assert response.status_code == 503
    payload = response.json()["detail"]
    assert payload["message"] == "sandbox unavailable"
    assert payload["errorCode"] == "UPSTREAM_UNREACHABLE"
    assert payload["retryable"] is True
