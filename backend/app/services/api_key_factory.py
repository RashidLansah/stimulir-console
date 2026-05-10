"""Customer API-key generation + hashing helpers.

Plaintext keys are returned to the caller exactly once at issue / rotate
time and are never persisted; only the blake3 hash is stored in the
license row. The hash is also embedded in the signed JWT so the deployed
hybrie runtime can verify presented keys without round-tripping to the
mint service.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

API_KEY_PREFIX = "hyb_"


def generate_api_key() -> str:
    """Generate a fresh customer API key.

    Format: ``hyb_`` + lowercase un-padded base32 of 32 random bytes.
    32 bytes (256 bits) of entropy is more than enough.
    """
    raw = secrets.token_bytes(32)
    encoded = base64.b32encode(raw).decode("ascii").rstrip("=").lower()
    return f"{API_KEY_PREFIX}{encoded}"


def hash_api_key(key: str) -> str:
    """Return the blake3 hex digest of ``key``.

    Falls back to BLAKE2b-256 if the ``blake3`` package is unavailable
    (only used in environments where the wheel can't install — the prod
    server expects blake3 so this fallback is purely a dev convenience).
    Use :func:`hash_algorithm` to discover which path is active.
    """
    try:
        import blake3  # type: ignore

        return blake3.blake3(key.encode("utf-8")).hexdigest()
    except Exception:
        return hashlib.blake2b(key.encode("utf-8"), digest_size=32).hexdigest()


def hash_algorithm() -> str:
    try:
        import blake3  # type: ignore  # noqa: F401

        return "blake3"
    except Exception:
        return "blake2b-256"


def constant_time_equals(a: str, b: str) -> bool:
    """Compare two hex digests in constant time."""
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


__all__ = [
    "API_KEY_PREFIX",
    "constant_time_equals",
    "generate_api_key",
    "hash_algorithm",
    "hash_api_key",
]
