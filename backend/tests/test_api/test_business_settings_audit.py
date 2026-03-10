from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.api.v1 import business_settings
from app.api.v1 import admin as admin_api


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


@pytest.mark.asyncio
async def test_update_business_ai_workspace_enabled_updates_owner_managed_workspace(monkeypatch):
    profile_id = uuid4()
    user_id = str(uuid4())
    settings = SimpleNamespace(ai_workspace_overrides={}, updated_at=None)

    monkeypatch.setattr(
        business_settings,
        "check_business_access",
        AsyncMock(return_value=SimpleNamespace(id=profile_id)),
    )
    monkeypatch.setattr(
        business_settings,
        "check_business_owner_access",
        AsyncMock(return_value=SimpleNamespace(role="owner")),
    )
    monkeypatch.setattr(
        business_settings,
        "get_or_create_settings",
        AsyncMock(return_value=settings),
    )
    monkeypatch.setattr(
        business_settings,
        "_is_superadmin_claim",
        lambda current_user: False,
    )
    monkeypatch.setattr(
        admin_api,
        "_get_platform_ai_settings_map",
        AsyncMock(return_value={"finance": {"enabled": True, "business_admin_toggleable": True}}),
    )
    monkeypatch.setattr(
        admin_api,
        "_resolve_business_ai_overrides",
        lambda current_settings, scope: dict(getattr(current_settings, "ai_workspace_overrides", {})),
    )
    monkeypatch.setattr(
        admin_api,
        "_compute_business_ai_scope_rows",
        lambda scope, overrides, platform_settings: [
            {
                "key": "finance",
                "label": "Finance Ops",
                "workspace": None,
                "business_enabled": bool(overrides.get("finance", True)),
                "platform_enabled": True,
                "effective_enabled": bool(overrides.get("finance", True)),
                "is_preview": False,
                "superadmin_only": False,
                "business_admin_toggleable": True,
            }
        ],
    )

    db = AsyncMock()
    result = await business_settings.update_business_ai_workspace_enabled(
        profile_id,
        workspace_key="finance",
        request=business_settings.AiWorkspaceEnabledRequest(enabled=False),
        db=db,
        current_user={"id": user_id},
    )

    assert settings.ai_workspace_overrides == {"finance": False}
    assert result.key == "finance"
    assert result.business_enabled is False
    assert result.business_admin_toggleable is True
    assert result.accessible is False
    db.commit.assert_awaited_once()
    db.refresh.assert_awaited_once_with(settings)


@pytest.mark.asyncio
async def test_update_business_ai_workspace_enabled_rejects_platform_locked_workspace(monkeypatch):
    profile_id = uuid4()
    user_id = str(uuid4())
    settings = SimpleNamespace(ai_workspace_overrides={}, updated_at=None)

    monkeypatch.setattr(
        business_settings,
        "check_business_access",
        AsyncMock(return_value=SimpleNamespace(id=profile_id)),
    )
    monkeypatch.setattr(
        business_settings,
        "check_business_owner_access",
        AsyncMock(return_value=SimpleNamespace(role="owner")),
    )
    monkeypatch.setattr(
        business_settings,
        "get_or_create_settings",
        AsyncMock(return_value=settings),
    )
    monkeypatch.setattr(
        admin_api,
        "_get_platform_ai_settings_map",
        AsyncMock(return_value={"finance": {"enabled": True, "business_admin_toggleable": False}}),
    )
    monkeypatch.setattr(
        admin_api,
        "_resolve_business_ai_overrides",
        lambda current_settings, scope: dict(getattr(current_settings, "ai_workspace_overrides", {})),
    )
    monkeypatch.setattr(
        admin_api,
        "_compute_business_ai_scope_rows",
        lambda scope, overrides, platform_settings: [
            {
                "key": "finance",
                "label": "Finance Ops",
                "workspace": None,
                "business_enabled": True,
                "platform_enabled": True,
                "effective_enabled": True,
                "is_preview": False,
                "superadmin_only": False,
                "business_admin_toggleable": False,
            }
        ],
    )

    db = AsyncMock()
    with pytest.raises(HTTPException) as exc_info:
        await business_settings.update_business_ai_workspace_enabled(
            profile_id,
            workspace_key="finance",
            request=business_settings.AiWorkspaceEnabledRequest(enabled=False),
            db=db,
            current_user={"id": user_id},
        )

    assert exc_info.value.status_code == 403
    assert "Overlord" in str(exc_info.value.detail)


@pytest.mark.asyncio
async def test_update_business_ai_feature_enabled_updates_owner_managed_feature(monkeypatch):
    profile_id = uuid4()
    user_id = str(uuid4())
    settings = SimpleNamespace(ai_feature_overrides={}, ai_workspace_overrides={}, updated_at=None)

    monkeypatch.setattr(
        business_settings,
        "check_business_access",
        AsyncMock(return_value=SimpleNamespace(id=profile_id)),
    )
    monkeypatch.setattr(
        business_settings,
        "check_business_owner_access",
        AsyncMock(return_value=SimpleNamespace(role="owner")),
    )
    monkeypatch.setattr(
        business_settings,
        "get_or_create_settings",
        AsyncMock(return_value=settings),
    )
    monkeypatch.setattr(
        business_settings,
        "_is_superadmin_claim",
        lambda current_user: False,
    )

    async def _fake_platform_settings(_db, scope):
        if scope == "workspace":
            return {"finance": {"enabled": True}}
        if scope == "feature":
            return {"voice_mode": {"enabled": True, "business_admin_toggleable": True}}
        raise AssertionError(f"Unexpected scope: {scope}")

    monkeypatch.setattr(
        admin_api,
        "_get_platform_ai_settings_map",
        _fake_platform_settings,
    )
    monkeypatch.setattr(
        admin_api,
        "_resolve_business_ai_overrides",
        lambda current_settings, scope: dict(
            getattr(current_settings, "ai_workspace_overrides" if scope == "workspace" else "ai_feature_overrides", {})
        ),
    )

    def _fake_scope_rows(scope, overrides, _platform_settings):
        if scope == "workspace":
            return [
                {
                    "key": "finance",
                    "label": "Finance Ops",
                    "workspace": None,
                    "business_enabled": True,
                    "platform_enabled": True,
                    "effective_enabled": True,
                    "is_preview": False,
                    "superadmin_only": False,
                    "business_admin_toggleable": False,
                }
            ]
        if scope == "feature":
            enabled = bool(overrides.get("voice_mode", True))
            return [
                {
                    "key": "voice_mode",
                    "label": "Voice Mode",
                    "workspace": "finance",
                    "business_enabled": enabled,
                    "platform_enabled": True,
                    "effective_enabled": enabled,
                    "is_preview": True,
                    "superadmin_only": False,
                    "business_admin_toggleable": True,
                }
            ]
        raise AssertionError(f"Unexpected scope: {scope}")

    monkeypatch.setattr(
        admin_api,
        "_compute_business_ai_scope_rows",
        _fake_scope_rows,
    )

    db = AsyncMock()
    result = await business_settings.update_business_ai_feature_enabled(
        profile_id,
        feature_key="voice_mode",
        request=business_settings.AiWorkspaceEnabledRequest(enabled=False),
        db=db,
        current_user={"id": user_id},
    )

    assert settings.ai_feature_overrides == {"voice_mode": False}
    assert result.key == "voice_mode"
    assert result.business_enabled is False
    assert result.business_admin_toggleable is True
    assert result.accessible is False
    db.commit.assert_awaited_once()
    db.refresh.assert_awaited_once_with(settings)


@pytest.mark.asyncio
async def test_update_business_ai_feature_enabled_rejects_platform_locked_feature(monkeypatch):
    profile_id = uuid4()
    user_id = str(uuid4())
    settings = SimpleNamespace(ai_feature_overrides={}, ai_workspace_overrides={}, updated_at=None)

    monkeypatch.setattr(
        business_settings,
        "check_business_access",
        AsyncMock(return_value=SimpleNamespace(id=profile_id)),
    )
    monkeypatch.setattr(
        business_settings,
        "check_business_owner_access",
        AsyncMock(return_value=SimpleNamespace(role="owner")),
    )
    monkeypatch.setattr(
        business_settings,
        "get_or_create_settings",
        AsyncMock(return_value=settings),
    )

    async def _fake_platform_settings(_db, scope):
        if scope == "feature":
            return {"voice_mode": {"enabled": True, "business_admin_toggleable": False}}
        if scope == "workspace":
            return {"finance": {"enabled": True}}
        raise AssertionError(f"Unexpected scope: {scope}")

    monkeypatch.setattr(
        admin_api,
        "_get_platform_ai_settings_map",
        _fake_platform_settings,
    )
    monkeypatch.setattr(
        admin_api,
        "_resolve_business_ai_overrides",
        lambda current_settings, scope: dict(
            getattr(current_settings, "ai_workspace_overrides" if scope == "workspace" else "ai_feature_overrides", {})
        ),
    )
    monkeypatch.setattr(
        admin_api,
        "_compute_business_ai_scope_rows",
        lambda scope, overrides, _platform_settings: [
            {
                "key": "voice_mode" if scope == "feature" else "finance",
                "label": "Voice Mode" if scope == "feature" else "Finance Ops",
                "workspace": "finance" if scope == "feature" else None,
                "business_enabled": True,
                "platform_enabled": True,
                "effective_enabled": True,
                "is_preview": scope == "feature",
                "superadmin_only": False,
                "business_admin_toggleable": False,
            }
        ],
    )

    db = AsyncMock()
    with pytest.raises(HTTPException) as exc_info:
        await business_settings.update_business_ai_feature_enabled(
            profile_id,
            feature_key="voice_mode",
            request=business_settings.AiWorkspaceEnabledRequest(enabled=False),
            db=db,
            current_user={"id": user_id},
        )

    assert exc_info.value.status_code == 403
    assert "Overlord" in str(exc_info.value.detail)
