from datetime import datetime, timezone
from typing import Any, Dict, List
import uuid
import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.api.deps import get_current_user
from app.core.database import get_async_session, get_db
from app.models.profile_invite import ProfileInvite, ProfileInviteStatus
from app.models.task import BusinessProfile
from app.models.user import ProfileMember, SignupStatus, User, UserRole
from app.services.autumn import AutumnError
from app.services.autumn_customer_provisioning import ensure_business_customer, is_autumn_not_configured_error
from app.services.avatar_sync import avatar_sync_service
from app.services.profile_invites import normalize_invite_email
from app.services.posthog_client import get_posthog_client, identify_context, new_context
from pydantic import BaseModel
from fastapi import BackgroundTasks

logger = logging.getLogger(__name__)

router = APIRouter()


class UserSync(BaseModel):
    id: str
    email: str
    full_name: str | None = None
    avatar_url: str | None = None


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str | None
    avatar_url: str | None
    is_superadmin: bool
    signup_status: str
    signup_business_name: str | None
    signup_industry: str | None
    signup_job_role: str | None
    signup_requested_at: datetime | None
    approval_requested_at: datetime | None
    details_reminder_count: int
    details_last_reminder_at: datetime | None
    admin_nudge_count: int
    admin_last_nudged_at: datetime | None
    approved_by: uuid.UUID | None
    approved_at: datetime | None
    approval_notes: str | None
    last_sign_in_at: datetime | None
    auth_created_at: datetime | None
    created_at: datetime
    updated_at: datetime | None

    class Config:
        from_attributes = True


# ---------------------------------------------------------------------------
# MFA status response models
# ---------------------------------------------------------------------------

class MFAFactorOut(BaseModel):
    id: str
    friendly_name: str | None = None
    factor_type: str
    status: str


class MFAStatusOut(BaseModel):
    aal: str
    amr: List[Any]
    factors: List[MFAFactorOut]
    totp_enrolled: bool
    totp_verified: bool


def _extract_signup_metadata(metadata: Dict[str, Any]) -> tuple[str | None, str | None, str | None]:
    business_name = metadata.get("signup_business_name") or metadata.get("business_name")
    industry = metadata.get("signup_industry") or metadata.get("industry")
    job_role = metadata.get("signup_job_role") or metadata.get("job_role")

    return (
        str(business_name).strip() if isinstance(business_name, str) else None,
        str(industry).strip() if isinstance(industry, str) else None,
        str(job_role).strip() if isinstance(job_role, str) else None,
    )


def _normalize_signup_field(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = value.strip()
    return cleaned or None


def _coerce_auth_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if cleaned.endswith("Z"):
        cleaned = f"{cleaned[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc).replace(tzinfo=None) if parsed.tzinfo else parsed


def _default_business_name(*, email: str, full_name: str | None, signup_business_name: str | None) -> str:
    explicit = _normalize_signup_field(signup_business_name)
    if explicit:
        return explicit
    if isinstance(full_name, str) and full_name.strip():
        return full_name.strip()
    local_part = str(email or '').split('@')[0].replace('.', ' ').replace('_', ' ').strip()
    return local_part.title() or 'My Business'


async def _ensure_default_profile_for_user(db: AsyncSession, user: User) -> None:
    existing_membership = await db.execute(
        select(ProfileMember).where(ProfileMember.user_id == user.id).limit(1)
    )
    if existing_membership.scalar_one_or_none() is not None:
        return

    business_name = _default_business_name(
        email=str(user.email or ''),
        full_name=user.full_name,
        signup_business_name=user.signup_business_name,
    )
    profile = BusinessProfile(
        id=uuid.uuid4(),
        name=business_name,
        industry=_normalize_signup_field(user.signup_industry),
        metadata_={
            'setup_draft': True,
            'onboarding_status': 'draft',
            'auto_provisioned': True,
            'created_from_auth_sync': True,
            'signup_role': _normalize_signup_field(user.signup_job_role),
        },
        vendor_patterns={},
        approval_workflows={},
        entity_mappings={},
        context_patterns={},
    )
    db.add(profile)
    await db.flush()

    db.add(
        ProfileMember(
            profile_id=profile.id,
            user_id=user.id,
            role=UserRole.OWNER.value,
        )
    )

    try:
        await ensure_business_customer(
            business_profile_id=profile.id,
            business_name=profile.name,
            owner_email=str(user.email or '').strip() or None,
        )
    except AutumnError as exc:
        if is_autumn_not_configured_error(exc):
            logger.warning('Skipping Autumn provisioning for auth-sync auto profile %s: %s', profile.id, exc.message)
        else:
            logger.warning('Failed to provision Autumn customer for auth-sync auto profile %s: %s', profile.id, exc.message)


async def _claim_pending_profile_invites(db: AsyncSession, user: User) -> int:
    normalized_email = normalize_invite_email(user.email)
    if not normalized_email:
        return 0

    invite_result = await db.execute(
        select(ProfileInvite).where(
            func.lower(ProfileInvite.email) == normalized_email,
            ProfileInvite.status == ProfileInviteStatus.PENDING.value,
        )
    )
    pending_invites = invite_result.scalars().all()
    if not pending_invites:
        return 0

    profile_ids = [invite.profile_id for invite in pending_invites]
    memberships_result = await db.execute(
        select(ProfileMember.profile_id).where(
            ProfileMember.user_id == user.id,
            ProfileMember.profile_id.in_(profile_ids),
        )
    )
    existing_profile_ids = set(memberships_result.scalars().all())

    accepted_count = 0
    now = datetime.utcnow()
    first_inviter_id = None
    for invite in pending_invites:
        first_inviter_id = first_inviter_id or invite.invited_by
        if invite.profile_id not in existing_profile_ids:
            db.add(
                ProfileMember(
                    profile_id=invite.profile_id,
                    user_id=user.id,
                    role=invite.role,
                )
            )
            existing_profile_ids.add(invite.profile_id)
        invite.status = ProfileInviteStatus.ACCEPTED.value
        invite.accepted_at = now
        accepted_count += 1

    if accepted_count > 0 and not user.is_superadmin:
        user.signup_status = SignupStatus.APPROVED.value
        user.approved_by = first_inviter_id
        user.approved_at = user.approved_at or now
        user.approval_notes = user.approval_notes or "Approved via business profile invite"

    return accepted_count


async def _sync_avatar_background(user_id: uuid.UUID, original_url: str):
    """Background task to sync avatar to Supabase Storage."""
    try:
        cached_url = await avatar_sync_service.sync_avatar(user_id, original_url)
        if cached_url:
            async with get_async_session() as db:
                result = await db.execute(select(User).where(User.id == user_id))
                user = result.scalar_one_or_none()
                if user:
                    user.avatar_url = cached_url
                    user.avatar_synced_at = datetime.utcnow()
                    await db.commit()
                    logger.info("Avatar cached for user %s", user_id)
    except Exception as e:
        logger.exception("Failed to sync avatar for user %s: %s", user_id, e)


@router.post("/sync", response_model=UserOut)
async def sync_user(
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Syncs the authenticated Supabase user to the local database.
    Creates the user if they don't exist, or updates them if they do.
    Also caches avatar to Supabase Storage to avoid Google CDN rate limiting.
    """
    user_id = uuid.UUID(current_user["id"])
    email = current_user["email"]

    # Extract metadata from Supabase token
    metadata = current_user.get("metadata", {}) or {}
    full_name = metadata.get("full_name") or metadata.get("name")
    original_avatar_url = metadata.get("avatar_url") or metadata.get("picture")
    signup_business_name, signup_industry, signup_job_role = _extract_signup_metadata(metadata)
    last_sign_in_at = _coerce_auth_datetime(current_user.get("last_sign_in_at"))
    auth_created_at = _coerce_auth_datetime(current_user.get("auth_created_at"))

    # Check if user exists by auth UUID first.
    result = await db.execute(select(User).where(User.id == user_id))
    db_user = result.scalar_one_or_none()

    # Environment-clone safety: if UUID differs but email already exists,
    # update that user record instead of raising duplicate-email on insert.
    if db_user is None:
        by_email = await db.execute(select(User).where(func.lower(User.email) == email.lower()))
        db_user = by_email.scalar_one_or_none()

    should_sync_avatar = False
    _is_new_user = False

    if db_user:
        # Update existing user
        db_user.email = email
        db_user.full_name = full_name
        db_user.updated_at = datetime.utcnow()
        if last_sign_in_at is not None:
            db_user.last_sign_in_at = last_sign_in_at
        if auth_created_at is not None:
            db_user.auth_created_at = auth_created_at

        # Check if avatar needs syncing
        should_sync_avatar = avatar_sync_service.should_sync_avatar(
            original_avatar_url=original_avatar_url,
            current_original_url=db_user.original_avatar_url,
            avatar_synced_at=db_user.avatar_synced_at,
        )

        # Update original URL tracking
        db_user.original_avatar_url = original_avatar_url

        # If no cached avatar yet, use original temporarily
        if not db_user.avatar_url and original_avatar_url:
            db_user.avatar_url = original_avatar_url

        if signup_business_name is not None:
            db_user.signup_business_name = signup_business_name
            db_user.signup_requested_at = db_user.signup_requested_at or datetime.utcnow()
        if signup_industry is not None:
            db_user.signup_industry = signup_industry
        if signup_job_role is not None:
            db_user.signup_job_role = signup_job_role

        if db_user.signup_status != SignupStatus.APPROVED.value:
            db_user.signup_status = SignupStatus.APPROVED.value
            db_user.approved_at = db_user.approved_at or datetime.utcnow()
            db_user.approval_notes = db_user.approval_notes or 'Auto-approved for self-serve onboarding'
        db_user.signup_requested_at = None
        db_user.approval_requested_at = None
    else:
        # Create new user
        is_first_user = (await db.execute(select(func.count(User.id)))).scalar() == 0
        signup_status = SignupStatus.APPROVED.value

        db_user = User(
            id=user_id,
            email=email,
            full_name=full_name,
            avatar_url=original_avatar_url,
            original_avatar_url=original_avatar_url,
            is_superadmin=is_first_user,
            signup_status=signup_status,
            signup_business_name=_normalize_signup_field(signup_business_name),
            signup_industry=_normalize_signup_field(signup_industry),
            signup_job_role=_normalize_signup_field(signup_job_role),
            signup_requested_at=None,
            last_sign_in_at=last_sign_in_at,
            auth_created_at=auth_created_at,
        )
        db_user.approved_at = datetime.utcnow()
        db_user.approval_notes = 'Auto-approved for self-serve onboarding'
        db.add(db_user)
        should_sync_avatar = bool(original_avatar_url)
        _is_new_user = True

    await _claim_pending_profile_invites(db, db_user)
    await _ensure_default_profile_for_user(db, db_user)

    # Self-serve onboarding is now immediate. Approval notifications remain disabled.

    db_user.details_reminder_count = int(db_user.details_reminder_count or 0)
    db_user.admin_nudge_count = int(db_user.admin_nudge_count or 0)

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        result = await db.execute(select(User).where(User.id == user_id))
        db_user = result.scalar_one_or_none()
        if db_user is None:
            by_email = await db.execute(select(User).where(func.lower(User.email) == email.lower()))
            db_user = by_email.scalar_one_or_none()
        if db_user is None:
            raise

        db_user.email = email
        db_user.full_name = full_name
        db_user.updated_at = datetime.utcnow()
        db_user.original_avatar_url = original_avatar_url
        if last_sign_in_at is not None:
            db_user.last_sign_in_at = last_sign_in_at
        if auth_created_at is not None:
            db_user.auth_created_at = auth_created_at
        if not db_user.avatar_url and original_avatar_url:
            db_user.avatar_url = original_avatar_url
        if signup_business_name is not None:
            db_user.signup_business_name = signup_business_name
            db_user.signup_requested_at = db_user.signup_requested_at or datetime.utcnow()
        if signup_industry is not None:
            db_user.signup_industry = signup_industry
        if signup_job_role is not None:
            db_user.signup_job_role = signup_job_role
        db_user.details_reminder_count = int(db_user.details_reminder_count or 0)
        db_user.admin_nudge_count = int(db_user.admin_nudge_count or 0)
        await db.commit()

    await db.refresh(db_user)

    # Sync avatar in background (don't block the response)
    if should_sync_avatar and original_avatar_url:
        background_tasks.add_task(_sync_avatar_background, user_id, original_avatar_url)

    # PostHog analytics
    try:
        posthog = get_posthog_client()
        user_id_str = str(user_id)
        with new_context():
            identify_context(user_id_str)
            if _is_new_user:
                posthog.capture(
                    "user_registered",
                    properties={
                        "$set": {
                            "signup_status": db_user.signup_status,
                            "signup_industry": db_user.signup_industry,
                            "signup_job_role": db_user.signup_job_role,
                        }
                    },
                )
            else:
                posthog.capture("user_synced")
    except Exception:
        logger.debug("PostHog capture failed in sync_user", exc_info=True)

    return db_user


@router.get("/me", response_model=UserOut)
async def get_me(
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get the current authenticated user from local DB"""
    user_id = uuid.UUID(current_user["id"])
    result = await db.execute(select(User).where(User.id == user_id))
    db_user = result.scalar_one_or_none()

    if db_user is None:
        email = str(current_user.get("email") or "").strip().lower()
        if email:
            by_email = await db.execute(select(User).where(func.lower(User.email) == email))
            db_user = by_email.scalar_one_or_none()

    if not db_user:
        # If not found locally but authenticated, we should probably sync
        # But for now, 404
        raise HTTPException(status_code=404, detail="User not found in local DB. Please sync.")

    return db_user


# ---------------------------------------------------------------------------
# MFA status endpoint
# ---------------------------------------------------------------------------

@router.get("/me/mfa-status", response_model=MFAStatusOut)
async def get_mfa_status(
    current_user: dict = Depends(get_current_user),
):
    """Return current user's MFA enrollment and assurance level.

    The response includes:
    - ``aal``: Authenticator Assurance Level from the JWT (``aal1`` or ``aal2``).
    - ``amr``: Authentication Methods Reference from the JWT.
    - ``factors``: MFA factors registered on the Supabase user object.
    - ``totp_enrolled``: Whether at least one TOTP factor exists (any status).
    - ``totp_verified``: Whether at least one TOTP factor is verified.
    """
    factors_raw: list[dict[str, Any]] = current_user.get("factors", []) or []
    factors_out = [
        MFAFactorOut(
            id=f.get("id", ""),
            friendly_name=f.get("friendly_name"),
            factor_type=f.get("factor_type", "unknown"),
            status=f.get("status", "unknown"),
        )
        for f in factors_raw
    ]

    totp_factors = [f for f in factors_out if f.factor_type == "totp"]
    totp_enrolled = len(totp_factors) > 0
    totp_verified = any(f.status == "verified" for f in totp_factors)

    return MFAStatusOut(
        aal=current_user.get("aal", "aal1"),
        amr=current_user.get("amr", []),
        factors=factors_out,
        totp_enrolled=totp_enrolled,
        totp_verified=totp_verified,
    )
