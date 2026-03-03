"""
Cleanup dud Autumn customers for organization-scoped billing.

Dud candidate definition (conservative):
- Autumn customer id maps to a known user id
- Autumn customer id does NOT map to a business profile id
- No active/scheduled non-free products
- No usage events for credits/tasks_per_agent

Usage:
  cd backend
  python scripts/cleanup_autumn_dud_customers.py            # dry-run
  python scripts/cleanup_autumn_dud_customers.py --apply    # delete candidates
"""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass
from pathlib import Path
import sys
from typing import Any

from sqlalchemy import select

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.database import get_async_session
from app.models.task import BusinessProfile
from app.models.user import User
from app.services.autumn import AutumnError, autumn_service


FEATURE_IDS = ["credits", "tasks_per_agent"]
PAGE_SIZE = 100
INCLUDE_ORPHANS = False
MAX_EVENT_TOTAL = 0
REQUIRE_EMPTY_EMAIL_FOR_ORPHANS = True


@dataclass
class Candidate:
    customer_id: str
    email: str | None
    active_products: list[str]
    event_total: int


def _extract_email(customer: dict[str, Any]) -> str | None:
    value = customer.get("email")
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _extract_active_products(products: list[dict[str, Any]]) -> list[str]:
    out: list[str] = []
    for product in products:
        if not isinstance(product, dict):
            continue
        product_id = str(product.get("id") or "").strip()
        if not product_id:
            continue
        scenario = str(product.get("scenario") or "").strip().lower()
        if scenario in {"active", "scheduled"}:
            out.append(product_id)
    return out


async def _load_customers() -> list[dict[str, Any]]:
    offset = 0
    all_customers: list[dict[str, Any]] = []
    while True:
        payload = await autumn_service.list_customers(limit=PAGE_SIZE, offset=offset)
        page = [item for item in payload.get("list", []) if isinstance(item, dict)]
        if not page:
            break
        all_customers.extend(page)
        if len(page) < PAGE_SIZE:
            break
        offset += len(page)
    return all_customers


async def _build_candidates() -> tuple[list[Candidate], int]:
    async with get_async_session() as db:
        users = (await db.execute(select(User.id, User.email))).all()
        profiles = (await db.execute(select(BusinessProfile.id))).scalars().all()

    user_id_to_email = {str(user_id): (email.strip().lower() if isinstance(email, str) else None) for user_id, email in users}
    user_ids = set(user_id_to_email.keys())
    business_ids = {str(profile_id) for profile_id in profiles}

    customers = await _load_customers()
    candidates: list[Candidate] = []

    for customer in customers:
        customer_id = str(customer.get("id") or "").strip()
        if not customer_id:
            continue

        # Keep business customers.
        if customer_id in business_ids:
            continue

        is_known_user = customer_id in user_ids
        if not is_known_user and not INCLUDE_ORPHANS:
            continue

        try:
            products = await autumn_service.list_products(customer_id=customer_id)
        except AutumnError as exc:
            if exc.status_code == 404:
                products = []
            else:
                raise
        active_products = _extract_active_products(products)
        has_non_free_active = any(product_id.lower() != "free" for product_id in active_products)
        if has_non_free_active:
            continue

        try:
            events_payload = await autumn_service.list_events(
                customer_id=customer_id,
                feature_ids=FEATURE_IDS,
                limit=1,
                offset=0,
            )
        except AutumnError as exc:
            if exc.status_code == 404:
                events_payload = {"events": [], "total": 0}
            else:
                raise
        total_raw = events_payload.get("total")
        if isinstance(total_raw, (int, float)):
            event_total = int(total_raw)
        else:
            event_total = len(events_payload.get("events", []))

        if event_total > MAX_EVENT_TOTAL:
            continue

        if not is_known_user and REQUIRE_EMPTY_EMAIL_FOR_ORPHANS:
            customer_email = _extract_email(customer)
            if customer_email:
                continue

        candidates.append(
            Candidate(
                customer_id=customer_id,
                email=_extract_email(customer) or user_id_to_email.get(customer_id),
                active_products=active_products,
                event_total=event_total,
            )
        )

    return candidates, len(customers)


async def main(apply: bool, delete_in_stripe: bool) -> int:
    candidates, total_customers = await _build_candidates()

    print(f"Autumn customers scanned: {total_customers}")
    print(f"Dud candidates: {len(candidates)}")
    for candidate in candidates:
        print(
            f"- {candidate.customer_id} "
            f"(email={candidate.email or 'n/a'}, active={candidate.active_products or ['free/none']}, events={candidate.event_total})"
        )

    if not apply:
        print("Dry run only. Re-run with --apply to delete these customers.")
        return 0

    deleted = 0
    failed = 0
    for candidate in candidates:
        try:
            await autumn_service.delete_customer(
                customer_id=candidate.customer_id,
                delete_in_stripe=delete_in_stripe,
            )
            deleted += 1
            print(f"deleted: {candidate.customer_id}")
        except AutumnError as exc:
            failed += 1
            print(f"failed: {candidate.customer_id} ({exc.status_code}: {exc.message})")

    print(f"Deleted: {deleted}")
    print(f"Failed: {failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Cleanup dud Autumn customers.")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Delete candidates (without this flag, script is dry-run).",
    )
    parser.add_argument(
        "--delete-in-stripe",
        action="store_true",
        help="Also delete linked Stripe customer records when provider supports it.",
    )
    parser.add_argument(
        "--include-orphans",
        action="store_true",
        help="Include customer IDs that are not in users table (and not business profile IDs).",
    )
    parser.add_argument(
        "--max-event-total",
        type=int,
        default=0,
        help="Maximum allowed events count for deletion candidates (default: 0).",
    )
    parser.add_argument(
        "--allow-orphan-email",
        action="store_true",
        help="If set with --include-orphans, allows deleting orphan customers even when email is present.",
    )
    args = parser.parse_args()
    INCLUDE_ORPHANS = bool(args.include_orphans)
    MAX_EVENT_TOTAL = max(int(args.max_event_total), 0)
    REQUIRE_EMPTY_EMAIL_FOR_ORPHANS = not bool(args.allow_orphan_email)
    raise SystemExit(asyncio.run(main(apply=bool(args.apply), delete_in_stripe=bool(args.delete_in_stripe))))
