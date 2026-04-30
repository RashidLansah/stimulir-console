from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from sqlalchemy import and_, func
from typing import List, Optional
from pydantic import BaseModel, Field
from datetime import datetime
import uuid
import logging

from app.core.database import get_db
from app.core.config import settings
from app.models.task import BusinessProfile, Task, TaskStatus
from app.models.user import SignupStatus, User, ProfileMember, UserRole
from app.models.profile_invite import ProfileInvite, ProfileInviteStatus
from app.models.integration import IntegrationConnection, ConnectionStatus
from app.models.business_settings import BusinessSettings
from app.models.finance_oauth import FinanceOAuthConnection
from app.models.engineering_ops import EngineeringIntegrationConfig
from app.models.tool_connections import MailToolConnection
from app.api import deps, rbac
from app.services.profile_invites import normalize_invite_email, send_profile_invite_email
from app.services.autumn import AutumnError
from app.services.autumn_customer_provisioning import (
    ensure_business_customer,
    is_autumn_not_configured_error,
)
from app.services.posthog_client import get_posthog_client, identify_context, new_context
from app.services.internal_slack_notify import notify_new_business_onboarded
from app.services.adaptive_execution_lineage import (
    BusinessAdaptiveExecutionLineageOut,
    build_business_adaptive_execution_lineage,
)
from app.services.credit_meter import check_credits_access

router = APIRouter()
logger = logging.getLogger(__name__)

PROFILE_INTEGRATION_PRIORITY = (
    "stimulir_ledger",
    "xero",
    "quickbooks",
    "free_agent",
    "truelayer",
    "attio",
    "stripe",
    "gmail",
    "outlook",
    "google_workspace",
    "slack",
    "teams",
    "telegram",
    "whatsapp",
    "github_mcp",
    "linear_mcp",
    "notion_mcp",
)
PROFILE_INTEGRATION_PRIORITY_RANK = {
    provider: index for index, provider in enumerate(PROFILE_INTEGRATION_PRIORITY)
}
COMMUNICATION_PROFILE_PROVIDERS = {
    "slack",
    "teams",
    "telegram",
    "whatsapp",
    "discord",
}
ADAPTIVE_COMPUTE_FEATURE_KEY = "adaptive_compute"
PROFILE_INTEGRATION_STATUS_RANK = {
    ConnectionStatus.ACTIVE.value: 0,
    ConnectionStatus.EXPIRED.value: 1,
    ConnectionStatus.ERROR.value: 2,
}


async def _resolve_current_user_id(current_user: dict, db: AsyncSession) -> uuid.UUID:
    """
    Resolve the local DB user id for the authenticated user.
    Falls back to email when auth UUID differs across environments.
    """
    token_user_id = uuid.UUID(current_user["id"])

    by_id = await db.execute(select(User.id).where(User.id == token_user_id))
    direct_id = by_id.scalar_one_or_none()
    if direct_id:
        return direct_id

    email = str(current_user.get("email") or "").strip().lower()
    if email:
        by_email = await db.execute(select(User.id).where(func.lower(User.email) == email))
        email_id = by_email.scalar_one_or_none()
        if email_id:
            return email_id

    return token_user_id


async def _get_member_role_or_403(
    profile_id: uuid.UUID,
    current_user: dict,
    db: AsyncSession,
) -> str:
    role = await rbac.get_user_role_in_profile(profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")
    return role


async def _get_member_profile_or_403(
    profile_id: uuid.UUID,
    current_user: dict,
    db: AsyncSession,
) -> tuple[BusinessProfile, str]:
    result = await db.execute(
        select(BusinessProfile).where(BusinessProfile.id == profile_id)
    )
    profile = result.scalar_one_or_none()
    if not profile:
        raise HTTPException(status_code=404, detail="Business profile not found")

    role = await _get_member_role_or_403(profile_id, current_user, db)
    return profile, role


def _require_role(role: str, allowed_roles: List[str]) -> None:
    if role not in allowed_roles:
        raise HTTPException(
            status_code=403,
            detail=f"Insufficient role. Required one of: {allowed_roles}",
        )


def _business_onboarding_ready(metadata: dict | None) -> bool:
    metadata = metadata or {}
    onboarding_status = str(metadata.get("onboarding_status") or "").strip().lower()
    if onboarding_status == "confirmed":
        return True
    if metadata.get("setup_draft") is False:
        return True
    return False


async def _resolve_onboarding_actor_context(
    current_user: dict,
    db: AsyncSession,
) -> tuple[Optional[str], Optional[str], Optional[str]]:
    user_email = str(current_user.get("email") or "").strip() or None
    metadata_claims = current_user.get("metadata") if isinstance(current_user.get("metadata"), dict) else {}
    user_name = str(metadata_claims.get("full_name") or metadata_claims.get("name") or "").strip() or None
    user_role = str(metadata_claims.get("signup_job_role") or "").strip() or None

    if user_name and user_role and user_email:
        return user_email, user_name, user_role

    local_user_id = await _resolve_current_user_id(current_user, db)
    local_user_result = await db.execute(select(User).where(User.id == local_user_id))
    local_user = local_user_result.scalar_one_or_none()
    if local_user is not None:
        user_name = user_name or (str(local_user.full_name or "").strip() or None)
        user_role = user_role or (str(local_user.signup_job_role or "").strip() or None)
        user_email = user_email or (str(local_user.email or "").strip() or None)

    return user_email, user_name, user_role


async def _record_onboarding_side_effects(
    db_profile: BusinessProfile,
    *,
    current_user: dict,
    db: AsyncSession,
    source: str,
    default_ops_workspace: Optional[str] = None,
) -> tuple[str, bool]:
    metadata = dict(db_profile.metadata_ or {})
    if not _business_onboarding_ready(metadata):
        logger.info(
            "Skipping onboarding side effects for business %s because profile is still draft.",
            db_profile.id,
        )
        return "not_ready", False

    now_iso = datetime.utcnow().isoformat()
    metadata_changed = False

    if not str(metadata.get("stimulir_onboarding_completed_at") or "").strip():
        metadata["stimulir_onboarding_completed_at"] = now_iso
        metadata_changed = True
    if not str(metadata.get("stimulir_onboarding_completion_source") or "").strip():
        metadata["stimulir_onboarding_completion_source"] = source
        metadata_changed = True
    if default_ops_workspace and not str(metadata.get("stimulir_onboarding_default_ops_workspace") or "").strip():
        metadata["stimulir_onboarding_default_ops_workspace"] = default_ops_workspace
        metadata["stimulir_onboarding_default_ops_domain"] = default_ops_workspace
        metadata_changed = True

    if str(metadata.get("customer_success_onboarded_notified_at") or "").strip():
        if metadata_changed:
            db_profile.metadata_ = metadata
            db_profile.version += 0.1
            await db.commit()
            await db.refresh(db_profile)
        return "already_notified", False

    user_email, user_name, user_role = await _resolve_onboarding_actor_context(current_user, db)

    notified = False
    try:
        notified = await notify_new_business_onboarded(
            user_email=user_email,
            user_name=user_name,
            business_name=db_profile.name,
            business_id=str(db_profile.id),
            industry=db_profile.industry,
            job_role=user_role,
            source=source,
        )
    except Exception:
        logger.debug("Internal Slack notification failed in onboarding side effects", exc_info=True)

    if notified:
        metadata["customer_success_onboarded_notified_at"] = now_iso
        metadata["customer_success_onboarded_source"] = source
        if default_ops_workspace:
            metadata["customer_success_onboarded_default_ops_workspace"] = default_ops_workspace
            metadata["customer_success_onboarded_default_ops_domain"] = default_ops_workspace
        metadata_changed = True

    if metadata_changed:
        db_profile.metadata_ = metadata
        db_profile.version += 0.1
        await db.commit()
        await db.refresh(db_profile)

    logger.info(
        "Onboarding side effects completed for business %s status=%s notified=%s source=%s",
        db_profile.id,
        "notified" if notified else "recorded",
        notified,
        source,
    )
    return ("notified" if notified else "recorded"), notified


def _serialize_business_profile(
    profile: BusinessProfile,
    *,
    task_count: Optional[int] = None,
    integration: Optional[dict] = None,
    integrations: Optional[list[dict]] = None,
) -> dict:
    normalized_industry = _normalize_business_profile_industry(profile.industry)
    return {
        "id": str(profile.id),
        "name": profile.name,
        "industry": normalized_industry,
        "metadata": profile.metadata_ or {},
        "vendor_patterns": profile.vendor_patterns or {},
        "approval_workflows": profile.approval_workflows or {},
        "entity_mappings": profile.entity_mappings or {},
        "context_patterns": profile.context_patterns or {},
        "created_at": profile.created_at,
        "updated_at": profile.updated_at,
        "version": profile.version,
        "task_count": task_count,
        "integration": integration,
        "integrations": integrations or [],
    }


def _normalize_business_profile_industry(industry: Optional[str]) -> Optional[str]:
    normalized = str(industry or "").strip()
    if not normalized:
        return None
    if normalized.casefold() == "saas":
        return "Technology"
    return normalized


def _get_primary_profile_integration(integrations: list[dict]) -> Optional[dict]:
    for item in integrations:
        provider = str(item.get("provider") or "").strip().lower()
        if provider and provider not in COMMUNICATION_PROFILE_PROVIDERS:
            return item
    return None


async def _get_profile_integrations(
    db: AsyncSession,
    profile_ids: list[uuid.UUID],
) -> dict[uuid.UUID, list[dict]]:
    if not profile_ids:
        return {}

    integrations_by_profile: dict[uuid.UUID, dict[str, dict]] = {}

    def _integration_sort_key(item: dict) -> tuple[int, int, str]:
        status = str(item.get("status") or ConnectionStatus.ERROR.value)
        provider = str(item.get("provider") or "").strip().lower()
        tenant = str(item.get("tenant_name") or "").strip().lower()
        return (
            PROFILE_INTEGRATION_STATUS_RANK.get(status, 9),
            PROFILE_INTEGRATION_PRIORITY_RANK.get(provider, 999),
            tenant,
        )

    def _upsert_integration(profile_id: uuid.UUID, item: dict) -> None:
        provider = str(item.get("provider") or "").strip().lower()
        if not provider:
            return
        profile_items = integrations_by_profile.setdefault(profile_id, {})
        existing = profile_items.get(provider)
        if existing is None or _integration_sort_key(item) < _integration_sort_key(existing):
            profile_items[provider] = item

    integrations_result = await db.execute(
        select(
            IntegrationConnection.business_profile_id,
            IntegrationConnection.provider,
            IntegrationConnection.status,
            IntegrationConnection.tenant_name,
            IntegrationConnection.last_sync_at,
        )
        .where(
            IntegrationConnection.business_profile_id.in_(profile_ids),
            IntegrationConnection.status != ConnectionStatus.DISCONNECTED.value,
        )
    )
    for business_profile_id, provider, status, tenant_name, last_sync_at in integrations_result.all():
        _upsert_integration(
            business_profile_id,
            {
                "provider": provider,
                "status": status,
                "tenant_name": tenant_name,
                "last_sync_at": last_sync_at,
            },
        )

    ledger_settings_result = await db.execute(
        select(
            BusinessSettings.business_profile_id,
            BusinessSettings.ledger_connected_at,
        )
        .where(
            BusinessSettings.business_profile_id.in_(profile_ids),
            BusinessSettings.ledger_enabled.is_(True),
        )
    )
    for business_profile_id, ledger_connected_at in ledger_settings_result.all():
        _upsert_integration(
            business_profile_id,
            {
                "provider": "stimulir_ledger",
                "status": ConnectionStatus.ACTIVE.value,
                "tenant_name": "Stimulir Ledger",
                "last_sync_at": ledger_connected_at,
            },
        )

    finance_oauth_result = await db.execute(
        select(
            FinanceOAuthConnection.business_profile_id,
            FinanceOAuthConnection.provider,
            FinanceOAuthConnection.status,
            FinanceOAuthConnection.external_workspace_name,
            FinanceOAuthConnection.external_account_name,
            FinanceOAuthConnection.last_validated_at,
            FinanceOAuthConnection.updated_at,
        )
        .where(
            FinanceOAuthConnection.business_profile_id.in_(profile_ids),
            FinanceOAuthConnection.enabled.is_(True),
            FinanceOAuthConnection.status != ConnectionStatus.DISCONNECTED.value,
        )
    )
    for (
        business_profile_id,
        provider,
        status,
        external_workspace_name,
        external_account_name,
        last_validated_at,
        updated_at,
    ) in finance_oauth_result.all():
        _upsert_integration(
            business_profile_id,
            {
                "provider": provider,
                "status": status,
                "tenant_name": external_workspace_name or external_account_name,
                "last_sync_at": last_validated_at or updated_at,
            },
        )

    engineering_result = await db.execute(
        select(
            EngineeringIntegrationConfig.business_profile_id,
            EngineeringIntegrationConfig.provider,
            EngineeringIntegrationConfig.last_validated_at,
            EngineeringIntegrationConfig.updated_at,
        )
        .where(
            EngineeringIntegrationConfig.business_profile_id.in_(profile_ids),
            EngineeringIntegrationConfig.enabled.is_(True),
            EngineeringIntegrationConfig.token_encrypted.is_not(None),
        )
    )
    for business_profile_id, provider, last_validated_at, updated_at in engineering_result.all():
        _upsert_integration(
            business_profile_id,
            {
                "provider": provider,
                "status": ConnectionStatus.ACTIVE.value,
                "tenant_name": None,
                "last_sync_at": last_validated_at or updated_at,
            },
        )

    mail_result = await db.execute(
        select(
            MailToolConnection.business_profile_id,
            MailToolConnection.provider,
            MailToolConnection.connected_email,
            MailToolConnection.updated_at,
        )
        .where(
            MailToolConnection.business_profile_id.in_([str(profile_id) for profile_id in profile_ids]),
            MailToolConnection.token_encrypted.is_not(None),
        )
    )
    for business_profile_id_raw, provider, connected_email, updated_at in mail_result.all():
        try:
            business_profile_id = uuid.UUID(str(business_profile_id_raw))
        except Exception:
            continue
        _upsert_integration(
            business_profile_id,
            {
                "provider": provider,
                "status": ConnectionStatus.ACTIVE.value,
                "tenant_name": connected_email,
                "last_sync_at": updated_at,
            },
        )

    return {
        profile_id: sorted(provider_items.values(), key=_integration_sort_key)
        for profile_id, provider_items in integrations_by_profile.items()
    }

# Pydantic models
class MemberOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: Optional[str] = None
    avatar_url: Optional[str] = None
    role: str
    joined_at: datetime

    class Config:
        from_attributes = True

class AddMemberRequest(BaseModel):
    email: str
    role: str = UserRole.STAFF.value

# Pydantic models
class VendorPattern(BaseModel):
    """Pattern for recognizing and categorizing vendors"""
    vendor_name: str
    category: str
    default_account_code: Optional[str] = None
    notes: Optional[str] = None

class ApprovalWorkflow(BaseModel):
    """Approval workflow configuration"""
    threshold: float = Field(default=1000.0, description="Amount threshold requiring approval")
    requires_approval: bool = True
    requires_mfa: bool = False
    govern_mode_enabled: bool = False
    approvers: List[str] = []
    auto_approve_categories: List[str] = []

class EntityMapping(BaseModel):
    """Mapping between external entities and internal representations"""
    external_name: str
    internal_name: str
    entity_type: str  # vendor, category, account, etc.
    confidence: float = 1.0

class ContextPattern(BaseModel):
    """Learned context patterns from user verification"""
    pattern_type: str  # expense_category, vendor_recognition, date_format, etc.
    pattern_value: dict
    frequency: int = 1
    last_used: Optional[datetime] = None

class BusinessProfileCreate(BaseModel):
    name: str
    industry: Optional[str] = None
    metadata_: Optional[dict] = Field(default={}, alias="metadata")
    vendor_patterns: Optional[dict] = {}
    approval_workflows: Optional[dict] = {}

    class Config:
        populate_by_name = True

class BusinessProfileUpdate(BaseModel):
    name: Optional[str] = None
    industry: Optional[str] = None
    metadata_: Optional[dict] = Field(default=None, alias="metadata")
    vendor_patterns: Optional[dict] = None
    approval_workflows: Optional[dict] = None
    entity_mappings: Optional[dict] = None
    context_patterns: Optional[dict] = None

    class Config:
        populate_by_name = True

class ProfileIntegrationOut(BaseModel):
    """Integration summary for a business profile"""
    provider: str
    status: str
    tenant_name: Optional[str] = None
    last_sync_at: Optional[datetime] = None

    class Config:
        from_attributes = True

class BusinessProfileOut(BaseModel):
    id: str
    name: str
    industry: Optional[str]
    metadata_: dict = Field(alias="metadata")
    vendor_patterns: dict
    approval_workflows: dict
    entity_mappings: dict
    context_patterns: dict
    created_at: datetime
    updated_at: datetime
    version: float

    # Computed stats
    task_count: Optional[int] = None
    approved_count: Optional[int] = None
    rejected_count: Optional[int] = None

    # Integration info
    integration: Optional[ProfileIntegrationOut] = None
    integrations: List[ProfileIntegrationOut] = Field(default_factory=list)

    class Config:
        from_attributes = True
        populate_by_name = True

class ProfileStatsOut(BaseModel):
    total_tasks: int
    pending_tasks: int
    approved_tasks: int
    rejected_tasks: int
    needs_context_tasks: int
    avg_confidence: float
    top_vendors: List[dict]
    top_categories: List[dict]
    verification_rate: float  # approved / (approved + rejected)

class LearnFromVerificationRequest(BaseModel):
    """Request to update profile based on a verification decision"""
    task_id: str
    decision: str  # approved, rejected
    corrections: Optional[dict] = None  # Any manual corrections made
    context_provided: Optional[dict] = None  # Additional context the user provided


class OnboardingCompleteRequest(BaseModel):
    source: Optional[str] = "chat_first_onboarding"
    default_ops_workspace: Optional[str] = None
    default_ops_domain: Optional[str] = None


class OnboardingCompleteResponse(BaseModel):
    status: str
    business_profile_id: str
    notified: bool


# Routes
@router.post("/", response_model=BusinessProfileOut)
async def create_business_profile(
    profile: BusinessProfileCreate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Create a new business profile and set creator as OWNER"""
    user_id = await _resolve_current_user_id(current_user, db)

    db_profile = BusinessProfile(
        id=uuid.uuid4(),
        name=profile.name,
        industry=_normalize_business_profile_industry(profile.industry),
        metadata_=profile.metadata_,
        vendor_patterns=profile.vendor_patterns,
        approval_workflows=profile.approval_workflows,
        entity_mappings={},
        context_patterns={},
    )
    db.add(db_profile)

    # Auto-add creator as OWNER
    membership = ProfileMember(
        profile_id=db_profile.id,
        user_id=user_id,
        role=UserRole.OWNER.value
    )
    db.add(membership)

    # Provision organization-scoped Autumn customer at profile creation.
    owner_email = str(current_user.get("email") or "").strip() or None
    try:
        await ensure_business_customer(
            business_profile_id=db_profile.id,
            business_name=db_profile.name,
            owner_email=owner_email,
        )
    except AutumnError as exc:
        if is_autumn_not_configured_error(exc):
            if str(getattr(settings, "ENVIRONMENT", "development")).strip().lower() == "production":
                raise HTTPException(status_code=503, detail="Billing is not configured in production")
            logger.warning(
                "Skipping Autumn provisioning for business %s: %s",
                db_profile.id,
                exc.message,
            )
        else:
            detail: dict[str, object] = {"message": "Failed to provision billing customer"}
            if exc.details is not None:
                detail["provider_error"] = exc.details
            raise HTTPException(status_code=502, detail=detail)

    await db.commit()
    await db.refresh(db_profile)

    # PostHog analytics
    try:
        posthog = get_posthog_client()
        actor_id = str(user_id)
        with new_context():
            identify_context(actor_id)
            posthog.capture(
                "business_profile_created",
                properties={
                    "profile_id": str(db_profile.id),
                    "industry": db_profile.industry,
                },
            )
    except Exception:
        logger.debug("PostHog capture failed in create_business_profile", exc_info=True)

    await _record_onboarding_side_effects(
        db_profile,
        current_user=current_user,
        db=db,
        source="business_profile_created",
    )

    return _serialize_business_profile(db_profile)

@router.get("/", response_model=List[BusinessProfileOut])
async def list_business_profiles(
    skip: int = 0,
    limit: int = 100,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """List all business profiles the user belongs to"""
    user_id = await _resolve_current_user_id(current_user, db)
    result = await db.execute(
        select(BusinessProfile)
        .join(ProfileMember)
        .where(ProfileMember.user_id == user_id)
        .offset(skip)
        .limit(limit)
        .order_by(BusinessProfile.created_at.desc())
    )

    profiles = result.scalars().all()

    if not profiles:
        return []

    profile_ids = [p.id for p in profiles]

    # Batch fetch task counts for all profiles
    task_counts_result = await db.execute(
        select(Task.business_profile_id, func.count(Task.id))
        .where(Task.business_profile_id.in_(profile_ids))
        .group_by(Task.business_profile_id)
    )
    task_counts = {row[0]: row[1] for row in task_counts_result.all()}

    integrations_by_profile = await _get_profile_integrations(db, profile_ids)
    profile_list = []
    for profile in profiles:
        profile_integrations = integrations_by_profile.get(profile.id, [])
        integration_data = _get_primary_profile_integration(profile_integrations)

        profile_list.append(
            _serialize_business_profile(
                profile,
                task_count=task_counts.get(profile.id, 0),
                integration=integration_data,
                integrations=profile_integrations,
            )
        )

    return profile_list

@router.get("/{profile_id}", response_model=BusinessProfileOut)
async def get_business_profile(
    profile_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Get a specific business profile by ID"""
    profile_uuid = uuid.UUID(profile_id)
    profile, _ = await _get_member_profile_or_403(profile_uuid, current_user, db)
    integrations_by_profile = await _get_profile_integrations(db, [profile_uuid])
    profile_integrations = integrations_by_profile.get(profile_uuid, [])
    return _serialize_business_profile(
        profile,
        integration=_get_primary_profile_integration(profile_integrations),
        integrations=profile_integrations,
    )

@router.put("/{profile_id}", response_model=BusinessProfileOut)
async def update_business_profile(
    profile_id: str,
    profile_update: BusinessProfileUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Update a business profile"""
    profile_uuid = uuid.UUID(profile_id)
    db_profile, role = await _get_member_profile_or_403(profile_uuid, current_user, db)
    _require_role(role, [UserRole.OWNER.value, UserRole.ACCOUNTANT.value])

    update_data = profile_update.model_dump(exclude_unset=True, by_alias=False)
    for key, value in update_data.items():
        if value is not None:
            if key == "industry":
                value = _normalize_business_profile_industry(value)
            setattr(db_profile, key, value)

    # Increment version on update
    db_profile.version += 0.1

    await db.commit()
    await db.refresh(db_profile)

    await _record_onboarding_side_effects(
        db_profile,
        current_user=current_user,
        db=db,
        source="business_profile_updated",
    )
    return _serialize_business_profile(db_profile)


@router.post("/{profile_id}/onboarding-complete", response_model=OnboardingCompleteResponse)
async def record_onboarding_complete(
    profile_id: str,
    payload: OnboardingCompleteRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """Record real onboarding completion and notify internal Slack once."""
    profile_uuid = uuid.UUID(profile_id)
    db_profile, role = await _get_member_profile_or_403(profile_uuid, current_user, db)
    _require_role(role, [UserRole.OWNER.value, UserRole.ACCOUNTANT.value])

    source = str(payload.source or "chat_first_onboarding").strip() or "chat_first_onboarding"
    default_ops_workspace = str(payload.default_ops_workspace or payload.default_ops_domain or "").strip() or None
    status, notified = await _record_onboarding_side_effects(
        db_profile,
        current_user=current_user,
        db=db,
        source=source,
        default_ops_workspace=default_ops_workspace,
    )

    return {
        "status": status,
        "business_profile_id": str(db_profile.id),
        "notified": notified,
    }

@router.delete("/{profile_id}")
async def delete_business_profile(
    profile_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Delete a business profile"""
    profile_uuid = uuid.UUID(profile_id)
    db_profile, role = await _get_member_profile_or_403(profile_uuid, current_user, db)
    _require_role(role, [UserRole.OWNER.value])

    await db.delete(db_profile)
    await db.commit()
    return {"message": "Business profile deleted"}

@router.get("/{profile_id}/stats", response_model=ProfileStatsOut)
async def get_profile_stats(
    profile_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Get statistics for a business profile"""
    profile_uuid = uuid.UUID(profile_id)
    await _get_member_role_or_403(profile_uuid, current_user, db)

    # Verify profile exists
    profile_result = await db.execute(
        select(BusinessProfile).where(BusinessProfile.id == profile_uuid)
    )
    if not profile_result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Business profile not found")

    # Get task counts by status
    tasks_result = await db.execute(
        select(Task).where(Task.business_profile_id == profile_uuid)
    )
    tasks = tasks_result.scalars().all()

    total = len(tasks)
    pending = sum(1 for t in tasks if t.status == TaskStatus.PENDING.value)
    approved = sum(1 for t in tasks if t.status == TaskStatus.APPROVED.value)
    rejected = sum(1 for t in tasks if t.status == TaskStatus.REJECTED.value)
    needs_context = sum(1 for t in tasks if t.status == TaskStatus.NEEDS_CONTEXT.value)

    # Calculate average confidence
    confidence_scores = [t.confidence_score for t in tasks if t.confidence_score]
    avg_confidence = sum(confidence_scores) / len(confidence_scores) if confidence_scores else 0.0

    # Extract top vendors from extracted_data
    vendor_counts = {}
    category_counts = {}
    for task in tasks:
        if task.extracted_data:
            vendor = task.extracted_data.get("vendor")
            category = task.extracted_data.get("category")
            if vendor:
                vendor_counts[vendor] = vendor_counts.get(vendor, 0) + 1
            if category:
                category_counts[category] = category_counts.get(category, 0) + 1

    top_vendors = sorted(
        [{"name": k, "count": v} for k, v in vendor_counts.items()],
        key=lambda x: x["count"],
        reverse=True
    )[:5]

    top_categories = sorted(
        [{"name": k, "count": v} for k, v in category_counts.items()],
        key=lambda x: x["count"],
        reverse=True
    )[:5]

    verification_rate = approved / (approved + rejected) if (approved + rejected) > 0 else 0.0

    return {
        "total_tasks": total,
        "pending_tasks": pending,
        "approved_tasks": approved,
        "rejected_tasks": rejected,
        "needs_context_tasks": needs_context,
        "avg_confidence": round(avg_confidence, 2),
        "top_vendors": top_vendors,
        "top_categories": top_categories,
        "verification_rate": round(verification_rate, 2),
    }

@router.post("/{profile_id}/learn")
async def learn_from_verification(
    profile_id: str,
    request: LearnFromVerificationRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Update the business profile based on a verification decision.
    This allows the profile to evolve and improve over time.
    """
    # Get the profile
    profile_uuid = uuid.UUID(profile_id)
    db_profile, role = await _get_member_profile_or_403(profile_uuid, current_user, db)
    _require_role(role, [UserRole.OWNER.value, UserRole.ACCOUNTANT.value, UserRole.STAFF.value])

    # Get the task
    task_result = await db.execute(
        select(Task).where(Task.id == uuid.UUID(request.task_id))
    )
    task = task_result.scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    # Update vendor patterns if corrections were provided
    if request.corrections:
        vendor_patterns = dict(db_profile.vendor_patterns) if db_profile.vendor_patterns else {}

        # Learn from vendor correction
        if "vendor" in request.corrections:
            vendor_name = request.corrections["vendor"]
            category = request.corrections.get("category", task.extracted_data.get("category", "Unknown"))
            vendor_patterns[vendor_name] = category

        db_profile.vendor_patterns = vendor_patterns

    # Update context patterns based on the decision
    context_patterns = dict(db_profile.context_patterns) if db_profile.context_patterns else {}

    if task.extracted_data:
        # Track category patterns
        category = task.extracted_data.get("category")
        if category:
            cat_key = f"category_{category}"
            if cat_key not in context_patterns:
                context_patterns[cat_key] = {"approved": 0, "rejected": 0}
            context_patterns[cat_key][request.decision] = context_patterns[cat_key].get(request.decision, 0) + 1

        # Track vendor patterns
        vendor = task.extracted_data.get("vendor")
        if vendor:
            vendor_key = f"vendor_{vendor}"
            if vendor_key not in context_patterns:
                context_patterns[vendor_key] = {"approved": 0, "rejected": 0}
            context_patterns[vendor_key][request.decision] = context_patterns[vendor_key].get(request.decision, 0) + 1

    # Store any additional context provided
    if request.context_provided:
        context_key = f"context_{datetime.utcnow().isoformat()}"
        context_patterns[context_key] = {
            "task_type": task.task_type,
            "context": request.context_provided,
            "decision": request.decision,
        }

    db_profile.context_patterns = context_patterns

    # Increment version to track evolution
    db_profile.version += 0.01

    await db.commit()
    await db.refresh(db_profile)

    return {
        "message": "Profile updated successfully",
        "new_version": db_profile.version,
        "patterns_learned": len(context_patterns),
    }

@router.post("/{profile_id}/add-vendor-pattern")
async def add_vendor_pattern(
    profile_id: str,
    pattern: VendorPattern,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Add or update a vendor pattern"""
    profile_uuid = uuid.UUID(profile_id)
    db_profile, role = await _get_member_profile_or_403(profile_uuid, current_user, db)
    _require_role(role, [UserRole.OWNER.value, UserRole.ACCOUNTANT.value])

    vendor_patterns = dict(db_profile.vendor_patterns) if db_profile.vendor_patterns else {}
    vendor_patterns[pattern.vendor_name] = {
        "category": pattern.category,
        "default_account_code": pattern.default_account_code,
        "notes": pattern.notes,
    }
    db_profile.vendor_patterns = vendor_patterns

    await db.commit()
    return {"message": f"Vendor pattern for '{pattern.vendor_name}' added"}

@router.post("/{profile_id}/add-entity-mapping")
async def add_entity_mapping(
    profile_id: str,
    mapping: EntityMapping,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Add or update an entity mapping"""
    profile_uuid = uuid.UUID(profile_id)
    db_profile, role = await _get_member_profile_or_403(profile_uuid, current_user, db)
    _require_role(role, [UserRole.OWNER.value, UserRole.ACCOUNTANT.value])

    entity_mappings = dict(db_profile.entity_mappings) if db_profile.entity_mappings else {}
    mapping_key = f"{mapping.entity_type}_{mapping.external_name}"
    entity_mappings[mapping_key] = {
        "internal_name": mapping.internal_name,
        "entity_type": mapping.entity_type,
        "confidence": mapping.confidence,
    }
    db_profile.entity_mappings = entity_mappings

    await db.commit()
    return {"message": f"Entity mapping for '{mapping.external_name}' added"}

@router.put("/{profile_id}/approval-workflow")
async def update_approval_workflow(
    profile_id: str,
    workflow: ApprovalWorkflow,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Update the approval workflow configuration"""
    profile_uuid = uuid.UUID(profile_id)
    db_profile, role = await _get_member_profile_or_403(profile_uuid, current_user, db)
    _require_role(role, [UserRole.OWNER.value, UserRole.ACCOUNTANT.value])

    db_profile.approval_workflows = {
        "threshold": workflow.threshold,
        "requires_approval": workflow.requires_approval,
        "requires_mfa": workflow.requires_mfa,
        "govern_mode_enabled": workflow.govern_mode_enabled,
        "approvers": workflow.approvers,
        "auto_approve_categories": workflow.auto_approve_categories,
    }

    await db.commit()
    return {"message": "Approval workflow updated"}

@router.get("/{profile_id}/adaptive-execution/lineage", response_model=BusinessAdaptiveExecutionLineageOut)
async def get_business_profile_adaptive_execution_lineage(
    profile_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """Return per-business adaptive memory lineage for members of the profile."""
    profile, _role = await _get_member_profile_or_403(profile_id, current_user, db)
    from app.api.v1.business_settings import ensure_business_ai_feature_accessible

    await ensure_business_ai_feature_accessible(
        db,
        profile_id,
        current_user,
        ADAPTIVE_COMPUTE_FEATURE_KEY,
        detail="Adaptive Compute is disabled for this business",
    )
    customer_data = {
        "name": str(getattr(profile, "name", "") or "").strip(),
        "email": str(current_user.get("email") or "").strip(),
    }
    try:
        allowed, reason = await check_credits_access(
            customer_id=str(profile_id),
            required_balance=1,
            customer_data=customer_data,
        )
    except AutumnError as exc:
        if is_autumn_not_configured_error(exc) and str(getattr(settings, "ENVIRONMENT", "development")).strip().lower() != "production":
            allowed, reason = True, None
        else:
            detail: dict[str, object] = {"message": "Failed to validate billing access for adaptive memory"}
            if exc.details is not None:
                detail["provider_error"] = exc.details
            raise HTTPException(status_code=exc.status_code or 502, detail=detail)
    if not allowed:
        raise HTTPException(status_code=403, detail=reason or "Billing limit reached for this plan")

    return await build_business_adaptive_execution_lineage(db, profile_id)


@router.get("/{profile_id}/members", response_model=List[MemberOut])
async def list_profile_members(
    profile_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """List all members of a business profile"""
    # Verify user has access to this profile
    role = await rbac.get_user_role_in_profile(profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

    result = await db.execute(
        select(ProfileMember)
        .where(ProfileMember.profile_id == profile_id)
        .options(selectinload(ProfileMember.user))
    )
    memberships = result.scalars().all()

    return [
        {
            "id": m.user.id,
            "email": m.user.email,
            "full_name": m.user.full_name,
            "avatar_url": m.user.avatar_url,
            "role": m.role,
            "joined_at": m.joined_at
        } for m in memberships
    ]

@router.post("/{profile_id}/members", status_code=201)
async def add_profile_member(
    profile_id: uuid.UUID,
    request: AddMemberRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Add a member to a business profile by email"""
    # Only Owners and Accountants can add members
    role = await rbac.get_user_role_in_profile(profile_id, current_user, db)
    if role not in [UserRole.OWNER.value, UserRole.ACCOUNTANT.value]:
        raise HTTPException(status_code=403, detail="Only owners and accountants can add members")

    requested_role = str(request.role or UserRole.STAFF.value).strip().lower()
    if requested_role not in {r.value for r in UserRole}:
        raise HTTPException(status_code=400, detail="Invalid role")

    normalized_email = normalize_invite_email(request.email)
    if not normalized_email:
        raise HTTPException(status_code=400, detail="Email is required")

    inviter_id = await _resolve_current_user_id(current_user, db)
    inviter_result = await db.execute(select(User).where(User.id == inviter_id))
    inviter_user = inviter_result.scalar_one_or_none()
    inviter_label = (
        inviter_user.full_name
        if inviter_user and inviter_user.full_name
        else (inviter_user.email if inviter_user else str(current_user.get("email") or "Stimulir Team"))
    )

    # Find user by email
    result = await db.execute(select(User).where(func.lower(User.email) == normalized_email))
    target_user = result.scalar_one_or_none()

    if target_user:
        # Check if already a member
        result = await db.execute(
            select(ProfileMember).where(
                ProfileMember.profile_id == profile_id,
                ProfileMember.user_id == target_user.id
            )
        )
        if result.scalar_one_or_none():
            raise HTTPException(status_code=400, detail="User is already a member")

        membership = ProfileMember(
            profile_id=profile_id,
            user_id=target_user.id,
            role=requested_role,
        )
        db.add(membership)

        pending_invite_result = await db.execute(
            select(ProfileInvite)
            .where(
                and_(
                    ProfileInvite.profile_id == profile_id,
                    func.lower(ProfileInvite.email) == normalized_email,
                    ProfileInvite.status == ProfileInviteStatus.PENDING.value,
                )
            )
            .order_by(ProfileInvite.invited_at.desc())
        )
        pending_invite = pending_invite_result.scalars().first()
        if pending_invite:
            pending_invite.status = ProfileInviteStatus.ACCEPTED.value
            pending_invite.accepted_at = datetime.utcnow()

        if (
            target_user.signup_status != SignupStatus.APPROVED.value
            and not target_user.is_superadmin
        ):
            target_user.signup_status = SignupStatus.APPROVED.value
            target_user.approved_by = inviter_id
            target_user.approved_at = datetime.utcnow()
            profile_label = (await db.execute(select(BusinessProfile.name).where(BusinessProfile.id == profile_id))).scalar_one_or_none() or "business profile"
            target_user.approval_notes = f"Approved via business invite to {profile_label}"

        await db.commit()

        # PostHog analytics
        try:
            posthog = get_posthog_client()
            with new_context():
                identify_context(str(inviter_id))
                posthog.capture(
                    "member_invited",
                    properties={
                        "profile_id": str(profile_id),
                        "role": requested_role,
                        "method": "direct_add",
                    },
                )
        except Exception:
            logger.debug("PostHog capture failed in add_profile_member", exc_info=True)

        return {"message": f"User {normalized_email} added as {requested_role}", "email_sent": False}

    # User doesn't exist yet: create/update pending invite and let them sign up first.
    existing_invite_result = await db.execute(
        select(ProfileInvite).where(
            and_(
                ProfileInvite.profile_id == profile_id,
                func.lower(ProfileInvite.email) == normalized_email,
                ProfileInvite.status == ProfileInviteStatus.PENDING.value,
            )
        )
    )
    existing_invite = existing_invite_result.scalar_one_or_none()
    if existing_invite:
        existing_invite.role = requested_role
        existing_invite.invited_by = inviter_id
        existing_invite.invited_at = datetime.utcnow()
        pending_invite = existing_invite
    else:
        pending_invite = ProfileInvite(
            profile_id=profile_id,
            email=normalized_email,
            role=requested_role,
            status=ProfileInviteStatus.PENDING.value,
            invited_by=inviter_id,
            invited_at=datetime.utcnow(),
        )
        db.add(pending_invite)

    profile_result = await db.execute(select(BusinessProfile).where(BusinessProfile.id == profile_id))
    profile = profile_result.scalar_one_or_none()
    profile_name = profile.name if profile else "your business"

    email_sent = await send_profile_invite_email(
        invitee_email=normalized_email,
        profile_name=profile_name,
        role=requested_role,
        inviter_label=inviter_label,
    )

    await db.commit()
    await db.refresh(pending_invite)

    # PostHog analytics
    try:
        posthog = get_posthog_client()
        with new_context():
            identify_context(str(inviter_id))
            posthog.capture(
                "member_invited",
                properties={
                    "profile_id": str(profile_id),
                    "role": requested_role,
                    "method": "email_invite",
                    "email_sent": email_sent,
                },
            )
    except Exception:
        logger.debug("PostHog capture failed in add_profile_member (invite)", exc_info=True)

    return {
        "message": (
            f"Invitation sent to {normalized_email}"
            if email_sent
            else f"Invite saved for {normalized_email}. They will be auto-added after they sign up."
        ),
        "invite_id": str(pending_invite.id),
        "email_sent": email_sent,
    }

@router.delete("/{profile_id}/members/{user_id}")
async def remove_profile_member(
    profile_id: uuid.UUID,
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Remove a member from a business profile"""
    # Only Owners can remove members (or themselves)
    role = await rbac.get_user_role_in_profile(profile_id, current_user, db)
    current_user_id = await _resolve_current_user_id(current_user, db)

    if role != UserRole.OWNER.value and current_user_id != user_id:
        raise HTTPException(status_code=403, detail="Only owners can remove members")

    result = await db.execute(
        select(ProfileMember).where(
            ProfileMember.profile_id == profile_id,
            ProfileMember.user_id == user_id
        )
    )
    membership = result.scalar_one_or_none()
    if not membership:
        raise HTTPException(status_code=404, detail="Membership not found")

    await db.delete(membership)
    await db.commit()
    return {"message": "Member removed"}
