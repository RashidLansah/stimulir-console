"""
Internal Slack Notifications

Posts to the Stimulir team's #customer-success channel using the bot token
from the connected Stimulir Slack workspace (T0AJWQPGDFH).

Falls back to SLACK_INTERNAL_WEBHOOK_URL if no bot token is available.
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

# Stimulir internal Slack workspace
STIMULIR_SLACK_TEAM_ID = "T0AJWQPGDFH"
CUSTOMER_SUCCESS_CHANNEL = "#customer-success"


def _is_production_environment() -> bool:
    env = str(getattr(settings, "ENVIRONMENT", "development") or "").strip().lower()
    return env in {"prod", "production"}


async def _get_bot_token() -> str | None:
    """Resolve the Stimulir Slack bot token from the DB."""
    try:
        from app.core.database import get_async_session
        from app.services.communication_channels import read_channel_state_payload

        async with get_async_session() as db:
            state = await read_channel_state_payload(
                db, provider="slack", account_key=STIMULIR_SLACK_TEAM_ID.lower()
            )
            if state and isinstance(state.get("state"), dict):
                token = state["state"].get("botToken")
                if token and str(token).startswith("xoxb-"):
                    return str(token)
    except Exception as exc:
        logger.debug("Failed to resolve Stimulir Slack bot token: %s", exc)
    return None


async def post_to_customer_success(*, text: str, blocks: list | None = None) -> bool:
    """Post a message to #customer-success.

    Uses the bot token from the connected Stimulir workspace first,
    falls back to SLACK_INTERNAL_WEBHOOK_URL.
    Returns True on success, False on failure (never raises).
    """
    if not _is_production_environment():
        logger.info(
            "Skipping internal customer-success Slack notification outside production (environment=%s)",
            getattr(settings, "ENVIRONMENT", "development"),
        )
        return False

    # Try bot token (Slack API) first
    bot_token = await _get_bot_token()
    if bot_token:
        try:
            payload: dict[str, Any] = {
                "channel": CUSTOMER_SUCCESS_CHANNEL,
                "text": text,
            }
            if blocks:
                payload["blocks"] = blocks
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    "https://slack.com/api/chat.postMessage",
                    json=payload,
                    headers={"Authorization": f"Bearer {bot_token}"},
                )
                data = resp.json()
                if data.get("ok"):
                    return True
                logger.warning("Slack chat.postMessage failed: %s", data.get("error"))
        except Exception as exc:
            logger.warning("Slack bot token post failed: %s", exc)

    # Fallback: webhook
    webhook_url = (getattr(settings, "SLACK_INTERNAL_WEBHOOK_URL", "") or "").strip()
    if not webhook_url:
        logger.debug("No Slack bot token or webhook configured, skipping notification")
        return False

    try:
        payload = {"text": text}
        if blocks:
            payload["blocks"] = blocks
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(webhook_url, json=payload)
            if resp.status_code != 200:
                logger.warning("Slack webhook failed status=%s", resp.status_code)
                return False
        return True
    except Exception as exc:
        logger.warning("Slack webhook error: %s", exc)
        return False


async def notify_new_business_onboarded(
    *,
    user_email: str | None,
    user_name: str | None,
    business_name: str,
    business_id: str,
    industry: str | None = None,
    job_role: str | None = None,
    source: str = "chat_first_onboarding",
) -> bool:
    """Notify #customer-success when a new business + owner is onboarded."""
    name = user_name or user_email or "Unknown"

    text = f"New business onboarded: *{business_name}* by {name}"

    blocks = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": "New Business Onboarded", "emoji": True},
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*Business:*\n{business_name}"},
                {"type": "mrkdwn", "text": f"*Owner:*\n{name}"},
                {"type": "mrkdwn", "text": f"*Email:*\n{user_email or 'N/A'}"},
                {"type": "mrkdwn", "text": f"*Source:*\n{source}"},
            ],
        },
    ]

    if industry or job_role:
        fields = []
        if industry:
            fields.append({"type": "mrkdwn", "text": f"*Industry:*\n{industry}"})
        if job_role:
            fields.append({"type": "mrkdwn", "text": f"*Role:*\n{job_role}"})
        blocks.append({"type": "section", "fields": fields})

    blocks.append({
        "type": "context",
        "elements": [
            {"type": "mrkdwn", "text": f"Business ID: `{business_id}`"},
        ],
    })

    return await post_to_customer_success(text=text, blocks=blocks)
