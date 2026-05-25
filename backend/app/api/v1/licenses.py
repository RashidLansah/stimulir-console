"""License-mint router — issue / approve / revoke / rotate hybrie licenses.

Issuance flow
-------------

1. ``POST /api/v1/licenses`` creates a row with ``status='pending'``. Body
   captures the customer's intent (tier, inference_mode, optional
   features / max_qps / billing_id, etc.). Returns the row metadata; no
   JWT or API key is minted yet.
2. ``POST /api/v1/licenses/{id}/approve`` — admin only. Transitions the
   row to ``active``, mints the JWT, generates a fresh API key, hashes it
   with blake3, embeds the hash in the JWT claims, and returns the
   plaintext API key + JWT *exactly once*. Subsequent reads only ever
   return the hash.
3. ``POST /api/v1/licenses/{id}/rotate-key`` — same logic as approve, but
   for an already-active license: replaces the API key + JWT.
4. ``POST /api/v1/licenses/{id}/revoke`` — sets ``status='revoked'`` so
   the next heartbeat fails.
5. ``POST /api/v1/licenses/heartbeat`` — open to the internet. Looks up
   the license by JWT ``sub`` and reports its current status. Rate-limited
   per license_id.
"""
from __future__ import annotations

import hashlib
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.business_scope import authorize_business_profile_access_or_superadmin
from app.core.cache import get_redis
from app.core.config import settings
from app.core.database import get_db
from app.models.license import (
    License,
    LicenseEvent,
    LicenseEventType,
    LicenseInferenceMode,
    LicenseStatus,
)
from app.services.api_key_factory import (
    generate_api_key,
    hash_api_key,
    hash_algorithm,
)
from app.services.autumn import AutumnError, autumn_service
from app.services.autumn_customer_provisioning import (
    _extract_active_product_ids,
    _is_duplicate_attach_error,
    ensure_customer_default_plan,
)
from app.services.byok_storage import (
    delete_provider_keys,
    retrieve_provider_keys,
    store_provider_keys,
)
from app.services.license_provisioning import (
    HYBRIE_MANAGED_INFERENCE_PRODUCT_ID,
    reconcile_license_from_products,
)
from app.services.license_signing import (
    decode_unverified_claims,
    get_license_signer,
    jwt_fingerprint,
)

logger = logging.getLogger(__name__)
router = APIRouter()


_HEARTBEAT_RATE_WINDOW_S = 60  # one heartbeat per license_id per minute
_HEARTBEAT_RATE_PREFIX = "license_heartbeat_rate:"

_DEFAULT_HEARTBEAT_INTERVAL_S = 3600
_DEFAULT_HEARTBEAT_GRACE_ATTEMPTS = 3
_DEFAULT_HEARTBEAT_URL = "https://license.hybrie.io/checkin"
_MANAGED_INFERENCE_FEATURES = [
    "llm",
    "vision",
    "tts",
    "stt",
    "embeddings",
    "artifacts",
    "widgets",
    "byok",
]


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------


_KNOWN_PROVIDERS = ("openai", "anthropic", "gemini")


class LicenseCreateIn(BaseModel):
    business_profile_id: UUID
    tier: Literal["starter", "pro", "enterprise"]
    inference_mode: Literal["byo_keys", "byo_cloud", "hybrie_cloud"]
    duration_days: int = Field(30, ge=1, le=730)
    allowed_providers: list[str] | None = None
    features: list[str] = Field(default_factory=list)
    max_qps: int | None = Field(default=None, ge=1)
    grace_period_s: int = Field(default=3600, ge=60, le=86_400)
    billing_id: str | None = None
    monthly_request_quota: int | None = Field(default=None, ge=0)
    byok_overage_pct: float = Field(default=5.0, ge=0.0, le=100.0)
    free_tier_daily_requests: int = Field(default=50, ge=0)

    # hybrie_cloud-specific overrides (otherwise pulled from settings)
    cloud_endpoint: str | None = None
    rate_card_version: str | None = None
    markup_input_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    markup_output_pct: float | None = Field(default=None, ge=0.0, le=100.0)

    @model_validator(mode="after")
    def _validate_providers(self) -> "LicenseCreateIn":
        if self.inference_mode == "byo_keys":
            providers = self.allowed_providers or list(_KNOWN_PROVIDERS)
            invalid = [p for p in providers if p.lower() not in _KNOWN_PROVIDERS]
            if invalid:
                raise ValueError(
                    f"allowed_providers contains unsupported entries: {invalid!r}"
                )
            self.allowed_providers = [p.lower() for p in providers]
        else:
            if self.allowed_providers:
                raise ValueError(
                    "allowed_providers is only valid when inference_mode='byo_keys'"
                )
        return self


class LicenseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    business_profile_id: UUID
    customer_user_id: UUID
    status: str
    tier: str
    inference_mode: str
    inference_config: dict[str, Any]
    features: list[str]
    max_qps: int | None
    grace_period_s: int
    expires_at: datetime
    api_key_hash: str
    customer_billing_id: str | None
    monthly_request_quota: int | None
    byok_overage_pct: float
    free_tier_daily_requests: int
    byok_secret_arn: str | None
    created_at: datetime
    approved_at: datetime | None
    revoked_at: datetime | None
    last_used_at: datetime | None
    last_heartbeat_at: datetime | None


class LicenseSecretOut(BaseModel):
    """Returned exactly once at approve / rotate time."""

    license: LicenseOut
    api_key: str
    api_key_hash_algorithm: str
    jwt: str


class ManagedInferenceIssueIn(BaseModel):
    business_profile_id: UUID
    customer_id: str | None = None
    customer_name: str | None = None
    customer_email: str | None = None
    duration_days: int = Field(365, ge=1, le=730)
    max_qps: int | None = Field(default=20, ge=1)
    monthly_request_quota: int | None = Field(default=None, ge=0)


class ByokIn(BaseModel):
    openai: str | None = None
    anthropic: str | None = None
    gemini: str | None = None

    def as_provider_dict(self) -> dict[str, str]:
        return {
            k: v
            for k, v in {
                "openai": self.openai,
                "anthropic": self.anthropic,
                "gemini": self.gemini,
            }.items()
            if v
        }


class ByokOut(BaseModel):
    license_id: UUID
    secret_arn: str
    providers_set: list[str]


class ByokProviderMetadata(BaseModel):
    provider: str
    configured: bool
    key_hint: str | None = None
    fingerprint: str | None = None


class ByokMetadataOut(BaseModel):
    license_id: UUID
    providers: list[ByokProviderMetadata]
    has_secret: bool


class HeartbeatIn(BaseModel):
    license_jwt: str = Field(min_length=8)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _user_uuid(current_user: dict[str, Any]) -> UUID:
    raw = str(current_user.get("id") or "").strip()
    try:
        return UUID(raw)
    except Exception as exc:  # pragma: no cover - guarded by deps
        raise HTTPException(status_code=401, detail="Invalid authenticated user") from exc


def _to_out(row: License) -> LicenseOut:
    return LicenseOut(
        id=row.id,
        business_profile_id=row.business_profile_id,
        customer_user_id=row.customer_user_id,
        status=row.status,
        tier=row.tier,
        inference_mode=row.inference_mode,
        inference_config=row.inference_config or {},
        features=list(row.features or []),
        max_qps=row.max_qps,
        grace_period_s=row.grace_period_s,
        expires_at=row.expires_at,
        api_key_hash=row.api_key_hash,
        customer_billing_id=row.customer_billing_id,
        monthly_request_quota=row.monthly_request_quota,
        byok_overage_pct=row.byok_overage_pct,
        free_tier_daily_requests=row.free_tier_daily_requests,
        byok_secret_arn=row.byok_secret_arn,
        created_at=row.created_at,
        approved_at=row.approved_at,
        revoked_at=row.revoked_at,
        last_used_at=row.last_used_at,
        last_heartbeat_at=row.last_heartbeat_at,
    )


def _build_inference_config(payload: LicenseCreateIn) -> dict[str, Any]:
    if payload.inference_mode == "byo_keys":
        providers = payload.allowed_providers or list(_KNOWN_PROVIDERS)
        return {"allowed_providers": providers}
    if payload.inference_mode == "byo_cloud":
        return {}
    # hybrie_cloud — pull defaults from settings if not overridden.
    return {
        "cloud_endpoint": payload.cloud_endpoint
        or getattr(settings, "HYBRIE_CLOUD_ENDPOINT", None)
        or "https://cloud.hybrie.io",
        "routing_token": "",  # filled at approve-time so each license gets a fresh token
        "rate_card_version": payload.rate_card_version
        or getattr(settings, "HYBRIE_RATE_CARD_VERSION", None)
        or _now_utc().strftime("%Y-%m-%d"),
        "markup_input_pct": payload.markup_input_pct
        if payload.markup_input_pct is not None
        else float(getattr(settings, "HYBRIE_MARKUP_INPUT_PCT", 8.0) or 8.0),
        "markup_output_pct": payload.markup_output_pct
        if payload.markup_output_pct is not None
        else float(getattr(settings, "HYBRIE_MARKUP_OUTPUT_PCT", 12.0) or 12.0),
    }


def _build_heartbeat_block() -> dict[str, Any]:
    return {
        "enabled": True,
        "url": str(
            getattr(settings, "HYBRIE_LICENSE_HEARTBEAT_URL", None)
            or _DEFAULT_HEARTBEAT_URL
        ),
        "interval_s": int(
            getattr(settings, "HYBRIE_LICENSE_HEARTBEAT_INTERVAL_S", None)
            or _DEFAULT_HEARTBEAT_INTERVAL_S
        ),
        "grace_attempts": int(
            getattr(settings, "HYBRIE_LICENSE_HEARTBEAT_GRACE_ATTEMPTS", None)
            or _DEFAULT_HEARTBEAT_GRACE_ATTEMPTS
        ),
    }


def _build_billing_block(row: License) -> dict[str, Any]:
    return {
        "customer_billing_id": row.customer_billing_id,
        "monthly_request_quota": row.monthly_request_quota,
        "byok_overage_pct": row.byok_overage_pct,
        "free_tier_daily_requests": row.free_tier_daily_requests,
    }


def _build_claims(row: License) -> dict[str, Any]:
    nbf = int(_now_utc().timestamp())
    exp = int(row.expires_at.timestamp())
    return {
        "iss": "stimulir-console",
        "sub": str(row.id),
        "business_profile_id": str(row.business_profile_id),
        "user_id": str(row.customer_user_id),
        "exp": exp,
        "nbf": nbf,
        "grace_period_s": int(row.grace_period_s),
        "api_key_hash": row.api_key_hash,
        "features": list(row.features or []),
        "tier": row.tier,
        "max_qps": row.max_qps,
        "inference_mode": row.inference_mode,
        "inference": dict(row.inference_config or {}),
        "heartbeat": _build_heartbeat_block(),
        "billing": _build_billing_block(row),
    }


async def _record_event(
    db: AsyncSession,
    *,
    license_id: UUID,
    event_type: LicenseEventType,
    actor_user_id: UUID | None,
    payload: dict[str, Any] | None = None,
) -> None:
    db.add(
        LicenseEvent(
            license_id=license_id,
            event_type=event_type.value,
            actor_user_id=actor_user_id,
            payload=payload or {},
        )
    )


def _require_superadmin(current_user: dict[str, Any]) -> None:
    if not bool(current_user.get("is_superadmin")):
        raise HTTPException(
            status_code=403,
            detail="Admin access required",
        )


def _raise_autumn_error(exc: AutumnError) -> None:
    detail = exc.details if isinstance(exc.details, dict) else {"message": exc.message}
    raise HTTPException(status_code=exc.status_code, detail=detail) from exc


def _managed_inference_config_for(
    row: License,
    payload: ManagedInferenceIssueIn,
) -> dict[str, Any]:
    tier = str(row.tier or "starter")
    if tier not in {"starter", "pro", "enterprise"}:
        tier = "starter"

    config_payload = LicenseCreateIn(
        business_profile_id=row.business_profile_id,
        tier=tier,  # type: ignore[arg-type]
        inference_mode="hybrie_cloud",
        duration_days=payload.duration_days,
        features=list(row.features or _MANAGED_INFERENCE_FEATURES),
        max_qps=payload.max_qps,
        billing_id=payload.customer_id,
        monthly_request_quota=payload.monthly_request_quota,
    )
    return _build_inference_config(config_payload)


async def _ensure_managed_inference_license(
    db: AsyncSession,
    *,
    payload: ManagedInferenceIssueIn,
) -> tuple[License, str]:
    customer_id = (payload.customer_id or str(payload.business_profile_id)).strip()
    if not customer_id:
        raise HTTPException(status_code=400, detail="customer_id is required")

    try:
        customer = await ensure_customer_default_plan(
            customer_id=customer_id,
            customer_name=payload.customer_name,
            customer_email=payload.customer_email,
        )
    except AutumnError as exc:
        _raise_autumn_error(exc)

    active_product_ids = set(_extract_active_product_ids(customer))
    if HYBRIE_MANAGED_INFERENCE_PRODUCT_ID not in active_product_ids:
        try:
            await autumn_service.attach(
                {
                    "customer_id": customer_id,
                    "product_id": HYBRIE_MANAGED_INFERENCE_PRODUCT_ID,
                }
            )
        except AutumnError as exc:
            if not _is_duplicate_attach_error(exc):
                _raise_autumn_error(exc)

    result = await reconcile_license_from_products(
        db,
        business_profile_id=payload.business_profile_id,
        active_product_ids=[HYBRIE_MANAGED_INFERENCE_PRODUCT_ID],
    )
    if result.action == "skipped_no_owner":
        await db.rollback()
        raise HTTPException(
            status_code=409,
            detail="No business owner found; add an owner before enabling Managed Inference",
        )

    license_result = await db.execute(
        select(License)
        .where(
            License.business_profile_id == payload.business_profile_id,
            License.status == LicenseStatus.ACTIVE.value,
        )
        .order_by(License.created_at.desc())
        .limit(1)
    )
    row = license_result.scalar_one_or_none()
    if row is None:
        await db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Managed Inference product attached but no active license was created",
        )

    row.inference_mode = LicenseInferenceMode.HYBRIE_CLOUD.value
    row.inference_config = _managed_inference_config_for(row, payload)
    row.features = list(dict.fromkeys([*list(row.features or []), *_MANAGED_INFERENCE_FEATURES]))
    row.max_qps = payload.max_qps
    row.monthly_request_quota = payload.monthly_request_quota
    row.customer_billing_id = customer_id
    if row.expires_at <= _now_utc():
        row.expires_at = _now_utc() + timedelta(days=payload.duration_days)

    return row, result.action


def _provider_key_metadata(provider_keys: dict[str, str]) -> list[ByokProviderMetadata]:
    rows: list[ByokProviderMetadata] = []
    for provider, key in sorted(provider_keys.items()):
        raw = str(key or "")
        fingerprint = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16] if raw else None
        rows.append(
            ByokProviderMetadata(
                provider=provider,
                configured=bool(raw),
                key_hint=f"...{raw[-4:]}" if len(raw) >= 4 else None,
                fingerprint=fingerprint,
            )
        )
    return rows


async def _get_license_for_user(
    db: AsyncSession,
    license_id: UUID,
    current_user: dict[str, Any],
) -> License:
    result = await db.execute(select(License).where(License.id == license_id))
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="License not found")

    if bool(current_user.get("is_superadmin")):
        return row

    # Otherwise the caller must have access to the license's business profile.
    await authorize_business_profile_access_or_superadmin(
        db=db,
        business_profile_id=row.business_profile_id,
        current_user=current_user,
    )
    return row


# ---------------------------------------------------------------------------
# CRUD endpoints
# ---------------------------------------------------------------------------


@router.post(
    "/licenses",
    response_model=LicenseOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_license(
    payload: LicenseCreateIn,
    db: AsyncSession = Depends(get_db),
    current_user: dict[str, Any] = Depends(deps.get_current_user),
) -> LicenseOut:
    # Caller must have access to the BusinessProfile.
    await authorize_business_profile_access_or_superadmin(
        db=db,
        business_profile_id=payload.business_profile_id,
        current_user=current_user,
    )

    expires_at = _now_utc() + timedelta(days=payload.duration_days)
    inference_cfg = _build_inference_config(payload)

    row = License(
        business_profile_id=payload.business_profile_id,
        customer_user_id=_user_uuid(current_user),
        jwt="",
        api_key_hash="",
        status=LicenseStatus.PENDING.value,
        inference_mode=payload.inference_mode,
        inference_config=inference_cfg,
        features=list(payload.features or []),
        tier=payload.tier,
        max_qps=payload.max_qps,
        grace_period_s=payload.grace_period_s,
        expires_at=expires_at,
        customer_billing_id=payload.billing_id,
        monthly_request_quota=payload.monthly_request_quota,
        byok_overage_pct=payload.byok_overage_pct,
        free_tier_daily_requests=payload.free_tier_daily_requests,
    )
    db.add(row)
    await db.flush()

    await _record_event(
        db,
        license_id=row.id,
        event_type=LicenseEventType.REQUESTED,
        actor_user_id=_user_uuid(current_user),
        payload={
            "tier": payload.tier,
            "inference_mode": payload.inference_mode,
            "duration_days": payload.duration_days,
        },
    )
    await db.commit()
    await db.refresh(row)
    return _to_out(row)


@router.get("/licenses", response_model=list[LicenseOut])
async def list_licenses(
    business_profile_id: UUID | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: dict[str, Any] = Depends(deps.get_current_user),
) -> list[LicenseOut]:
    stmt = select(License).order_by(License.created_at.desc())
    if business_profile_id is not None:
        await authorize_business_profile_access_or_superadmin(
            db=db,
            business_profile_id=business_profile_id,
            current_user=current_user,
        )
        stmt = stmt.where(License.business_profile_id == business_profile_id)
    elif not bool(current_user.get("is_superadmin")):
        # Non-admins must scope to a BP they belong to. Empty-scope scan would
        # leak across tenants.
        raise HTTPException(
            status_code=400,
            detail="business_profile_id is required",
        )

    result = await db.execute(stmt)
    return [_to_out(r) for r in result.scalars().all()]


@router.post(
    "/licenses/admin/managed-inference/enable",
    response_model=LicenseOut,
)
async def admin_enable_managed_inference_license(
    payload: ManagedInferenceIssueIn,
    db: AsyncSession = Depends(get_db),
    current_user: dict[str, Any] = Depends(deps.get_current_user),
) -> LicenseOut:
    """Attach the MI product and reconcile a hybrie_cloud license only."""
    _require_superadmin(current_user)
    row, _action = await _ensure_managed_inference_license(db, payload=payload)
    await db.commit()
    await db.refresh(row)
    return _to_out(row)


@router.get("/licenses/{license_id}", response_model=LicenseOut)
async def get_license(
    license_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict[str, Any] = Depends(deps.get_current_user),
) -> LicenseOut:
    row = await _get_license_for_user(db, license_id, current_user)
    return _to_out(row)


# ---------------------------------------------------------------------------
# Approval / rotation / revocation
# ---------------------------------------------------------------------------


def _mint_token_for(row: License) -> tuple[str, str, str]:
    """Generate a new api_key, hash, and signed JWT for ``row``.

    Mutates ``row.api_key_hash`` so the JWT and DB stay in lock-step.
    Returns ``(plaintext_api_key, api_key_hash, jwt_string)``.
    """
    api_key = generate_api_key()
    api_key_hash = hash_api_key(api_key)
    row.api_key_hash = api_key_hash
    claims = _build_claims(row)
    jwt = get_license_signer().sign(claims)
    return api_key, api_key_hash, jwt


@router.post(
    "/licenses/{license_id}/approve",
    response_model=LicenseSecretOut,
)
async def approve_license(
    license_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict[str, Any] = Depends(deps.get_current_user),
) -> LicenseSecretOut:
    _require_superadmin(current_user)

    result = await db.execute(select(License).where(License.id == license_id))
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="License not found")
    if row.status != LicenseStatus.PENDING.value:
        raise HTTPException(
            status_code=409,
            detail=f"License is in status={row.status!r}; only 'pending' can be approved",
        )

    if row.expires_at <= _now_utc():
        # Auto-extend by the duration originally asked for; pending rows
        # might sit in the queue past the requested expiry while billing
        # confirms.
        row.expires_at = _now_utc() + timedelta(days=30)

    api_key, api_key_hash, jwt = _mint_token_for(row)
    row.jwt = jwt
    row.status = LicenseStatus.ACTIVE.value
    row.approved_at = _now_utc()

    await _record_event(
        db,
        license_id=row.id,
        event_type=LicenseEventType.APPROVED,
        actor_user_id=_user_uuid(current_user),
        payload={
            "jwt_fingerprint": jwt_fingerprint(jwt),
            "api_key_hash_algorithm": hash_algorithm(),
        },
    )

    await db.commit()
    await db.refresh(row)
    return LicenseSecretOut(
        license=_to_out(row),
        api_key=api_key,
        api_key_hash_algorithm=hash_algorithm(),
        jwt=jwt,
    )


@router.post("/licenses/{license_id}/revoke", response_model=LicenseOut)
async def revoke_license(
    license_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict[str, Any] = Depends(deps.get_current_user),
) -> LicenseOut:
    row = await _get_license_for_user(db, license_id, current_user)
    if row.status == LicenseStatus.REVOKED.value:
        return _to_out(row)

    row.status = LicenseStatus.REVOKED.value
    row.revoked_at = _now_utc()

    await _record_event(
        db,
        license_id=row.id,
        event_type=LicenseEventType.REVOKED,
        actor_user_id=_user_uuid(current_user),
    )
    await db.commit()
    await db.refresh(row)
    return _to_out(row)


@router.post(
    "/licenses/{license_id}/rotate-key",
    response_model=LicenseSecretOut,
)
async def rotate_key(
    license_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict[str, Any] = Depends(deps.get_current_user),
) -> LicenseSecretOut:
    row = await _get_license_for_user(db, license_id, current_user)
    if row.status not in (LicenseStatus.ACTIVE.value, LicenseStatus.PENDING.value):
        raise HTTPException(
            status_code=409,
            detail=f"License is in status={row.status!r}; cannot rotate",
        )

    api_key, _api_key_hash, jwt = _mint_token_for(row)
    row.jwt = jwt
    row.status = LicenseStatus.ACTIVE.value
    if row.approved_at is None:
        row.approved_at = _now_utc()

    await _record_event(
        db,
        license_id=row.id,
        event_type=LicenseEventType.ROTATED,
        actor_user_id=_user_uuid(current_user),
        payload={"jwt_fingerprint": jwt_fingerprint(jwt)},
    )
    await db.commit()
    await db.refresh(row)
    return LicenseSecretOut(
        license=_to_out(row),
        api_key=api_key,
        api_key_hash_algorithm=hash_algorithm(),
        jwt=jwt,
    )


# ---------------------------------------------------------------------------
# BYOK
# ---------------------------------------------------------------------------


@router.post("/licenses/{license_id}/byok", response_model=ByokOut)
async def store_byok_keys(
    license_id: UUID,
    payload: ByokIn,
    db: AsyncSession = Depends(get_db),
    current_user: dict[str, Any] = Depends(deps.get_current_user),
) -> ByokOut:
    row = await _get_license_for_user(db, license_id, current_user)
    if row.inference_mode != LicenseInferenceMode.BYO_KEYS.value:
        raise HTTPException(
            status_code=409,
            detail="BYOK is only valid for inference_mode='byo_keys'",
        )

    provider_keys = payload.as_provider_dict()
    if not provider_keys:
        raise HTTPException(
            status_code=400,
            detail="At least one provider key is required",
        )

    new_arn = store_provider_keys(
        license_id=str(row.id),
        provider_keys=provider_keys,
        existing_arn=row.byok_secret_arn,
    )
    row.byok_secret_arn = new_arn

    await _record_event(
        db,
        license_id=row.id,
        event_type=LicenseEventType.BYOK_STORED,
        actor_user_id=_user_uuid(current_user),
        payload={"providers": sorted(provider_keys.keys())},
    )
    await db.commit()
    await db.refresh(row)

    return ByokOut(
        license_id=row.id,
        secret_arn=new_arn,
        providers_set=sorted(provider_keys.keys()),
    )


@router.get("/licenses/{license_id}/byok", response_model=ByokMetadataOut)
async def get_byok_keys_metadata(
    license_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict[str, Any] = Depends(deps.get_current_user),
) -> ByokMetadataOut:
    row = await _get_license_for_user(db, license_id, current_user)
    if row.inference_mode != LicenseInferenceMode.BYO_KEYS.value:
        raise HTTPException(
            status_code=409,
            detail="BYOK is only valid for inference_mode='byo_keys'",
        )

    provider_keys = retrieve_provider_keys(str(row.id), row.byok_secret_arn)
    return ByokMetadataOut(
        license_id=row.id,
        providers=_provider_key_metadata(provider_keys),
        has_secret=bool(row.byok_secret_arn),
    )


@router.delete("/licenses/{license_id}/byok/{provider}", response_model=ByokMetadataOut)
async def delete_byok_provider_key(
    license_id: UUID,
    provider: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict[str, Any] = Depends(deps.get_current_user),
) -> ByokMetadataOut:
    row = await _get_license_for_user(db, license_id, current_user)
    if row.inference_mode != LicenseInferenceMode.BYO_KEYS.value:
        raise HTTPException(
            status_code=409,
            detail="BYOK is only valid for inference_mode='byo_keys'",
        )

    normalized_provider = str(provider or "").strip().lower()
    if normalized_provider not in _KNOWN_PROVIDERS:
        raise HTTPException(status_code=404, detail="Provider not found")

    provider_keys = retrieve_provider_keys(str(row.id), row.byok_secret_arn)
    if normalized_provider not in provider_keys:
        raise HTTPException(status_code=404, detail="Provider not found")

    provider_keys.pop(normalized_provider, None)
    if provider_keys:
        row.byok_secret_arn = store_provider_keys(
            license_id=str(row.id),
            provider_keys=provider_keys,
            existing_arn=None,
        )
    else:
        delete_provider_keys(row.byok_secret_arn)
        row.byok_secret_arn = None

    await _record_event(
        db,
        license_id=row.id,
        event_type=LicenseEventType.BYOK_DELETED,
        actor_user_id=_user_uuid(current_user),
        payload={"provider": normalized_provider},
    )
    await db.commit()
    await db.refresh(row)

    return ByokMetadataOut(
        license_id=row.id,
        providers=_provider_key_metadata(provider_keys),
        has_secret=bool(row.byok_secret_arn),
    )


# ---------------------------------------------------------------------------
# Heartbeat (public)
# ---------------------------------------------------------------------------


async def _check_and_record_rate_limit(license_id: str) -> bool:
    """Return True if the heartbeat is within the per-license rate.

    Uses Redis ``SET NX EX`` when available so the limit is shared across
    workers; falls back to a no-op (allow) if Redis is offline so we don't
    accidentally lock customers out during an infra blip.
    """
    key = f"{_HEARTBEAT_RATE_PREFIX}{license_id}"
    redis = await get_redis()
    if redis is None:
        return True
    try:
        # `set` returns True on success (key did not exist), None/False if
        # it already existed.
        result = await redis.set(
            name=key,
            value=str(int(time.time())),
            nx=True,
            ex=_HEARTBEAT_RATE_WINDOW_S,
        )
        return bool(result)
    except Exception:
        logger.debug("heartbeat rate-limit redis check failed", exc_info=True)
        return True


@router.post("/licenses/heartbeat")
async def license_heartbeat(
    payload: HeartbeatIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Public endpoint — deployed hybrie runtimes check in here.

    On any failure we deliberately return a bare 401 (no body) so a probe
    cannot use the response to enumerate license states.
    """
    token = payload.license_jwt.strip()
    fingerprint = jwt_fingerprint(token)
    claims = decode_unverified_claims(token)
    sub = str(claims.get("sub") or "").strip()

    if not sub:
        logger.info(
            "heartbeat denied: malformed JWT fingerprint=%s ip=%s",
            fingerprint,
            request.client.host if request.client else "?",
        )
        raise HTTPException(status_code=401)

    # Rate-limit before doing the DB lookup so a flooder pays at most one
    # query per minute per license_id.
    if not await _check_and_record_rate_limit(sub):
        # Treat over-rate as 401 (don't tell the caller) but log it.
        logger.info(
            "heartbeat rate-limited license_id=%s fingerprint=%s",
            sub,
            fingerprint,
        )
        raise HTTPException(status_code=401)

    try:
        license_uuid = UUID(sub)
    except Exception:
        logger.info(
            "heartbeat denied: sub is not a UUID fingerprint=%s claims=%s",
            fingerprint,
            claims,
        )
        raise HTTPException(status_code=401)

    result = await db.execute(select(License).where(License.id == license_uuid))
    row = result.scalar_one_or_none()
    if row is None:
        logger.info(
            "heartbeat denied: license not found license_id=%s claims=%s",
            sub,
            claims,
        )
        raise HTTPException(status_code=401)

    # The deployed runtime presents back the JWT we issued. If they don't
    # match (maybe an old token after a rotate-key), reject — they need to
    # pull the new credentials.
    if row.jwt != token:
        logger.info(
            "heartbeat denied: jwt mismatch license_id=%s fingerprint=%s",
            sub,
            fingerprint,
        )
        raise HTTPException(status_code=401)

    now = _now_utc()
    if row.status != LicenseStatus.ACTIVE.value:
        logger.info(
            "heartbeat denied: status=%s license_id=%s",
            row.status,
            sub,
        )
        raise HTTPException(status_code=401)
    if row.expires_at <= now:
        # Auto-expire so the next admin queue surfaces this clearly.
        row.status = LicenseStatus.EXPIRED.value
        await _record_event(
            db,
            license_id=row.id,
            event_type=LicenseEventType.DENIED,
            actor_user_id=None,
            payload={"reason": "expired"},
        )
        await db.commit()
        logger.info("heartbeat denied: expired license_id=%s", sub)
        raise HTTPException(status_code=401)

    row.last_heartbeat_at = now
    row.last_used_at = now
    await _record_event(
        db,
        license_id=row.id,
        event_type=LicenseEventType.HEARTBEAT,
        actor_user_id=None,
        payload={"fingerprint": fingerprint},
    )
    await db.commit()

    return {"status": "ok", "license_id": str(row.id)}
