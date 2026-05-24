"""Resolver for operator-managed inference (MI) credentials.

The MI proxy (``app.api.v1.inference_proxy._handle_mi``) used to read
``settings.HYBRIE_API_KEY`` directly. That blocked secret rotation without
a container restart and left no audit trail. The new flow:

    customer hyb_* key  ->  proxy  ->  resolver.get_managed_inference_credential
                                            (60s in-process cache, asyncio.Lock-guarded)
                                            ->  decrypt + return ResolvedCredential
    ->  hybrie_inference_client (overridden api_key + base_url)  ->  upstream

Fallback chain (in priority order):

1. Active row from ``platform_inference_config`` (DB)
2. ``settings.HYBRIE_API_KEY`` env var — logged once at INFO when first used
3. ``None`` — caller (the proxy) decides the user-facing failure mode (503)

Cache invariants:

- Per-provider entry, TTL ``_CACHE_TTL_SECONDS`` (60 s default).
- Refresh is serialised by an ``asyncio.Lock`` per provider so a stampede
  on cache expiry results in exactly one SELECT + one decrypt.
- Mutating endpoints MUST call ``invalidate_cache(provider)`` so the next
  request picks up the rotation immediately.

Security:

- Decrypted secrets are kept only in the returned ``ResolvedCredential``
  and in the cache entry. Neither is logged. The cache is in-process —
  not persisted, not serialised.
- Errors decrypting a row are surfaced as ``None`` (treated as "no active
  credential") with a WARNING log carrying the row id but never the
  ciphertext.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.platform_inference_config import PlatformInferenceConfig
from app.services.integration_crypto import decrypt_secret

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Public dataclass — never includes the raw row
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class ResolvedCredential:
    """A managed-inference credential the proxy can use for one upstream call.

    Attributes
    ----------
    row_id:
        Primary key of the source row in ``platform_inference_config``.
        ``None`` when the credential was resolved from the env-var
        fallback path (no DB row).
    provider:
        Provider slug, e.g. ``"nebius"``.
    plaintext_secret:
        Decrypted upstream bearer / secret. Never log this value.
    base_url:
        Per-row override of ``settings.HYBRIE_API_URL``. ``None`` means
        "use the global default" — the proxy applies the fallback.
    status:
        Row status (``active`` / ``disabled`` / ``invalid``). For
        env-fallback resolution, set to ``"env_fallback"`` so callers can
        distinguish.
    last_verified_at:
        Last successful upstream ping (``None`` for env-fallback rows).
    """

    row_id: Optional[UUID]
    provider: str
    plaintext_secret: str
    base_url: Optional[str]
    status: str
    last_verified_at: Optional[datetime]


# ---------------------------------------------------------------------------
# Cache internals
# ---------------------------------------------------------------------------


_CACHE_TTL_SECONDS: float = 60.0

# Cached resolved credential + the monotonic clock at insertion time.
_cache: dict[str, tuple[float, ResolvedCredential]] = {}
# Per-provider lock — refresh + cache write are serialised.
_provider_locks: dict[str, asyncio.Lock] = {}
# Guard for the locks dict itself (rare contention; just lazy init).
_locks_creation_lock = asyncio.Lock()

# One-time "env fallback in use" warning per provider so we don't spam.
_env_fallback_warned: set[str] = set()


def _now_monotonic() -> float:
    return time.monotonic()


async def _get_provider_lock(provider: str) -> asyncio.Lock:
    """Return (or lazily create) the per-provider refresh lock."""
    lock = _provider_locks.get(provider)
    if lock is not None:
        return lock
    async with _locks_creation_lock:
        lock = _provider_locks.get(provider)
        if lock is None:
            lock = asyncio.Lock()
            _provider_locks[provider] = lock
        return lock


def _read_cache(provider: str) -> Optional[ResolvedCredential]:
    entry = _cache.get(provider)
    if entry is None:
        return None
    inserted_at, value = entry
    if _now_monotonic() - inserted_at >= _CACHE_TTL_SECONDS:
        return None
    return value


def _write_cache(provider: str, value: ResolvedCredential) -> None:
    _cache[provider] = (_now_monotonic(), value)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


async def get_managed_inference_credential(
    db: AsyncSession,
    *,
    provider: str = "nebius",
    force_refresh: bool = False,
) -> Optional[ResolvedCredential]:
    """Resolve the active credential for ``provider``.

    Cache key is ``provider``. TTL is 60 s. On miss / expiry / explicit
    ``force_refresh`` the function takes the per-provider lock, queries
    the active row, decrypts the secret, and caches the result.

    Returns ``None`` when neither an active DB row nor an env-var
    fallback is available — the caller decides the user-facing response.
    """
    if not force_refresh:
        cached = _read_cache(provider)
        if cached is not None:
            return cached

    lock = await _get_provider_lock(provider)
    async with lock:
        # Re-check the cache inside the lock so a stampede converges to
        # one SELECT + one decrypt rather than N.
        if not force_refresh:
            cached = _read_cache(provider)
            if cached is not None:
                return cached

        resolved = await _resolve_from_db(db, provider=provider)
        if resolved is None:
            resolved = _resolve_from_env(provider=provider)

        if resolved is not None:
            _write_cache(provider, resolved)
        return resolved


def invalidate_cache(provider: Optional[str] = None) -> None:
    """Force a cache miss on the next ``get_managed_inference_credential`` call.

    Call this from admin mutation endpoints after rotating / activating /
    verifying / soft-deleting a config row so the next inference request
    picks up the change immediately rather than waiting for TTL expiry.

    Passing ``provider=None`` clears the cache for every provider — handy
    in tests and for the "blast cache" admin button.
    """
    if provider is None:
        _cache.clear()
        return
    _cache.pop(provider, None)


# ---------------------------------------------------------------------------
# Internal resolution helpers
# ---------------------------------------------------------------------------


async def _resolve_from_db(
    db: AsyncSession, *, provider: str
) -> Optional[ResolvedCredential]:
    """SELECT the active row + decrypt. Returns ``None`` on miss or error."""
    try:
        result = await db.execute(
            select(PlatformInferenceConfig).where(
                PlatformInferenceConfig.provider == provider,
                PlatformInferenceConfig.status == "active",
            )
        )
    except SQLAlchemyError as exc:
        logger.warning(
            "platform_inference_resolver db lookup failed provider=%s err=%s",
            provider,
            exc,
        )
        return None

    row: Optional[PlatformInferenceConfig] = result.scalar_one_or_none()
    if row is None:
        return None

    try:
        plaintext = decrypt_secret(row.encrypted_secret)
    except (ValueError, TypeError) as exc:
        logger.warning(
            "platform_inference_resolver decrypt failed provider=%s row_id=%s err=%s",
            provider,
            row.id,
            exc,
        )
        return None

    return ResolvedCredential(
        row_id=row.id,
        provider=row.provider,
        plaintext_secret=plaintext,
        base_url=(row.upstream_base_url or None),
        status=row.status,
        last_verified_at=row.last_verified_at,
    )


def _resolve_from_env(*, provider: str) -> Optional[ResolvedCredential]:
    """Fallback to ``settings.HYBRIE_API_KEY`` when no active DB row exists."""
    env_secret = (getattr(settings, "HYBRIE_API_KEY", "") or "").strip()
    if not env_secret:
        return None

    if provider not in _env_fallback_warned:
        _env_fallback_warned.add(provider)
        logger.info(
            "platform_inference_resolver provider=%s falling back to "
            "settings.HYBRIE_API_KEY env var — operator should provision "
            "a platform_inference_config row to enable rotation",
            provider,
        )

    return ResolvedCredential(
        row_id=None,
        provider=provider,
        plaintext_secret=env_secret,
        base_url=(getattr(settings, "HYBRIE_API_URL", None) or None),
        status="env_fallback",
        last_verified_at=None,
    )


__all__ = [
    "ResolvedCredential",
    "get_managed_inference_credential",
    "invalidate_cache",
]
