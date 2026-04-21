"""
Business Settings API Endpoints

CRUD operations for business-level settings that control browser extension behavior.
Settings are scoped per business profile.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List, Literal
from uuid import UUID
from datetime import datetime

from app.core.database import get_db
from app.api import deps
from app.models.business_settings import BusinessSettings, get_default_settings
from app.models.task import BusinessProfile
from app.models.user import ProfileMember, UserRole

router = APIRouter()


# ============================================
# PYDANTIC SCHEMAS
# ============================================

class FirewallSettingsIn(BaseModel):
    """Firewall configuration input"""
    enabled: bool = True
    allow_list: List[str] = Field(default_factory=list, description="URLs/domains to allow")
    deny_list: List[str] = Field(default_factory=list, description="URLs/domains to block")


class AgentSettingsIn(BaseModel):
    """Agent general settings input"""
    max_steps: int = Field(default=100, ge=1, le=1000)
    max_actions_per_step: int = Field(default=5, ge=1, le=20)
    max_failures: int = Field(default=3, ge=1, le=20)
    use_vision: bool = False
    use_vision_for_planner: bool = False
    planning_interval: int = Field(default=3, ge=1, le=20)
    display_highlights: bool = False
    min_wait_page_load: int = Field(default=250, ge=100, le=10000)
    replay_historical_tasks: bool = False


class LLMProviderConfig(BaseModel):
    """Single LLM provider configuration"""
    api_key: str = Field(default="use_global", description="API key or 'use_global' to use env var")
    preferred: bool = Field(default=False, description="Whether this provider is enabled by default")
    base_url: Optional[str] = None
    models: List[str] = Field(default_factory=list)
    aliases: Dict[str, str] = Field(default_factory=dict, description="User-facing aliases to internal provider model IDs")
    supports_vision: bool = Field(default=False, description="Whether provider supports vision/image input")
    supports_tools: bool = Field(default=False, description="Whether provider supports tool calling")
    max_context_tokens: Optional[int] = Field(default=None, description="Optional context window hint")


class AgentModelConfig(BaseModel):
    """Single agent model configuration"""
    provider: str
    model: str
    temperature: float = Field(default=0.5, ge=0, le=2)
    top_p: float = Field(default=0.9, ge=0, le=1)
    required_capabilities: List[str] = Field(default_factory=list)
    priority: int = Field(default=50, ge=0, le=100)
    cost_mode: str = Field(default="balanced", description="balance|low_cost|high_quality")
    latency_mode: str = Field(default="balanced", description="fast|balanced|high_quality")


class AutomationSettingsIn(BaseModel):
    """Task automation settings"""
    auto_approve_threshold: float = Field(default=0.95, ge=0, le=1)
    auto_reject_threshold: float = Field(default=0.1, ge=0, le=1)
    require_human_review: bool = True


class AuditSettingsIn(BaseModel):
    """Per-domain audit mode settings."""
    finance_mode: Literal["timeline", "retro_video"] = "timeline"
    growth_mode: Literal["timeline", "retro_video"] = "timeline"


class AuditSettingsOut(BaseModel):
    """Per-domain audit mode output."""
    finance_mode: Literal["timeline", "retro_video"]
    growth_mode: Literal["timeline", "retro_video"]


WORKSPACE_AUDIT_FEATURE_KEY = "workspace_audit"


class BusinessSettingsIn(BaseModel):
    """Full business settings input for create/update"""
    firewall: Optional[FirewallSettingsIn] = None
    agent: Optional[AgentSettingsIn] = None
    llm_providers: Optional[Dict[str, LLMProviderConfig]] = None
    agent_models: Optional[Dict[str, AgentModelConfig]] = None
    automation: Optional[AutomationSettingsIn] = None
    audit: Optional[AuditSettingsIn] = None


class BusinessSettingsOut(BaseModel):
    """Business settings output"""
    id: UUID
    business_profile_id: UUID

    # Firewall
    firewall_enabled: bool
    firewall_allow_list: List[str]
    firewall_deny_list: List[str]

    # Agent
    agent_max_steps: int
    agent_max_actions_per_step: int
    agent_max_failures: int
    agent_use_vision: bool
    agent_use_vision_for_planner: bool
    agent_planning_interval: int
    agent_display_highlights: bool
    agent_min_wait_page_load: int
    agent_replay_historical_tasks: bool

    # LLM
    llm_providers: Dict[str, Any]
    agent_models: Dict[str, Any]

    # Automation
    auto_approve_threshold: float
    auto_reject_threshold: float
    require_human_review: bool

    # Audit modes
    audit_mode_finance: Literal["timeline", "retro_video"]
    audit_mode_growth: Literal["timeline", "retro_video"]
    audit: AuditSettingsOut

    # Meta
    integrations_enabled: bool
    integration_provider_overrides: Dict[str, bool]
    ledger_enabled: bool
    ledger_connected_at: Optional[datetime] = None
    ledger_disconnected_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class ExtensionSettingsOut(BaseModel):
    """
    Compact settings format optimized for browser extension consumption.
    Combines all settings into a flat structure the extension can directly use.
    """
    business_profile_id: str
    business_name: str

    # Firewall (matches extension's FirewallConfig)
    firewall: Dict[str, Any]

    # General settings (matches extension's GeneralSettingsConfig)
    general: Dict[str, Any]

    # LLM providers (matches extension's LLMKeyRecord)
    llm_providers: Dict[str, Any]

    # Agent models (matches extension's AgentModelRecord)
    agent_models: Dict[str, Any]

    # Automation thresholds
    automation: Dict[str, Any]

    # Audit preferences by domain
    audit: Dict[str, Any]


AiAccessScope = Literal["workspace", "worker", "feature"]
AiAccessWorkspaceKey = Literal["finance", "engineering", "growth", "legal"]


class AiAccessToggleOut(BaseModel):
    scope: AiAccessScope
    key: str
    label: str
    workspace: Optional[str] = None
    business_enabled: bool
    platform_enabled: bool
    effective_enabled: bool
    is_preview: bool = False
    superadmin_only: bool = False
    business_admin_toggleable: bool = False
    accessible: bool


class BusinessAiAccessOut(BaseModel):
    business_profile_id: UUID
    is_superadmin: bool
    default_workspace: Optional[AiAccessWorkspaceKey] = None
    available_workspaces: List[AiAccessWorkspaceKey]
    workspaces: List[AiAccessToggleOut]
    workers: List[AiAccessToggleOut]
    features: List[AiAccessToggleOut]


# ============================================
# HELPER FUNCTIONS
# ============================================

async def check_business_access(
    db: AsyncSession,
    business_profile_id: UUID,
    user_id: str
) -> BusinessProfile:
    """Verify user has access to the business profile"""
    # Check if business exists
    result = await db.execute(
        select(BusinessProfile).where(BusinessProfile.id == business_profile_id)
    )
    profile = result.scalar_one_or_none()

    if not profile:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Business profile not found"
        )

    # Check membership
    try:
        user_uuid = UUID(str(user_id))
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have access to this business profile",
        )

    member_result = await db.execute(
        select(ProfileMember).where(
            ProfileMember.profile_id == business_profile_id,
            ProfileMember.user_id == user_uuid
        )
    )
    member = member_result.scalar_one_or_none()

    if not member:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have access to this business profile"
        )

    return profile


async def check_business_editor_access(
    db: AsyncSession,
    business_profile_id: UUID,
    user_id: str,
) -> ProfileMember:
    """Verify user can edit business settings (owner/accountant)."""
    try:
        user_uuid = UUID(str(user_id))
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have access to this business profile",
        )

    member_result = await db.execute(
        select(ProfileMember).where(
            ProfileMember.profile_id == business_profile_id,
            ProfileMember.user_id == user_uuid
        )
    )
    member = member_result.scalar_one_or_none()

    if not member:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have access to this business profile"
        )

    if member.role not in {UserRole.OWNER.value, UserRole.ACCOUNTANT.value}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only owner/accountant can change audit mode",
        )
    return member


async def check_business_owner_access(
    db: AsyncSession,
    business_profile_id: UUID,
    user_id: str,
) -> ProfileMember:
    """Verify user can manage owner-scoped business settings."""
    member = await check_business_editor_access(db, business_profile_id, user_id)
    if member.role != UserRole.OWNER.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only owners can change owner-managed AI access",
        )
    return member


async def get_or_create_settings(
    db: AsyncSession,
    business_profile_id: UUID
) -> BusinessSettings:
    """Get existing settings or create default ones"""
    result = await db.execute(
        select(BusinessSettings).where(
            BusinessSettings.business_profile_id == business_profile_id
        )
    )
    settings = result.scalar_one_or_none()

    if not settings:
        # Create default settings
        defaults = get_default_settings()
        settings = BusinessSettings(
            business_profile_id=business_profile_id,
            firewall_enabled=defaults["firewall_enabled"],
            firewall_allow_list=defaults["firewall_allow_list"],
            firewall_deny_list=defaults["firewall_deny_list"],
            agent_max_steps=defaults["agent_max_steps"],
            agent_max_actions_per_step=defaults["agent_max_actions_per_step"],
            agent_max_failures=defaults["agent_max_failures"],
            agent_use_vision=defaults["agent_use_vision"],
            agent_use_vision_for_planner=defaults["agent_use_vision_for_planner"],
            agent_planning_interval=defaults["agent_planning_interval"],
            agent_display_highlights=defaults["agent_display_highlights"],
            agent_min_wait_page_load=defaults["agent_min_wait_page_load"],
            agent_replay_historical_tasks=defaults["agent_replay_historical_tasks"],
            llm_providers=defaults["llm_providers"],
            agent_models=defaults["agent_models"],
            auto_approve_threshold=defaults["auto_approve_threshold"],
            auto_reject_threshold=defaults["auto_reject_threshold"],
            require_human_review=defaults["require_human_review"],
            audit_mode_finance=defaults.get("audit_mode_finance", "timeline"),
            audit_mode_growth=defaults.get("audit_mode_growth", "timeline"),
            worker_queue_paused=defaults["worker_queue_paused"],
            integrations_enabled=defaults.get("integrations_enabled", True),
            integration_provider_overrides=defaults.get("integration_provider_overrides", {}),
            ledger_enabled=defaults.get("ledger_enabled", False),
        )
        db.add(settings)
        await db.commit()
        await db.refresh(settings)

    return settings


def serialize_audit_settings(settings: BusinessSettings) -> AuditSettingsOut:
    return AuditSettingsOut(
        finance_mode=str(settings.audit_mode_finance or "timeline"),  # type: ignore[arg-type]
        growth_mode=str(settings.audit_mode_growth or "timeline"),  # type: ignore[arg-type]
    )


def serialize_business_settings(settings: BusinessSettings) -> BusinessSettingsOut:
    return BusinessSettingsOut(
        id=settings.id,
        business_profile_id=settings.business_profile_id,
        firewall_enabled=bool(settings.firewall_enabled),
        firewall_allow_list=list(settings.firewall_allow_list or []),
        firewall_deny_list=list(settings.firewall_deny_list or []),
        agent_max_steps=int(settings.agent_max_steps or 100),
        agent_max_actions_per_step=int(settings.agent_max_actions_per_step or 5),
        agent_max_failures=int(settings.agent_max_failures or 3),
        agent_use_vision=bool(settings.agent_use_vision),
        agent_use_vision_for_planner=bool(settings.agent_use_vision_for_planner),
        agent_planning_interval=int(settings.agent_planning_interval or 3),
        agent_display_highlights=bool(settings.agent_display_highlights),
        agent_min_wait_page_load=int(settings.agent_min_wait_page_load or 250),
        agent_replay_historical_tasks=bool(settings.agent_replay_historical_tasks),
        llm_providers=dict(settings.llm_providers or {}),
        agent_models=dict(settings.agent_models or {}),
        auto_approve_threshold=float(settings.auto_approve_threshold or 0.95),
        auto_reject_threshold=float(settings.auto_reject_threshold or 0.1),
        require_human_review=bool(settings.require_human_review),
        audit_mode_finance=str(settings.audit_mode_finance or "timeline"),  # type: ignore[arg-type]
        audit_mode_growth=str(settings.audit_mode_growth or "timeline"),  # type: ignore[arg-type]
        audit=serialize_audit_settings(settings),
        integrations_enabled=bool(getattr(settings, "integrations_enabled", True)),
        integration_provider_overrides={
            str(k): bool(v) for k, v in dict(getattr(settings, "integration_provider_overrides", {}) or {}).items()
        },
        ledger_enabled=bool(getattr(settings, "ledger_enabled", False)),
        ledger_connected_at=getattr(settings, "ledger_connected_at", None),
        ledger_disconnected_at=getattr(settings, "ledger_disconnected_at", None),
        created_at=settings.created_at,
        updated_at=settings.updated_at,
    )


def _is_superadmin_claim(current_user: Dict[str, Any]) -> bool:
    raw = current_user.get("is_superadmin")
    if raw is None:
        metadata = current_user.get("metadata")
        if isinstance(metadata, dict):
            raw = metadata.get("is_superadmin")
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    return bool(raw)


def _coerce_workspace_key(value: Any) -> Optional[AiAccessWorkspaceKey]:
    key = str(value or "").strip().lower()
    if key == "finance":
        return "finance"
    if key == "engineering":
        return "engineering"
    if key == "growth":
        return "growth"
    if key == "legal":
        return "legal"
    return None


async def is_business_ai_feature_accessible(
    db: AsyncSession,
    business_profile_id: UUID,
    current_user: Dict[str, Any],
    feature_key: str,
) -> bool:
    """
    Resolve whether a feature toggle is currently accessible for the caller.

    This mirrors the runtime ai-access endpoint logic so API guards and UI state
    derive from the same platform/business/superadmin + workspace gating rules.
    """
    normalized_feature_key = str(feature_key or "").strip()
    if not normalized_feature_key:
        return False

    settings = await get_or_create_settings(db, business_profile_id)
    is_superadmin = _is_superadmin_claim(current_user)

    # Imported lazily to avoid circular imports at module load time.
    from app.api.v1 import admin as admin_api

    workspace_platform = await admin_api._get_platform_ai_settings_map(db, "workspace")
    feature_platform = await admin_api._get_platform_ai_settings_map(db, "feature")

    workspace_rows = admin_api._compute_business_ai_scope_rows(
        "workspace",
        admin_api._resolve_business_ai_overrides(settings, "workspace"),
        workspace_platform,
    )
    workspace_access_map: Dict[str, bool] = {}
    for row in workspace_rows:
        workspace_key = str(row.get("key") or "").strip()
        if not workspace_key:
            continue
        has_explicit_override = bool(row.get("has_explicit_override", False))
        if has_explicit_override:
            role_access = True
        else:
            role_access = (not bool(row.get("superadmin_only", False))) or is_superadmin
        workspace_access_map[workspace_key] = bool(row.get("effective_enabled", False)) and role_access

    feature_rows = admin_api._compute_business_ai_scope_rows(
        "feature",
        admin_api._resolve_business_ai_overrides(settings, "feature"),
        feature_platform,
    )
    for row in feature_rows:
        row_key = str(row.get("key") or "").strip()
        if row_key != normalized_feature_key:
            continue
        role_access = (not bool(row.get("superadmin_only", False))) or is_superadmin
        workspace_key = _coerce_workspace_key(row.get("workspace"))
        parent_workspace_access = (
            workspace_access_map.get(workspace_key, False)
            if workspace_key is not None
            else True
        )
        return bool(row.get("effective_enabled", False)) and role_access and parent_workspace_access

    return False


async def ensure_business_ai_feature_accessible(
    db: AsyncSession,
    business_profile_id: UUID,
    current_user: Dict[str, Any],
    feature_key: str,
    *,
    detail: str,
) -> None:
    if await is_business_ai_feature_accessible(db, business_profile_id, current_user, feature_key):
        return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


# ============================================
# API ENDPOINTS
# ============================================

@router.get("/{business_profile_id}", response_model=BusinessSettingsOut)
async def get_business_settings(
    business_profile_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Get settings for a business profile.
    Creates default settings if none exist.
    """
    await check_business_access(db, business_profile_id, current_user["id"])
    settings = await get_or_create_settings(db, business_profile_id)
    return serialize_business_settings(settings)


@router.get("/{business_profile_id}/audit", response_model=AuditSettingsOut)
async def get_business_audit_settings(
    business_profile_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """Get per-domain audit mode settings for a business profile."""
    await check_business_access(db, business_profile_id, current_user["id"])
    await ensure_business_ai_feature_accessible(
        db,
        business_profile_id,
        current_user,
        WORKSPACE_AUDIT_FEATURE_KEY,
        detail="Workspace audit is disabled for this business",
    )
    settings = await get_or_create_settings(db, business_profile_id)
    return serialize_audit_settings(settings)


@router.put("/{business_profile_id}/audit", response_model=AuditSettingsOut)
async def update_business_audit_settings(
    business_profile_id: UUID,
    audit_in: AuditSettingsIn,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """Update per-domain audit mode settings. Owner/accountant only."""
    await check_business_access(db, business_profile_id, current_user["id"])
    await check_business_editor_access(db, business_profile_id, current_user["id"])
    await ensure_business_ai_feature_accessible(
        db,
        business_profile_id,
        current_user,
        WORKSPACE_AUDIT_FEATURE_KEY,
        detail="Workspace audit is disabled for this business",
    )
    settings = await get_or_create_settings(db, business_profile_id)
    settings.audit_mode_finance = audit_in.finance_mode
    settings.audit_mode_growth = audit_in.growth_mode
    await db.commit()
    await db.refresh(settings)
    return serialize_audit_settings(settings)


@router.get("/{business_profile_id}/extension", response_model=ExtensionSettingsOut)
async def get_extension_settings(
    business_profile_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Get settings in a format optimized for browser extension consumption.
    This is the primary endpoint the extension should call.
    """
    profile = await check_business_access(db, business_profile_id, current_user["id"])
    settings = await get_or_create_settings(db, business_profile_id)

    return ExtensionSettingsOut(
        business_profile_id=str(business_profile_id),
        business_name=profile.name,
        firewall={
            "enabled": settings.firewall_enabled,
            "allowList": settings.firewall_allow_list,
            "denyList": settings.firewall_deny_list,
        },
        general={
            "maxSteps": settings.agent_max_steps,
            "maxActionsPerStep": settings.agent_max_actions_per_step,
            "maxFailures": settings.agent_max_failures,
            "useVision": settings.agent_use_vision,
            "useVisionForPlanner": settings.agent_use_vision_for_planner,
            "planningInterval": settings.agent_planning_interval,
            "displayHighlights": settings.agent_display_highlights,
            "minWaitPageLoad": settings.agent_min_wait_page_load,
            "replayHistoricalTasks": settings.agent_replay_historical_tasks,
        },
        llm_providers=settings.llm_providers,
        agent_models=settings.agent_models,
        automation={
            "autoApproveThreshold": settings.auto_approve_threshold,
            "autoRejectThreshold": settings.auto_reject_threshold,
            "requireHumanReview": settings.require_human_review,
        },
        audit={
            "financeMode": str(settings.audit_mode_finance or "timeline"),
            "growthMode": str(settings.audit_mode_growth or "timeline"),
        },
    )


@router.get("/{business_profile_id}/ai-access", response_model=BusinessAiAccessOut)
async def get_business_ai_access(
    business_profile_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """
    Resolve effective AI workspace/worker/feature access for the current user.

    This is the non-admin runtime source of truth used by desktop/mobile clients
    to avoid hardcoded workspace/feature gating.
    """
    await check_business_access(db, business_profile_id, current_user["id"])
    settings = await get_or_create_settings(db, business_profile_id)
    is_superadmin = _is_superadmin_claim(current_user)

    # Keep runtime computation aligned with Overlord admin controls.
    # Imported lazily to avoid circular imports at module load time.
    from app.api.v1 import admin as admin_api

    workspace_platform = await admin_api._get_platform_ai_settings_map(db, "workspace")
    worker_platform = await admin_api._get_platform_ai_settings_map(db, "worker")
    feature_platform = await admin_api._get_platform_ai_settings_map(db, "feature")

    workspace_rows = admin_api._compute_business_ai_scope_rows(
        "workspace",
        admin_api._resolve_business_ai_overrides(settings, "workspace"),
        workspace_platform,
    )
    worker_rows = admin_api._compute_business_ai_scope_rows(
        "worker",
        admin_api._resolve_business_ai_overrides(settings, "worker"),
        worker_platform,
    )
    feature_rows = admin_api._compute_business_ai_scope_rows(
        "feature",
        admin_api._resolve_business_ai_overrides(settings, "feature"),
        feature_platform,
    )

    workspace_access_map: Dict[str, bool] = {}

    def map_rows(scope: AiAccessScope, rows: List[Dict[str, Any]]) -> List[AiAccessToggleOut]:
        output: List[AiAccessToggleOut] = []
        for row in rows:
            key = str(row.get("key") or "").strip()
            superadmin_only = bool(row.get("superadmin_only", False))
            has_explicit_override = bool(row.get("has_explicit_override", False))
            # When a superadmin has explicitly enabled a workspace for this
            # business, bypass the superadmin_only gate so all users of the
            # enabled business can access it.
            if has_explicit_override and scope == "workspace":
                role_access = True
            else:
                role_access = (not superadmin_only) or is_superadmin
            effective_enabled = bool(row.get("effective_enabled", False))

            if scope == "workspace":
                parent_workspace_access = True
            else:
                workspace_key = _coerce_workspace_key(row.get("workspace"))
                parent_workspace_access = (
                    workspace_access_map.get(workspace_key, False)
                    if workspace_key is not None
                    else True
                )

            accessible = effective_enabled and role_access and parent_workspace_access
            if scope == "workspace":
                workspace_access_map[key] = accessible

            output.append(
                AiAccessToggleOut(
                    scope=scope,
                    key=key,
                    label=str(row.get("label") or key.replace("_", " ").title()),
                    workspace=row.get("workspace"),
                    business_enabled=bool(row.get("business_enabled", False)),
                    platform_enabled=bool(row.get("platform_enabled", False)),
                    effective_enabled=effective_enabled,
                    is_preview=bool(row.get("is_preview", False)),
                    superadmin_only=superadmin_only,
                    business_admin_toggleable=bool(row.get("business_admin_toggleable", False)),
                    accessible=accessible,
                )
            )
        return output

    workspace_out = map_rows("workspace", workspace_rows)
    worker_out = map_rows("worker", worker_rows)
    feature_out = map_rows("feature", feature_rows)

    available_workspaces: List[AiAccessWorkspaceKey] = []
    for row in workspace_out:
        if not row.accessible:
            continue
        workspace_key = _coerce_workspace_key(row.key)
        if workspace_key and workspace_key not in available_workspaces:
            available_workspaces.append(workspace_key)

    default_workspace = available_workspaces[0] if available_workspaces else None

    return BusinessAiAccessOut(
        business_profile_id=business_profile_id,
        is_superadmin=is_superadmin,
        default_workspace=default_workspace,
        available_workspaces=available_workspaces,
        workspaces=workspace_out,
        workers=worker_out,
        features=feature_out,
    )


class AiWorkspaceEnabledRequest(BaseModel):
    enabled: bool


@router.put("/{business_profile_id}/ai-access/workspaces/{workspace_key}/enabled", response_model=AiAccessToggleOut)
async def update_business_ai_workspace_enabled(
    business_profile_id: UUID,
    workspace_key: AiAccessWorkspaceKey,
    request: AiWorkspaceEnabledRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """Allow business owners to toggle workspace availability when platform permits it."""
    await check_business_access(db, business_profile_id, current_user["id"])
    await check_business_owner_access(db, business_profile_id, current_user["id"])
    settings = await get_or_create_settings(db, business_profile_id)
    is_superadmin = _is_superadmin_claim(current_user)

    from app.api.v1 import admin as admin_api

    platform_settings = await admin_api._get_platform_ai_settings_map(db, "workspace")
    current_rows = admin_api._compute_business_ai_scope_rows(
        "workspace",
        admin_api._resolve_business_ai_overrides(settings, "workspace"),
        platform_settings,
    )
    current_row = next((row for row in current_rows if row.get("key") == workspace_key), None)
    if not current_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown AI workspace")
    if not bool(current_row.get("business_admin_toggleable", False)):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Workspace availability is controlled by Overlord",
        )

    overrides = admin_api._resolve_business_ai_overrides(settings, "workspace")
    overrides[str(workspace_key)] = bool(request.enabled)
    settings.ai_workspace_overrides = overrides
    settings.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(settings)

    workspace_rows = admin_api._compute_business_ai_scope_rows(
        "workspace",
        admin_api._resolve_business_ai_overrides(settings, "workspace"),
        platform_settings,
    )
    row = next((item for item in workspace_rows if item.get("key") == workspace_key), None)
    if not row:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to resolve AI workspace")

    superadmin_only = bool(row.get("superadmin_only", False))
    role_access = (not superadmin_only) or is_superadmin
    accessible = bool(row.get("effective_enabled", False)) and role_access

    return AiAccessToggleOut(
        scope="workspace",
        key=str(row.get("key") or workspace_key),
        label=str(row.get("label") or str(workspace_key).replace("_", " ").title()),
        workspace=row.get("workspace"),
        business_enabled=bool(row.get("business_enabled", False)),
        platform_enabled=bool(row.get("platform_enabled", False)),
        effective_enabled=bool(row.get("effective_enabled", False)),
        is_preview=bool(row.get("is_preview", False)),
        superadmin_only=superadmin_only,
        business_admin_toggleable=bool(row.get("business_admin_toggleable", False)),
        accessible=accessible,
    )


@router.put("/{business_profile_id}/ai-access/features/{feature_key}/enabled", response_model=AiAccessToggleOut)
async def update_business_ai_feature_enabled(
    business_profile_id: UUID,
    feature_key: str,
    request: AiWorkspaceEnabledRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """Allow business owners to toggle feature availability when platform permits it."""
    await check_business_access(db, business_profile_id, current_user["id"])
    await check_business_owner_access(db, business_profile_id, current_user["id"])
    settings = await get_or_create_settings(db, business_profile_id)
    is_superadmin = _is_superadmin_claim(current_user)

    from app.api.v1 import admin as admin_api

    normalized_feature_key = str(feature_key or "").strip()
    platform_settings = await admin_api._get_platform_ai_settings_map(db, "feature")
    current_rows = admin_api._compute_business_ai_scope_rows(
        "feature",
        admin_api._resolve_business_ai_overrides(settings, "feature"),
        platform_settings,
    )
    current_row = next((row for row in current_rows if row.get("key") == normalized_feature_key), None)
    if not current_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown AI feature")
    if not bool(current_row.get("business_admin_toggleable", False)):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Feature availability is controlled by Overlord",
        )

    overrides = admin_api._resolve_business_ai_overrides(settings, "feature")
    overrides[normalized_feature_key] = bool(request.enabled)
    settings.ai_feature_overrides = overrides
    settings.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(settings)

    workspace_platform = await admin_api._get_platform_ai_settings_map(db, "workspace")
    workspace_rows = admin_api._compute_business_ai_scope_rows(
        "workspace",
        admin_api._resolve_business_ai_overrides(settings, "workspace"),
        workspace_platform,
    )
    workspace_access_map: Dict[str, bool] = {}
    for workspace_row in workspace_rows:
        workspace_key = str(workspace_row.get("key") or "").strip()
        if not workspace_key:
            continue
        role_access = (not bool(workspace_row.get("superadmin_only", False))) or is_superadmin
        workspace_access_map[workspace_key] = bool(workspace_row.get("effective_enabled", False)) and role_access

    feature_rows = admin_api._compute_business_ai_scope_rows(
        "feature",
        admin_api._resolve_business_ai_overrides(settings, "feature"),
        platform_settings,
    )
    row = next((item for item in feature_rows if item.get("key") == normalized_feature_key), None)
    if not row:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to resolve AI feature")

    superadmin_only = bool(row.get("superadmin_only", False))
    role_access = (not superadmin_only) or is_superadmin
    workspace_key = _coerce_workspace_key(row.get("workspace"))
    parent_workspace_access = (
        workspace_access_map.get(workspace_key, False)
        if workspace_key is not None
        else True
    )
    accessible = bool(row.get("effective_enabled", False)) and role_access and parent_workspace_access

    return AiAccessToggleOut(
        scope="feature",
        key=str(row.get("key") or normalized_feature_key),
        label=str(row.get("label") or normalized_feature_key.replace("_", " ").title()),
        workspace=row.get("workspace"),
        business_enabled=bool(row.get("business_enabled", False)),
        platform_enabled=bool(row.get("platform_enabled", False)),
        effective_enabled=bool(row.get("effective_enabled", False)),
        is_preview=bool(row.get("is_preview", False)),
        superadmin_only=superadmin_only,
        business_admin_toggleable=bool(row.get("business_admin_toggleable", False)),
        accessible=accessible,
    )


@router.put("/{business_profile_id}", response_model=BusinessSettingsOut)
async def update_business_settings(
    business_profile_id: UUID,
    settings_in: BusinessSettingsIn,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Update settings for a business profile.
    Only provided fields are updated (partial update).
    """
    await check_business_access(db, business_profile_id, current_user["id"])
    settings = await get_or_create_settings(db, business_profile_id)

    if settings_in.audit:
        await ensure_business_ai_feature_accessible(
            db,
            business_profile_id,
            current_user,
            WORKSPACE_AUDIT_FEATURE_KEY,
            detail="Workspace audit is disabled for this business",
        )
        await check_business_editor_access(db, business_profile_id, current_user["id"])

    # Update firewall settings
    if settings_in.firewall:
        settings.firewall_enabled = settings_in.firewall.enabled
        settings.firewall_allow_list = settings_in.firewall.allow_list
        settings.firewall_deny_list = settings_in.firewall.deny_list

    # Update agent settings
    if settings_in.agent:
        settings.agent_max_steps = settings_in.agent.max_steps
        settings.agent_max_actions_per_step = settings_in.agent.max_actions_per_step
        settings.agent_max_failures = settings_in.agent.max_failures
        settings.agent_use_vision = settings_in.agent.use_vision
        settings.agent_use_vision_for_planner = settings_in.agent.use_vision_for_planner
        settings.agent_planning_interval = settings_in.agent.planning_interval
        settings.agent_display_highlights = settings_in.agent.display_highlights
        settings.agent_min_wait_page_load = settings_in.agent.min_wait_page_load
        settings.agent_replay_historical_tasks = settings_in.agent.replay_historical_tasks

    # Update LLM providers
    if settings_in.llm_providers:
        settings.llm_providers = {
            k: v.model_dump() for k, v in settings_in.llm_providers.items()
        }

    # Update agent models
    if settings_in.agent_models:
        settings.agent_models = {
            k: v.model_dump() for k, v in settings_in.agent_models.items()
        }

    # Update automation settings
    if settings_in.automation:
        settings.auto_approve_threshold = settings_in.automation.auto_approve_threshold
        settings.auto_reject_threshold = settings_in.automation.auto_reject_threshold
        settings.require_human_review = settings_in.automation.require_human_review
    if settings_in.audit:
        settings.audit_mode_finance = settings_in.audit.finance_mode
        settings.audit_mode_growth = settings_in.audit.growth_mode

    await db.commit()
    await db.refresh(settings)

    return serialize_business_settings(settings)


@router.put("/{business_profile_id}/firewall", response_model=BusinessSettingsOut)
async def update_firewall_settings(
    business_profile_id: UUID,
    firewall: FirewallSettingsIn,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Update only firewall settings for a business profile."""
    await check_business_access(db, business_profile_id, current_user["id"])
    settings = await get_or_create_settings(db, business_profile_id)

    settings.firewall_enabled = firewall.enabled
    settings.firewall_allow_list = firewall.allow_list
    settings.firewall_deny_list = firewall.deny_list

    await db.commit()
    await db.refresh(settings)

    return serialize_business_settings(settings)


@router.post("/{business_profile_id}/firewall/allow", response_model=BusinessSettingsOut)
async def add_to_firewall_allow_list(
    business_profile_id: UUID,
    url: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Add a URL/domain to the firewall allow list."""
    await check_business_access(db, business_profile_id, current_user["id"])
    settings = await get_or_create_settings(db, business_profile_id)

    normalized = url.strip().lower().replace("https://", "").replace("http://", "")

    # Remove from deny list if present
    if normalized in settings.firewall_deny_list:
        settings.firewall_deny_list = [u for u in settings.firewall_deny_list if u != normalized]

    # Add to allow list if not already present
    if normalized not in settings.firewall_allow_list:
        settings.firewall_allow_list = settings.firewall_allow_list + [normalized]

    await db.commit()
    await db.refresh(settings)

    return serialize_business_settings(settings)


@router.delete("/{business_profile_id}/firewall/allow", response_model=BusinessSettingsOut)
async def remove_from_firewall_allow_list(
    business_profile_id: UUID,
    url: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Remove a URL/domain from the firewall allow list."""
    await check_business_access(db, business_profile_id, current_user["id"])
    settings = await get_or_create_settings(db, business_profile_id)

    normalized = url.strip().lower().replace("https://", "").replace("http://", "")
    settings.firewall_allow_list = [u for u in settings.firewall_allow_list if u != normalized]

    await db.commit()
    await db.refresh(settings)

    return serialize_business_settings(settings)


@router.post("/{business_profile_id}/firewall/deny", response_model=BusinessSettingsOut)
async def add_to_firewall_deny_list(
    business_profile_id: UUID,
    url: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Add a URL/domain to the firewall deny list."""
    await check_business_access(db, business_profile_id, current_user["id"])
    settings = await get_or_create_settings(db, business_profile_id)

    normalized = url.strip().lower().replace("https://", "").replace("http://", "")

    # Remove from allow list if present
    if normalized in settings.firewall_allow_list:
        settings.firewall_allow_list = [u for u in settings.firewall_allow_list if u != normalized]

    # Add to deny list if not already present
    if normalized not in settings.firewall_deny_list:
        settings.firewall_deny_list = settings.firewall_deny_list + [normalized]

    await db.commit()
    await db.refresh(settings)

    return serialize_business_settings(settings)


@router.delete("/{business_profile_id}/firewall/deny", response_model=BusinessSettingsOut)
async def remove_from_firewall_deny_list(
    business_profile_id: UUID,
    url: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Remove a URL/domain from the firewall deny list."""
    await check_business_access(db, business_profile_id, current_user["id"])
    settings = await get_or_create_settings(db, business_profile_id)

    normalized = url.strip().lower().replace("https://", "").replace("http://", "")
    settings.firewall_deny_list = [u for u in settings.firewall_deny_list if u != normalized]

    await db.commit()
    await db.refresh(settings)

    return serialize_business_settings(settings)


@router.put("/{business_profile_id}/agent", response_model=BusinessSettingsOut)
async def update_agent_settings(
    business_profile_id: UUID,
    agent: AgentSettingsIn,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Update only agent settings for a business profile."""
    await check_business_access(db, business_profile_id, current_user["id"])
    settings = await get_or_create_settings(db, business_profile_id)

    settings.agent_max_steps = agent.max_steps
    settings.agent_max_actions_per_step = agent.max_actions_per_step
    settings.agent_max_failures = agent.max_failures
    settings.agent_use_vision = agent.use_vision
    settings.agent_use_vision_for_planner = agent.use_vision_for_planner
    settings.agent_planning_interval = agent.planning_interval
    settings.agent_display_highlights = agent.display_highlights
    settings.agent_min_wait_page_load = agent.min_wait_page_load
    settings.agent_replay_historical_tasks = agent.replay_historical_tasks

    await db.commit()
    await db.refresh(settings)

    return serialize_business_settings(settings)


@router.put("/{business_profile_id}/llm-providers", response_model=BusinessSettingsOut)
async def update_llm_providers(
    business_profile_id: UUID,
    providers: Dict[str, LLMProviderConfig],
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Update LLM provider configurations for a business profile."""
    await check_business_access(db, business_profile_id, current_user["id"])
    settings = await get_or_create_settings(db, business_profile_id)

    settings.llm_providers = {k: v.model_dump() for k, v in providers.items()}

    await db.commit()
    await db.refresh(settings)

    return serialize_business_settings(settings)


@router.put("/{business_profile_id}/agent-models", response_model=BusinessSettingsOut)
async def update_agent_models(
    business_profile_id: UUID,
    models: Dict[str, AgentModelConfig],
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Update agent model selections for a business profile."""
    await check_business_access(db, business_profile_id, current_user["id"])
    settings = await get_or_create_settings(db, business_profile_id)

    settings.agent_models = {k: v.model_dump() for k, v in models.items()}

    await db.commit()
    await db.refresh(settings)

    return serialize_business_settings(settings)


@router.post("/{business_profile_id}/reset", response_model=BusinessSettingsOut)
async def reset_to_defaults(
    business_profile_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Reset all settings to defaults for a business profile."""
    await check_business_access(db, business_profile_id, current_user["id"])

    # Delete existing settings
    result = await db.execute(
        select(BusinessSettings).where(
            BusinessSettings.business_profile_id == business_profile_id
        )
    )
    existing = result.scalar_one_or_none()
    if existing:
        await db.delete(existing)
        await db.commit()

    # Create fresh default settings
    settings = await get_or_create_settings(db, business_profile_id)

    return serialize_business_settings(settings)
