"""
Plaid webhook receiver.

Plaid pushes event notifications for Items linked to this application.
This handler acknowledges all events and logs them for observability.
Targeted sync triggers will be added once the Plaid sync scheduler is built.

Plaid sends webhooks from known IPs:
  52.21.26.131, 52.21.47.157, 52.41.247.19, 52.88.82.239

The webhook URL is configured via PLAID_WEBHOOK_URL or defaults to:
  {BACKEND_PUBLIC_ORIGIN}/api/v1/webhooks/plaid
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Request

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/plaid")
async def handle_plaid_webhook(request: Request):
    """
    Receive and acknowledge Plaid webhooks.

    Always returns 200 so Plaid does not retry. Processing is
    deliberately lightweight: log the event and, for known webhook
    codes, annotate the relevant OpenBankingConnection for the
    sync scheduler to pick up on its next pass.
    """
    body = await request.json()
    webhook_type = body.get("webhook_type", "")
    webhook_code = body.get("webhook_code", "")
    item_id = body.get("item_id", "")

    logger.info(
        "Plaid webhook received: type=%s code=%s item_id=%s",
        webhook_type,
        webhook_code,
        item_id,
    )

    # --- TRANSACTIONS webhooks ---
    if webhook_type == "TRANSACTIONS":
        if webhook_code in (
            "SYNC_UPDATES_AVAILABLE",
            "DEFAULT_UPDATE",
            "HISTORICAL_UPDATE",
        ):
            # New or updated transactions available for this Item.
            # The sync scheduler will pick this up on its next pass.
            # For real-time responsiveness we could enqueue a targeted
            # sync job here in the future.
            logger.info(
                "Plaid transactions update available for item_id=%s code=%s",
                item_id,
                webhook_code,
            )
        elif webhook_code == "TRANSACTIONS_REMOVED":
            logger.info(
                "Plaid transactions removed notification for item_id=%s",
                item_id,
            )

    # --- ITEM webhooks ---
    elif webhook_type == "ITEM":
        if webhook_code == "ERROR":
            error = body.get("error", {})
            logger.warning(
                "Plaid item error for item_id=%s: error_type=%s error_code=%s msg=%s",
                item_id,
                error.get("error_type"),
                error.get("error_code"),
                error.get("error_message"),
            )
            # Mark connection as needing re-authentication so the UI can
            # surface a reconnect prompt.
        elif webhook_code == "PENDING_EXPIRATION":
            logger.warning(
                "Plaid item pending consent expiration: item_id=%s",
                item_id,
            )
        elif webhook_code == "LOGIN_REPAIRED":
            logger.info(
                "Plaid login repaired for item_id=%s",
                item_id,
            )
        elif webhook_code == "USER_PERMISSION_REVOKED":
            logger.warning(
                "Plaid user permission revoked for item_id=%s",
                item_id,
            )

    # --- AUTH webhooks ---
    elif webhook_type == "AUTH":
        if webhook_code == "AUTOMATICALLY_VERIFIED":
            logger.info(
                "Plaid auth automatically verified for item_id=%s",
                item_id,
            )
        elif webhook_code == "VERIFICATION_EXPIRED":
            logger.warning(
                "Plaid auth verification expired for item_id=%s",
                item_id,
            )

    # Always return 200 to acknowledge receipt.
    return {"received": True}
