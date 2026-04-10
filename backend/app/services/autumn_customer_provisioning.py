from __future__ import annotations

import logging
import json
from typing import Any
from uuid import UUID

from app.services.autumn import AutumnError, autumn_service

logger = logging.getLogger(__name__)

DEFAULT_FREE_PRODUCT_ID = "free"
CORE_SUBSCRIPTION_PRODUCT_IDS = frozenset({"free", "pro", "pro-annual"})
_ACTIVE_PRODUCT_STATUSES = frozenset({"active", "scheduled"})


def _has_nonempty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _normalize_customer_data(*, name: str | None, email: str | None) -> dict[str, str]:
    out: dict[str, str] = {}
    if _has_nonempty_text(name):
        out["name"] = str(name).strip()
    if _has_nonempty_text(email):
        out["email"] = str(email).strip()
    return out


def _should_sync_customer_profile(customer: dict[str, Any], desired: dict[str, str]) -> bool:
    if not desired:
        return False
    if _has_nonempty_text(desired.get("name")) and not _has_nonempty_text(customer.get("name")):
        return True
    if _has_nonempty_text(desired.get("email")) and not _has_nonempty_text(customer.get("email")):
        return True
    return False


def is_autumn_not_configured_error(exc: AutumnError) -> bool:
    if exc.status_code != 503:
        return False
    return "not configured" in str(exc.message or "").lower()


def _extract_active_product_ids(customer: dict[str, Any]) -> list[str]:
    products = customer.get("products")
    if not isinstance(products, list):
        return []

    active: list[str] = []
    for product in products:
        if not isinstance(product, dict):
            continue
        status = str(product.get("status") or "").strip().lower()
        if status not in _ACTIVE_PRODUCT_STATUSES:
            continue
        product_id = str(product.get("id") or "").strip().lower()
        if product_id:
            active.append(product_id)
    return active


def customer_has_active_core_plan(customer: dict[str, Any]) -> bool:
    return any(product_id in CORE_SUBSCRIPTION_PRODUCT_IDS for product_id in _extract_active_product_ids(customer))


def _is_duplicate_attach_error(exc: AutumnError) -> bool:
    if exc.status_code not in {400, 409}:
        return False
    message = str(exc.message or "").strip().lower()
    details_text = ""
    if exc.details is not None:
        try:
            details_text = json.dumps(exc.details).lower()
        except Exception:
            details_text = str(exc.details).lower()
    combined = f"{message} {details_text}".strip()
    return any(token in combined for token in ("already", "exists", "duplicate", "active"))


async def _ensure_customer_record(
    *,
    customer_id: str,
    name: str | None,
    email: str | None,
) -> dict[str, Any]:
    if not customer_id:
        raise ValueError("customer_id is required")

    customer_data = _normalize_customer_data(name=name, email=email)

    try:
        customer = await autumn_service.get_customer(customer_id=customer_id)
    except AutumnError as exc:
        if exc.status_code != 404:
            raise
        logger.info("Autumn customer missing for business %s, creating.", customer_id)
        return await autumn_service.create_customer(
            customer_id=customer_id,
            name=customer_data.get("name"),
            email=customer_data.get("email"),
        )

    if _should_sync_customer_profile(customer, customer_data):
        logger.info("Autumn customer missing profile fields for business %s, syncing.", customer_id)
        return await autumn_service.create_customer(
            customer_id=customer_id,
            name=customer_data.get("name"),
            email=customer_data.get("email"),
        )

    return customer


async def ensure_customer_default_plan(
    *,
    customer_id: UUID | str,
    customer_name: str | None,
    customer_email: str | None,
    default_product_id: str = DEFAULT_FREE_PRODUCT_ID,
) -> dict[str, Any]:
    safe_customer_id = str(customer_id).strip()
    if not safe_customer_id:
        raise ValueError("customer_id is required")

    customer = await _ensure_customer_record(
        customer_id=safe_customer_id,
        name=customer_name,
        email=customer_email,
    )
    if customer_has_active_core_plan(customer):
        return customer

    logger.info(
        "Autumn customer %s missing active core plan, attaching default product %s.",
        safe_customer_id,
        default_product_id,
    )
    try:
        await autumn_service.attach(
            {
                "customer_id": safe_customer_id,
                "product_id": default_product_id,
            }
        )
    except AutumnError as exc:
        if not _is_duplicate_attach_error(exc):
            raise
        logger.info(
            "Autumn default plan attach already satisfied for customer %s: %s",
            safe_customer_id,
            exc.message,
        )

    return await _ensure_customer_record(
        customer_id=safe_customer_id,
        name=customer_name,
        email=customer_email,
    )


async def ensure_business_customer(
    *,
    business_profile_id: UUID | str,
    business_name: str | None,
    owner_email: str | None,
) -> dict[str, Any]:
    customer_id = str(business_profile_id).strip()
    return await ensure_customer_default_plan(
        customer_id=customer_id,
        customer_name=business_name,
        customer_email=owner_email,
    )
