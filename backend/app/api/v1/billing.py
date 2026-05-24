from __future__ import annotations

import math
from typing import Any
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from datetime import datetime, timezone

from app.api import deps
from app.core.database import get_db
from app.models.engineering_compute import UsageEvent
from app.models.license import License
from app.models.task import BusinessProfile
from app.models.user import ProfileMember, UserRole
from app.models.user import User
from app.services import hybrie_meter
from app.services.autumn import AutumnError, autumn_service
from app.services.autumn_customer_provisioning import (
    DEFAULT_FREE_PRODUCT_ID,
    _extract_active_product_ids,
    ensure_customer_default_plan,
)
from app.services.autumn_webhook_verifier import (
    WebhookVerificationError,
    verify_and_parse,
)
from app.services.license_provisioning import reconcile_license_from_products
from app.services.posthog_client import get_posthog_client, identify_context, new_context

import logging

logger = logging.getLogger(__name__)
router = APIRouter()


class BillingOption(BaseModel):
    feature_id: str = Field(..., min_length=1)
    quantity: int = Field(..., gt=0)


class BillingCheckoutRequest(BaseModel):
    product_id: str = Field(..., min_length=1)
    product_ids: list[str] = Field(default_factory=list)
    success_url: str | None = None
    options: list[BillingOption] = Field(default_factory=list)
    business_profile_id: str | None = None


class BillingAttachRequest(BaseModel):
    product_id: str = Field(..., min_length=1)
    product_ids: list[str] = Field(default_factory=list)
    options: list[BillingOption] = Field(default_factory=list)
    business_profile_id: str | None = None


class BillingCancelRequest(BaseModel):
    product_id: str = Field(..., min_length=1)
    cancel_immediately: bool = False
    business_profile_id: str | None = None


class BillingProductsResponse(BaseModel):
    products: list[dict[str, Any]] = Field(default_factory=list)


class BillingCustomerResponse(BaseModel):
    customer_id: str
    customer: dict[str, Any] = Field(default_factory=dict)


class BillingActionResponse(BaseModel):
    url: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class BillingPortalRequest(BaseModel):
    return_url: str | None = None
    business_profile_id: str | None = None


class BillingPortalResponse(BaseModel):
    customer_id: str
    url: str


class BillingAdminCustomerResponse(BaseModel):
    customer_id: str
    has_customer: bool = False
    customer: dict[str, Any] = Field(default_factory=dict)
    products: list[dict[str, Any]] = Field(default_factory=list)


class BillingAdminCustomerEventsResponse(BaseModel):
    customer_id: str
    feature_ids: list[str] = Field(default_factory=list)
    events: list[dict[str, Any]] = Field(default_factory=list)
    total: int | None = None
    limit: int = 50
    offset: int = 0


class BillingUsageMetric(BaseModel):
    value: int | float | str | None = None
    unlimited: bool = False
    used: int | float | None = None
    limit: int | float | str | None = None
    remaining: int | float | str | None = None


class BillingAdminUsageTelemetryEntry(BaseModel):
    scope: str
    subject_id: str
    customer_id: str
    name: str | None = None
    email: str | None = None
    role: str | None = None
    has_customer: bool = False
    active_products: list[str] = Field(default_factory=list)
    features: dict[str, BillingUsageMetric] = Field(default_factory=dict)
    event_count: int = 0
    event_total: int | None = None


class BillingAdminUsageTelemetryResponse(BaseModel):
    business_profile_id: str
    business_name: str
    feature_ids: list[str] = Field(default_factory=list)
    business: BillingAdminUsageTelemetryEntry
    members: list[BillingAdminUsageTelemetryEntry] = Field(default_factory=list)


class BillingAdminPortalRequest(BaseModel):
    return_url: str | None = None


class BillingAdminPortalResponse(BaseModel):
    customer_id: str
    url: str


# ── Hybrie snapshot ────────────────────────────────────────────────────────

class HybrieSnapshotMtdByMode(BaseModel):
    mode: str
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_pence: int = 0


class HybrieSnapshotMtdByProvider(BaseModel):
    provider: str
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_pence: int = 0


class HybrieSnapshotDailyPoint(BaseModel):
    """One day of MTD usage. The frontend renders these as the x-axis of the
    "Usage over time" chart. Days with no usage are NOT included — the
    chart-rendering layer fills in zero gaps when it has the full date
    range (period_start/period_end on the parent payload).
    """
    date: str  # ISO-8601 date (YYYY-MM-DD)
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_pence: int = 0


class HybrieSnapshotAdapterCoverage(BaseModel):
    """Distribution of MI requests across the public size buckets
    (``hybrie-small`` / ``-mid`` / ``-large`` / ``-vision``). Surfaces in
    the "Adapter coverage" KPI tile so operators see the mix their
    workspace is actually using — the dominant tier appears as the
    headline value, the rest as a sub-line.

    Percentages are out of ``total_mi_requests`` (not out of all
    requests) so BYOK traffic doesn't dilute the MI mix.

    Computed by stripping any vendor-native upstream names back to the
    customer-visible bucket via the rate-card model dimension on
    usage_events (already populated by ``_handle_mi`` to keep billing
    consistent — see ``inference_proxy._MI_SIZE_BUCKET_TO_UPSTREAM_MODEL``).
    """
    total_mi_requests: int = 0
    small_pct: float = 0.0
    mid_pct: float = 0.0
    large_pct: float = 0.0
    vision_pct: float = 0.0
    dominant_tier: str | None = None  # "small" | "mid" | "large" | "vision" | None


class HybrieSnapshotMtd(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    voice_minutes: float = 0.0
    cost_pence: int = 0
    cost_gbp: float = 0.0
    requests: int = 0
    by_mode: list[HybrieSnapshotMtdByMode] = Field(default_factory=list)
    by_provider: list[HybrieSnapshotMtdByProvider] = Field(default_factory=list)
    daily: list[HybrieSnapshotDailyPoint] = Field(default_factory=list)
    adapter_coverage: HybrieSnapshotAdapterCoverage = Field(
        default_factory=HybrieSnapshotAdapterCoverage
    )


class HybrieSnapshotLicense(BaseModel):
    id: str
    tier: str
    inference_mode: str
    monthly_request_quota: int | None = None
    byok_overage_pct: float = 0.0
    free_tier_daily_requests: int = 0
    mtd_request_count: int = 0
    quota_used_pct: float | None = None


class HybrieSnapshotResponse(BaseModel):
    customer_id: str
    period_start: str
    period_end: str
    mtd: HybrieSnapshotMtd = Field(default_factory=HybrieSnapshotMtd)
    license: HybrieSnapshotLicense | None = None
    autumn_events: list[dict[str, Any]] = Field(default_factory=list)
    unmetered_event_count: int = 0


# Mapping from model string (stored on usage_events) → adapter-coverage
# bucket. Keys mirror ``inference_proxy._MI_SIZE_BUCKET_TO_UPSTREAM_MODEL``
# AND the canonical upstream names that arrive via the
# upstream-native-passthrough branch in ``_derive_provider``.
#
# A "tier" here is the public MI customer-visible bucket. Anything we
# don't recognise falls into the ``mid`` tier (matches the rate-card
# fallback in ``_DEFAULT_MODEL_FOR_PROVIDER``).
_MODEL_TO_ADAPTER_TIER: dict[str, str] = {
    # Customer-visible MI size buckets — written when customers send these
    # directly via /api/v1/inference.
    "hybrie-small": "small",
    "hybrie-mid": "mid",
    "hybrie-large": "large",
    "hybrie-vision": "vision",
    # Upstream-native pass-through names (workspace chat sends these via
    # Pi → HybrIE → cloud upstream = our MI proxy).
    "Qwen/Qwen3-4B-Instruct-2507": "small",
    "MiniMaxAI/MiniMax-M2.5": "mid",
    "Qwen/Qwen2.5-VL-72B-Instruct": "vision",
}


def _adapter_tier_for_model(model: str | None) -> str:
    """Best-effort: which adapter tier does ``model`` represent?

    Lookup order:
      1. Exact match (covers ``hybrie-mid`` AND ``MiniMaxAI/MiniMax-M2.5``).
      2. Lowercased exact match (covers a casing drift in stored rows).
      3. Default: ``mid`` (matches the rate-card fallback so the headline
         tier we surface won't disagree with what we billed).
    """
    if not model:
        return "mid"
    if model in _MODEL_TO_ADAPTER_TIER:
        return _MODEL_TO_ADAPTER_TIER[model]
    lowered = model.lower()
    for known_model, tier in _MODEL_TO_ADAPTER_TIER.items():
        if known_model.lower() == lowered:
            return tier
    return "mid"


def _compute_adapter_coverage(
    mi_model_rows: list[Any],
) -> HybrieSnapshotAdapterCoverage:
    """Aggregate MI request counts by tier and return percentages.

    Args:
        mi_model_rows: Sequence of row-like objects with ``model`` (str)
            and ``requests`` (int) attributes — the result of the
            ``GROUP BY usage_events.model WHERE mode='mi'`` query above.

    Returns:
        Coverage with per-tier percentages summing to 100 (rounded to one
        decimal place), ``total_mi_requests``, and a ``dominant_tier``
        label (the highest-share tier, or ``None`` if there's no MI
        traffic this period).
    """
    tier_counts: dict[str, int] = {"small": 0, "mid": 0, "large": 0, "vision": 0}
    total = 0
    for row in mi_model_rows:
        model = getattr(row, "model", None)
        requests = int(getattr(row, "requests", 0) or 0)
        if requests <= 0:
            continue
        tier = _adapter_tier_for_model(model)
        tier_counts[tier] = tier_counts.get(tier, 0) + requests
        total += requests

    if total == 0:
        # No MI usage this period — return an empty coverage rather than
        # a divide-by-zero or a 25/25/25/25 default.
        return HybrieSnapshotAdapterCoverage()

    def pct(n: int) -> float:
        return round(n * 100.0 / total, 1)

    return HybrieSnapshotAdapterCoverage(
        total_mi_requests=total,
        small_pct=pct(tier_counts["small"]),
        mid_pct=pct(tier_counts["mid"]),
        large_pct=pct(tier_counts["large"]),
        vision_pct=pct(tier_counts["vision"]),
        dominant_tier=max(tier_counts, key=tier_counts.get) if total else None,
    )


class BillingAdminCreateCustomerRequest(BaseModel):
    name: str | None = None
    email: str | None = None
    fingerprint: str | None = None


class BillingAdminCreateCustomerResponse(BillingAdminCustomerResponse):
    created: bool = False


def _get_customer_data(current_user: dict[str, Any]) -> dict[str, str]:
    metadata = current_user.get("metadata") or {}
    full_name = metadata.get("full_name") or metadata.get("name")
    email = current_user.get("email")

    return _normalize_customer_data(name=full_name, email=email)


def _normalize_customer_data(*, name: str | None = None, email: str | None = None) -> dict[str, str]:
    out: dict[str, str] = {}
    if isinstance(name, str) and name.strip():
        out["name"] = name.strip()
    if isinstance(email, str) and email.strip():
        out["email"] = email.strip()
    return out


def _merge_customer_data(base: dict[str, str], overrides: dict[str, str]) -> dict[str, str]:
    merged: dict[str, str] = {}
    if "name" in base:
        merged["name"] = base["name"]
    if "email" in base:
        merged["email"] = base["email"]
    if "name" in overrides:
        merged["name"] = overrides["name"]
    if "email" in overrides:
        merged["email"] = overrides["email"]
    return merged


def _has_nonempty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _should_sync_customer_profile(customer: dict[str, Any], desired: dict[str, str]) -> bool:
    if not desired:
        return False
    if _has_nonempty_text(desired.get("name")) and not _has_nonempty_text(customer.get("name")):
        return True
    if _has_nonempty_text(desired.get("email")) and not _has_nonempty_text(customer.get("email")):
        return True
    return False


async def _resolve_db_user(current_user: dict[str, Any], db: AsyncSession) -> User | None:
    raw_user_id = str(current_user.get("id") or "").strip()
    db_user: User | None = None

    if raw_user_id:
        try:
            user_id = uuid.UUID(raw_user_id)
            result = await db.execute(select(User).where(User.id == user_id))
            db_user = result.scalar_one_or_none()
        except Exception:
            db_user = None

    if db_user is None:
        email = str(current_user.get("email") or "").strip().lower()
        if email:
            result = await db.execute(select(User).where(func.lower(User.email) == email))
            db_user = result.scalar_one_or_none()

    return db_user


async def _resolve_profile_owner_email(*, db: AsyncSession, profile_id: uuid.UUID) -> str | None:
    result = await db.execute(
        select(User.email)
        .join(ProfileMember, ProfileMember.user_id == User.id)
        .where(
            ProfileMember.profile_id == profile_id,
            ProfileMember.role == UserRole.OWNER.value,
        )
        .order_by(ProfileMember.joined_at.asc())
        .limit(1)
    )
    owner_email = result.scalar_one_or_none()
    if isinstance(owner_email, str) and owner_email.strip():
        return owner_email.strip()
    return None


async def _resolve_profile_customer_data(
    *,
    db: AsyncSession,
    profile: BusinessProfile,
    fallback_email: str | None = None,
) -> dict[str, str]:
    profile_id = getattr(profile, "id", None)
    owner_email: str | None = None
    if isinstance(profile_id, uuid.UUID):
        owner_email = await _resolve_profile_owner_email(db=db, profile_id=profile_id)
    return _normalize_customer_data(
        name=getattr(profile, "name", None),
        email=owner_email or fallback_email,
    )


async def _resolve_customer_data_for_customer_id(
    *,
    db: AsyncSession,
    customer_id: str,
    fallback_email: str | None = None,
) -> dict[str, str]:
    safe_customer_id = str(customer_id or "").strip()
    if not safe_customer_id:
        return _normalize_customer_data(email=fallback_email)
    try:
        profile_uuid = uuid.UUID(safe_customer_id)
    except Exception:
        return _normalize_customer_data(email=fallback_email)

    profile = (
        await db.execute(select(BusinessProfile).where(BusinessProfile.id == profile_uuid))
    ).scalar_one_or_none()
    if not profile:
        return _normalize_customer_data(email=fallback_email)
    return await _resolve_profile_customer_data(
        db=db,
        profile=profile,
        fallback_email=fallback_email,
    )


async def _resolve_customer_id_for_profile(
    *,
    db: AsyncSession,
    current_user: dict[str, Any],
    business_profile_id: str,
    require_manage_role: bool,
) -> tuple[str, dict[str, str]]:
    raw_profile_id = str(business_profile_id or "").strip()
    if not raw_profile_id:
        raise HTTPException(status_code=400, detail="business_profile_id is required")
    try:
        profile_uuid = uuid.UUID(raw_profile_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid business_profile_id")

    profile = (
        await db.execute(select(BusinessProfile).where(BusinessProfile.id == profile_uuid))
    ).scalar_one_or_none()
    if not profile:
        raise HTTPException(status_code=404, detail="Business profile not found")

    db_user = await _resolve_db_user(current_user, db)
    if not db_user:
        raise HTTPException(status_code=401, detail="Authenticated user not found")

    is_superadmin = bool(getattr(db_user, "is_superadmin", False))
    if not is_superadmin:
        membership = (
            await db.execute(
                select(ProfileMember).where(
                    ProfileMember.profile_id == profile_uuid,
                    ProfileMember.user_id == db_user.id,
                )
            )
        ).scalar_one_or_none()
        if not membership:
            raise HTTPException(status_code=403, detail="Not a member of this business profile")

        if require_manage_role and membership.role not in {UserRole.OWNER.value, UserRole.ACCOUNTANT.value}:
            raise HTTPException(
                status_code=403,
                detail="Billing changes require owner or accountant role",
            )

    # Organization-scoped billing customer: one customer per business profile.
    user_customer_data = _get_customer_data(current_user)
    profile_customer_data = await _resolve_profile_customer_data(
        db=db,
        profile=profile,
        fallback_email=user_customer_data.get("email"),
    )
    customer_data = profile_customer_data or user_customer_data
    return str(profile_uuid), customer_data


async def _resolve_customer_context(
    *,
    current_user: dict[str, Any],
    db: AsyncSession,
    business_profile_id: str | None,
    require_manage_role: bool,
) -> tuple[str, dict[str, str]]:
    if not business_profile_id:
        raise HTTPException(
            status_code=400,
            detail="business_profile_id is required for organization-scoped billing",
        )
    return await _resolve_customer_id_for_profile(
        db=db,
        current_user=current_user,
        business_profile_id=business_profile_id,
        require_manage_role=require_manage_role,
    )


def _normalize_product_ids(primary_product_id: str, extra_product_ids: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for raw in [primary_product_id, *extra_product_ids]:
        product_id = str(raw or "").strip()
        if not product_id:
            continue
        key = product_id.lower()
        if key in seen:
            continue
        seen.add(key)
        ordered.append(product_id)
    return ordered


def _normalize_feature_ids(feature_ids: list[str] | None) -> list[str]:
    parsed = [
        item.strip()
        for item in (feature_ids or [])
        if isinstance(item, str) and item.strip()
    ]
    return parsed or ["credits", "tasks_per_agent"]


def _is_unlimited_value(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return isinstance(value, float) and math.isinf(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        return lowered in {"inf", "infinity", "unlimited", "∞"}
    return False


def _normalize_usage_value(value: Any) -> int | float | str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        if value.is_integer():
            return int(value)
        return value
    if isinstance(value, str):
        trimmed = value.strip()
        if not trimmed:
            return None
        parsed_int = None
        try:
            parsed_int = int(trimmed)
        except ValueError:
            parsed_int = None
        if parsed_int is not None:
            return parsed_int

        parsed_float = None
        try:
            parsed_float = float(trimmed)
        except ValueError:
            parsed_float = None
        if parsed_float is not None and not (math.isnan(parsed_float) or math.isinf(parsed_float)):
            if parsed_float.is_integer():
                return int(parsed_float)
            return parsed_float
        return trimmed
    return str(value)


def _format_metric_part(value: int | float | str | None) -> str:
    if value is None:
        return "—"
    if isinstance(value, str):
        return value
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _extract_usage_metric(
    customer: dict[str, Any],
    feature_id: str,
    *,
    event_usage: int | float | None = None,
) -> BillingUsageMetric:
    features = customer.get("features")
    if not isinstance(features, dict):
        return BillingUsageMetric(value=None, unlimited=False, used=None, limit=None, remaining=None)

    raw = features.get(feature_id)
    if raw is None:
        return BillingUsageMetric(value=None, unlimited=False, used=None, limit=None, remaining=None)

    if isinstance(raw, dict):
        unlimited = bool(raw.get("unlimited") is True)
        limit_candidate = (
            raw.get("included_usage")
            if raw.get("included_usage") is not None
            else raw.get("limit")
        )
        if _is_unlimited_value(limit_candidate):
            unlimited = True

        used_raw = _normalize_usage_value(raw.get("usage"))
        if isinstance(event_usage, (int, float)) and event_usage > 0 and (
            used_raw is None or used_raw == 0
        ):
            used_raw = int(event_usage) if float(event_usage).is_integer() else float(event_usage)

        limit_raw = "∞" if unlimited else _normalize_usage_value(limit_candidate)
        remaining_candidate = (
            raw.get("balance")
            if raw.get("balance") is not None
            else raw.get("remaining")
            if raw.get("remaining") is not None
            else raw.get("value")
        )
        if unlimited and (
            remaining_candidate is None
            or _is_unlimited_value(remaining_candidate)
            or _normalize_usage_value(remaining_candidate) in {0, "0"}
        ):
            remaining_raw: int | float | str | None = "∞"
        else:
            remaining_raw = _normalize_usage_value(remaining_candidate)

        display_value: int | float | str | None = None
        if used_raw is not None and (limit_raw is not None or unlimited):
            display_value = f"{_format_metric_part(used_raw)}/{_format_metric_part(limit_raw if limit_raw is not None else '∞')}"
        elif remaining_raw is not None and (limit_raw is not None or unlimited):
            display_value = f"{_format_metric_part(remaining_raw)}/{_format_metric_part(limit_raw if limit_raw is not None else '∞')}"
        else:
            display_value = remaining_raw if remaining_raw is not None else limit_raw

        return BillingUsageMetric(
            value=display_value,
            unlimited=unlimited,
            used=used_raw if isinstance(used_raw, (int, float)) else None,
            limit=limit_raw,
            remaining=remaining_raw,
        )

    if _is_unlimited_value(raw):
        return BillingUsageMetric(value="∞", unlimited=True, used=None, limit="∞", remaining="∞")

    normalized = _normalize_usage_value(raw)
    return BillingUsageMetric(value=normalized, unlimited=False, used=None, limit=None, remaining=normalized)


def _extract_active_products(customer: dict[str, Any]) -> list[str]:
    products = customer.get("products")
    if not isinstance(products, list):
        return []

    active: list[str] = []
    for product in products:
        if not isinstance(product, dict):
            continue
        status = str(product.get("status") or "").strip().lower()
        if status not in {"active", "scheduled"}:
            continue
        product_id = str(product.get("id") or "").strip()
        if product_id:
            active.append(product_id)
    return active


async def _get_usage_entry(
    *,
    customer_id: str,
    customer_data: dict[str, str],
    feature_ids: list[str],
    limit: int,
    scope: str,
    subject_id: str,
    name: str | None,
    email: str | None,
    role: str | None,
    create_on_missing: bool,
) -> BillingAdminUsageTelemetryEntry:
    has_customer = False
    customer: dict[str, Any] = {}

    try:
        customer = await ensure_customer_default_plan(
            customer_id=customer_id,
            customer_name=customer_data.get("name"),
            customer_email=customer_data.get("email"),
        )
        has_customer = True
    except AutumnError as exc:
        if exc.status_code != 404:
            raise
        if create_on_missing:
            customer = await ensure_customer_default_plan(
                customer_id=customer_id,
                customer_name=customer_data.get("name"),
                customer_email=customer_data.get("email"),
            )
            has_customer = True
        else:
            return BillingAdminUsageTelemetryEntry(
                scope=scope,
                subject_id=subject_id,
                customer_id=customer_id,
                name=name,
                email=email,
                role=role,
                has_customer=False,
                active_products=[],
                features={
                    feature_id: BillingUsageMetric(value=None, unlimited=False, used=None, limit=None, remaining=None)
                    for feature_id in feature_ids
                },
                event_count=0,
                event_total=None,
            )

    events: list[dict[str, Any]] = []
    total: int | None = None
    event_usage_by_feature: dict[str, float] = {}
    try:
        event_response = await autumn_service.list_events(
            customer_id=customer_id,
            feature_ids=feature_ids,
            limit=limit,
            offset=0,
            name=customer_data.get("name"),
            email=customer_data.get("email"),
        )
        events = [item for item in event_response.get("events", []) if isinstance(item, dict)]
        for event in events:
            feature = str(event.get("feature_id") or "").strip()
            if not feature:
                continue
            raw_value = event.get("value")
            if isinstance(raw_value, bool):
                continue
            if isinstance(raw_value, (int, float)):
                numeric = float(raw_value)
            elif isinstance(raw_value, str):
                try:
                    numeric = float(raw_value.strip())
                except Exception:
                    continue
            else:
                continue
            event_usage_by_feature[feature] = event_usage_by_feature.get(feature, 0.0) + numeric
        total_raw = event_response.get("total")
        if isinstance(total_raw, (int, float)):
            total = int(total_raw)
    except AutumnError as exc:
        if exc.status_code != 404:
            raise

    return BillingAdminUsageTelemetryEntry(
        scope=scope,
        subject_id=subject_id,
        customer_id=customer_id,
        name=name,
        email=email,
        role=role,
        has_customer=has_customer,
        active_products=_extract_active_products(customer),
        features={
            feature_id: _extract_usage_metric(
                customer,
                feature_id,
                event_usage=event_usage_by_feature.get(feature_id),
            )
            for feature_id in feature_ids
        },
        event_count=len(events),
        event_total=total,
    )


def _product_is_prepaid(product: dict[str, Any]) -> bool:
    items = product.get("items")
    if not isinstance(items, list):
        return False
    for item in items:
        if not isinstance(item, dict):
            continue
        usage_model = str(item.get("usage_model") or "").strip().lower()
        if usage_model == "prepaid":
            return True
    return False


def _is_restricted_plan_addon(product: dict[str, Any]) -> bool:
    return bool(product.get("is_add_on")) and not _product_is_prepaid(product)


async def _enforce_user_addon_activation_policy(
    *,
    customer_id: str,
    customer_data: dict[str, str],
    product_ids: list[str],
) -> None:
    if not product_ids:
        return
    try:
        products = await autumn_service.list_products(
            customer_id=customer_id,
            name=customer_data.get("name"),
            email=customer_data.get("email"),
            bootstrap_missing=True,
        )
    except AutumnError as exc:
        _raise_autumn_error(exc)

    product_map: dict[str, dict[str, Any]] = {}
    for product in products:
        product_id = str(product.get("id") or "").strip().lower()
        if product_id:
            product_map[product_id] = product

    blocked: list[str] = []
    for product_id in product_ids:
        matched = product_map.get(product_id.lower())
        if not matched:
            continue
        if _is_restricted_plan_addon(matched):
            name = str(matched.get("name") or matched.get("id") or product_id).strip()
            blocked.append(name or product_id)

    if blocked:
        blocked_list = ", ".join(blocked)
        raise HTTPException(
            status_code=403,
            detail=f"Plan add-ons can only be enabled by superadmin ({blocked_list}).",
        )


def _raise_autumn_error(exc: AutumnError) -> None:
    detail: dict[str, Any] = {"message": exc.message}
    if exc.details is not None:
        detail["provider_error"] = exc.details
    raise HTTPException(status_code=exc.status_code, detail=detail)


async def _require_superadmin(
    current_user: dict = Depends(deps.get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    raw_user_id = str(current_user.get("id") or "").strip()
    db_user: User | None = None

    if raw_user_id:
        try:
            user_id = uuid.UUID(raw_user_id)
            result = await db.execute(select(User).where(User.id == user_id))
            db_user = result.scalar_one_or_none()
        except Exception:
            db_user = None

    if db_user is None:
        email = str(current_user.get("email") or "").strip().lower()
        if email:
            result = await db.execute(select(User).where(func.lower(User.email) == email))
            db_user = result.scalar_one_or_none()

    if not db_user or not bool(db_user.is_superadmin):
        raise HTTPException(status_code=403, detail="Requires Superadmin privileges")

    return db_user


@router.get("/products", response_model=BillingProductsResponse)
async def list_billing_products(
    business_profile_id: str | None = Query(default=None),
    current_user: dict = Depends(deps.get_current_user),
    db: AsyncSession = Depends(get_db),
) -> BillingProductsResponse:
    customer_id, customer_data = await _resolve_customer_context(
        current_user=current_user,
        db=db,
        business_profile_id=business_profile_id,
        require_manage_role=False,
    )
    try:
        await ensure_customer_default_plan(
            customer_id=customer_id,
            customer_name=customer_data.get("name"),
            customer_email=customer_data.get("email"),
        )
        products = await autumn_service.list_products(
            customer_id=customer_id,
            name=customer_data.get("name"),
            email=customer_data.get("email"),
        )
    except AutumnError as exc:
        _raise_autumn_error(exc)
    return BillingProductsResponse(products=products)


@router.get("/customer", response_model=BillingCustomerResponse)
async def get_billing_customer(
    business_profile_id: str | None = Query(default=None),
    current_user: dict = Depends(deps.get_current_user),
    db: AsyncSession = Depends(get_db),
) -> BillingCustomerResponse:
    customer_id, customer_data = await _resolve_customer_context(
        current_user=current_user,
        db=db,
        business_profile_id=business_profile_id,
        require_manage_role=False,
    )

    try:
        customer = await ensure_customer_default_plan(
            customer_id=customer_id,
            customer_name=customer_data.get("name"),
            customer_email=customer_data.get("email"),
        )
    except AutumnError as exc:
        _raise_autumn_error(exc)

    return BillingCustomerResponse(customer_id=customer_id, customer=customer)


def _current_month_window() -> tuple[datetime, datetime]:
    now = datetime.now(timezone.utc)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    # Next month start = end of this month's window (exclusive).
    if start.month == 12:
        end = start.replace(year=start.year + 1, month=1)
    else:
        end = start.replace(month=start.month + 1)
    return start, end


@router.get("/hybrie/snapshot", response_model=HybrieSnapshotResponse)
async def get_hybrie_snapshot(
    business_profile_id: str | None = Query(default=None),
    current_user: dict = Depends(deps.get_current_user),
    db: AsyncSession = Depends(get_db),
) -> HybrieSnapshotResponse:
    """Per-workspace HybrIE inference billing snapshot for the current month.

    Aggregates from ``usage_events`` (the source of truth — these are the
    same rows the hybrie meter reports to Autumn) and cross-references
    Autumn's recorded events for reconciliation. Includes the active
    License (if any) so the UI can render quota progress + tier.
    """
    customer_id, customer_data = await _resolve_customer_context(
        current_user=current_user,
        db=db,
        business_profile_id=business_profile_id,
        require_manage_role=False,
    )
    profile_uuid = uuid.UUID(customer_id)
    period_start, period_end = _current_month_window()

    # ── usage_events aggregates (MTD) ────────────────────────────────
    base_filter = [
        UsageEvent.business_profile_id == profile_uuid,
        UsageEvent.ts >= period_start,
        UsageEvent.ts < period_end,
    ]

    totals_row = (
        await db.execute(
            select(
                func.coalesce(func.sum(UsageEvent.input_tokens), 0).label("input_tokens"),
                func.coalesce(func.sum(UsageEvent.output_tokens), 0).label("output_tokens"),
                func.coalesce(func.sum(UsageEvent.cached_tokens), 0).label("cached_tokens"),
                func.coalesce(func.sum(UsageEvent.minutes_voice), 0).label("voice_minutes"),
                func.coalesce(func.sum(UsageEvent.cost_gbp), 0).label("cost_gbp"),
                func.count(UsageEvent.id).label("requests"),
            ).where(*base_filter)
        )
    ).one()

    by_mode_rows = (
        await db.execute(
            select(
                UsageEvent.mode,
                func.count(UsageEvent.id).label("requests"),
                func.coalesce(func.sum(UsageEvent.input_tokens), 0).label("input_tokens"),
                func.coalesce(func.sum(UsageEvent.output_tokens), 0).label("output_tokens"),
                func.coalesce(func.sum(UsageEvent.cost_gbp), 0).label("cost_gbp"),
            )
            .where(*base_filter)
            .group_by(UsageEvent.mode)
        )
    ).all()

    by_provider_rows = (
        await db.execute(
            select(
                UsageEvent.provider,
                func.count(UsageEvent.id).label("requests"),
                func.coalesce(func.sum(UsageEvent.input_tokens), 0).label("input_tokens"),
                func.coalesce(func.sum(UsageEvent.output_tokens), 0).label("output_tokens"),
                func.coalesce(func.sum(UsageEvent.cost_gbp), 0).label("cost_gbp"),
            )
            .where(*base_filter)
            .group_by(UsageEvent.provider)
            .order_by(func.coalesce(func.sum(UsageEvent.cost_gbp), 0).desc())
        )
    ).all()

    unmetered_count = (
        await db.execute(
            select(func.count(UsageEvent.id)).where(
                *base_filter, UsageEvent.metered_at.is_(None)
            )
        )
    ).scalar_one() or 0

    # ── Daily time-series (P1 — "Usage over time" chart) ─────────────
    #
    # Group by calendar day on the workspace's tz-naive ``ts`` column.
    # ``func.date(...)`` works across sqlite + postgres dialects:
    #   - sqlite returns a ``YYYY-MM-DD`` string
    #   - postgres returns a ``date`` object
    # Both serialise cleanly to the ISO string the frontend chart expects.
    # Days with zero usage are omitted — the chart's rendering layer is
    # responsible for filling gaps using ``period_start`` / ``period_end``.
    daily_rows = (
        await db.execute(
            select(
                func.date(UsageEvent.ts).label("day"),
                func.count(UsageEvent.id).label("requests"),
                func.coalesce(func.sum(UsageEvent.input_tokens), 0).label("input_tokens"),
                func.coalesce(func.sum(UsageEvent.output_tokens), 0).label("output_tokens"),
                func.coalesce(func.sum(UsageEvent.cost_gbp), 0).label("cost_gbp"),
            )
            .where(*base_filter)
            .group_by(func.date(UsageEvent.ts))
            .order_by(func.date(UsageEvent.ts))
        )
    ).all()

    # ── Adapter coverage — MI size-bucket distribution ───────────────
    #
    # Only MI rows count toward the coverage mix (BYOK has its own
    # provider tiering — diluting it would mis-represent how MI is
    # being used). We GROUP BY ``model`` then bucket the result post-hoc
    # so the rate-card model strings stay in one place
    # (``inference_proxy._MI_SIZE_BUCKET_TO_UPSTREAM_MODEL``).
    mi_model_rows = (
        await db.execute(
            select(
                UsageEvent.model,
                func.count(UsageEvent.id).label("requests"),
            )
            .where(*base_filter, UsageEvent.mode == "mi")
            .group_by(UsageEvent.model)
        )
    ).all()
    adapter_coverage = _compute_adapter_coverage(mi_model_rows)

    cost_gbp_total = float(totals_row.cost_gbp or 0)
    mtd = HybrieSnapshotMtd(
        input_tokens=int(totals_row.input_tokens or 0),
        output_tokens=int(totals_row.output_tokens or 0),
        cached_tokens=int(totals_row.cached_tokens or 0),
        voice_minutes=float(totals_row.voice_minutes or 0),
        cost_pence=int(round(cost_gbp_total * 100)),
        cost_gbp=cost_gbp_total,
        requests=int(totals_row.requests or 0),
        by_mode=[
            HybrieSnapshotMtdByMode(
                mode=row.mode,
                requests=int(row.requests or 0),
                input_tokens=int(row.input_tokens or 0),
                output_tokens=int(row.output_tokens or 0),
                cost_pence=int(round(float(row.cost_gbp or 0) * 100)),
            )
            for row in by_mode_rows
        ],
        by_provider=[
            HybrieSnapshotMtdByProvider(
                provider=row.provider,
                requests=int(row.requests or 0),
                input_tokens=int(row.input_tokens or 0),
                output_tokens=int(row.output_tokens or 0),
                cost_pence=int(round(float(row.cost_gbp or 0) * 100)),
            )
            for row in by_provider_rows
        ],
        daily=[
            HybrieSnapshotDailyPoint(
                # Both sqlite (str) and postgres (date) values stringify
                # to the ISO ``YYYY-MM-DD`` format the chart expects.
                date=str(row.day),
                requests=int(row.requests or 0),
                input_tokens=int(row.input_tokens or 0),
                output_tokens=int(row.output_tokens or 0),
                cost_pence=int(round(float(row.cost_gbp or 0) * 100)),
            )
            for row in daily_rows
        ],
        adapter_coverage=adapter_coverage,
    )

    # ── Active License (tier, quota) ─────────────────────────────────
    license_row: License | None = (
        await db.execute(
            select(License)
            .where(
                License.business_profile_id == profile_uuid,
                License.status == "active",
            )
            .order_by(License.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    license_payload: HybrieSnapshotLicense | None = None
    if license_row is not None:
        quota_used_pct: float | None = None
        if license_row.monthly_request_quota and license_row.monthly_request_quota > 0:
            quota_used_pct = round(
                100.0 * mtd.requests / float(license_row.monthly_request_quota),
                2,
            )
        license_payload = HybrieSnapshotLicense(
            id=str(license_row.id),
            tier=str(license_row.tier),
            inference_mode=str(license_row.inference_mode),
            monthly_request_quota=license_row.monthly_request_quota,
            byok_overage_pct=float(license_row.byok_overage_pct or 0),
            free_tier_daily_requests=int(license_row.free_tier_daily_requests or 0),
            mtd_request_count=mtd.requests,
            quota_used_pct=quota_used_pct,
        )

    # ── Autumn reconciliation (best-effort) ──────────────────────────
    autumn_events: list[dict[str, Any]] = []
    try:
        autumn_response = await autumn_service.list_events(
            customer_id=customer_id,
            feature_ids=list(hybrie_meter.ALL_FEATURE_IDS),
            limit=50,
            offset=0,
            name=customer_data.get("name"),
            email=customer_data.get("email"),
            bootstrap_missing=False,
        )
        autumn_events = autumn_response.get("events", []) or []
    except AutumnError:
        # Reconciliation is best-effort — never block the dashboard.
        autumn_events = []

    return HybrieSnapshotResponse(
        customer_id=customer_id,
        period_start=period_start.isoformat(),
        period_end=period_end.isoformat(),
        mtd=mtd,
        license=license_payload,
        autumn_events=autumn_events,
        unmetered_event_count=int(unmetered_count),
    )


@router.post("/portal", response_model=BillingPortalResponse)
async def open_billing_portal(
    payload: BillingPortalRequest,
    current_user: dict = Depends(deps.get_current_user),
    db: AsyncSession = Depends(get_db),
) -> BillingPortalResponse:
    customer_id, customer_data = await _resolve_customer_context(
        current_user=current_user,
        db=db,
        business_profile_id=payload.business_profile_id,
        require_manage_role=True,
    )

    try:
        customer = await autumn_service.get_customer(customer_id=customer_id)
        if _should_sync_customer_profile(customer, customer_data):
            customer = await autumn_service.create_customer(
                customer_id=customer_id,
                name=customer_data.get("name"),
                email=customer_data.get("email"),
            )
    except AutumnError as exc:
        if exc.status_code != 404:
            _raise_autumn_error(exc)
        try:
            customer = await autumn_service.create_customer(
                customer_id=customer_id,
                name=customer_data.get("name"),
                email=customer_data.get("email"),
            )
        except AutumnError as create_exc:
            _raise_autumn_error(create_exc)

    try:
        url = await autumn_service.open_billing_portal(
            customer_id=customer_id,
            return_url=payload.return_url,
        )
    except AutumnError as exc:
        _raise_autumn_error(exc)

    if not url:
        raise HTTPException(status_code=502, detail="Billing portal URL not returned by provider")

    return BillingPortalResponse(customer_id=customer_id, url=url)


@router.post("/checkout", response_model=BillingActionResponse)
async def billing_checkout(
    payload: BillingCheckoutRequest,
    current_user: dict = Depends(deps.get_current_user),
    db: AsyncSession = Depends(get_db),
) -> BillingActionResponse:
    customer_id, customer_data = await _resolve_customer_context(
        current_user=current_user,
        db=db,
        business_profile_id=payload.business_profile_id,
        require_manage_role=True,
    )
    requested_product_ids = _normalize_product_ids(payload.product_id, payload.product_ids)
    await _enforce_user_addon_activation_policy(
        customer_id=customer_id,
        customer_data=customer_data,
        product_ids=requested_product_ids,
    )

    request_payload: dict[str, Any] = {
        "customer_id": customer_id,
        "product_id": payload.product_id,
    }
    if payload.product_ids:
        request_payload["product_ids"] = payload.product_ids
    if payload.success_url:
        request_payload["success_url"] = payload.success_url
    if payload.options:
        request_payload["options"] = [item.model_dump() for item in payload.options]

    if customer_data:
        request_payload["customer_data"] = customer_data

    try:
        data = await autumn_service.checkout(request_payload)
    except AutumnError as exc:
        _raise_autumn_error(exc)

    try:
        posthog = get_posthog_client()
        actor_id = str(current_user.get("id") or "")
        with new_context():
            identify_context(actor_id)
            posthog.capture(
                "billing_checkout_started",
                properties={
                    "product_id": payload.product_id,
                    "profile_id": str(payload.business_profile_id) if payload.business_profile_id else None,
                },
            )
    except Exception:
        pass

    url = autumn_service.checkout_url(data)
    if url:
        data["url"] = url
    return BillingActionResponse(url=url, data=data)


@router.post("/attach", response_model=BillingActionResponse)
async def billing_attach(
    payload: BillingAttachRequest,
    current_user: dict = Depends(deps.get_current_user),
    db: AsyncSession = Depends(get_db),
) -> BillingActionResponse:
    customer_id, customer_data = await _resolve_customer_context(
        current_user=current_user,
        db=db,
        business_profile_id=payload.business_profile_id,
        require_manage_role=True,
    )
    requested_product_ids = _normalize_product_ids(payload.product_id, payload.product_ids)
    await _enforce_user_addon_activation_policy(
        customer_id=customer_id,
        customer_data=customer_data,
        product_ids=requested_product_ids,
    )

    request_payload: dict[str, Any] = {
        "customer_id": customer_id,
        "product_id": payload.product_id,
    }
    if payload.product_ids:
        request_payload["product_ids"] = payload.product_ids
    if payload.options:
        request_payload["options"] = [item.model_dump() for item in payload.options]

    try:
        data = await autumn_service.attach(request_payload)
    except AutumnError as exc:
        _raise_autumn_error(exc)

    try:
        posthog = get_posthog_client()
        actor_id = str(current_user.get("id") or "")
        with new_context():
            identify_context(actor_id)
            posthog.capture(
                "billing_subscription_attached",
                properties={
                    "product_id": payload.product_id,
                    "profile_id": str(payload.business_profile_id) if payload.business_profile_id else None,
                },
            )
    except Exception:
        pass

    return BillingActionResponse(url=autumn_service.checkout_url(data), data=data)


@router.post("/cancel", response_model=BillingActionResponse)
async def billing_cancel(
    payload: BillingCancelRequest,
    current_user: dict = Depends(deps.get_current_user),
    db: AsyncSession = Depends(get_db),
) -> BillingActionResponse:
    customer_id, _customer_data = await _resolve_customer_context(
        current_user=current_user,
        db=db,
        business_profile_id=payload.business_profile_id,
        require_manage_role=True,
    )

    request_payload: dict[str, Any] = {
        "customer_id": customer_id,
        "product_id": payload.product_id,
        "cancel_immediately": payload.cancel_immediately,
    }

    try:
        data = await autumn_service.cancel(request_payload)
    except AutumnError as exc:
        _raise_autumn_error(exc)

    if str(payload.product_id or "").strip().lower() != DEFAULT_FREE_PRODUCT_ID:
        try:
            await ensure_customer_default_plan(
                customer_id=customer_id,
                customer_name=_customer_data.get("name"),
                customer_email=_customer_data.get("email"),
            )
        except AutumnError:
            pass

    try:
        posthog = get_posthog_client()
        actor_id = str(current_user.get("id") or "")
        with new_context():
            identify_context(actor_id)
            posthog.capture(
                "billing_subscription_cancelled",
                properties={
                    "product_id": payload.product_id,
                    "profile_id": str(payload.business_profile_id) if payload.business_profile_id else None,
                    "cancel_immediately": payload.cancel_immediately,
                },
            )
    except Exception:
        pass

    return BillingActionResponse(url=autumn_service.checkout_url(data), data=data)


@router.post("/admin/customer/{customer_id}/checkout", response_model=BillingActionResponse)
async def admin_billing_checkout(
    customer_id: str,
    payload: BillingCheckoutRequest,
    _admin: User = Depends(_require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> BillingActionResponse:
    safe_customer_id = customer_id.strip()
    if not safe_customer_id:
        raise HTTPException(status_code=400, detail="Customer ID is required")

    request_payload: dict[str, Any] = {
        "customer_id": safe_customer_id,
        "product_id": payload.product_id,
    }
    if payload.product_ids:
        request_payload["product_ids"] = payload.product_ids
    if payload.success_url:
        request_payload["success_url"] = payload.success_url
    if payload.options:
        request_payload["options"] = [item.model_dump() for item in payload.options]
    customer_data = await _resolve_customer_data_for_customer_id(
        db=db,
        customer_id=safe_customer_id,
    )
    if customer_data:
        request_payload["customer_data"] = customer_data

    try:
        data = await autumn_service.checkout(request_payload)
    except AutumnError as exc:
        _raise_autumn_error(exc)

    url = autumn_service.checkout_url(data)
    if url:
        data["url"] = url
    return BillingActionResponse(url=url, data=data)


@router.post("/admin/customer/{customer_id}/attach", response_model=BillingActionResponse)
async def admin_billing_attach(
    customer_id: str,
    payload: BillingAttachRequest,
    _admin: User = Depends(_require_superadmin),
) -> BillingActionResponse:
    safe_customer_id = customer_id.strip()
    if not safe_customer_id:
        raise HTTPException(status_code=400, detail="Customer ID is required")

    request_payload: dict[str, Any] = {
        "customer_id": safe_customer_id,
        "product_id": payload.product_id,
    }
    if payload.product_ids:
        request_payload["product_ids"] = payload.product_ids
    if payload.options:
        request_payload["options"] = [item.model_dump() for item in payload.options]

    try:
        data = await autumn_service.attach(request_payload)
    except AutumnError as exc:
        _raise_autumn_error(exc)

    return BillingActionResponse(url=autumn_service.checkout_url(data), data=data)


@router.post("/admin/customer/{customer_id}/cancel", response_model=BillingActionResponse)
async def admin_billing_cancel(
    customer_id: str,
    payload: BillingCancelRequest,
    _admin: User = Depends(_require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> BillingActionResponse:
    safe_customer_id = customer_id.strip()
    if not safe_customer_id:
        raise HTTPException(status_code=400, detail="Customer ID is required")

    request_payload: dict[str, Any] = {
        "customer_id": safe_customer_id,
        "product_id": payload.product_id,
        "cancel_immediately": payload.cancel_immediately,
    }

    try:
        data = await autumn_service.cancel(request_payload)
    except AutumnError as exc:
        _raise_autumn_error(exc)

    if str(payload.product_id or "").strip().lower() != DEFAULT_FREE_PRODUCT_ID:
        try:
            customer_data = await _resolve_customer_data_for_customer_id(
                db=db,
                customer_id=safe_customer_id,
            )
            await ensure_customer_default_plan(
                customer_id=safe_customer_id,
                customer_name=customer_data.get("name"),
                customer_email=customer_data.get("email"),
            )
        except AutumnError:
            pass

    return BillingActionResponse(url=autumn_service.checkout_url(data), data=data)


@router.post("/admin/customer/{customer_id}/create", response_model=BillingAdminCreateCustomerResponse)
async def admin_create_customer(
    customer_id: str,
    payload: BillingAdminCreateCustomerRequest,
    _admin: User = Depends(_require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> BillingAdminCreateCustomerResponse:
    safe_customer_id = customer_id.strip()
    if not safe_customer_id:
        raise HTTPException(status_code=400, detail="Customer ID is required")

    resolved_customer_data = await _resolve_customer_data_for_customer_id(
        db=db,
        customer_id=safe_customer_id,
    )
    requested_customer_data = _normalize_customer_data(
        name=payload.name,
        email=payload.email,
    )
    customer_data = _merge_customer_data(resolved_customer_data, requested_customer_data)

    created = False
    try:
        customer = await autumn_service.get_customer(customer_id=safe_customer_id)
        if _should_sync_customer_profile(customer, customer_data):
            customer = await autumn_service.create_customer(
                customer_id=safe_customer_id,
                name=customer_data.get("name"),
                email=customer_data.get("email"),
                fingerprint=payload.fingerprint,
            )
    except AutumnError as exc:
        if exc.status_code != 404:
            _raise_autumn_error(exc)
        created = True
        try:
            customer = await autumn_service.create_customer(
                customer_id=safe_customer_id,
                name=customer_data.get("name"),
                email=customer_data.get("email"),
                fingerprint=payload.fingerprint,
            )
        except AutumnError as create_exc:
            _raise_autumn_error(create_exc)

    try:
        products = await autumn_service.list_products(
            customer_id=safe_customer_id,
            name=customer_data.get("name"),
            email=customer_data.get("email"),
            fingerprint=payload.fingerprint,
        )
    except AutumnError as exc:
        _raise_autumn_error(exc)

    return BillingAdminCreateCustomerResponse(
        customer_id=safe_customer_id,
        created=created,
        customer=customer,
        products=products,
    )


@router.get("/admin/customer/{customer_id}", response_model=BillingAdminCustomerResponse)
async def admin_get_customer_snapshot(
    customer_id: str,
    _admin: User = Depends(_require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> BillingAdminCustomerResponse:
    safe_customer_id = customer_id.strip()
    if not safe_customer_id:
        raise HTTPException(status_code=400, detail="Customer ID is required")

    customer_data = await _resolve_customer_data_for_customer_id(
        db=db,
        customer_id=safe_customer_id,
    )

    has_customer = False
    customer: dict[str, Any] = {}
    products: list[dict[str, Any]] = []
    try:
        customer = await ensure_customer_default_plan(
            customer_id=safe_customer_id,
            customer_name=customer_data.get("name"),
            customer_email=customer_data.get("email"),
        )
        has_customer = True
        try:
            products = await autumn_service.list_products(
                customer_id=safe_customer_id,
                name=customer_data.get("name"),
                email=customer_data.get("email"),
            )
        except AutumnError as products_exc:
            if products_exc.status_code != 404:
                _raise_autumn_error(products_exc)
    except AutumnError as exc:
        if exc.status_code != 404:
            _raise_autumn_error(exc)

    return BillingAdminCustomerResponse(
        customer_id=safe_customer_id,
        has_customer=has_customer,
        customer=customer,
        products=products,
    )


@router.get("/admin/customer/{customer_id}/events", response_model=BillingAdminCustomerEventsResponse)
async def admin_get_customer_events(
    customer_id: str,
    feature_id: list[str] | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _admin: User = Depends(_require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> BillingAdminCustomerEventsResponse:
    safe_customer_id = customer_id.strip()
    if not safe_customer_id:
        raise HTTPException(status_code=400, detail="Customer ID is required")

    feature_ids = _normalize_feature_ids(feature_id)
    customer_data = await _resolve_customer_data_for_customer_id(
        db=db,
        customer_id=safe_customer_id,
    )

    try:
        data = await autumn_service.list_events(
            customer_id=safe_customer_id,
            feature_ids=feature_ids,
            limit=limit,
            offset=offset,
            name=customer_data.get("name"),
            email=customer_data.get("email"),
        )
    except AutumnError as exc:
        if exc.status_code != 404:
            _raise_autumn_error(exc)
        data = {"events": [], "total": 0, "limit": limit, "offset": offset}

    return BillingAdminCustomerEventsResponse(
        customer_id=safe_customer_id,
        feature_ids=feature_ids,
        events=[item for item in data.get("events", []) if isinstance(item, dict)],
        total=data.get("total"),
        limit=int(data.get("limit", limit)),
        offset=int(data.get("offset", offset)),
    )


@router.get("/admin/business/{business_profile_id}/usage", response_model=BillingAdminUsageTelemetryResponse)
async def admin_get_business_usage_telemetry(
    business_profile_id: str,
    feature_id: list[str] | None = Query(default=None),
    events_limit: int = Query(default=20, ge=1, le=200),
    _admin: User = Depends(_require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> BillingAdminUsageTelemetryResponse:
    raw_profile_id = str(business_profile_id or "").strip()
    if not raw_profile_id:
        raise HTTPException(status_code=400, detail="business_profile_id is required")
    try:
        profile_uuid = uuid.UUID(raw_profile_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid business_profile_id")

    profile = (
        await db.execute(select(BusinessProfile).where(BusinessProfile.id == profile_uuid))
    ).scalar_one_or_none()
    if not profile:
        raise HTTPException(status_code=404, detail="Business profile not found")

    feature_ids = _normalize_feature_ids(feature_id)
    owner_email = await _resolve_profile_owner_email(db=db, profile_id=profile_uuid)

    business_customer_data = await _resolve_profile_customer_data(
        db=db,
        profile=profile,
        fallback_email=owner_email,
    )
    try:
        business_row = await _get_usage_entry(
            customer_id=str(profile_uuid),
            customer_data=business_customer_data,
            feature_ids=feature_ids,
            limit=events_limit,
            scope="business",
            subject_id=str(profile_uuid),
            name=getattr(profile, "name", None),
            email=owner_email,
            role="business",
            create_on_missing=False,
        )
    except AutumnError as exc:
        _raise_autumn_error(exc)

    members_result = await db.execute(
        select(ProfileMember, User)
        .join(User, ProfileMember.user_id == User.id)
        .where(ProfileMember.profile_id == profile_uuid)
        .order_by(ProfileMember.joined_at.asc())
    )
    member_rows: list[BillingAdminUsageTelemetryEntry] = []
    for membership, member_user in members_result.all():
        member_rows.append(
            BillingAdminUsageTelemetryEntry(
                scope="member",
                subject_id=str(member_user.id),
                customer_id=business_row.customer_id,
                name=getattr(member_user, "full_name", None) or getattr(member_user, "email", None),
                email=getattr(member_user, "email", None),
                role=getattr(membership, "role", None),
                has_customer=business_row.has_customer,
                active_products=list(business_row.active_products),
                features={
                    feature_key: metric.model_copy(deep=True)
                    for feature_key, metric in business_row.features.items()
                },
                event_count=business_row.event_count,
                event_total=business_row.event_total,
            )
        )

    return BillingAdminUsageTelemetryResponse(
        business_profile_id=str(profile_uuid),
        business_name=str(getattr(profile, "name", "") or ""),
        feature_ids=feature_ids,
        business=business_row,
        members=member_rows,
    )


@router.post("/admin/customer/{customer_id}/portal", response_model=BillingAdminPortalResponse)
async def admin_open_customer_billing_portal(
    customer_id: str,
    payload: BillingAdminPortalRequest,
    _admin: User = Depends(_require_superadmin),
) -> BillingAdminPortalResponse:
    safe_customer_id = customer_id.strip()
    if not safe_customer_id:
        raise HTTPException(status_code=400, detail="Customer ID is required")

    try:
        url = await autumn_service.open_billing_portal(
            customer_id=safe_customer_id,
            return_url=payload.return_url,
        )
    except AutumnError as exc:
        _raise_autumn_error(exc)

    if not url:
        raise HTTPException(status_code=502, detail="Billing portal URL not returned by provider")

    return BillingAdminPortalResponse(customer_id=safe_customer_id, url=url)


# ── Autumn webhook (Svix-signed, public) ──────────────────────────────────
#
# Registered in the Autumn dashboard under "Webhooks -> Add endpoint" with
# the URL ``<BACKEND_PUBLIC_ORIGIN>/api/v1/billing/webhooks/autumn``. The
# secret printed by Autumn goes into ``settings.AUTUMN_WEBHOOK_SECRET``.
#
# Auth: Svix signature header (no Bearer token). The endpoint is PUBLIC.


@router.post("/webhooks/autumn", status_code=200)
async def autumn_webhook(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Process Autumn ``customer.products.updated`` notifications.

    Flow:
      1. Read raw body + headers, verify Svix signature -> JSON payload.
      2. Branch on ``payload["type"]``:
         - ``customer.products.updated``: extract the customer object,
           map its active products to a License state, and reconcile.
         - Any other event type: ack with ``handled=False``.
      3. Always return 200 on success. Signature failure returns 401.

    Idempotent: a duplicate event for the same product set finds nothing
    to update and returns ``action='noop'``.
    """
    raw_body = await request.body()
    try:
        payload = await verify_and_parse(
            headers=request.headers,
            raw_body=raw_body,
        )
    except WebhookVerificationError as exc:
        # Generic 401 — never echo back the raw error message (signature
        # bytes / secrets must not appear in API responses).
        logger.warning(
            "autumn_webhook: rejected unverified request (%s)", str(exc)
        )
        raise HTTPException(status_code=401, detail="invalid webhook signature")

    event_type = str(payload.get("type") or "").strip()
    if event_type != "customer.products.updated":
        # Ack other events so Autumn doesn't retry forever, but don't act.
        return {"ok": True, "event": event_type or None, "handled": False}

    data = payload.get("data")
    if not isinstance(data, dict):
        return {"ok": True, "event": event_type, "handled": False, "reason": "missing_data"}

    # Defensive: Autumn nests the customer under data.customer; fall back to
    # data itself when it already looks like a customer payload.
    customer_obj = data.get("customer")
    if not isinstance(customer_obj, dict):
        if "products" in data or "id" in data:
            customer_obj = data
        else:
            return {
                "ok": True,
                "event": event_type,
                "handled": False,
                "reason": "no_customer_object",
            }

    raw_customer_id = str(customer_obj.get("id") or "").strip()
    if not raw_customer_id:
        return {
            "ok": True,
            "event": event_type,
            "handled": False,
            "reason": "missing_customer_id",
        }

    # business_profile_id is the customer id in this app.
    try:
        business_profile_id = uuid.UUID(raw_customer_id)
    except (ValueError, TypeError):
        # Customer ids that aren't UUIDs aren't our workspaces. Log but ack.
        logger.info(
            "autumn_webhook: skipping non-UUID customer_id (event=%s)", event_type
        )
        return {
            "ok": True,
            "event": event_type,
            "handled": False,
            "reason": "non_uuid_customer",
        }

    active_product_ids = _extract_active_product_ids(customer_obj)

    try:
        result = await reconcile_license_from_products(
            db,
            business_profile_id=business_profile_id,
            active_product_ids=active_product_ids,
        )
        await db.commit()
    except Exception:
        await db.rollback()
        # Re-raise so the orchestrator returns 500 and Autumn retries.
        # Reconciliation must be safe to retry (we use scalar_one_or_none
        # + idempotent update; duplicate events produce noop).
        raise

    logger.info(
        "autumn_webhook: reconciled business_profile_id=%s action=%s tier=%s",
        business_profile_id,
        result.action,
        result.tier,
    )

    return {
        "ok": True,
        "event": event_type,
        "handled": True,
        "action": result.action,
        "license_id": str(result.license_id) if result.license_id else None,
        "tier": result.tier,
    }
