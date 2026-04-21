from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from typing import Any, Callable, Mapping, TypeVar

from app.services.autumn import AutumnError, autumn_service
from app.services.autumn_customer_provisioning import ensure_customer_default_plan

logger = logging.getLogger(__name__)

T = TypeVar("T")

CLOUD_BASIC_QUERY_CREDITS = 3
CLOUD_ADVANCED_QUERY_CREDITS = 10
AGENT_RUN_START_CREDITS = 8
AGENT_RUN_PER_MINUTE_CREDITS = 3
AGENT_RUN_TOOL_ACTION_CREDITS = 1
AGENT_RUN_EXTRA_DOMAIN_CREDITS = 2
AGENT_RUN_CREDITS_CAP = 60

QUERY_TIER_BASIC = "basic"
QUERY_TIER_ADVANCED = "advanced"

_BASIC_QUERY_HINTS = (
    "mini",
    "small",
    "flash",
    "haiku",
    "lite",
)

_ADVANCED_QUERY_HINTS = (
    "gpt-4",
    "gpt-5",
    "claude",
    "opus",
    "sonnet",
    "o1",
    "o3",
    "kimi-k2",
    "minimax-m2",
    "glm-4",
    "deepseek-r1",
)

_DOMAIN_ALIAS = {
    "finance_ops": "finance",
    "finance_accounting": "finance",
    "engineering_ops": "engineering",
    "growth_ops": "growth",
    "legal_ops": "legal",
}


@dataclass(frozen=True)
class AgentRunCredits:
    total_credits: int
    raw_total_credits: int
    capped: bool
    start_credits: int
    minute_credits: int
    tool_credits: int
    extra_domain_credits: int
    minutes_billed: int
    tool_actions_billed: int
    extra_domains_billed: int


@dataclass(frozen=True)
class CloudQueryCharge:
    customer_id: str | None
    customer_data: dict[str, str]
    query_tier: str
    credits: int


def build_customer_data_from_user(current_user: Mapping[str, Any] | None) -> dict[str, str]:
    current_user = current_user or {}
    metadata = current_user.get("metadata") if isinstance(current_user, Mapping) else {}
    metadata = metadata if isinstance(metadata, Mapping) else {}
    name = metadata.get("full_name") or metadata.get("name")
    email = current_user.get("email") if isinstance(current_user, Mapping) else None

    customer_data: dict[str, str] = {}
    if isinstance(name, str) and name.strip():
        customer_data["name"] = name.strip()
    if isinstance(email, str) and email.strip():
        customer_data["email"] = email.strip()
    return customer_data


def resolve_customer_id(context: Mapping[str, Any] | None, current_user: Mapping[str, Any] | None) -> str | None:
    ctx = context if isinstance(context, Mapping) else {}
    for key in ("business_profile_id", "businessProfileId"):
        value = str(ctx.get(key) or "").strip()
        if value:
            return value
    # Billing is organization-scoped: never fall back to per-user IDs.
    return None


def infer_query_tier(*, context: Mapping[str, Any] | None, model: str | None) -> str:
    ctx = context if isinstance(context, Mapping) else {}
    explicit = str(
        ctx.get("billing_query_tier")
        or ctx.get("query_tier")
        or ctx.get("billingTier")
        or ""
    ).strip().lower()
    if explicit in {QUERY_TIER_BASIC, QUERY_TIER_ADVANCED}:
        return explicit

    raw_model = str(model or "").strip().lower()
    if raw_model:
        if any(hint in raw_model for hint in _BASIC_QUERY_HINTS):
            return QUERY_TIER_BASIC
        if any(hint in raw_model for hint in _ADVANCED_QUERY_HINTS):
            return QUERY_TIER_ADVANCED

    # Default conservative policy: treat unknowns as advanced cloud queries.
    return QUERY_TIER_ADVANCED


def cloud_query_credits(tier: str) -> int:
    normalized = str(tier or "").strip().lower()
    if normalized == QUERY_TIER_BASIC:
        return CLOUD_BASIC_QUERY_CREDITS
    return CLOUD_ADVANCED_QUERY_CREDITS


def prepare_cloud_query_charge(
    *,
    context: Mapping[str, Any] | None,
    current_user: Mapping[str, Any] | None,
    model: str | None = None,
) -> CloudQueryCharge:
    query_tier = infer_query_tier(context=context, model=model)
    return CloudQueryCharge(
        customer_id=resolve_customer_id(context, current_user),
        customer_data=build_customer_data_from_user(current_user),
        query_tier=query_tier,
        credits=cloud_query_credits(query_tier),
    )


async def guard_cloud_query_credits(
    *,
    charge: CloudQueryCharge,
    on_check_error: Callable[[AutumnError], T],
    on_limit_reached: Callable[[str], T],
) -> T | None:
    customer_id = str(charge.customer_id or "").strip()
    if not customer_id:
        return None

    try:
        allowed, reason = await check_credits_access(
            customer_id=customer_id,
            required_balance=charge.credits,
            customer_data=charge.customer_data,
        )
    except AutumnError as exc:
        return on_check_error(exc)

    if not allowed:
        return on_limit_reached(reason or "Credit limit reached for this billing plan")

    return None


async def track_cloud_query_credits(
    *,
    charge: CloudQueryCharge,
    route_label: str,
) -> None:
    customer_id = str(charge.customer_id or "").strip()
    if not customer_id:
        return

    try:
        await track_credits_usage(
            customer_id=customer_id,
            value=charge.credits,
            customer_data=charge.customer_data,
        )
    except AutumnError as exc:
        logger.warning(
            "Autumn credit track failed customer_id=%s route=%s credits=%s: %s",
            customer_id,
            route_label,
            charge.credits,
            exc.message,
        )


def normalize_domain(value: str) -> str:
    raw = str(value or "").strip().lower()
    if not raw:
        return ""
    return _DOMAIN_ALIAS.get(raw, raw)


def extract_run_domains(*, primary_domain: str, context: Mapping[str, Any] | None) -> list[str]:
    ctx = context if isinstance(context, Mapping) else {}
    ordered: list[str] = []
    seen: set[str] = set()

    def _add(raw: Any) -> None:
        text = str(raw or "").strip()
        if not text:
            return
        parts = [part.strip() for part in text.split(",")] if "," in text else [text]
        for part in parts:
            normalized = normalize_domain(part)
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            ordered.append(normalized)

    _add(primary_domain)
    for key in ("domain", "workspace_domain", "operation_domain", "business_operation_domain"):
        _add(ctx.get(key))

    for key in ("domains", "workspace_domains", "extra_domains", "additional_domains", "cross_domains"):
        raw = ctx.get(key)
        if isinstance(raw, list):
            for item in raw:
                _add(item)
        else:
            _add(raw)

    if not ordered:
        return [normalize_domain(primary_domain) or "finance"]
    return ordered


def calculate_agent_run_credits(
    *,
    duration_seconds: float,
    tool_action_count: int,
    domain_count: int,
) -> AgentRunCredits:
    safe_duration = max(float(duration_seconds or 0.0), 0.0)
    minutes_billed = max(1, int(math.ceil(safe_duration / 60.0)))
    tool_actions_billed = max(int(tool_action_count or 0), 0)
    extra_domains_billed = max(int(domain_count or 1) - 1, 0)

    start_credits = AGENT_RUN_START_CREDITS
    minute_credits = minutes_billed * AGENT_RUN_PER_MINUTE_CREDITS
    tool_credits = tool_actions_billed * AGENT_RUN_TOOL_ACTION_CREDITS
    extra_domain_credits = extra_domains_billed * AGENT_RUN_EXTRA_DOMAIN_CREDITS

    raw_total = start_credits + minute_credits + tool_credits + extra_domain_credits
    total = min(raw_total, AGENT_RUN_CREDITS_CAP)

    return AgentRunCredits(
        total_credits=total,
        raw_total_credits=raw_total,
        capped=raw_total > AGENT_RUN_CREDITS_CAP,
        start_credits=start_credits,
        minute_credits=minute_credits,
        tool_credits=tool_credits,
        extra_domain_credits=extra_domain_credits,
        minutes_billed=minutes_billed,
        tool_actions_billed=tool_actions_billed,
        extra_domains_billed=extra_domains_billed,
    )


def calculate_agent_run_preflight_credits(*, tool_action_count: int, domain_count: int) -> AgentRunCredits:
    # Minimum expected run charge: start cost + first minute + known tool/domain costs.
    return calculate_agent_run_credits(
        duration_seconds=1.0,
        tool_action_count=tool_action_count,
        domain_count=domain_count,
    )


async def check_credits_access(
    *,
    customer_id: str,
    required_balance: int,
    customer_data: Mapping[str, str] | None = None,
) -> tuple[bool, str | None]:
    needed = max(int(required_balance or 0), 0)
    if needed <= 0:
        return True, None

    payload: dict[str, Any] = {
        "customer_id": str(customer_id).strip(),
        "feature_id": "credits",
        "required_balance": needed,
    }
    if customer_data:
        payload["customer_data"] = dict(customer_data)

    retry_after_bootstrap = False
    try:
        check_data = await autumn_service.check_feature(payload)
    except AutumnError as exc:
        if exc.status_code != 404:
            raise
        retry_after_bootstrap = True
        check_data = {}

    allowed = check_data.get("allowed")
    if isinstance(allowed, bool) and allowed:
        return True, None

    if retry_after_bootstrap or not isinstance(allowed, bool) or allowed is False:
        await ensure_customer_default_plan(
            customer_id=customer_id,
            customer_name=(customer_data or {}).get("name"),
            customer_email=(customer_data or {}).get("email"),
        )
        check_data = await autumn_service.check_feature(payload)
        allowed = check_data.get("allowed")
        if isinstance(allowed, bool) and allowed:
            return True, None

    reason = str(
        check_data.get("message")
        or check_data.get("reason")
        or "Credit limit reached for this billing plan"
    ).strip()
    return False, reason or "Credit limit reached for this billing plan"


async def track_credits_usage(
    *,
    customer_id: str,
    value: int,
    customer_data: Mapping[str, str] | None = None,
) -> None:
    amount = max(int(value or 0), 0)
    if amount <= 0:
        return

    payload: dict[str, Any] = {
        "customer_id": str(customer_id).strip(),
        "feature_id": "credits",
        "value": amount,
    }
    if customer_data:
        payload["customer_data"] = dict(customer_data)
    await autumn_service.track_feature(payload)
