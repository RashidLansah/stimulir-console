from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.api.v1 import business_settings


@pytest.mark.asyncio
async def test_get_business_audit_settings_returns_domain_modes(monkeypatch):
    profile_id = uuid4()
    user_id = str(uuid4())
    settings = SimpleNamespace(audit_mode_finance="timeline", audit_mode_growth="retro_video")

    monkeypatch.setattr(
        business_settings,
        "check_business_access",
        AsyncMock(return_value=SimpleNamespace(id=profile_id)),
    )
    monkeypatch.setattr(
        business_settings,
        "get_or_create_settings",
        AsyncMock(return_value=settings),
    )

    db = AsyncMock()
    result = await business_settings.get_business_audit_settings(
        profile_id,
        db=db,
        current_user={"id": user_id},
    )

    assert result.finance_mode == "timeline"
    assert result.growth_mode == "retro_video"


@pytest.mark.asyncio
async def test_update_business_audit_settings_allows_owner_accountant(monkeypatch):
    profile_id = uuid4()
    user_id = str(uuid4())
    settings = SimpleNamespace(audit_mode_finance="timeline", audit_mode_growth="timeline")

    monkeypatch.setattr(
        business_settings,
        "check_business_access",
        AsyncMock(return_value=SimpleNamespace(id=profile_id)),
    )
    monkeypatch.setattr(
        business_settings,
        "check_business_editor_access",
        AsyncMock(return_value=SimpleNamespace(role="owner")),
    )
    monkeypatch.setattr(
        business_settings,
        "get_or_create_settings",
        AsyncMock(return_value=settings),
    )

    db = AsyncMock()
    payload = business_settings.AuditSettingsIn(finance_mode="retro_video", growth_mode="timeline")
    result = await business_settings.update_business_audit_settings(
        profile_id,
        audit_in=payload,
        db=db,
        current_user={"id": user_id},
    )

    assert settings.audit_mode_finance == "retro_video"
    assert settings.audit_mode_growth == "timeline"
    assert result.finance_mode == "retro_video"
    assert result.growth_mode == "timeline"
    db.commit.assert_awaited_once()
    db.refresh.assert_awaited_once_with(settings)


@pytest.mark.asyncio
async def test_update_business_audit_settings_forbids_staff(monkeypatch):
    profile_id = uuid4()
    user_id = str(uuid4())

    monkeypatch.setattr(
        business_settings,
        "check_business_access",
        AsyncMock(return_value=SimpleNamespace(id=profile_id)),
    )
    monkeypatch.setattr(
        business_settings,
        "check_business_editor_access",
        AsyncMock(side_effect=HTTPException(status_code=403, detail="Only owner/accountant can change audit mode")),
    )

    db = AsyncMock()
    payload = business_settings.AuditSettingsIn(finance_mode="timeline", growth_mode="retro_video")

    with pytest.raises(HTTPException) as exc_info:
        await business_settings.update_business_audit_settings(
            profile_id,
            audit_in=payload,
            db=db,
            current_user={"id": user_id},
        )

    assert exc_info.value.status_code == 403
    assert "owner/accountant" in str(exc_info.value.detail)
