"""
Backfill org-scoped Autumn customers for existing business profiles.

Usage:
  cd backend
  python scripts/backfill_autumn_business_customers.py                  # dry run
  python scripts/backfill_autumn_business_customers.py --apply          # create/sync
  python scripts/backfill_autumn_business_customers.py --apply --business-id <uuid>
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
import sys
import uuid

from sqlalchemy import select

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.database import get_async_session
from app.models.task import BusinessProfile
from app.models.user import ProfileMember, User, UserRole
from app.services.autumn import AutumnError, autumn_service
from app.services.autumn_customer_provisioning import (
    ensure_business_customer,
    is_autumn_not_configured_error,
)


def _has_nonempty_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _should_sync(customer: dict, desired_name: str | None, desired_email: str | None) -> bool:
    if _has_nonempty_text(desired_name) and not _has_nonempty_text(customer.get("name")):
        return True
    if _has_nonempty_text(desired_email) and not _has_nonempty_text(customer.get("email")):
        return True
    return False


async def _resolve_owner_email(*, profile_id: uuid.UUID) -> str | None:
    async with get_async_session() as db:
        owner_result = await db.execute(
            select(User.email)
            .join(ProfileMember, ProfileMember.user_id == User.id)
            .where(
                ProfileMember.profile_id == profile_id,
                ProfileMember.role == UserRole.OWNER.value,
            )
            .order_by(ProfileMember.joined_at.asc())
            .limit(1)
        )
        owner_email = owner_result.scalar_one_or_none()
        if isinstance(owner_email, str) and owner_email.strip():
            return owner_email.strip()
        return None


async def _load_profiles(target_ids: set[uuid.UUID] | None) -> list[BusinessProfile]:
    async with get_async_session() as db:
        query = select(BusinessProfile).order_by(BusinessProfile.created_at.asc())
        if target_ids:
            query = query.where(BusinessProfile.id.in_(target_ids))
        rows = await db.execute(query)
        return list(rows.scalars().all())


async def main(*, apply: bool, business_ids: list[str]) -> int:
    parsed_ids: set[uuid.UUID] = set()
    for raw in business_ids:
        text = str(raw or "").strip()
        if not text:
            continue
        parsed_ids.add(uuid.UUID(text))

    profiles = await _load_profiles(parsed_ids or None)
    if not profiles:
        print("No business profiles found.")
        return 0

    print(f"Profiles scanned: {len(profiles)}")

    missing = 0
    sync_needed = 0
    unchanged = 0
    created = 0
    synced = 0
    failed = 0

    for profile in profiles:
        customer_id = str(profile.id)
        name = str(profile.name or "").strip() or None
        owner_email = await _resolve_owner_email(profile_id=profile.id)

        try:
            customer = await autumn_service.get_customer(customer_id=customer_id)
            needs_sync = _should_sync(customer, name, owner_email)
            if needs_sync:
                sync_needed += 1
                print(f"[sync-needed] {customer_id} name={name!r} owner_email={owner_email!r}")
                if apply:
                    await ensure_business_customer(
                        business_profile_id=profile.id,
                        business_name=name,
                        owner_email=owner_email,
                    )
                    synced += 1
                    print(f"[synced] {customer_id}")
            else:
                unchanged += 1
                print(f"[ok] {customer_id}")
            continue
        except AutumnError as exc:
            if is_autumn_not_configured_error(exc):
                print(f"[error] Autumn not configured: {exc.message}")
                return 1
            if exc.status_code != 404:
                failed += 1
                print(f"[error] {customer_id} ({exc.status_code}: {exc.message})")
                continue

        missing += 1
        print(f"[missing] {customer_id} name={name!r} owner_email={owner_email!r}")
        if apply:
            try:
                await ensure_business_customer(
                    business_profile_id=profile.id,
                    business_name=name,
                    owner_email=owner_email,
                )
                created += 1
                print(f"[created] {customer_id}")
            except AutumnError as exc:
                failed += 1
                print(f"[error] {customer_id} create failed ({exc.status_code}: {exc.message})")

    print("---")
    print(f"missing={missing} sync_needed={sync_needed} unchanged={unchanged}")
    if apply:
        print(f"created={created} synced={synced} failed={failed}")
    else:
        print("Dry run only. Re-run with --apply to create/sync missing customers.")

    return 0 if failed == 0 else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Backfill Autumn customers for business profiles.")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Create/sync customer records in Autumn. Default is dry-run.",
    )
    parser.add_argument(
        "--business-id",
        action="append",
        default=[],
        help="Optional business profile UUID (can be repeated).",
    )
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main(apply=bool(args.apply), business_ids=list(args.business_id or []))))
