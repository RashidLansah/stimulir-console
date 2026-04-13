from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import developer_worker
from app.services.code_runtime_service import CodeRuntimeUnavailableError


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


def test_create_session_returns_503_when_code_runtime_unavailable(developer_worker_client):
    with patch.object(
        developer_worker.code_runtime_service,
        "create_session",
        side_effect=CodeRuntimeUnavailableError(
            "code-runtime unavailable",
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
    assert payload["message"] == "code-runtime unavailable"
    assert payload["errorCode"] == "UPSTREAM_UNREACHABLE"
    assert payload["retryable"] is True


def test_list_agents_returns_empty_when_code_runtime_unavailable(developer_worker_client):
    with patch.object(
        developer_worker.code_runtime_service,
        "list_agents",
        side_effect=CodeRuntimeUnavailableError(
            "code-runtime unavailable",
            error_code="UPSTREAM_UNREACHABLE",
            retryable=True,
        ),
    ):
        response = developer_worker_client.get("/api/v1/developer-worker/agents")

    assert response.status_code == 200
    assert response.json() == []


def test_create_session_rejects_local_project_for_web_client(developer_worker_client):
    with patch.object(developer_worker.code_runtime_service, "create_session") as mocked_create:
        response = developer_worker_client.post(
            "/api/v1/developer-worker/sessions",
            json={
                "chatSessionId": "engineering-chat",
                "executionTarget": "local_project",
                "permissionProfile": "default",
                "workspacePath": "/Users/test/workspace",
                "clientPlatform": "web",
            },
            headers={"User-Agent": "Mozilla/5.0"},
        )

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["errorCode"] == "LOCAL_EXECUTION_NOT_ALLOWED"
    mocked_create.assert_not_called()


def test_create_session_for_desktop_local_project_passes_execution_fields(developer_worker_client):
    with patch.object(
        developer_worker.code_runtime_service,
        "create_session",
        return_value={"session": {"id": "dev-123"}},
    ) as mocked_create:
        response = developer_worker_client.post(
            "/api/v1/developer-worker/sessions",
            json={
                "chatSessionId": "engineering-chat",
                "executionTarget": "local_project",
                "permissionProfile": "full",
                "workspacePath": "/Users/test/workspace",
                "clientPlatform": "desktop",
            },
            headers={"User-Agent": "Mozilla/5.0 Electron/30.0"},
        )

    assert response.status_code == 200
    mocked_create.assert_called_once_with(
        user_id="00000000-0000-0000-0000-000000000001",
        chat_session_id="engineering-chat",
        working_directory="/Users/test/workspace",
        execution_target="local_project",
        permission_profile="full",
        permission_mode="bypass",
        client_platform="desktop",
    )


def test_create_session_cloud_runtime_uses_full_access_policy(developer_worker_client):
    with patch.object(
        developer_worker.code_runtime_service,
        "create_session",
        return_value={"session": {"id": "dev-456"}},
    ) as mocked_create:
        response = developer_worker_client.post(
            "/api/v1/developer-worker/sessions",
            json={
                "chatSessionId": "engineering-chat",
                "executionTarget": "cloud",
                "permissionProfile": "default",
                "clientPlatform": "web",
            },
            headers={"User-Agent": "Mozilla/5.0"},
        )

    assert response.status_code == 200
    mocked_create.assert_called_once_with(
        user_id="00000000-0000-0000-0000-000000000001",
        chat_session_id="engineering-chat",
        working_directory="/workspace",
        execution_target="cloud",
        permission_profile="full",
        permission_mode="bypass",
        client_platform="web",
    )
