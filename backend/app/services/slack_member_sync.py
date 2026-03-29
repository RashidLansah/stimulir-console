"""Sync Slack workspace members after OAuth install.

Fetches users.list from Slack API and upserts into slack_workspace_members table.
Used by the chase flow to resolve recipient names/emails to Slack user IDs for DMs.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.communication import SlackWorkspaceMember

logger = logging.getLogger(__name__)


async def sync_slack_workspace_members(
    db: AsyncSession,
    *,
    bot_token: str,
    team_id: str,
    business_profile_id: UUID,
) -> int:
    """Fetch all workspace members from Slack and upsert into DB.

    Returns the number of members synced.
    """
    members = await _fetch_slack_members(bot_token)
    if not members:
        logger.warning("No members returned from Slack users.list for team %s", team_id)
        return 0

    synced = 0
    now = datetime.utcnow()

    for member in members:
        slack_user_id = str(member.get("id") or "").strip()
        if not slack_user_id:
            continue

        profile = member.get("profile") or {}
        display_name = (
            str(profile.get("display_name") or "").strip()
            or str(profile.get("display_name_normalized") or "").strip()
            or str(member.get("name") or "").strip()
        )
        real_name = (
            str(profile.get("real_name") or "").strip()
            or str(profile.get("real_name_normalized") or "").strip()
            or str(member.get("real_name") or "").strip()
        )
        email = str(profile.get("email") or "").strip() or None
        avatar_url = str(
            profile.get("image_192") or profile.get("image_72") or profile.get("image_48") or ""
        ).strip() or None
        tz = str(member.get("tz") or "").strip() or None

        # Stash additional profile fields in metadata
        meta: dict[str, Any] = {}
        for key in ("first_name", "last_name", "title", "phone", "status_text", "status_emoji", "pronouns"):
            val = str(profile.get(key) or "").strip()
            if val:
                meta[key] = val
        if member.get("is_owner"):
            meta["is_owner"] = True
        if member.get("is_primary_owner"):
            meta["is_primary_owner"] = True
        if member.get("is_restricted"):
            meta["is_restricted"] = True
        if member.get("is_ultra_restricted"):
            meta["is_ultra_restricted"] = True
        slack_username = str(member.get("name") or "").strip()
        if slack_username:
            meta["username"] = slack_username

        # Upsert
        existing = await db.execute(
            select(SlackWorkspaceMember).where(
                and_(
                    SlackWorkspaceMember.business_profile_id == business_profile_id,
                    SlackWorkspaceMember.team_id == team_id,
                    SlackWorkspaceMember.slack_user_id == slack_user_id,
                )
            )
        )
        row = existing.scalar_one_or_none()

        if row:
            row.display_name = display_name or row.display_name
            row.real_name = real_name or row.real_name
            row.email = email or row.email
            row.is_bot = bool(member.get("is_bot"))
            row.is_admin = bool(member.get("is_admin"))
            row.is_deleted = bool(member.get("deleted"))
            row.avatar_url = avatar_url or row.avatar_url
            row.timezone = tz or row.timezone
            row.metadata_json = {**(row.metadata_json or {}), **meta}
            row.synced_at = now
        else:
            row = SlackWorkspaceMember(
                business_profile_id=business_profile_id,
                team_id=team_id,
                slack_user_id=slack_user_id,
                display_name=display_name or None,
                real_name=real_name or None,
                email=email,
                is_bot=bool(member.get("is_bot")),
                is_admin=bool(member.get("is_admin")),
                is_deleted=bool(member.get("deleted")),
                avatar_url=avatar_url,
                timezone=tz,
                metadata_json=meta,
                synced_at=now,
            )
            db.add(row)
        synced += 1

    await db.flush()
    logger.info("Synced %d Slack members for team %s (business %s)", synced, team_id, business_profile_id)
    return synced


async def resolve_slack_user_id(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    team_id: str,
    recipient: str,
) -> str | None:
    """Resolve a recipient name/email to a Slack user ID.

    Matches against display_name, real_name, and email (case-insensitive).
    Returns the slack_user_id or None.
    """
    recipient_lower = recipient.strip().lower()
    if not recipient_lower:
        return None

    # Fetch active (non-bot, non-deleted) members for this workspace
    # Use func.upper for case-insensitive team_id matching
    from sqlalchemy import func
    result = await db.execute(
        select(SlackWorkspaceMember).where(
            and_(
                SlackWorkspaceMember.business_profile_id == business_profile_id,
                func.upper(SlackWorkspaceMember.team_id) == team_id.upper(),
                SlackWorkspaceMember.is_bot.is_(False),
                SlackWorkspaceMember.is_deleted.is_(False),
            )
        )
    )
    members = result.scalars().all()

    # Exact match first (email, display_name, real_name, username)
    for m in members:
        if m.email and m.email.lower() == recipient_lower:
            return m.slack_user_id
        if m.display_name and m.display_name.lower() == recipient_lower:
            return m.slack_user_id
        if m.real_name and m.real_name.lower() == recipient_lower:
            return m.slack_user_id
        meta = m.metadata_json or {}
        username = str(meta.get("username") or "").lower()
        if username and username == recipient_lower:
            return m.slack_user_id
        first = str(meta.get("first_name") or "").lower()
        last = str(meta.get("last_name") or "").lower()
        if first and last and f"{first} {last}" == recipient_lower:
            return m.slack_user_id

    # Partial match (contains)
    for m in members:
        meta = m.metadata_json or {}
        name_parts = [
            (m.display_name or "").lower(),
            (m.real_name or "").lower(),
            (m.email or "").split("@")[0].lower() if m.email else "",
            str(meta.get("username") or "").lower(),
            str(meta.get("first_name") or "").lower(),
        ]
        for part in name_parts:
            if part and (recipient_lower in part or part in recipient_lower):
                return m.slack_user_id

    return None


async def _fetch_slack_members(bot_token: str) -> list[dict[str, Any]]:
    """Paginate through Slack users.list API."""
    all_members: list[dict[str, Any]] = []
    cursor = None

    async with httpx.AsyncClient(timeout=30.0) as client:
        for _ in range(20):  # safety limit
            params: dict[str, Any] = {"limit": 200}
            if cursor:
                params["cursor"] = cursor

            resp = await client.get(
                "https://slack.com/api/users.list",
                params=params,
                headers={
                    "Authorization": f"Bearer {bot_token}",
                    "Accept": "application/json",
                },
            )
            resp.raise_for_status()
            data = resp.json()

            if not data.get("ok"):
                logger.warning("Slack users.list failed: %s", data.get("error"))
                break

            members = data.get("members") or []
            all_members.extend(members)

            cursor = (data.get("response_metadata") or {}).get("next_cursor")
            if not cursor:
                break

    return all_members
