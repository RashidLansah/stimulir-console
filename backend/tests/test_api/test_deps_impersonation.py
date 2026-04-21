from datetime import datetime
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app.api import deps


def _build_request(path: str) -> Request:
    async def _receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": path,
            "headers": [],
            "query_string": b"",
            "scheme": "http",
            "server": ("testserver", 80),
            "client": ("testclient", 1234),
        },
        _receive,
    )


@pytest.mark.asyncio
async def test_get_current_user_applies_impersonation_for_superadmin(monkeypatch):
    admin_id = uuid4()
    target_id = uuid4()
    auth_service = SimpleNamespace(
        is_configured=True,
        init_error=None,
        get_current_user=AsyncMock(
            return_value={"id": str(admin_id), "email": "admin@example.com", "metadata": {}}
        ),
    )

    monkeypatch.setattr(
        deps,
        "_resolve_local_user",
        AsyncMock(
            return_value=deps._LocalUserSnapshot(
                id=admin_id,
                signup_status="approved",
                is_superadmin=True,
            )
        ),
    )
    monkeypatch.setattr(
        deps,
        "_resolve_impersonation_target",
        AsyncMock(
            return_value=deps._ImpersonationTarget(
                id=target_id,
                email="member@example.com",
                signup_status="approved",
                is_superadmin=False,
                last_sign_in_at=datetime(2026, 3, 29, 9, 0, 0),
                auth_created_at=datetime(2026, 3, 1, 8, 0, 0),
            )
        ),
    )
    enforce_mock = AsyncMock()
    monkeypatch.setattr(deps, "_enforce_signup_approval", enforce_mock)

    user = await deps.get_current_user(
        _build_request("/api/v1/tasks"),
        authorization="Bearer test-token",
        x_impersonate_user_id=str(target_id),
        auth_service=auth_service,
    )

    assert user["id"] == str(target_id)
    assert user["email"] == "member@example.com"
    assert user["is_impersonating"] is True
    assert user["impersonated_by_id"] == str(admin_id)
    assert user["last_sign_in_at"].startswith("2026-03-29T09:00:00")
    enforce_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_current_user_rejects_impersonation_for_non_superadmin(monkeypatch):
    user_id = uuid4()
    auth_service = SimpleNamespace(
        is_configured=True,
        init_error=None,
        get_current_user=AsyncMock(
            return_value={"id": str(user_id), "email": "member@example.com", "metadata": {}}
        ),
    )

    monkeypatch.setattr(
        deps,
        "_resolve_local_user",
        AsyncMock(
            return_value=deps._LocalUserSnapshot(
                id=user_id,
                signup_status="approved",
                is_superadmin=False,
            )
        ),
    )
    monkeypatch.setattr(deps, "_enforce_signup_approval", AsyncMock())

    with pytest.raises(HTTPException) as exc_info:
        await deps.get_current_user(
            _build_request("/api/v1/tasks"),
            authorization="Bearer test-token",
            x_impersonate_user_id=str(uuid4()),
            auth_service=auth_service,
        )

    assert exc_info.value.status_code == 403
    assert "Impersonation requires superadmin access" in str(exc_info.value.detail)


@pytest.mark.asyncio
async def test_get_current_user_ignores_impersonation_on_admin_routes(monkeypatch):
    admin_id = uuid4()
    target_id = uuid4()
    auth_service = SimpleNamespace(
        is_configured=True,
        init_error=None,
        get_current_user=AsyncMock(
            return_value={"id": str(admin_id), "email": "admin@example.com", "metadata": {}}
        ),
    )

    monkeypatch.setattr(
        deps,
        "_resolve_local_user",
        AsyncMock(
            return_value=deps._LocalUserSnapshot(
                id=admin_id,
                signup_status="approved",
                is_superadmin=True,
            )
        ),
    )
    resolve_impersonation_target = AsyncMock()
    monkeypatch.setattr(deps, "_resolve_impersonation_target", resolve_impersonation_target)
    enforce_mock = AsyncMock()
    monkeypatch.setattr(deps, "_enforce_signup_approval", enforce_mock)

    user = await deps.get_current_user(
        _build_request("/api/v1/admin/console-users"),
        authorization="Bearer test-token",
        x_impersonate_user_id=str(target_id),
        auth_service=auth_service,
    )

    assert user["id"] == str(admin_id)
    assert user["email"] == "admin@example.com"
    resolve_impersonation_target.assert_not_awaited()
    enforce_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_current_user_returns_503_when_local_user_resolution_unavailable(monkeypatch):
    user_id = uuid4()
    auth_service = SimpleNamespace(
        is_configured=True,
        init_error=None,
        get_current_user=AsyncMock(
            return_value={"id": str(user_id), "email": "member@example.com", "metadata": {}}
        ),
    )

    monkeypatch.setattr(
        deps,
        "_resolve_local_user",
        AsyncMock(
            side_effect=deps.LocalUserResolutionUnavailable(
                "User resolution is temporarily unavailable because the database pool is exhausted."
            )
        ),
    )

    with pytest.raises(HTTPException) as exc_info:
        await deps.get_current_user(
            _build_request("/api/v1/tasks"),
            authorization="Bearer test-token",
            x_impersonate_user_id=None,
            auth_service=auth_service,
        )

    assert exc_info.value.status_code == 503
    assert "database pool is exhausted" in str(exc_info.value.detail).lower()
