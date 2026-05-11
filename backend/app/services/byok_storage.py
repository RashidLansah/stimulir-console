"""BYOK (bring-your-own-keys) provider-key storage.

Customers on the ``byo_keys`` inference mode upload their own provider
API keys (OpenAI, Anthropic, Gemini, etc.). We store them in AWS Secrets
Manager in production and in an envelope-encrypted DB column in dev.

The deployed hybrie runtime reads them out of Secrets Manager directly
using the customer's IAM role (or via a presigned secret URL — the prod
side's choice). The license-mint service only stores / rotates / deletes.

Selection at runtime is driven by ``BYOK_STORAGE_BACKEND``:

- ``encrypted_db`` (default for dev) — AES-GCM-encrypted JSON, opaque
  string returned as the "ARN" so callers can look it up later.
- ``aws_secrets_manager`` — real AWS Secrets Manager.
"""
from __future__ import annotations

import base64
import functools
import json
import logging
import os
from abc import ABC, abstractmethod
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

logger = logging.getLogger(__name__)

# A short namespace tag we paste in front of every encrypted-db "ARN" so
# the heartbeat / runtime side can immediately distinguish dev keys from
# prod ones.
_ENCRYPTED_DB_PREFIX = "encdb-v1:"


class ByokStorage(ABC):
    @abstractmethod
    def store(
        self,
        license_id: str,
        provider_keys: dict[str, str],
        *,
        existing_arn: str | None = None,
    ) -> str:
        """Persist provider keys for ``license_id``.

        Returns an opaque identifier (Secrets Manager ARN, or our own
        prefixed token in encrypted-db mode) that should be stored on the
        license row.
        """

    @abstractmethod
    def retrieve(self, secret_arn: str) -> dict[str, str]:
        """Return the stored ``{provider: api_key}`` mapping."""

    @abstractmethod
    def delete(self, secret_arn: str) -> None: ...


# ---------------------------------------------------------------------------
# AES-GCM helpers for the encrypted-db backend
# ---------------------------------------------------------------------------


def _load_context_key() -> bytes:
    raw = os.environ.get("CONTEXT_ENCRYPTION_KEY", "").strip()
    if not raw:
        # Dev convenience: derive an ephemeral key. In production the env
        # var is required (BYOK rows would not survive a restart).
        logger.warning(
            "CONTEXT_ENCRYPTION_KEY not set — using ephemeral BYOK encryption key"
        )
        return AESGCM.generate_key(bit_length=256)
    try:
        decoded = base64.b64decode(raw)
    except Exception as exc:  # pragma: no cover
        raise RuntimeError(
            "CONTEXT_ENCRYPTION_KEY must be base64-encoded 32-byte key"
        ) from exc
    if len(decoded) not in (16, 24, 32):
        raise RuntimeError(
            "CONTEXT_ENCRYPTION_KEY must decode to 16/24/32 bytes for AES-GCM"
        )
    return decoded


# ---------------------------------------------------------------------------
# Encrypted-DB backend (dev fallback)
# ---------------------------------------------------------------------------


class EncryptedDbByokStorage(ByokStorage):
    """In-row AES-GCM encrypted JSON. Stored verbatim in
    ``licenses.byok_secret_arn`` with the prefix `encdb-v1:`.

    Layout inside the prefixed token::

        encdb-v1:<base64-url(nonce)>.<base64-url(ciphertext+tag)>

    The "license_id" is bound into the AAD so a swapped row cannot decrypt.
    """

    def __init__(self, key: bytes | None = None) -> None:
        self._key = key or _load_context_key()
        self._aesgcm = AESGCM(self._key)
        # In a multi-instance deployment we need shared storage. For the
        # encrypted_db backend the secret blob lives directly in
        # licenses.byok_secret_arn (it IS the "ARN"), so no extra table is
        # needed. The class only does the crypto.

    def _encrypt(self, license_id: str, plaintext: bytes) -> str:
        nonce = os.urandom(12)
        aad = license_id.encode("utf-8")
        ct = self._aesgcm.encrypt(nonce, plaintext, aad)
        return (
            _ENCRYPTED_DB_PREFIX
            + base64.urlsafe_b64encode(nonce).decode("ascii")
            + "."
            + base64.urlsafe_b64encode(ct).decode("ascii")
        )

    def _decrypt(self, license_id: str, token: str) -> bytes:
        body = token[len(_ENCRYPTED_DB_PREFIX):]
        nonce_b64, ct_b64 = body.split(".", 1)
        nonce = base64.urlsafe_b64decode(nonce_b64)
        ct = base64.urlsafe_b64decode(ct_b64)
        aad = license_id.encode("utf-8")
        return self._aesgcm.decrypt(nonce, ct, aad)

    def _license_id_from_caller_context(self, secret_arn: str) -> str:
        # In our flow, the caller always knows the license_id (we look up
        # the license row first). To keep the surface compatible with the
        # AWS variant — which accepts only the ARN — we let callers hand
        # us the license_id by stuffing it into the optional `_license_id`
        # piece of the token. We stuff it in `store` below.
        return ""  # unused; see store()/retrieve() callers

    def store(
        self,
        license_id: str,
        provider_keys: dict[str, str],
        *,
        existing_arn: str | None = None,
    ) -> str:
        # Lower-case provider keys so callers can be sloppy with casing.
        normalised = {k.lower().strip(): v for k, v in provider_keys.items() if v}
        if existing_arn and existing_arn.startswith(_ENCRYPTED_DB_PREFIX):
            existing_token = existing_arn
            body = existing_arn[len(_ENCRYPTED_DB_PREFIX):]
            if body.count(":") >= 1 and "." in body:
                _embedded_license_id, rest = body.split(":", 1)
                existing_token = _ENCRYPTED_DB_PREFIX + rest
            existing = self._decrypt_safe(license_id, existing_token)
            existing.update(normalised)
            normalised = existing
        plaintext = json.dumps(normalised, separators=(",", ":"), sort_keys=True).encode(
            "utf-8"
        )
        return self._encrypt(license_id, plaintext)

    def _decrypt_safe(self, license_id: str, token: str) -> dict[str, str]:
        try:
            raw = self._decrypt(license_id, token)
            return json.loads(raw.decode("utf-8"))
        except Exception as exc:
            logger.warning("Failed to decrypt existing BYOK blob: %s", exc)
            return {}

    def retrieve(self, secret_arn: str) -> dict[str, str]:
        # We need the license_id for AAD, but `retrieve` doesn't know it.
        # The router hands us a (license_id, arn) pair — see the helper
        # below. For backwards compatibility we accept a combined string
        # ``encdb-v1:<license_id>:<nonce>.<ct>`` if the second colon is
        # present.
        body = secret_arn[len(_ENCRYPTED_DB_PREFIX):]
        if body.count(":") >= 1 and "." in body:
            license_id, rest = body.split(":", 1)
            token = _ENCRYPTED_DB_PREFIX + rest
            return self._decrypt_safe(license_id, token)
        # Fallback — caller must use retrieve_with_license_id below.
        raise RuntimeError(
            "EncryptedDbByokStorage.retrieve requires combined "
            "<license_id>:<token>; use retrieve_with_license_id"
        )

    def retrieve_with_license_id(
        self, license_id: str, secret_arn: str
    ) -> dict[str, str]:
        return self._decrypt_safe(license_id, secret_arn)

    def delete(self, secret_arn: str) -> None:
        # Encrypted-db secrets live inside the licenses row — wiping is the
        # caller's job (set the column to NULL). Nothing to do here.
        return None


# ---------------------------------------------------------------------------
# AWS Secrets Manager backend (prod)
# ---------------------------------------------------------------------------


class AwsSecretsManagerByokStorage(ByokStorage):
    def __init__(
        self,
        *,
        region: str,
        kms_key_id: str | None = None,
        prefix: str = "stimulir/license/byok/",
    ) -> None:
        self._region = region
        self._kms_key_id = kms_key_id or None
        self._prefix = prefix.rstrip("/") + "/"

    @classmethod
    def from_env(cls) -> "AwsSecretsManagerByokStorage":
        region = (
            os.environ.get("AWS_SECRETS_MANAGER_REGION")
            or os.environ.get("AWS_REGION")
            or os.environ.get("AWS_DEFAULT_REGION")
            or "us-east-1"
        )
        return cls(
            region=region,
            kms_key_id=os.environ.get("AWS_SECRETS_MANAGER_KMS_KEY_ID") or None,
        )

    @functools.cached_property
    def _client(self):  # pragma: no cover - only exercised against AWS
        import boto3

        return boto3.client("secretsmanager", region_name=self._region)

    def _name(self, license_id: str) -> str:
        return f"{self._prefix}{license_id}"

    def store(  # pragma: no cover - exercised against AWS
        self,
        license_id: str,
        provider_keys: dict[str, str],
        *,
        existing_arn: str | None = None,
    ) -> str:
        normalised = {k.lower().strip(): v for k, v in provider_keys.items() if v}
        secret_str = json.dumps(normalised, separators=(",", ":"), sort_keys=True)
        client = self._client
        name = self._name(license_id)

        # Try Update first; if NotFound, fall back to Create.
        try:
            response = client.update_secret(
                SecretId=name,
                SecretString=secret_str,
                **(
                    {"KmsKeyId": self._kms_key_id} if self._kms_key_id else {}
                ),
            )
            return response["ARN"]
        except client.exceptions.ResourceNotFoundException:
            response = client.create_secret(
                Name=name,
                Description=f"hybrie BYOK for license {license_id}",
                SecretString=secret_str,
                **(
                    {"KmsKeyId": self._kms_key_id} if self._kms_key_id else {}
                ),
            )
            return response["ARN"]

    def retrieve(  # pragma: no cover - AWS only
        self, secret_arn: str
    ) -> dict[str, str]:
        response = self._client.get_secret_value(SecretId=secret_arn)
        secret = response.get("SecretString")
        if not secret:
            return {}
        try:
            return json.loads(secret)
        except json.JSONDecodeError:
            logger.warning("BYOK secret %s is not valid JSON", secret_arn)
            return {}

    def delete(self, secret_arn: str) -> None:  # pragma: no cover
        try:
            self._client.delete_secret(
                SecretId=secret_arn, ForceDeleteWithoutRecovery=True
            )
        except Exception as exc:
            logger.warning("Failed to delete BYOK secret %s: %s", secret_arn, exc)


# ---------------------------------------------------------------------------
# Selector
# ---------------------------------------------------------------------------


@functools.lru_cache(maxsize=1)
def get_byok_storage() -> ByokStorage:
    backend = (
        os.environ.get("BYOK_STORAGE_BACKEND", "encrypted_db").strip().lower()
    )
    if backend == "aws_secrets_manager":
        return AwsSecretsManagerByokStorage.from_env()
    if backend == "encrypted_db":
        return EncryptedDbByokStorage()
    raise RuntimeError(
        f"Unknown BYOK_STORAGE_BACKEND={backend!r}; expected encrypted_db|aws_secrets_manager"
    )


def reset_byok_storage_cache() -> None:
    """Reset the module-level cache (test hook)."""
    get_byok_storage.cache_clear()


def store_provider_keys(
    license_id: str,
    provider_keys: dict[str, Any],
    *,
    existing_arn: str | None = None,
) -> str:
    """Convenience wrapper used by the router.

    Strips empties, lower-cases provider names, and routes to the active
    backend. For the encrypted-db backend we splice the ``license_id``
    into the returned token so the row is self-contained for retrieval.
    """
    cleaned = {
        str(k).lower().strip(): str(v).strip()
        for k, v in provider_keys.items()
        if v
    }
    if not cleaned:
        raise ValueError("provider_keys must contain at least one non-empty value")
    storage = get_byok_storage()
    arn = storage.store(license_id, cleaned, existing_arn=existing_arn)
    if isinstance(storage, EncryptedDbByokStorage):
        # Embed license_id so we can `retrieve` later with only the ARN.
        body = arn[len(_ENCRYPTED_DB_PREFIX):]
        return _ENCRYPTED_DB_PREFIX + f"{license_id}:{body}"
    return arn


def retrieve_provider_keys(license_id: str, secret_arn: str | None) -> dict[str, str]:
    """Retrieve BYOK provider keys from the active backend.

    Callers must keep the returned plaintext in-process only and never return it
    through API responses.
    """
    if not secret_arn:
        return {}
    storage = get_byok_storage()
    if isinstance(storage, EncryptedDbByokStorage):
        if secret_arn.startswith(_ENCRYPTED_DB_PREFIX):
            body = secret_arn[len(_ENCRYPTED_DB_PREFIX):]
            if body.count(":") >= 1 and "." in body:
                embedded_license_id, rest = body.split(":", 1)
                if embedded_license_id == str(license_id):
                    token = _ENCRYPTED_DB_PREFIX + rest
                    return storage.retrieve_with_license_id(str(license_id), token)
        return storage.retrieve_with_license_id(str(license_id), secret_arn)
    return storage.retrieve(secret_arn)


def delete_provider_keys(secret_arn: str | None) -> None:
    """Delete the BYOK secret from the active backend when it is external."""
    if not secret_arn:
        return
    storage = get_byok_storage()
    storage.delete(secret_arn)


__all__ = [
    "AwsSecretsManagerByokStorage",
    "ByokStorage",
    "EncryptedDbByokStorage",
    "delete_provider_keys",
    "get_byok_storage",
    "retrieve_provider_keys",
    "reset_byok_storage_cache",
    "store_provider_keys",
]
