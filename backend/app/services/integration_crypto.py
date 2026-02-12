"""
Encryption utilities for per-business integration credentials.

We store opaque encrypted blobs in Postgres. This is distinct from browser context
crypto (backend/app/services/crypto.py) and uses a dedicated key.
"""

from __future__ import annotations

import base64
import os
from dataclasses import dataclass
from typing import Optional

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import settings


def _load_key() -> bytes:
    """
    Load the integration encryption key.

    Expected: base64-encoded 32 bytes.
    """
    raw = (getattr(settings, "INTEGRATION_ENCRYPTION_KEY", "") or "").strip() or (os.getenv("INTEGRATION_ENCRYPTION_KEY", "") or "").strip()
    if not raw:
        raise ValueError("INTEGRATION_ENCRYPTION_KEY not configured")
    key = base64.b64decode(raw)
    if len(key) != 32:
        raise ValueError("INTEGRATION_ENCRYPTION_KEY must decode to 32 bytes")
    return key


@dataclass(frozen=True)
class EncryptedSecret:
    """Envelope for encrypted data. Stored as base64(nonce + ciphertext)."""

    value: str


def encrypt_secret(plaintext: str) -> EncryptedSecret:
    if plaintext is None:
        raise ValueError("plaintext is required")
    key = _load_key()
    aesgcm = AESGCM(key)
    nonce = os.urandom(12)
    ct = aesgcm.encrypt(nonce, plaintext.encode("utf-8"), None)
    return EncryptedSecret(base64.b64encode(nonce + ct).decode("utf-8"))


def decrypt_secret(encrypted_b64: str) -> str:
    if not encrypted_b64:
        raise ValueError("encrypted value is required")
    key = _load_key()
    raw = base64.b64decode(encrypted_b64)
    if len(raw) < 13:
        raise ValueError("encrypted value is invalid")
    nonce = raw[:12]
    ct = raw[12:]
    aesgcm = AESGCM(key)
    pt = aesgcm.decrypt(nonce, ct, None)
    return pt.decode("utf-8")


def has_configured_key() -> bool:
    try:
        _load_key()
        return True
    except Exception:
        return False

