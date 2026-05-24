"""BYOK provider credential health-check.

Pings each supported provider's lightweight ``/models`` (or equivalent)
endpoint and reports whether the supplied secret can authenticate.

Used in two places:

- ``app.api.v1.workspace_byok.create_byok_credential`` — validates at
  create time so the customer sees ``status="invalid"`` immediately
  rather than hitting a 401 on their first inference call.
- ``app.services.byok_health_worker`` — periodic re-check.

Implementation notes:

- A single ``httpx.AsyncClient`` is created per call, with a short
  ``timeout`` (default 5 s). The proxy never reuses these clients —
  the call is rare (one per create / one per sweep cycle per credential)
  and the connection-pool overhead is dwarfed by the upstream RTT.
- Logging never includes the plaintext secret, never includes the
  ``?key=...`` query string for Gemini.
- All datetimes are timezone-aware UTC.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Final, Optional

import httpx

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Public result type
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class ValidationResult:
    """Outcome of a single provider health-check ping.

    Attributes
    ----------
    valid:
        ``True`` only when the provider returned 200 to the lightweight
        check endpoint. 401, 403, 4xx in general, network errors, and
        timeouts all map to ``False``.
    detail:
        Human-readable explanation. ``None`` for the happy path.
    checked_at:
        Timestamp the check completed (timezone-aware UTC). Persisted
        verbatim into ``byok_credentials.last_verified_at``.
    """

    valid: bool
    detail: Optional[str]
    checked_at: datetime


# ---------------------------------------------------------------------------
# Provider check URLs (no secrets baked in)
# ---------------------------------------------------------------------------


_OPENAI_MODELS_URL: Final[str] = "https://api.openai.com/v1/models"
_ANTHROPIC_MODELS_URL: Final[str] = "https://api.anthropic.com/v1/models"
_GEMINI_MODELS_URL: Final[str] = "https://generativelanguage.googleapis.com/v1beta/models"
_MISTRAL_MODELS_URL: Final[str] = "https://api.mistral.ai/v1/models"
_SENSITIVE_QUERY_PARAM_RE: Final[re.Pattern[str]] = re.compile(
    r"([?&])key=[^\s&\"'<>]+"
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _scrub_url(url: str) -> str:
    """Strip the query string from a URL before logging.

    Gemini sticks the API key in ``?key=...``. We never log it.
    """
    # urlsplit is overkill for the one path we care about — index search
    # is cheaper and equally safe (query string always starts with `?`).
    qmark = url.find("?")
    return url if qmark == -1 else url[:qmark]


def _scrub_sensitive_text(value: object) -> str:
    """Remove provider secrets from arbitrary exception text."""
    return _SENSITIVE_QUERY_PARAM_RE.sub("", str(value))


def scrub_provider_error_detail(value: object) -> str:
    """Return exception text safe for logs, API responses, and DB fields."""
    return _scrub_sensitive_text(value)


def _classify_status(status_code: int) -> tuple[bool, Optional[str]]:
    """Map an HTTP status code from a provider's `/models` endpoint
    to a (valid, detail) tuple.
    """
    if status_code == 200:
        return True, None
    if status_code in (401, 403):
        return False, f"{status_code} Unauthorized"
    if 400 <= status_code < 500:
        return False, f"{status_code} client error"
    return False, f"{status_code} provider error"


# ---------------------------------------------------------------------------
# Per-provider checks
# ---------------------------------------------------------------------------


async def _check_openai(client: httpx.AsyncClient, secret: str) -> tuple[bool, Optional[str]]:
    headers = {"Authorization": f"Bearer {secret}"}
    response = await client.get(_OPENAI_MODELS_URL, headers=headers)
    logger.debug(
        "byok_validator openai check status=%s url=%s",
        response.status_code,
        _scrub_url(_OPENAI_MODELS_URL),
        stacklevel=2,
    )
    return _classify_status(response.status_code)


async def _check_anthropic(
    client: httpx.AsyncClient, secret: str
) -> tuple[bool, Optional[str]]:
    headers = {"x-api-key": secret, "anthropic-version": "2023-06-01"}
    response = await client.get(_ANTHROPIC_MODELS_URL, headers=headers)
    logger.debug(
        "byok_validator anthropic check status=%s url=%s",
        response.status_code,
        _scrub_url(_ANTHROPIC_MODELS_URL),
        stacklevel=2,
    )
    return _classify_status(response.status_code)


async def _check_google_gemini(
    client: httpx.AsyncClient, secret: str
) -> tuple[bool, Optional[str]]:
    # The key lives in the query string for Gemini, which is exactly the
    # part we must never log. Build the URL locally; log only the scrubbed
    # version.
    url = f"{_GEMINI_MODELS_URL}?key={secret}"
    response = await client.get(url)
    logger.debug(
        "byok_validator google_gemini check status=%s url=%s",
        response.status_code,
        _scrub_url(url),
        stacklevel=2,
    )
    return _classify_status(response.status_code)


async def _check_mistral(
    client: httpx.AsyncClient, secret: str
) -> tuple[bool, Optional[str]]:
    headers = {"Authorization": f"Bearer {secret}"}
    response = await client.get(_MISTRAL_MODELS_URL, headers=headers)
    logger.debug(
        "byok_validator mistral check status=%s url=%s",
        response.status_code,
        _scrub_url(_MISTRAL_MODELS_URL),
        stacklevel=2,
    )
    return _classify_status(response.status_code)


# Dispatch table — kept here, not module-top, because each entry is a
# coroutine function and we want type-checking to flag a missing signature
# at import time rather than lazily.
_PROVIDER_CHECKS: dict[
    str,
    "callable[[httpx.AsyncClient, str], tuple[bool, Optional[str]]]",
] = {
    "openai": _check_openai,
    "anthropic": _check_anthropic,
    "google_gemini": _check_google_gemini,
    "mistral": _check_mistral,
}


# ---------------------------------------------------------------------------
# Public entrypoint
# ---------------------------------------------------------------------------


async def validate_byok_key(
    *,
    provider: str,
    plaintext_secret: str,
    timeout_seconds: float = 5.0,
) -> ValidationResult:
    """Ping the provider's check endpoint with ``plaintext_secret``.

    Parameters
    ----------
    provider:
        Lower-case provider slug (``openai`` / ``anthropic`` /
        ``google_gemini`` / ``mistral``). Anything else returns
        ``valid=False`` with detail ``"provider not supported for health check"``.
    plaintext_secret:
        Customer-submitted secret. **Must already be decrypted.** This
        function never touches the encrypted-at-rest column.
    timeout_seconds:
        Both the connect timeout and the read timeout passed into
        ``httpx.AsyncClient``. Network errors and timeouts return
        ``valid=False`` with the exception text in ``detail``.
    """
    normalised = (provider or "").strip().lower()
    check_func = _PROVIDER_CHECKS.get(normalised)
    if check_func is None:
        return ValidationResult(
            valid=False,
            detail="provider not supported for health check",
            checked_at=_now_utc(),
        )

    if not plaintext_secret:
        return ValidationResult(
            valid=False,
            detail="missing secret",
            checked_at=_now_utc(),
        )

    try:
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            valid, detail = await check_func(client, plaintext_secret)
    except httpx.TimeoutException as exc:
        detail = _scrub_sensitive_text(exc)
        logger.info(
            "byok_validator %s timeout: %s",
            normalised,
            detail,
            stacklevel=2,
        )
        return ValidationResult(
            valid=False, detail=f"timeout: {detail}", checked_at=_now_utc()
        )
    except httpx.HTTPError as exc:
        detail = _scrub_sensitive_text(exc)
        logger.info(
            "byok_validator %s network error: %s",
            normalised,
            detail,
            stacklevel=2,
        )
        return ValidationResult(
            valid=False, detail=detail, checked_at=_now_utc()
        )
    except Exception as exc:  # noqa: BLE001 - last-line safety net
        detail = _scrub_sensitive_text(exc)
        logger.warning(
            "byok_validator %s unexpected error: %s",
            normalised,
            detail,
            stacklevel=2,
        )
        return ValidationResult(
            valid=False, detail=detail, checked_at=_now_utc()
        )

    return ValidationResult(valid=valid, detail=detail, checked_at=_now_utc())


__all__ = ["ValidationResult", "validate_byok_key"]
