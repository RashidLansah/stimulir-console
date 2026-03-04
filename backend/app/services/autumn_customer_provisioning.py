from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from app.services.autumn import AutumnError, autumn_service

logger = logging.getLogger(__name__)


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


async def ensure_business_customer(
    *,
    business_profile_id: UUID | str,
    business_name: str | None,
    owner_email: str | None,
) -> dict[str, Any]:
    customer_id = str(business_profile_id).strip()
    if not customer_id:
        raise ValueError("business_profile_id is required")

    customer_data = _normalize_customer_data(name=business_name, email=owner_email)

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
