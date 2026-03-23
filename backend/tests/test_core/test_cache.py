"""Tests for the Redis-backed TTL cache layer.

These tests exercise the in-process fallback path (no Redis required) and
verify the public API contract: get/set/delete with TTL expiry, JSON
serialization, and pattern-based deletion.
"""

from __future__ import annotations

from time import monotonic
from unittest.mock import AsyncMock

import pytest

# ---------------------------------------------------------------------------
# Ensure the cache module always uses the in-process fallback during tests.
# We patch _redis_available so get_redis() returns None immediately.
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _force_local_cache(monkeypatch):
    """Disable Redis for all tests in this module, force in-process fallback."""
    import app.core.cache as cache_mod

    monkeypatch.setattr(cache_mod, "_redis_available", False)
    monkeypatch.setattr(cache_mod, "_redis_client", None)
    # Clear the local cache between tests
    cache_mod._LOCAL_CACHE.clear()
    yield
    cache_mod._LOCAL_CACHE.clear()


# ---------------------------------------------------------------------------
# Basic string get/set
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cache_set_and_get():
    from app.core.cache import cache_get, cache_set

    await cache_set("test:key1", "hello", ttl=60)
    result = await cache_get("test:key1")
    assert result == "hello"


@pytest.mark.asyncio
async def test_cache_get_miss():
    from app.core.cache import cache_get

    result = await cache_get("nonexistent:key")
    assert result is None


@pytest.mark.asyncio
async def test_cache_delete():
    from app.core.cache import cache_delete, cache_get, cache_set

    await cache_set("test:del", "value", ttl=60)
    assert await cache_get("test:del") == "value"

    await cache_delete("test:del")
    assert await cache_get("test:del") is None


# ---------------------------------------------------------------------------
# TTL expiry
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cache_ttl_expiry(monkeypatch):
    import app.core.cache as cache_mod
    from app.core.cache import cache_get, cache_set

    # Set with 1-second TTL
    await cache_set("test:ttl", "ephemeral", ttl=1)
    assert await cache_get("test:ttl") == "ephemeral"

    # Manually expire the entry by manipulating the local cache
    full_key = cache_mod.PREFIX + "test:ttl"
    if full_key in cache_mod._LOCAL_CACHE:
        _, value = cache_mod._LOCAL_CACHE[full_key]
        cache_mod._LOCAL_CACHE[full_key] = (monotonic() - 1, value)

    assert await cache_get("test:ttl") is None


# ---------------------------------------------------------------------------
# JSON helpers
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cache_json_roundtrip():
    from app.core.cache import cache_get_json, cache_set_json

    data = {"user_id": "abc-123", "is_admin": True, "count": 42}
    await cache_set_json("test:json", data, ttl=60)
    result = await cache_get_json("test:json")
    assert result == data


@pytest.mark.asyncio
async def test_cache_json_miss():
    from app.core.cache import cache_get_json

    result = await cache_get_json("nonexistent:json")
    assert result is None


@pytest.mark.asyncio
async def test_cache_json_corrupted_value():
    from app.core.cache import cache_get_json, cache_set

    # Store invalid JSON
    await cache_set("test:bad_json", "not-json{{{", ttl=60)
    result = await cache_get_json("test:bad_json")
    assert result is None


# ---------------------------------------------------------------------------
# Pattern deletion
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cache_delete_pattern():
    from app.core.cache import cache_delete_pattern, cache_get, cache_set

    await cache_set("scope:a:1", "v1", ttl=60)
    await cache_set("scope:a:2", "v2", ttl=60)
    await cache_set("scope:b:1", "v3", ttl=60)

    await cache_delete_pattern("scope:a:*")

    assert await cache_get("scope:a:1") is None
    assert await cache_get("scope:a:2") is None
    assert await cache_get("scope:b:1") == "v3"


# ---------------------------------------------------------------------------
# LRU eviction
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_local_cache_lru_eviction(monkeypatch):
    import app.core.cache as cache_mod
    from app.core.cache import cache_get, cache_set

    # Reduce max size for testing
    monkeypatch.setattr(cache_mod, "_LOCAL_CACHE_MAX", 5)

    for i in range(10):
        await cache_set(f"evict:{i}", f"val{i}", ttl=60)

    # Only the 5 most recent should survive
    assert len(cache_mod._LOCAL_CACHE) == 5

    # Oldest entries should be evicted
    assert await cache_get("evict:0") is None
    assert await cache_get("evict:4") is None
    # Newest should survive
    assert await cache_get("evict:9") == "val9"
    assert await cache_get("evict:8") == "val8"


# ---------------------------------------------------------------------------
# Redis lifecycle helpers
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_close_redis_noop_when_not_connected():
    """close_redis should not raise even if no client was created."""
    from app.core.cache import close_redis

    await close_redis()  # Should not raise


@pytest.mark.asyncio
async def test_reset_redis_state():
    import app.core.cache as cache_mod
    from app.core.cache import reset_redis_state

    # After forcing False, reset should allow retry
    assert cache_mod._redis_available is False
    reset_redis_state()
    assert cache_mod._redis_available is None


# ---------------------------------------------------------------------------
# Redis path (mocked)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cache_set_get_with_redis(monkeypatch):
    """When Redis is available, get/set should use Redis."""
    import app.core.cache as cache_mod

    mock_redis = AsyncMock()
    mock_redis.get = AsyncMock(return_value="redis_value")
    mock_redis.setex = AsyncMock()

    monkeypatch.setattr(cache_mod, "_redis_available", True)
    monkeypatch.setattr(cache_mod, "_redis_client", mock_redis)

    from app.core.cache import cache_get, cache_set

    await cache_set("redis:key", "redis_value", ttl=30)
    mock_redis.setex.assert_awaited_once()

    result = await cache_get("redis:key")
    assert result == "redis_value"
    mock_redis.get.assert_awaited_once()


@pytest.mark.asyncio
async def test_cache_falls_back_on_redis_error(monkeypatch):
    """If Redis raises, operations should fall back to local cache."""
    import app.core.cache as cache_mod

    mock_redis = AsyncMock()
    mock_redis.get = AsyncMock(side_effect=ConnectionError("Redis down"))
    mock_redis.setex = AsyncMock(side_effect=ConnectionError("Redis down"))

    monkeypatch.setattr(cache_mod, "_redis_available", True)
    monkeypatch.setattr(cache_mod, "_redis_client", mock_redis)

    from app.core.cache import cache_get, cache_set

    # Set should fall back to local
    await cache_set("fallback:key", "local_val", ttl=60)

    # Get from Redis fails, but local cache should have it
    result = await cache_get("fallback:key")
    assert result == "local_val"
