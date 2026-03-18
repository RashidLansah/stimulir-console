"""Shared constants and utilities for the bookkeeper flow.

Centralizes types, constants, and small helper functions that are used
across bookkeeper_worker, bookkeeper_prompts, and accounting_publish_worker
to eliminate duplication.  No business logic lives here.
"""

import logging
from enum import Enum
from typing import Any

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Terminal-state enum
# ---------------------------------------------------------------------------

class BookkeeperTerminalState(str, Enum):
    """Terminal states a bookkeeping task can reach.

    Inherits from ``str`` so bare ``== "string"`` comparisons work without
    requiring callers to use ``.value``.
    """

    PUBLISHED_API_PENDING_BROWSER_RECONCILIATION = (
        "published_api_pending_browser_reconciliation"
    )
    APPROVED_RECONCILIATION = "approved_reconciliation"
    PUBLISHED_RECONCILIATION_API = "published_reconciliation_api"
    REAUTH_REQUIRED = "reauth_required"
    API_PUBLISH_FALLBACK_BROWSER = "api_publish_fallback_browser"


# ---------------------------------------------------------------------------
# Auth-wall block reasons
# ---------------------------------------------------------------------------

AUTH_WALL_BLOCK_REASONS: set[str] = {
    "waf_block",
    "login_wall",
    "policy_login_blocked",
}

# ---------------------------------------------------------------------------
# Generic statement tokens (used by bookkeeper_prompts for search-hint
# derivation — these tokens are too common to be useful search terms)
# ---------------------------------------------------------------------------

GENERIC_STATEMENT_TOKENS: set[str] = {
    "subscription",
    "invoice",
    "payment",
    "purchase",
    "card",
    "card_purchase",
    "charge",
    "spent",
    "received",
    "san",
    "francisco",
    "usa",
    "gbp",
    "usd",
    "eur",
    "max",
    "plan",
}

# ---------------------------------------------------------------------------
# Text / type helpers
# ---------------------------------------------------------------------------

def to_text(value: Any) -> str:
    """Coerce *value* to a stripped string, treating ``None`` as empty."""
    if value is None:
        return ""
    return str(value).strip()


def bookkeeping_mode(extracted: Any) -> str:
    """Return the canonical bookkeeping mode from task extracted_data.

    Returns ``"api_publish"`` when the task is configured for API-first
    publishing, otherwise ``"browser"`` (the default).
    """
    if not isinstance(extracted, dict):
        return "browser"
    raw = to_text(extracted.get("bookkeeping_mode")).lower()
    if raw in {"api_publish", "api", "publish"}:
        return "api_publish"
    return "browser"
