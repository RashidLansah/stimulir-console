"""Shared MCP bearer-key authentication.

External MCP clients (Claude Desktop etc.) pass their Stimulir API key as a
per-tool-call argument named ``stimulir_api_key``. This helper hashes the
presented key with the same blake3 algorithm used at issue time
(:mod:`app.services.api_key_factory`) and looks the row up in ``api_keys``.

Two failure modes return ``None`` rather than raising:

- The presented key does not match any row.
- The matching row has ``revoked_at != NULL`` (the key has been revoked).

Callers are expected to translate ``None`` into a tool-shaped error payload
(see ``ERROR_INVALID_API_KEY`` in each server module).
"""
from __future__ import annotations

import logging
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.models.engineering_compute import ApiKey
from app.services.api_key_factory import hash_api_key

logger = logging.getLogger(__name__)

# Keys must look like ``hyb_<base32>``; anything shorter than the prefix is
# rejected before we even hit the DB.
_MIN_KEY_LENGTH: Final[int] = 8


async def resolve_workspace(
    db: AsyncSession,
    *,
    stimulir_api_key: str,
) -> ApiKey | None:
    """Look up the ``ApiKey`` row corresponding to ``stimulir_api_key``.

    Returns the row when (and only when) the blake3 hash matches an existing
    row whose ``revoked_at`` is ``NULL``. Returns ``None`` on miss, revoked,
    empty input, or any database error — callers must treat ``None`` as an
    unauthenticated request.

    The full key is never logged. On miss we log the first 7 characters of
    the presented key (the public ``hyb_xxx`` prefix only) to aid support
    diagnostics; on hit we log only the redacted ``prefix`` column.
    """
    if not isinstance(stimulir_api_key, str):
        return None
    if len(stimulir_api_key) < _MIN_KEY_LENGTH:
        return None

    try:
        digest = hash_api_key(stimulir_api_key)
    except (TypeError, ValueError) as exc:
        logger.warning("mcp auth: failed to hash presented key: %s", exc)
        return None

    try:
        result = await db.execute(
            select(ApiKey).where(ApiKey.api_key_hash == digest).limit(1)
        )
        row: ApiKey | None = result.scalar_one_or_none()
    except (RuntimeError, OSError) as exc:
        logger.warning("mcp auth: database lookup failed: %s", exc)
        return None
    except Exception as exc:  # noqa: BLE001 — bound to db driver-specific errors
        logger.warning("mcp auth: unexpected database error: %s", exc)
        return None

    if row is None:
        logger.info(
            "mcp auth: presented key %s did not match any row",
            stimulir_api_key[:7],
        )
        return None

    if row.revoked_at is not None:
        logger.info("mcp auth: presented key %s is revoked", row.prefix)
        return None

    return row


__all__ = ["resolve_workspace"]
