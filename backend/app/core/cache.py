"""Redis-backed TTL cache with in-process fallback.

Reduces database egress by caching frequently-queried auth and settings data.
Falls back to an in-process LRU cache if Redis is unavailable so that dev
environments without Redis still function normally.

Usage::

    from app.core.cache import cache_get_json, cache_set_json, cache_delete, TTL_SHORT

    # Read-through pattern
    cached = await cache_get_json(f"business_profile:{profile_id}")
    if cached is not None:
        return cached
    data = await _fetch_from_db(...)
    await cache_set_json(f"business_profile:{profile_id}", data, ttl=TTL_MEDIUM)
    return data

    # Invalidation (on write)
    await cache_delete(f"business_profile:{profile_id}")
"""

from __future__ import annotations

import json
import logging
from collections import OrderedDict
from time import monotonic
from typing import Any, Optional

import redis.asyncio as redis

from app.core.config import settings

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# TTL defaults (seconds)
# ---------------------------------------------------------------------------
TTL_SHORT = 30  # User lookups, membership checks
TTL_MEDIUM = 300  # Business settings, profiles (5 min)
TTL_LONG = 600  # Platform settings that rarely change (10 min)

# ---------------------------------------------------------------------------
# Cache key prefix -- all keys namespaced to avoid collisions with other
# Redis consumers (Celery, sessions, etc.)
# ---------------------------------------------------------------------------
PREFIX = "stimulir:cache:"

# ---------------------------------------------------------------------------
# Module-level state
# ---------------------------------------------------------------------------
_redis_client: Optional[redis.Redis] = None
_redis_available: Optional[bool] = None

# In-process fallback (bounded LRU with TTL)
_LOCAL_CACHE: OrderedDict[str, tuple[float, Any]] = OrderedDict()
_LOCAL_CACHE_MAX = 2048


# ---------------------------------------------------------------------------
# Redis lifecycle
# ---------------------------------------------------------------------------

async def get_redis() -> Optional[redis.Redis]:
    """Return the shared Redis client, or *None* if Redis is unreachable.

    On first call the function attempts a PING; if it fails the module
    remembers the failure and returns *None* immediately on subsequent calls
    until :func:`reset_redis_state` is called (e.g. on reconnect attempts in
    a health-check loop).
    """
    global _redis_client, _redis_available

    if _redis_available is False:
        return None
    if _redis_client is not None:
        return _redis_client

    try:
        client = redis.from_url(
            settings.REDIS_URL,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
        )
        await client.ping()
        _redis_client = client
        _redis_available = True
        logger.info("Redis cache connected: %s", settings.REDIS_URL)
        return _redis_client
    except Exception as exc:
        logger.warning("Redis unavailable, using in-process fallback cache: %s", exc)
        _redis_available = False
        return None


async def close_redis() -> None:
    """Gracefully close the Redis connection (call during app shutdown)."""
    global _redis_client, _redis_available
    if _redis_client is not None:
        try:
            await _redis_client.aclose()
        except Exception:
            pass
    _redis_client = None
    _redis_available = None


def reset_redis_state() -> None:
    """Allow a retry of the Redis connection on next :func:`get_redis` call."""
    global _redis_available
    _redis_available = None


# ---------------------------------------------------------------------------
# In-process fallback helpers
# ---------------------------------------------------------------------------

def _local_get(key: str) -> Any:
    """Read from the in-process TTL cache. Returns *None* on miss/expiry."""
    entry = _LOCAL_CACHE.get(key)
    if entry is None:
        return None
    expires_at, value = entry
    if expires_at < monotonic():
        _LOCAL_CACHE.pop(key, None)
        return None
    # Promote to most-recently-used end
    _LOCAL_CACHE.move_to_end(key)
    return value


def _local_set(key: str, value: Any, ttl: int) -> None:
    """Write to the in-process TTL cache, evicting LRU entries if needed."""
    _LOCAL_CACHE[key] = (monotonic() + ttl, value)
    _LOCAL_CACHE.move_to_end(key)
    while len(_LOCAL_CACHE) > _LOCAL_CACHE_MAX:
        _LOCAL_CACHE.popitem(last=False)


def _local_delete(key: str) -> None:
    """Remove a single key from the in-process cache."""
    _LOCAL_CACHE.pop(key, None)


# ---------------------------------------------------------------------------
# Public cache API -- string values
# ---------------------------------------------------------------------------

async def cache_get(key: str) -> Optional[str]:
    """Get a string value from cache (Redis first, then local fallback)."""
    full_key = PREFIX + key
    r = await get_redis()
    if r is not None:
        try:
            return await r.get(full_key)
        except Exception:
            logger.debug("Redis GET failed for %s, falling back to local", key, exc_info=True)
    return _local_get(full_key)


async def cache_set(key: str, value: str, ttl: int = TTL_SHORT) -> None:
    """Set a string value in cache with the given TTL (seconds)."""
    full_key = PREFIX + key
    r = await get_redis()
    if r is not None:
        try:
            await r.setex(full_key, ttl, value)
            return
        except Exception:
            logger.debug("Redis SETEX failed for %s, falling back to local", key, exc_info=True)
    _local_set(full_key, value, ttl)


async def cache_delete(key: str) -> None:
    """Delete a cache entry from both Redis and the local fallback."""
    full_key = PREFIX + key
    r = await get_redis()
    if r is not None:
        try:
            await r.delete(full_key)
        except Exception:
            logger.debug("Redis DELETE failed for %s", key, exc_info=True)
    _local_delete(full_key)


async def cache_delete_pattern(pattern: str) -> None:
    """Delete all keys matching a glob *pattern* (e.g. ``business_settings:*``).

    In the local fallback this is an O(n) scan; in Redis it uses SCAN to avoid
    blocking the server.
    """
    full_pattern = PREFIX + pattern
    r = await get_redis()
    if r is not None:
        try:
            cursor = 0
            while True:
                cursor, keys = await r.scan(cursor=cursor, match=full_pattern, count=100)
                if keys:
                    await r.delete(*keys)
                if cursor == 0:
                    break
        except Exception:
            logger.debug("Redis SCAN/DELETE failed for pattern %s", pattern, exc_info=True)

    # Always purge from local cache as well
    import fnmatch

    to_remove = [k for k in _LOCAL_CACHE if fnmatch.fnmatch(k, full_pattern)]
    for k in to_remove:
        _LOCAL_CACHE.pop(k, None)


# ---------------------------------------------------------------------------
# Public cache API -- JSON values
# ---------------------------------------------------------------------------

async def cache_get_json(key: str) -> Optional[dict]:
    """Get a JSON-deserialized dict from cache. Returns *None* on miss."""
    raw = await cache_get(key)
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        # Corrupted entry -- purge it
        await cache_delete(key)
        return None


async def cache_set_json(key: str, value: dict, ttl: int = TTL_SHORT) -> None:
    """Serialize *value* as JSON and store it in cache with the given TTL."""
    await cache_set(key, json.dumps(value, default=str), ttl)
