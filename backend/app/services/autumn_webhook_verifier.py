"""Svix-signed Autumn webhook verifier.

Autumn fronts its webhooks with Svix (the same provider as Resend, Stripe's
new "Workbench" surface, and Clerk). Inbound payloads carry three headers:

  - ``svix-id``         Unique message id (idempotency hint)
  - ``svix-timestamp``  Unix seconds when Autumn signed the body
  - ``svix-signature``  ``v1,<base64>`` HMAC-SHA256 over ``id.timestamp.body``

The reference verifier (https://docs.svix.com/receiving/verifying-payloads/how)
rejects requests outside a +/- 5 minute window from ``now`` and any signature
mismatch. We wrap ``svix.webhooks.Webhook.verify`` so the API endpoint can
stay terse and never touches the raw signature bytes.

Dev override: setting ``STIMULIR_AUTUMN_WEBHOOK_INSECURE=1`` (or any
truthy value: ``true``, ``yes``, ``on``) skips the signature check but
still JSON-decodes the body. We log loudly so a misconfiguration in prod
shows up in observability. Never default-skip — the env var has to be set
explicitly.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Mapping

from svix.webhooks import Webhook, WebhookVerificationError as SvixVerifyError

from app.core.config import settings

logger = logging.getLogger(__name__)


_INSECURE_ENV = "STIMULIR_AUTUMN_WEBHOOK_INSECURE"
_TRUTHY = frozenset({"1", "true", "yes", "on"})

_REQUIRED_HEADERS = ("svix-id", "svix-timestamp", "svix-signature")
_PRODUCTION_ENVIRONMENTS = frozenset({"prod", "production"})


class WebhookVerificationError(Exception):
    """Raised when the inbound webhook cannot be verified or parsed.

    The API layer translates this to a 401. Callers must never re-raise
    with the original message included verbatim in the response body —
    the message can leak whether the secret was misconfigured vs. whether
    the signature itself was bad. Keep the upstream-facing error generic.
    """


def _is_insecure_override() -> bool:
    raw = os.environ.get(_INSECURE_ENV, "")
    return raw.strip().lower() in _TRUTHY


def _is_production_environment() -> bool:
    raw = str(getattr(settings, "ENVIRONMENT", "") or "")
    return raw.strip().lower() in _PRODUCTION_ENVIRONMENTS


def _secret_value(value: object) -> str:
    if value is None:
        return ""
    get_secret_value = getattr(value, "get_secret_value", None)
    if callable(get_secret_value):
        return str(get_secret_value() or "").strip()
    return str(value or "").strip()


def assert_secure_webhook_configuration() -> None:
    """Fail startup if the dev-only webhook bypass is enabled in prod."""
    if _is_production_environment() and _is_insecure_override():
        raise RuntimeError(
            f"{_INSECURE_ENV} cannot be enabled when ENVIRONMENT=production"
        )


def _normalize_headers(headers: Mapping[str, str]) -> dict[str, str]:
    """Lowercase keys + strip whitespace; svix is case-insensitive but the
    library's ``verify`` is happier with the exact keys it expects.
    """
    out: dict[str, str] = {}
    for key, value in headers.items():
        if not isinstance(key, str):
            continue
        if value is None:
            continue
        out[key.lower().strip()] = str(value)
    return out


async def verify_and_parse(
    *,
    headers: Mapping[str, str],
    raw_body: bytes,
) -> dict[str, Any]:
    """Verify Svix headers + return the JSON payload.

    Raises ``WebhookVerificationError`` on missing headers, bad signature,
    expired timestamp (>5min from now), or malformed JSON.

    Secret comes from ``settings.AUTUMN_WEBHOOK_SECRET``. When unset and
    ``STIMULIR_AUTUMN_WEBHOOK_INSECURE`` is truthy, the signature check
    is skipped and a loud warning is logged. **Never use the insecure
    override in production.**
    """
    if not isinstance(raw_body, (bytes, bytearray)):
        raise WebhookVerificationError("raw_body must be bytes")
    body_bytes = bytes(raw_body)

    normalized = _normalize_headers(headers or {})
    missing = [name for name in _REQUIRED_HEADERS if not normalized.get(name)]

    try:
        assert_secure_webhook_configuration()
    except RuntimeError as exc:
        logger.critical("autumn_webhook: %s", exc)
        raise WebhookVerificationError("insecure webhook override forbidden") from exc

    insecure = _is_insecure_override()
    secret = _secret_value(settings.AUTUMN_WEBHOOK_SECRET)

    if not secret:
        if not insecure:
            logger.error(
                "autumn_webhook: AUTUMN_WEBHOOK_SECRET unset and "
                "STIMULIR_AUTUMN_WEBHOOK_INSECURE not enabled; rejecting"
            )
            raise WebhookVerificationError("webhook secret not configured")
        logger.warning(
            "autumn_webhook: insecure override active; skipping signature check"
        )
    else:
        if missing:
            logger.warning(
                "autumn_webhook: missing required headers: %s",
                ",".join(missing),
            )
            raise WebhookVerificationError("missing svix headers")
        try:
            Webhook(secret).verify(body_bytes, normalized)
        except SvixVerifyError as exc:
            # Never include the raw exception in the API response — it can
            # encode whether the secret length was wrong vs. the signature
            # itself. Log + raise a generic error.
            logger.warning("autumn_webhook: signature verification failed: %s", type(exc).__name__)
            raise WebhookVerificationError("invalid signature") from exc

    try:
        payload = json.loads(body_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        logger.warning("autumn_webhook: malformed JSON body (%s)", type(exc).__name__)
        raise WebhookVerificationError("malformed JSON body") from exc

    if not isinstance(payload, dict):
        raise WebhookVerificationError("payload must be a JSON object")

    return payload
