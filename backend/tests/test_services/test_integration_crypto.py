import base64
import os

import pytest

from app.services.integration_crypto import decrypt_secret, encrypt_secret


def test_encrypt_decrypt_roundtrip(monkeypatch):
    key = base64.b64encode(b"x" * 32).decode("utf-8")
    monkeypatch.setenv("INTEGRATION_ENCRYPTION_KEY", key)
    # Settings are read from env via pydantic-settings at import time, but decrypt/encrypt
    # also checks os.environ as a fallback.
    plaintext = "super-secret-token"
    enc = encrypt_secret(plaintext).value
    assert isinstance(enc, str)
    assert enc != plaintext
    dec = decrypt_secret(enc)
    assert dec == plaintext


def test_missing_key_raises(monkeypatch):
    monkeypatch.delenv("INTEGRATION_ENCRYPTION_KEY", raising=False)
    # Also clear the already-instantiated settings value (pydantic caches settings at import time).
    import app.core.config as config_module
    monkeypatch.setattr(config_module.settings, "INTEGRATION_ENCRYPTION_KEY", "", raising=False)
    with pytest.raises(ValueError):
        encrypt_secret("x")
