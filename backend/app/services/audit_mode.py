from __future__ import annotations

import logging
from typing import Literal, Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import (
    TTL_LONG,
    TTL_MEDIUM,
    cache_delete,
    cache_delete_pattern,
    cache_get_json,
    cache_set_json,
)
from app.models.business_settings import BusinessSettings, get_default_settings
from app.models.platform_access import PlatformAIAccessSetting

logger = logging.getLogger(__name__)

AuditMode = Literal["timeline", "retro_video"]
AuditDomain = Literal["finance", "growth", "engineering", "unknown"]
WORKSPACE_AUDIT_FEATURE_KEY = "workspace_audit"


def normalize_audit_mode(value: object) -> AuditMode:
    raw = str(value or "").strip().lower()
    if raw == "retro_video":
        return "retro_video"
    return "timeline"


def infer_task_audit_domain(task_type: Optional[str], extracted_data: Optional[dict]) -> AuditDomain:
    task_type_value = str(task_type or "").strip().lower()
    extracted = extracted_data or {}
    raw_domain = str(extracted.get("ops_domain") or extracted.get("domain") or "").strip().lower()

    if task_type_value.startswith("growth_") or raw_domain == "growth_ops":
        return "growth"
    if task_type_value.startswith("engineering_") or raw_domain == "engineering_ops":
        return "engineering"
    if task_type_value in {"bookkeeping", "reconciliation", "bank_transaction", "invoice", "expense"}:
        return "finance"
    return "finance"


# ---------------------------------------------------------------------------
# Cached helpers for the two heaviest DB queries
# ---------------------------------------------------------------------------

async def _cached_platform_ai_access_enabled(
    db: AsyncSession,
    scope: str,
    key: str,
) -> bool:
    """Return whether a PlatformAIAccessSetting row is enabled.

    Cached for TTL_LONG (600 s) because platform-level toggles rarely change.
    """
    cache_key = f"platform_ai_access:{scope}:{key}"
    cached = await cache_get_json(cache_key)
    if cached is not None:
        return bool(cached.get("enabled", True))

    feature_row = (
        await db.execute(
            select(PlatformAIAccessSetting.enabled).where(
                PlatformAIAccessSetting.scope == scope,
                PlatformAIAccessSetting.key == key,
            )
        )
    ).first()

    enabled = True if feature_row is None else bool(feature_row[0])
    await cache_set_json(cache_key, {"enabled": enabled}, ttl=TTL_LONG)
    return enabled


async def _cached_business_settings_for_audit(
    db: AsyncSession,
    business_profile_id: UUID,
) -> dict:
    """Return the audit-relevant business settings fields as a plain dict.

    This is the zero-DB-egress hot path: on cache hit the database is never
    touched. On miss, a single SELECT (or INSERT for first-time profiles) is
    executed and the result is cached for TTL_MEDIUM (300 s).

    Returns a dict with keys: audit_mode_finance, audit_mode_growth,
    ai_feature_overrides.
    """
    cache_key = f"business_settings:{business_profile_id}"
    cached = await cache_get_json(cache_key)
    if cached is not None:
        return cached

    result = await db.execute(
        select(BusinessSettings).where(
            BusinessSettings.business_profile_id == business_profile_id
        )
    )
    settings = result.scalar_one_or_none()

    if settings is None:
        # First access for this profile -- create default settings.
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
        )
        db.add(settings)
        await db.flush()

    data = {
        "audit_mode_finance": settings.audit_mode_finance or "timeline",
        "audit_mode_growth": settings.audit_mode_growth or "timeline",
        "ai_feature_overrides": (
            settings.ai_feature_overrides
            if isinstance(settings.ai_feature_overrides, dict)
            else {}
        ),
    }
    await cache_set_json(cache_key, data, ttl=TTL_MEDIUM)
    return data


async def resolve_audit_mode_for_new_task(
    db: AsyncSession,
    business_profile_id: Optional[UUID],
    domain: AuditDomain,
) -> AuditMode:
    if not business_profile_id:
        return "timeline"

    settings_data = await _cached_business_settings_for_audit(db, business_profile_id)
    platform_feature_enabled = await _cached_platform_ai_access_enabled(
        db, "feature", WORKSPACE_AUDIT_FEATURE_KEY
    )
    raw_feature_overrides = settings_data.get("ai_feature_overrides") or {}
    business_feature_enabled = bool(raw_feature_overrides.get(WORKSPACE_AUDIT_FEATURE_KEY, True))
    if not (platform_feature_enabled and business_feature_enabled):
        return "timeline"

    if domain == "growth":
        return normalize_audit_mode(settings_data.get("audit_mode_growth"))
    if domain == "finance":
        return normalize_audit_mode(settings_data.get("audit_mode_finance"))

    return "timeline"


def resolve_effective_audit_mode(
    preferred: Optional[str],
    *,
    has_retro_video: bool,
) -> tuple[AuditMode, bool, Optional[str]]:
    preference = normalize_audit_mode(preferred)
    if preference == "retro_video" and not has_retro_video:
        return "timeline", True, "retro_video_unavailable"
    return preference, False, None


# ---------------------------------------------------------------------------
# Cache invalidation helpers
# ---------------------------------------------------------------------------

async def invalidate_platform_ai_access_cache(scope: str, key: str) -> None:
    """Invalidate a single platform AI access setting cache entry."""
    await cache_delete(f"platform_ai_access:{scope}:{key}")


async def invalidate_platform_ai_access_scope_cache(scope: str) -> None:
    """Invalidate all platform AI access settings for a given scope."""
    await cache_delete_pattern(f"platform_ai_access:{scope}:*")


async def invalidate_business_settings_cache(business_profile_id: UUID) -> None:
    """Invalidate cached business settings for a profile."""
    await cache_delete(f"business_settings:{business_profile_id}")
