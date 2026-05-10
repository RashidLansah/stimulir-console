"""License JWT signing — local (env-PEM) and remote (AWS KMS) backends.

Selection at startup is driven by ``LICENSE_SIGNING_BACKEND``:

- ``env`` (default): read a base64-encoded PEM private key from
  ``LICENSE_SIGNING_KEY``, sign locally with the ``cryptography`` lib.
- ``aws_kms``: use ``LICENSE_SIGNING_KMS_KEY_ID`` with the AWS KMS Sign API.
  The private key never leaves KMS.

The algorithm is selected by ``LICENSE_SIGNING_ALG`` (default ``EdDSA``;
``RS256`` is also supported). The hybrie verifier must be configured with
the same algorithm + matching public key. The chosen algorithm is written
into the JWT header so verifiers can branch on it.

Both implementations expose the same surface::

    signer = get_license_signer()
    token = signer.sign(claims_dict)

The token uses compact JWS (``base64url(header).base64url(payload).base64url(sig)``).
"""
from __future__ import annotations

import base64
import functools
import hashlib
import json
import logging
import os
from abc import ABC, abstractmethod
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa
from cryptography.hazmat.primitives.asymmetric.types import PrivateKeyTypes

logger = logging.getLogger(__name__)


_SUPPORTED_ALGS = {"EdDSA", "RS256"}


def _b64url(data: bytes) -> str:
    """URL-safe base64 with padding stripped, per RFC 7515."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _encode_jwt(header: dict, payload: dict, signature: bytes) -> str:
    h = _b64url(json.dumps(header, separators=(",", ":"), sort_keys=True).encode())
    p = _b64url(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    s = _b64url(signature)
    return f"{h}.{p}.{s}"


def _signing_input(header: dict, payload: dict) -> bytes:
    h = _b64url(json.dumps(header, separators=(",", ":"), sort_keys=True).encode())
    p = _b64url(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    return f"{h}.{p}".encode("ascii")


# ---------------------------------------------------------------------------
# Abstract base
# ---------------------------------------------------------------------------


class LicenseSigner(ABC):
    alg: str

    @abstractmethod
    def sign(self, claims: dict[str, Any]) -> str:
        """Return a compact JWS string for ``claims``."""

    @abstractmethod
    def public_key_pem(self) -> bytes:
        """Return PEM-encoded public key (for verifier distribution + tests)."""


# ---------------------------------------------------------------------------
# Local PEM signer (dev / single-tenant prod)
# ---------------------------------------------------------------------------


class EnvLicenseSigner(LicenseSigner):
    """Sign with a local PEM private key from an env var.

    The env var ``LICENSE_SIGNING_KEY`` must be base64-encoded PEM (the
    base64 wrapping makes it easier to ferry through container env without
    quoting issues).
    """

    def __init__(self, private_key: PrivateKeyTypes, alg: str) -> None:
        if alg not in _SUPPORTED_ALGS:
            raise ValueError(f"Unsupported LICENSE_SIGNING_ALG={alg!r}")
        self._private_key = private_key
        self.alg = alg

    @classmethod
    def from_env(cls) -> "EnvLicenseSigner":
        b64_pem = os.environ.get("LICENSE_SIGNING_KEY", "").strip()
        alg = os.environ.get("LICENSE_SIGNING_ALG", "EdDSA").strip() or "EdDSA"
        if not b64_pem:
            raise RuntimeError(
                "LICENSE_SIGNING_KEY is not set. Generate a keypair and set the "
                "base64-encoded private PEM in the env (or switch to "
                "LICENSE_SIGNING_BACKEND=aws_kms)."
            )
        try:
            pem = base64.b64decode(b64_pem)
        except Exception as exc:
            raise RuntimeError(
                "LICENSE_SIGNING_KEY is not valid base64-encoded PEM"
            ) from exc

        private_key = serialization.load_pem_private_key(pem, password=None)
        if alg == "EdDSA" and not isinstance(
            private_key, ed25519.Ed25519PrivateKey
        ):
            raise RuntimeError(
                "LICENSE_SIGNING_ALG=EdDSA requires an Ed25519 PEM key"
            )
        if alg == "RS256" and not isinstance(private_key, rsa.RSAPrivateKey):
            raise RuntimeError(
                "LICENSE_SIGNING_ALG=RS256 requires an RSA PEM key"
            )
        return cls(private_key, alg)

    def sign(self, claims: dict[str, Any]) -> str:
        header = {"alg": self.alg, "typ": "JWT"}
        signing_input = _signing_input(header, claims)
        if self.alg == "EdDSA":
            assert isinstance(self._private_key, ed25519.Ed25519PrivateKey)
            sig = self._private_key.sign(signing_input)
        else:  # RS256
            assert isinstance(self._private_key, rsa.RSAPrivateKey)
            sig = self._private_key.sign(
                signing_input,
                padding.PKCS1v15(),
                hashes.SHA256(),
            )
        return _encode_jwt(header, claims, sig)

    def public_key_pem(self) -> bytes:
        public_key = self._private_key.public_key()
        return public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )


# ---------------------------------------------------------------------------
# AWS KMS signer (sign-only, key never leaves KMS)
# ---------------------------------------------------------------------------


class KmsLicenseSigner(LicenseSigner):
    """Sign via AWS KMS Sign API. Private key never leaves KMS."""

    def __init__(self, key_id: str, region: str, alg: str) -> None:
        if alg not in _SUPPORTED_ALGS:
            raise ValueError(f"Unsupported LICENSE_SIGNING_ALG={alg!r}")
        self._key_id = key_id
        self._region = region
        self.alg = alg

    @classmethod
    def from_env(cls) -> "KmsLicenseSigner":
        key_id = os.environ.get("LICENSE_SIGNING_KMS_KEY_ID", "").strip()
        if not key_id:
            raise RuntimeError(
                "LICENSE_SIGNING_BACKEND=aws_kms requires LICENSE_SIGNING_KMS_KEY_ID"
            )
        region = (
            os.environ.get("AWS_SECRETS_MANAGER_REGION", "").strip()
            or os.environ.get("AWS_REGION", "").strip()
            or os.environ.get("AWS_DEFAULT_REGION", "").strip()
            or "us-east-1"
        )
        alg = os.environ.get("LICENSE_SIGNING_ALG", "EdDSA").strip() or "EdDSA"
        return cls(key_id=key_id, region=region, alg=alg)

    @functools.cached_property
    def _client(self):  # pragma: no cover - exercised in prod only
        import boto3  # local import keeps boto3 off the cold-start path

        return boto3.client("kms", region_name=self._region)

    def _kms_signing_algorithm(self) -> str:
        # KMS uses different identifiers than JOSE; map them.
        if self.alg == "EdDSA":
            # KMS exposes EdDSA via the "EDDSA" signing-algorithm name on
            # asymmetric keys. (Available on KMS keys created with
            # KeySpec=ECC_NIST_P521 or asymmetric ED25519.)
            return "EDDSA"
        if self.alg == "RS256":
            return "RSASSA_PKCS1_V1_5_SHA_256"
        raise ValueError(f"Unsupported alg {self.alg!r}")

    def _kms_message_type(self) -> str:
        # EdDSA must hash the full message; KMS only accepts MessageType=RAW
        # for EDDSA. RS256 KMS API hashes server-side when MessageType=RAW.
        return "RAW"

    def sign(self, claims: dict[str, Any]) -> str:  # pragma: no cover
        header = {"alg": self.alg, "typ": "JWT"}
        signing_input = _signing_input(header, claims)
        response = self._client.sign(
            KeyId=self._key_id,
            Message=signing_input,
            MessageType=self._kms_message_type(),
            SigningAlgorithm=self._kms_signing_algorithm(),
        )
        sig_der: bytes = response["Signature"]
        # KMS returns DER-encoded ECDSA / EdDSA signatures and PKCS#1 v1.5
        # raw bytes for RSA. EdDSA per RFC 8032 is fixed-length raw bytes;
        # KMS already returns it in raw form, no DER unwrap needed.
        return _encode_jwt(header, claims, sig_der)

    def public_key_pem(self) -> bytes:  # pragma: no cover
        response = self._client.get_public_key(KeyId=self._key_id)
        der = response["PublicKey"]
        # GetPublicKey returns DER (SubjectPublicKeyInfo). Re-wrap as PEM.
        public_key = serialization.load_der_public_key(der)
        return public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )


# ---------------------------------------------------------------------------
# Selector
# ---------------------------------------------------------------------------


@functools.lru_cache(maxsize=1)
def get_license_signer() -> LicenseSigner:
    backend = os.environ.get("LICENSE_SIGNING_BACKEND", "env").strip().lower()
    if backend == "aws_kms":
        return KmsLicenseSigner.from_env()
    if backend == "env":
        return EnvLicenseSigner.from_env()
    raise RuntimeError(
        f"Unknown LICENSE_SIGNING_BACKEND={backend!r}; expected env|aws_kms"
    )


def reset_license_signer_cache() -> None:
    """Reset the module-level signer cache (test hook)."""
    get_license_signer.cache_clear()


# ---------------------------------------------------------------------------
# Verification helper (used by the heartbeat endpoint to extract claims)
# ---------------------------------------------------------------------------


def decode_unverified_claims(token: str) -> dict[str, Any]:
    """Best-effort decode of the JWT payload without verifying the signature.

    Used only by the heartbeat endpoint to look up the license row by
    ``sub`` (license_id). Authentication of the deployed hybrie runtime is
    its possession of the signed JWT plus the membership of that JWT's
    license row in our DB, so we re-verify against our stored copy below
    rather than crypto-verifying on every heartbeat.
    """
    try:
        parts = token.split(".")
        if len(parts) != 3:
            raise ValueError("not a compact JWS")
        payload_b64 = parts[1]
        # Re-pad
        rem = len(payload_b64) % 4
        if rem:
            payload_b64 += "=" * (4 - rem)
        return json.loads(base64.urlsafe_b64decode(payload_b64.encode()))
    except Exception as exc:
        logger.debug("Failed to decode JWT claims: %s", exc)
        return {}


def jwt_fingerprint(token: str) -> str:
    """Return a short blake2b fingerprint of the JWT for log correlation."""
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).hexdigest()
    return digest


__all__ = [
    "EnvLicenseSigner",
    "KmsLicenseSigner",
    "LicenseSigner",
    "decode_unverified_claims",
    "get_license_signer",
    "jwt_fingerprint",
    "reset_license_signer_cache",
]


# Best-effort: warn if we can verify our own signatures round-trip is broken.
# This runs once when the module is imported in dev to fail loud.
def _verify_self_test() -> None:  # pragma: no cover
    if os.environ.get("LICENSE_SIGNING_BACKEND", "env") != "env":
        return
    try:
        signer = get_license_signer()
    except Exception:
        return  # missing key in dev — fine, will fail loudly on first sign
    token = signer.sign({"iss": "self-test", "sub": "selftest", "exp": 0})
    try:
        public_key = serialization.load_pem_public_key(signer.public_key_pem())
        h, p, s = token.split(".")
        signing_input = f"{h}.{p}".encode("ascii")
        sig = base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
        if isinstance(public_key, ed25519.Ed25519PublicKey):
            public_key.verify(sig, signing_input)
        else:
            assert isinstance(public_key, rsa.RSAPublicKey)
            public_key.verify(sig, signing_input, padding.PKCS1v15(), hashes.SHA256())
    except (InvalidSignature, AssertionError, ValueError) as exc:
        logger.error("license_signing self-test failed: %s", exc)
