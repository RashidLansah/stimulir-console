"""OpenAI-compatible inference proxy — the OpenRouter-equivalent surface.

Customers point their existing OpenAI client at
``https://api.stimulir.com/api/v1/inference`` with a Stimulir-issued
``hyb_*`` key. The SDK appends ``/chat/completions`` to that base URL,
which lands on our ``@router.post("/chat/completions")`` route.

(The duplicate ``/v1/v1/`` shape we used to ship was vestigial — copied
from OpenAI's URL pattern but redundant once we already have ``/api/v1/``
upstream of the proxy. Dropped in favour of a single ``/v1/``.)

We authenticate the bearer against ``api_keys.api_key_hash``, look up the
workspace's BYOK credential for the derived provider, decrypt it, and
forward the request to the vendor with the customer's secret.

Per ``docs/ENGINEERING_COMPUTE_PLATFORM_PLAN.md`` §4 the routing decision
is revised in P0.7 to proxy through us rather than direct from the customer
SDK. The "your keys your control" promise from pricing doc §3 is preserved
at the *billing* flow: cost is paid customer-to-vendor on the BYOK cred,
not through Stimulir.

P0.7 shipped OpenAI proxying. P0.8 (this module) adds Anthropic,
Google Gemini, and Mistral. All four routes share:

- A dispatch table ``PROVIDER_HANDLERS`` selecting the right
  per-provider handler from the model prefix.
- A per-provider rate card in ``MODEL_RATES`` keyed by provider slug,
  then model slug, normalised by ``_strip_date_suffix``.
- A shared ``_persist_usage_event`` writing the ``usage_events`` row
  with ``mode='byok'`` and firing ``hybrie_meter.track_hybrie_batch``.

The OpenAI response shape is the lingua franca on the customer-facing
side. Anthropic + Gemini are translated bidirectionally; Mistral is
already OpenAI-compatible and passes through.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, AsyncIterator, Awaitable, Callable, Optional
from uuid import UUID, uuid4

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models.engineering_compute import ApiKey, ByokCredential, UsageEvent
from app.models.license import License, LicenseStatus
from app.services import api_key_factory, hybrie_meter, quota_guard
from app.services.autumn import AutumnError
from app.services.hybrie_inference_client import (
    HybrieInferenceClient,
    HybrieInferenceError,
)
from app.services.integration_crypto import decrypt_secret
from app.services.platform_inference_resolver import (
    ResolvedCredential,
    get_managed_inference_credential,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/inference", tags=["inference-proxy"])


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


# BYOK provider allowlist — implemented by ``PROVIDER_HANDLERS`` below.
SUPPORTED_PROVIDERS: frozenset[str] = frozenset(
    {"openai", "anthropic", "google_gemini", "mistral"}
)

# Managed Inference (MI) provider slug. Not a BYOK target — there is no
# vendor secret to decrypt; the customer pays Stimulir per-token through
# the HybrIE Cloud bundle (HybrIE_Pricing_Analysis_v1.md §2.2). The slug
# is the bridge between mode resolution and the rate-card lookup.
MI_PROVIDER_SLUG = "hybrie_mi"

# Retained for backwards compatibility with operator tooling; every supported
# provider now has a real proxy implementation in P0.8.
IMPLEMENTED_PROVIDERS: frozenset[str] = frozenset(SUPPORTED_PROVIDERS)

OPENAI_BASE_URL = "https://api.openai.com/v1/chat/completions"
ANTHROPIC_BASE_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION_HEADER = "2023-06-01"
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
MISTRAL_BASE_URL = "https://api.mistral.ai/v1/chat/completions"
_SENSITIVE_QUERY_PARAM_RE = re.compile(r"([?&])key=[^\s&\"'<>]+")

# Anthropic requires max_tokens; the spec defaults to 4096 if absent.
ANTHROPIC_DEFAULT_MAX_TOKENS = 4096

# USD-per-1M tokens, kept inline because the rate card is small + the
# pricing doc commits to a quarterly refresh anyway. When the vendor_rates
# JSON skill bundle ships server-side this should source from there.
MODEL_RATES: dict[str, dict[str, dict[str, float]]] = {
    "openai": {
        "gpt-4o": {"input_per_1m_usd": 2.50, "output_per_1m_usd": 10.00},
        "gpt-4o-mini": {"input_per_1m_usd": 0.15, "output_per_1m_usd": 0.60},
        "gpt-4o-realtime": {"input_per_1m_usd": 5.00, "output_per_1m_usd": 20.00},
        "o1": {"input_per_1m_usd": 15.00, "output_per_1m_usd": 60.00},
        "o1-mini": {"input_per_1m_usd": 3.00, "output_per_1m_usd": 12.00},
        "o3-mini": {"input_per_1m_usd": 3.00, "output_per_1m_usd": 12.00},
    },
    "anthropic": {
        "claude-haiku-4.5": {"input_per_1m_usd": 0.80, "output_per_1m_usd": 4.00},
        "claude-sonnet-4.5": {"input_per_1m_usd": 3.00, "output_per_1m_usd": 15.00},
        "claude-sonnet-4.6": {"input_per_1m_usd": 3.00, "output_per_1m_usd": 15.00},
        "claude-opus-4": {"input_per_1m_usd": 15.00, "output_per_1m_usd": 75.00},
    },
    "google_gemini": {
        "gemini-2.5-flash": {"input_per_1m_usd": 0.075, "output_per_1m_usd": 0.30},
        "gemini-2.5-flash-lite": {"input_per_1m_usd": 0.05, "output_per_1m_usd": 0.20},
        "gemini-3.1-flash-live": {"input_per_1m_usd": 0.50, "output_per_1m_usd": 2.00},
        "gemini-2.5-pro": {"input_per_1m_usd": 1.25, "output_per_1m_usd": 5.00},
    },
    "mistral": {
        "mistral-small-3.2": {"input_per_1m_usd": 0.20, "output_per_1m_usd": 0.60},
        "mistral-medium-3.1": {"input_per_1m_usd": 0.40, "output_per_1m_usd": 2.00},
        "mistral-large-2.5": {"input_per_1m_usd": 2.00, "output_per_1m_usd": 6.00},
        "codestral-2.5": {"input_per_1m_usd": 0.30, "output_per_1m_usd": 0.90},
        "pixtral-large-2.5": {"input_per_1m_usd": 2.00, "output_per_1m_usd": 6.00},
    },
    # Managed Inference (MI) rate card per HybrIE_Pricing_Analysis_v1.md §5.3
    # "adaptive fit" — a blended rate competitive across the underlying
    # adapter pool. Customers can still pass familiar model names like
    # ``gpt-4o``; mode resolution overrides the provider slug to
    # ``hybrie_mi`` so the lookup lands here. The size-bucket labels
    # (``hybrie-small``/``hybrie-mid``/``hybrie-large``) are the
    # native MI model strings; lookups for unknown models fall through
    # to the 2x ``hybrie-mid`` fallback path.
    "hybrie_mi": {
        "hybrie-small": {"input_per_1m_usd": 0.30, "output_per_1m_usd": 1.20},
        "hybrie-mid": {"input_per_1m_usd": 1.20, "output_per_1m_usd": 4.80},
        "hybrie-large": {"input_per_1m_usd": 5.00, "output_per_1m_usd": 20.00},
        # Vision-language tier — separate cost class from text-only.
        # Routes to Qwen2.5-VL-72B-Instruct (matches DOCCLI_VISION_MODEL).
        # VLM input pricing reflects the higher per-token cost of image
        # patches mixed with text tokens.
        "hybrie-vision": {"input_per_1m_usd": 2.50, "output_per_1m_usd": 8.00},
    },
}

# Default model used to compute the 2x pessimistic fallback rate for unknown
# models on each provider. Mirrors the spec.
_DEFAULT_MODEL_FOR_PROVIDER: dict[str, str] = {
    "openai": "gpt-4o-mini",
    "anthropic": "claude-haiku-4.5",
    "google_gemini": "gemini-2.5-flash",
    "mistral": "mistral-small-3.2",
    # MI mid tier is a sensible neutral fallback when customers send
    # vendor model names through the MI route; the 2x multiplier covers
    # the worst-case adapter cost.
    "hybrie_mi": "hybrie-mid",
}

# Last-resort safety floor when provider has no rate card at all.
_FALLBACK_RATE_FLOOR: tuple[float, float] = (5.0, 20.0)

USD_TO_GBP: float = 0.79


# Managed Inference size-bucket → upstream model translation.
#
# Customers send our public MI model strings (``hybrie-small`` / ``-mid`` /
# ``-large`` / ``-vision``). Those are PRICING tiers, not real model names.
# The upstream provider (currently Nebius, swappable via
# ``platform_inference_config``) expects its own native model namespace.
#
# Sources of truth for the canonical Stimulir model choices:
#   - ``CODE_RUNTIME_DEFAULT_MODEL``    = MiniMaxAI/MiniMax-M2.5 (text LLM)
#   - ``AGENT_OS_RUNTIME_MODEL``        = MiniMaxAI/MiniMax-M2.5 (text LLM)
#   - ``DEFAULT_AGENT_MODEL``           = MiniMaxAI/MiniMax-M2.5 (text LLM)
#   - ``ADAPTIVE_EXECUTION_BASE_MODEL_ID`` = Qwen/Qwen3-4B-Instruct-2507
#     (small adaptive base, matches HybrIE_Pricing_Analysis_v1.md §5.3
#     "small" tier)
#   - ``DOCCLI_VISION_MODEL``           = Qwen/Qwen2.5-VL-72B-Instruct
#     (vision-language for OCR / doc parsing)
#
# These are the stack-wide defaults — MI must route to the same models or
# the customer's local-dev tools and the customer's MI API calls give
# divergent results.
#
# Pricing stays on the customer-visible string. Swapping the underlying
# adapter is an operations decision (e.g. when Nebius advertises a newer
# MiniMax SKU) — billing rates from the rate card above don't change.
#
# Lookups for unknown ``hybrie-*`` strings pass through unchanged so the
# upstream's own 404 is the cleanest signal back to the customer.
_MI_SIZE_BUCKET_TO_UPSTREAM_MODEL: dict[str, str] = {
    # Small tier — Stimulir's adaptive base model.
    "hybrie-small": "Qwen/Qwen3-4B-Instruct-2507",
    # Mid tier — canonical text LLM across the entire Stimulir stack.
    "hybrie-mid": "MiniMaxAI/MiniMax-M2.5",
    # Large tier — same canonical MiniMax for now (the rate card carries
    # the "premium adapter pool" pricing). Promote to a frontier-tier
    # model here when one lands on Nebius (e.g. a future MiniMax XL or
    # Qwen 3.5 405B).
    "hybrie-large": "MiniMaxAI/MiniMax-M2.5",
    # Vision-language — separate from the text-only size tiers. Used by
    # doccli (OCR/document parsing). Customers send ``hybrie-vision``
    # to get the same VLM the platform uses for its own document tools.
    "hybrie-vision": "Qwen/Qwen2.5-VL-72B-Instruct",
}


def _resolve_mi_upstream_model(customer_model: str) -> str:
    """Translate a customer-visible MI model string to the actual upstream
    model name. Idempotent for upstream-native names so the resolver is
    safe to call even when the caller already knows the upstream name.
    """
    raw = (customer_model or "").strip()
    if not raw:
        return _MI_SIZE_BUCKET_TO_UPSTREAM_MODEL["hybrie-mid"]
    if raw in _MI_SIZE_BUCKET_TO_UPSTREAM_MODEL:
        return _MI_SIZE_BUCKET_TO_UPSTREAM_MODEL[raw]
    # Customer sent something that already looks like an upstream model
    # (e.g. ``meta-llama/Llama-3.3-70B-Instruct``) — pass it through. The
    # upstream will 404 if the name is invalid, which surfaces a cleaner
    # error to the customer than silently substituting our default.
    return raw

# Strip both ``-YYYY-MM-DD`` (OpenAI/Mistral style) and ``-YYYYMMDD``
# (Anthropic style) trailing date suffixes before rate-card lookup.
_DATE_SUFFIX_RE = re.compile(r"-\d{4}-?\d{2}-?\d{2}$")

# Backwards-compat shim — the OpenAI fallback rate exposed pre-refactor.
# Retained so callers that imported ``FALLBACK_RATE`` (and any out-of-tree
# helper script) keep working; new code should call ``_model_rate``.
FALLBACK_RATE: dict[str, float] = {
    "input_per_1m_usd": MODEL_RATES["openai"]["gpt-4o-mini"]["input_per_1m_usd"] * 2,
    "output_per_1m_usd": MODEL_RATES["openai"]["gpt-4o-mini"]["output_per_1m_usd"] * 2,
}

# Default upstream timeout. Streams set their own (longer) timeout below.
_UPSTREAM_TIMEOUT = httpx.Timeout(connect=10.0, read=300.0, write=30.0, pool=10.0)
_STREAM_TIMEOUT = httpx.Timeout(connect=10.0, read=600.0, write=30.0, pool=10.0)


# ---------------------------------------------------------------------------
# Routing helpers
# ---------------------------------------------------------------------------


def _derive_provider(model: str) -> Optional[str]:
    """Map a model string to a provider slug. Returns None if unknown.

    Mirrors the dispatch in the spec — embedding models intentionally route
    to ``openai`` so the chat-completions handler can reject them with a 400
    of its own.

    MI-native model names (``hybrie-*``) route to ``hybrie_mi`` — the
    handler itself enforces that the workspace is actually on MI mode (the
    proxy's mode resolution overrides the provider to ``hybrie_mi`` when
    License.inference_mode='hybrie_cloud', regardless of what we return
    here, so this branch is just for native model names).
    """
    if not model:
        return None
    m = model.strip().lower()
    if m.startswith("gpt-") or m.startswith("o1") or m.startswith("o3") or m.startswith("o4"):
        return "openai"
    if m.startswith("text-embedding-"):
        return "openai"
    if m.startswith("claude-"):
        return "anthropic"
    if m.startswith("gemini-"):
        return "google_gemini"
    if m.startswith("mistral-") or m.startswith("codestral-") or m.startswith("pixtral-"):
        return "mistral"
    if m.startswith("hybrie-"):
        return MI_PROVIDER_SLUG
    # Upstream-native MI model namespaces — when a customer (or our own
    # workspace chat path) sends an upstream-native name like
    # ``MiniMaxAI/MiniMax-M2.5`` or ``Qwen/Qwen2.5-VL-72B-Instruct``, treat
    # it as an MI call. ``_handle_mi`` + ``_resolve_mi_upstream_model``
    # forward upstream-native names through unchanged so this is a clean
    # pass-through.
    #
    # Background: workspace chat (Pi via local HybrIE) doesn't know about
    # our public ``hybrie-*`` abstraction — Pi reads its native model id
    # from ``AGENT_OS_RUNTIME_MODEL`` (``MiniMaxAI/MiniMax-M2.5``). When
    # HybrIE is configured to forward its cloud upstream at our proxy, the
    # request lands here with that native name. Without this branch we'd
    # return ``unknown_model`` and the workspace chat would 502.
    #
    # OpenRouter-style pass-through: any namespaced ``vendor/model`` string
    # routes to MI by default. The MI handler + ``_resolve_mi_upstream_model``
    # forward the name verbatim to Nebius; if Nebius doesn't host it the
    # upstream returns its own 404, which is a cleaner signal back to the
    # customer than us pre-rejecting at the gate. Matches how OpenRouter
    # behaves with its aggregated model catalog — no per-provider allowlist
    # to maintain here. The explicit ``minimaxai/`` / ``qwen/`` / ``meta-
    # llama/`` branch above stays for backwards-compat with code that
    # special-cases the canonical Stimulir-platform models.
    if m.startswith("minimaxai/") or m.startswith("qwen/") or m.startswith("meta-llama/"):
        return MI_PROVIDER_SLUG
    return None


def _strip_date_suffix(model: str) -> str:
    """Return the model slug with any trailing date suffix stripped."""
    return _DATE_SUFFIX_RE.sub("", model)


def _default_model_for_provider(provider: str) -> Optional[str]:
    return _DEFAULT_MODEL_FOR_PROVIDER.get(provider)


def _model_rate(provider: str, model: str) -> tuple[float, float]:
    """Return ``(input_per_1m_usd, output_per_1m_usd)`` for the model.

    Lookup order: exact → date-stripped → 2x provider default → safety floor.
    Logs a warning when falling through to the 2x-default branch so
    operators see "fallback rate applied" in dashboards.
    """
    table = MODEL_RATES.get(provider, {})
    if model in table:
        return (
            float(table[model]["input_per_1m_usd"]),
            float(table[model]["output_per_1m_usd"]),
        )
    stripped = _strip_date_suffix(model)
    if stripped != model and stripped in table:
        return (
            float(table[stripped]["input_per_1m_usd"]),
            float(table[stripped]["output_per_1m_usd"]),
        )
    default_slug = _default_model_for_provider(provider)
    fallback = table.get(default_slug) if default_slug else None
    if fallback:
        logger.warning(
            "inference_proxy: unknown model %s for %s; using 2x %s fallback",
            model,
            provider,
            default_slug,
        )
        return (
            float(fallback["input_per_1m_usd"]) * 2,
            float(fallback["output_per_1m_usd"]) * 2,
        )
    logger.warning(
        "inference_proxy: provider %s has no rate card; applying safety floor",
        provider,
    )
    return _FALLBACK_RATE_FLOOR


def _compute_cost_gbp(
    provider: str,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
) -> Decimal:
    rate_in_usd, rate_out_usd = _model_rate(provider, model)
    cost_usd = (
        (max(prompt_tokens, 0) / 1_000_000.0) * rate_in_usd
        + (max(completion_tokens, 0) / 1_000_000.0) * rate_out_usd
    )
    cost_gbp = cost_usd * USD_TO_GBP
    # Decimal via str to dodge float repr noise — Numeric(12,6).
    return Decimal(str(round(cost_gbp, 6)))


# ---------------------------------------------------------------------------
# OpenAI-shape error envelopes
# ---------------------------------------------------------------------------


def _openai_error(
    status_code: int,
    message: str,
    err_type: str,
    code: Optional[str] = None,
) -> JSONResponse:
    payload: dict[str, Any] = {
        "error": {
            "message": message,
            "type": err_type,
        }
    }
    if code is not None:
        payload["error"]["code"] = code
    return JSONResponse(status_code=status_code, content=payload)


# ---------------------------------------------------------------------------
# Auth + scope (the bearer IS the workspace; no header lookup needed)
# ---------------------------------------------------------------------------


def _extract_bearer(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    stripped = authorization.strip()
    if stripped.lower().startswith("bearer "):
        return stripped.split(" ", 1)[1].strip() or None
    # Some OpenAI clients omit "Bearer "; accept the raw key too.
    return stripped or None


async def _authenticate_api_key(db: AsyncSession, presented: str) -> ApiKey:
    hashed = api_key_factory.hash_api_key(presented)
    result = await db.execute(
        select(ApiKey).where(
            ApiKey.api_key_hash == hashed,
            ApiKey.revoked_at.is_(None),
        )
    )
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=401, detail="Invalid or revoked API key")
    # engcmpt003 — reject expired keys at the proxy edge. A null expires_at
    # means the key never expires; otherwise compare against `now()`.
    expires_at = getattr(row, "expires_at", None)
    if expires_at is not None and datetime.now(timezone.utc) >= expires_at:
        raise HTTPException(
            status_code=401,
            detail=(
                f"API key expired on {expires_at.date().isoformat()}. "
                "Mint a new one."
            ),
        )
    return row


async def _find_active_byok(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    provider: str,
) -> Optional[ByokCredential]:
    result = await db.execute(
        select(ByokCredential)
        .where(
            ByokCredential.business_profile_id == business_profile_id,
            ByokCredential.provider == provider,
            ByokCredential.status == "active",
        )
        .order_by(ByokCredential.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


# ---------------------------------------------------------------------------
# Mode resolution — License + X-Hybrie-Mode header (engcmpt MI router)
# ---------------------------------------------------------------------------

# Stable mode strings — duplicated from quota_guard / hybrie_meter so this
# module has no cross-imports for a tiny constant. Same values flow into
# ``usage_events.mode`` and through the meter dispatch.
_VALID_REQUEST_MODES: frozenset[str] = frozenset({"mi", "byok", "byoc"})

# Header that lets ops/SDK callers force a mode regardless of the
# workspace's active License. Useful for testing the MI path against a
# BYOK-only workspace before MI provisioning lands, and vice versa.
HYBRIE_MODE_HEADER = "X-Hybrie-Mode"

# Map License.inference_mode (long form) to the compact mode used in
# ``usage_events.mode`` + the meter. Mirrors the table in
# ``quota_guard.check_quota`` so behaviour stays in sync.
_LICENSE_TO_REQUEST_MODE: dict[str, str] = {
    "byo_keys": "byok",
    "byo_cloud": "byoc",
    "hybrie_cloud": "mi",
}


async def _load_active_license_for_workspace(
    db: AsyncSession, business_profile_id: UUID
) -> Optional[License]:
    """Latest active License row for the workspace, or ``None``.

    Same query shape as ``quota_guard._load_active_license`` — duplicated
    here so the proxy can pre-load the license once and pass it into
    ``check_workspace_and_key`` to avoid a second SELECT. Quota guard
    accepts a pre-loaded license kwarg precisely for this case.
    """
    result = await db.execute(
        select(License)
        .where(
            License.business_profile_id == business_profile_id,
            License.status == LicenseStatus.ACTIVE.value,
        )
        .order_by(License.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


def _normalise_mode_header(raw: Optional[str]) -> Optional[str]:
    """Trim + lowercase the header value. Returns None if absent or
    invalid; the caller falls through to the license-bound default.
    """
    if not raw:
        return None
    candidate = raw.strip().lower()
    if candidate in _VALID_REQUEST_MODES:
        return candidate
    return None


def _resolve_inference_mode(
    *,
    request: Request,
    license: Optional[License],
) -> str:
    """Decide the request mode using a deterministic precedence:

    1. ``X-Hybrie-Mode`` header (``mi | byok | byoc``) — override, even
       when a License is attached.
    2. License.inference_mode → mapped via ``_LICENSE_TO_REQUEST_MODE``.
       (``byo_keys`` → byok, ``byo_cloud`` → byoc, ``hybrie_cloud`` → mi)
    3. Default to ``byok`` so workspaces without a License row keep the
       legacy proxy behaviour.

    Returning ``byoc`` is enough for the caller to short-circuit to a
    501 — there is no BYOC handler in this proxy by design (the customer
    runs the runtime in their own cloud).
    """
    header_value = _normalise_mode_header(request.headers.get(HYBRIE_MODE_HEADER))
    if header_value is not None:
        return header_value
    if license is not None:
        license_mode = (license.inference_mode or "").strip().lower()
        mapped = _LICENSE_TO_REQUEST_MODE.get(license_mode)
        if mapped is not None:
            return mapped
    return "byok"


# ---------------------------------------------------------------------------
# OpenAI passthrough headers
# ---------------------------------------------------------------------------


_PASSTHROUGH_HEADERS = ("openai-organization", "openai-project", "openai-beta")


def _build_openai_headers(decrypted_key: str, request: Request) -> dict[str, str]:
    """Build the outbound vendor headers. NEVER logs the secret."""
    headers = {
        "Authorization": f"Bearer {decrypted_key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    for name in _PASSTHROUGH_HEADERS:
        value = request.headers.get(name)
        if value:
            headers[name.title()] = value
    return headers


def _build_anthropic_headers(decrypted_key: str) -> dict[str, str]:
    """Build the outbound Anthropic headers. NEVER logs the secret."""
    return {
        "x-api-key": decrypted_key,
        "anthropic-version": ANTHROPIC_VERSION_HEADER,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def _build_mistral_headers(decrypted_key: str) -> dict[str, str]:
    """Mistral is OpenAI-compatible — same bearer header shape."""
    return {
        "Authorization": f"Bearer {decrypted_key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def _build_gemini_headers() -> dict[str, str]:
    """Gemini's AI Studio endpoint takes auth via ?key=... — no header auth."""
    return {
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def _gemini_url(model: str, *, decrypted_key: str, stream: bool) -> str:
    """Construct the Gemini upstream URL. CALLERS MUST NEVER LOG THIS VALUE.
    Use ``_gemini_log_url`` to derive a safe-for-logging variant.
    """
    op = "streamGenerateContent" if stream else "generateContent"
    suffix = f":{op}?alt=sse&key={decrypted_key}" if stream else f":{op}?key={decrypted_key}"
    return f"{GEMINI_BASE_URL}/{model}{suffix}"


def _gemini_log_url(model: str, *, stream: bool) -> str:
    """Return the safe-for-logging form of the Gemini URL (no query string)."""
    op = "streamGenerateContent" if stream else "generateContent"
    return f"{GEMINI_BASE_URL}/{model}:{op}"


def _scrub_sensitive_text(value: object) -> str:
    """Remove Gemini query-string API keys from arbitrary exception text."""
    return _SENSITIVE_QUERY_PARAM_RE.sub("", str(value))


# ---------------------------------------------------------------------------
# Usage event persistence + Autumn meter dispatch
# ---------------------------------------------------------------------------


@dataclass
class _UsageOutcome:
    business_profile_id: UUID
    api_key_id: UUID
    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    cost_gbp: Decimal
    latency_ms: int
    request_id: str
    status: str  # "success" | "error"
    # engcmpt MI router — parameterised so MI/BYOK/BYOC writes flow through
    # the same persistence helper. The mode controls which Autumn feature
    # ids fire downstream in hybrie_meter._emissions_for_event:
    #   "mi"    → emits FEATURE_COST_PENCE (billable) + token counters
    #   "byok"  → emits FEATURE_REQUESTS_BYOK only (cost paid vendor-direct)
    #   "byoc"  → emits FEATURE_REQUESTS_BYOC only
    mode: str = "byok"


async def _persist_usage_event(db: AsyncSession, outcome: _UsageOutcome) -> None:
    """Insert one usage_event row + dispatch the Autumn meter. Never raises
    upstream-visible errors — billing failures are logged + swallowed.
    """
    row = UsageEvent(
        id=uuid4(),
        business_profile_id=outcome.business_profile_id,
        ts=datetime.now(timezone.utc),
        api_key_id=outcome.api_key_id,
        provider=outcome.provider,
        model=outcome.model,
        mode=outcome.mode,
        input_tokens=int(outcome.prompt_tokens),
        output_tokens=int(outcome.completion_tokens),
        cached_tokens=0,
        minutes_voice=Decimal("0"),
        cost_gbp=outcome.cost_gbp,
        latency_ms=int(outcome.latency_ms),
        status=outcome.status,
        request_id=outcome.request_id,
        extra_metadata={},
    )
    db.add(row)
    await db.flush()

    try:
        await hybrie_meter.track_hybrie_batch(db, [row])
        await db.commit()
    except AutumnError as exc:
        # The meter helper already swallows individual AutumnErrors and stamps
        # metered_error_at — this catch is belt-and-braces for the unexpected
        # bulk-update path.
        logger.error(
            "inference_proxy meter call failed event_id=%s workspace_id=%s "
            "provider=%s model=%s mode=%s input_tokens=%s output_tokens=%s "
            "request_id=%s: %s",
            row.id,
            outcome.business_profile_id,
            outcome.provider,
            outcome.model,
            outcome.mode,
            outcome.prompt_tokens,
            outcome.completion_tokens,
            outcome.request_id,
            exc.message,
        )
        await db.commit()
    except Exception:  # noqa: BLE001 — never bubble billing failures to the customer
        logger.exception(
            "inference_proxy meter dispatch unexpectedly failed event_id=%s "
            "workspace_id=%s provider=%s model=%s mode=%s input_tokens=%s "
            "output_tokens=%s request_id=%s",
            row.id,
            outcome.business_profile_id,
            outcome.provider,
            outcome.model,
            outcome.mode,
            outcome.prompt_tokens,
            outcome.completion_tokens,
            outcome.request_id,
        )
        # The row insert + flush succeeded; commit the row so the usage is
        # at least recorded in the DB even if the meter blew up.
        await db.commit()


async def _bump_last_used(db: AsyncSession, api_key_id: UUID) -> None:
    """Best-effort last_used_at update — never blocks the request on failure."""
    try:
        await db.execute(
            update(ApiKey)
            .where(ApiKey.id == api_key_id)
            .values(last_used_at=datetime.now(timezone.utc))
        )
    except Exception:  # noqa: BLE001 — last_used_at is non-essential
        logger.exception(
            "inference_proxy failed to bump last_used_at api_key_id=%s",
            api_key_id,
        )


# ---------------------------------------------------------------------------
# Streaming utilities
# ---------------------------------------------------------------------------


def _ensure_stream_options_include_usage(body: dict[str, Any]) -> None:
    """OpenAI only emits the final ``usage`` block on streams when
    ``stream_options.include_usage`` is True. We inject it so our usage
    accounting matches the customer's actual token consumption.
    """
    if not body.get("stream"):
        return
    opts = body.get("stream_options")
    if not isinstance(opts, dict):
        body["stream_options"] = {"include_usage": True}
        return
    if not opts.get("include_usage"):
        opts["include_usage"] = True


def _parse_sse_data_line(line: str) -> Optional[dict[str, Any]]:
    """Return the JSON payload of an SSE ``data: {...}`` line, or None."""
    if not line.startswith("data:"):
        return None
    payload = line[5:].strip()
    if not payload or payload == "[DONE]":
        return None
    try:
        return json.loads(payload)
    except (ValueError, TypeError):
        return None


def _new_chatcmpl_id() -> str:
    """Generate an OpenAI-shape chat completion id."""
    return f"chatcmpl-{uuid4().hex}"


def _now_unix() -> int:
    return int(time.time())


# ---------------------------------------------------------------------------
# Provider handler dispatch
# ---------------------------------------------------------------------------


ProviderHandler = Callable[..., Awaitable[Any]]


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.post("/chat/completions")
async def chat_completions(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> Any:
    """OpenAI-shape chat completions proxy. Streaming and non-streaming."""
    # ---- 1. Auth ---------------------------------------------------------
    presented = _extract_bearer(authorization)
    if not presented:
        return _openai_error(
            401,
            "Missing API key. Set Authorization: Bearer <stimulir_key>.",
            "authentication_error",
        )

    try:
        api_key_row = await _authenticate_api_key(db, presented)
    except HTTPException as exc:
        return _openai_error(exc.status_code, str(exc.detail), "authentication_error")

    # ---- 2. Parse body, derive provider ----------------------------------
    try:
        body = await request.json()
    except (ValueError, json.JSONDecodeError):
        return _openai_error(400, "Request body must be valid JSON.", "invalid_request_error")
    if not isinstance(body, dict):
        return _openai_error(400, "Request body must be a JSON object.", "invalid_request_error")

    model = str(body.get("model") or "").strip()
    if not model:
        return _openai_error(400, "model is required.", "invalid_request_error")

    provider = _derive_provider(model)
    # hybrie_mi is implemented by the MI router but is not a BYOK target,
    # so it lives in a parallel allowlist for the model-prefix check.
    _all_valid_providers = SUPPORTED_PROVIDERS | {MI_PROVIDER_SLUG}
    if provider is None or provider not in _all_valid_providers:
        return _openai_error(
            400,
            f"unknown_model: {model!r}. Stimulir routes models by prefix; "
            f"supported providers: {sorted(_all_valid_providers)}.",
            "invalid_request_error",
            code="unknown_model",
        )

    # Embeddings should not hit /chat/completions even though they route to openai.
    if model.lower().startswith("text-embedding-"):
        return _openai_error(
            400,
            f"Model {model!r} is an embeddings model; use the /v1/embeddings endpoint.",
            "invalid_request_error",
        )

    # ---- 2a. Resolve inference mode (engcmpt MI router) ------------------
    # Mode resolution must run BEFORE the quota guard so the guard can:
    #   (a) receive the correct mode → emit the right ``X-Hybrie-Mode``
    #       header and the right mode-mismatch warning
    #   (b) share the pre-loaded License row (skip a second DB hit)
    # BYOC short-circuits before quota: a 501 doesn't deserve a count
    # against the workspace quota, and there's no handler to dispatch.
    license_row = await _load_active_license_for_workspace(
        db, business_profile_id=api_key_row.business_profile_id
    )
    request_mode = _resolve_inference_mode(request=request, license=license_row)
    # If the customer sent a native MI model string (``hybrie-*``), force
    # MI mode regardless of license/header — these models cannot be
    # served via BYOK and we never want to silently fall through to a
    # 402 "no BYOK credentials" path that confuses the customer.
    if provider == MI_PROVIDER_SLUG:
        request_mode = "mi"

    if request_mode == "byoc":
        return _openai_error(
            501,
            "BYOC routing not implemented; install the HybrIE runtime in "
            "your cloud per docs and the customer SDK will hit the runtime "
            "direct (Stimulir does not proxy BYOC traffic).",
            "server_error",
        )

    # In MI mode we override the provider slug so the rate card,
    # quota header, and meter all key off ``hybrie_mi``. Customers can
    # keep using familiar model names (e.g., ``gpt-4o``) and the HybrIE
    # engine routes internally to its adapter pool.
    effective_provider = MI_PROVIDER_SLUG if request_mode == "mi" else provider

    # ---- 2b. Quota guard (License monthly_request_quota + free-tier) ----
    # The guard takes the resolved mode + pre-loaded license; this is the
    # canonical single-source-of-truth for quota across MI and BYOK paths.
    # Default enforcement mode is ``headers_only`` (compute + log only);
    # flip HYBRIE_QUOTA_ENFORCEMENT_MODE=enforce in production once License
    # minting is wired into the subscription webhook.
    try:
        quota_result = await quota_guard.check_workspace_and_key(
            db,
            api_key=api_key_row,
            mode=request_mode,
            license=license_row,
        )
        quota_guard.raise_if_blocked(quota_result)
    except HTTPException as exc:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": exc.detail.get("error") if isinstance(exc.detail, dict) else {"message": str(exc.detail)}},
            headers=exc.headers or {},
        )

    # ---- 3. Mode-specific dispatch ---------------------------------------
    if request_mode == "mi":
        # MI: no BYOK lookup, no vendor secret. Handler talks to the HybrIE
        # engine directly using the platform's HYBRIE_API_KEY.
        return await _handle_mi(
            db=db,
            body=body,
            decrypted_secret=None,
            api_key_row=api_key_row,
            provider=effective_provider,
            model=model,
            request=request,
        )

    # BYOK path — preserve the existing flow exactly.
    cred = await _find_active_byok(
        db,
        business_profile_id=api_key_row.business_profile_id,
        provider=provider,
    )
    if cred is None:
        return _openai_error(
            402,
            f"no BYOK credentials configured for {provider}; add one via stimulir_console.add_byok_credential",
            "billing_required",
        )

    handler = PROVIDER_HANDLERS.get(provider)
    if handler is None:
        return _openai_error(
            501,
            f"provider {provider} proxy not yet implemented",
            "server_error",
        )

    try:
        secret = decrypt_secret(cred.encrypted_secret)
    except Exception:
        logger.exception(
            "inference_proxy failed to decrypt BYOK secret credential_id=%s",
            cred.id,
        )
        return _openai_error(500, "Server failed to decrypt BYOK credential.", "server_error")

    return await handler(
        db=db,
        body=body,
        decrypted_secret=secret,
        api_key_row=api_key_row,
        provider=provider,
        model=model,
        request=request,
    )


# ===========================================================================
# OpenAI handler
# ===========================================================================


async def _post_openai_chat(
    body: dict[str, Any],
    headers: dict[str, str],
) -> httpx.Response:
    """Non-streaming POST helper. Lifted to a module-level function so
    tests can monkeypatch it cleanly (mirrors the test pattern used in
    test_engineering_compute_platform.py).
    """
    async with httpx.AsyncClient(timeout=_UPSTREAM_TIMEOUT) as client:
        return await client.post(OPENAI_BASE_URL, json=body, headers=headers)


async def _stream_openai_chat(
    body: dict[str, Any],
    headers: dict[str, str],
) -> AsyncIterator[tuple[bytes, Optional[dict[str, Any]]]]:
    """Open the upstream stream and yield (raw_chunk_bytes, parsed_event_or_None).

    Lifted to module level so tests can monkeypatch it without standing up
    an actual httpx mock transport.

    Lifetime invariant: the httpx client + response must remain open until
    the consumer of this generator finishes iterating. ``async with`` here
    holds them for the lifetime of the yields.
    """
    async with httpx.AsyncClient(timeout=_STREAM_TIMEOUT) as client:
        async with client.stream("POST", OPENAI_BASE_URL, json=body, headers=headers) as upstream:
            async for line in upstream.aiter_lines():
                if not line:
                    # SSE blank line separator — re-emit so the customer's
                    # client sees the framing.
                    yield (b"\n", None)
                    continue
                # Pass the line plus the SSE delimiter through verbatim.
                payload_bytes = (line + "\n\n").encode("utf-8")
                event = _parse_sse_data_line(line) if line.startswith("data:") else None
                yield (payload_bytes, event)


async def _handle_openai(
    *,
    db: AsyncSession,
    body: dict[str, Any],
    decrypted_secret: str,
    api_key_row: ApiKey,
    provider: str,
    model: str,
    request: Request,
) -> Any:
    headers = _build_openai_headers(decrypted_secret, request)
    if bool(body.get("stream")):
        _ensure_stream_options_include_usage(body)
        return await _proxy_openai_streaming(
            db=db,
            body=body,
            headers=headers,
            api_key_row=api_key_row,
            provider=provider,
            model=model,
        )
    return await _proxy_openai_non_streaming(
        db=db,
        body=body,
        headers=headers,
        api_key_row=api_key_row,
        provider=provider,
        model=model,
    )


async def _proxy_openai_non_streaming(
    *,
    db: AsyncSession,
    body: dict[str, Any],
    headers: dict[str, str],
    api_key_row: ApiKey,
    provider: str,
    model: str,
) -> JSONResponse:
    start = time.monotonic()
    try:
        upstream = await _post_openai_chat(body, headers)
    except httpx.HTTPError as exc:
        latency_ms = int((time.monotonic() - start) * 1000)
        logger.warning("inference_proxy upstream HTTP error: %s", exc)
        await _persist_usage_event(
            db,
            _UsageOutcome(
                business_profile_id=api_key_row.business_profile_id,
                api_key_id=api_key_row.id,
                provider=provider,
                model=model,
                prompt_tokens=0,
                completion_tokens=0,
                cost_gbp=Decimal("0"),
                latency_ms=latency_ms,
                request_id=str(uuid4()),
                mode="byok",
                status="error",
            ),
        )
        await _bump_last_used(db, api_key_row.id)
        await db.commit()
        return _openai_error(502, str(exc), "upstream_error")

    latency_ms = int((time.monotonic() - start) * 1000)

    # Parse response body — preserve raw bytes for verbatim forwarding.
    try:
        upstream_json = upstream.json()
    except (ValueError, TypeError):
        upstream_json = None

    response_id = ""
    prompt_tokens = 0
    completion_tokens = 0
    if isinstance(upstream_json, dict):
        response_id = str(upstream_json.get("id") or "") or ""
        usage = upstream_json.get("usage") if isinstance(upstream_json.get("usage"), dict) else None
        if usage:
            prompt_tokens = int(usage.get("prompt_tokens") or 0)
            completion_tokens = int(usage.get("completion_tokens") or 0)

    request_id = response_id or str(uuid4())
    status = "success" if upstream.status_code < 400 else "error"
    cost_gbp = (
        _compute_cost_gbp(provider, model, prompt_tokens, completion_tokens)
        if status == "success"
        else Decimal("0")
    )

    await _persist_usage_event(
        db,
        _UsageOutcome(
            business_profile_id=api_key_row.business_profile_id,
            api_key_id=api_key_row.id,
            provider=provider,
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_gbp=cost_gbp,
            latency_ms=latency_ms,
            request_id=request_id,
            mode="byok",
            status=status,
        ),
    )
    await _bump_last_used(db, api_key_row.id)
    await db.commit()

    if upstream_json is not None:
        return JSONResponse(status_code=upstream.status_code, content=upstream_json)
    return JSONResponse(
        status_code=upstream.status_code,
        content={"error": {"message": "Upstream returned non-JSON body.", "type": "upstream_error"}},
    )


async def _proxy_openai_streaming(
    *,
    db: AsyncSession,
    body: dict[str, Any],
    headers: dict[str, str],
    api_key_row: ApiKey,
    provider: str,
    model: str,
) -> StreamingResponse:
    start = time.monotonic()

    state: dict[str, Any] = {
        "response_id": "",
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "status": "success",
        "errored": False,
    }

    async def _generator() -> AsyncIterator[bytes]:
        try:
            async for chunk_bytes, event in _stream_openai_chat(body, headers):
                yield chunk_bytes
                if event is None:
                    continue
                if not state["response_id"]:
                    chunk_id = event.get("id")
                    if chunk_id:
                        state["response_id"] = str(chunk_id)
                usage = event.get("usage")
                if isinstance(usage, dict):
                    state["prompt_tokens"] = int(usage.get("prompt_tokens") or state["prompt_tokens"])
                    state["completion_tokens"] = int(
                        usage.get("completion_tokens") or state["completion_tokens"]
                    )
        except httpx.HTTPError as exc:
            state["status"] = "error"
            state["errored"] = True
            logger.warning("inference_proxy upstream stream error: %s", exc)
            err = json.dumps({"error": {"message": str(exc), "type": "upstream_error"}})
            yield f"data: {err}\n\n".encode("utf-8")
        finally:
            latency_ms = int((time.monotonic() - start) * 1000)
            cost_gbp = (
                _compute_cost_gbp(provider, model, state["prompt_tokens"], state["completion_tokens"])
                if state["status"] == "success"
                else Decimal("0")
            )
            request_id = state["response_id"] or str(uuid4())
            try:
                await _persist_usage_event(
                    db,
                    _UsageOutcome(
                        business_profile_id=api_key_row.business_profile_id,
                        api_key_id=api_key_row.id,
                        provider=provider,
                        model=model,
                        prompt_tokens=state["prompt_tokens"],
                        completion_tokens=state["completion_tokens"],
                        cost_gbp=cost_gbp,
                        latency_ms=latency_ms,
                        request_id=request_id,
                        mode="byok",
                        status=state["status"],
                    ),
                )
                await _bump_last_used(db, api_key_row.id)
                await db.commit()
            except Exception:  # noqa: BLE001 — billing failures never break the stream
                logger.exception(
                    "inference_proxy streaming usage_event persist failed "
                    "business_profile_id=%s",
                    api_key_row.business_profile_id,
                )

    return StreamingResponse(_generator(), media_type="text/event-stream")


# ===========================================================================
# Anthropic handler
# ===========================================================================


_ANTHROPIC_STOP_REASON_MAP: dict[str, str] = {
    "end_turn": "stop",
    "stop_sequence": "stop",
    "max_tokens": "length",
    "tool_use": "tool_calls",
}


def _openai_to_anthropic_body(body: dict[str, Any]) -> dict[str, Any]:
    """Translate an OpenAI chat-completions body into an Anthropic request body.

    Extracts ``system`` role messages into the top-level ``system`` field.
    Defaults ``max_tokens`` to 4096 (Anthropic requires it).
    Translates OpenAI ``tools`` to Anthropic ``tools`` (best-effort, non-stream).
    """
    messages_in = body.get("messages") or []
    system_chunks: list[str] = []
    out_messages: list[dict[str, Any]] = []
    for msg in messages_in:
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "")
        content = msg.get("content")
        if role == "system":
            if isinstance(content, str):
                system_chunks.append(content)
            elif isinstance(content, list):
                for part in content:
                    if isinstance(part, dict) and isinstance(part.get("text"), str):
                        system_chunks.append(part["text"])
            continue
        # user/assistant/tool messages forward as-is (with the same content shape).
        if role in ("user", "assistant", "tool"):
            out_messages.append({"role": role, "content": content})

    out: dict[str, Any] = {
        "model": body.get("model"),
        "messages": out_messages,
        "max_tokens": int(body.get("max_tokens") or ANTHROPIC_DEFAULT_MAX_TOKENS),
    }
    if system_chunks:
        out["system"] = "\n\n".join(system_chunks)

    for key in ("temperature", "top_p", "top_k", "stop_sequences"):
        if key in body and body[key] is not None:
            out[key] = body[key]
    # OpenAI's ``stop`` maps to Anthropic's ``stop_sequences``.
    if "stop" in body and body["stop"] is not None and "stop_sequences" not in out:
        stop = body["stop"]
        out["stop_sequences"] = [stop] if isinstance(stop, str) else list(stop)

    if bool(body.get("stream")):
        out["stream"] = True

    tools = body.get("tools")
    if isinstance(tools, list) and tools:
        translated: list[dict[str, Any]] = []
        for tool in tools:
            if not isinstance(tool, dict):
                continue
            if tool.get("type") == "function" and isinstance(tool.get("function"), dict):
                fn = tool["function"]
                translated.append(
                    {
                        "name": fn.get("name"),
                        "description": fn.get("description") or "",
                        "input_schema": fn.get("parameters") or {"type": "object"},
                    }
                )
        if translated:
            out["tools"] = translated

    return out


def _anthropic_to_openai_response(
    upstream: dict[str, Any],
    *,
    fallback_model: str,
) -> dict[str, Any]:
    """Translate an Anthropic ``/v1/messages`` non-streaming response into
    an OpenAI chat-completions response.
    """
    msg_id = str(upstream.get("id") or uuid4().hex)
    model_out = str(upstream.get("model") or fallback_model)
    content_parts = upstream.get("content") or []
    text_pieces: list[str] = []
    if isinstance(content_parts, list):
        for part in content_parts:
            if isinstance(part, dict) and part.get("type") == "text":
                txt = part.get("text")
                if isinstance(txt, str):
                    text_pieces.append(txt)
    content = "".join(text_pieces)

    stop_reason = str(upstream.get("stop_reason") or "end_turn")
    finish_reason = _ANTHROPIC_STOP_REASON_MAP.get(stop_reason, "stop")

    usage = upstream.get("usage") if isinstance(upstream.get("usage"), dict) else {}
    input_tokens = int(usage.get("input_tokens") or 0)
    output_tokens = int(usage.get("output_tokens") or 0)

    return {
        "id": f"chatcmpl-{msg_id}",
        "object": "chat.completion",
        "created": _now_unix(),
        "model": model_out,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": finish_reason,
            }
        ],
        "usage": {
            "prompt_tokens": input_tokens,
            "completion_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
        },
    }


async def _post_anthropic_chat(
    body: dict[str, Any],
    headers: dict[str, str],
) -> httpx.Response:
    """Non-streaming POST helper for Anthropic. Module-level for monkeypatching."""
    async with httpx.AsyncClient(timeout=_UPSTREAM_TIMEOUT) as client:
        return await client.post(ANTHROPIC_BASE_URL, json=body, headers=headers)


async def _stream_anthropic_raw(
    body: dict[str, Any],
    headers: dict[str, str],
) -> AsyncIterator[tuple[str, Optional[dict[str, Any]]]]:
    """Open the Anthropic SSE stream and yield (event_name, parsed_data).

    Anthropic emits two-line SSE events:
        event: message_start
        data: {...}

    We yield once per data block with the most recent ``event`` name.
    """
    current_event: Optional[str] = None
    async with httpx.AsyncClient(timeout=_STREAM_TIMEOUT) as client:
        async with client.stream("POST", ANTHROPIC_BASE_URL, json=body, headers=headers) as upstream:
            async for line in upstream.aiter_lines():
                if not line:
                    continue
                if line.startswith("event:"):
                    current_event = line[6:].strip()
                    continue
                if line.startswith("data:"):
                    payload = line[5:].strip()
                    if not payload:
                        continue
                    try:
                        data = json.loads(payload)
                    except (ValueError, TypeError):
                        data = None
                    yield (current_event or "", data)


async def _handle_anthropic(
    *,
    db: AsyncSession,
    body: dict[str, Any],
    decrypted_secret: str,
    api_key_row: ApiKey,
    provider: str,
    model: str,
    request: Request,
) -> Any:
    stream_requested = bool(body.get("stream"))
    has_tools = bool(body.get("tools"))
    if stream_requested and has_tools:
        return _openai_error(
            501,
            "Anthropic tools + streaming is not yet implemented in the Stimulir proxy; "
            "set stream=false or omit tools and retry.",
            "server_error",
        )

    anthropic_body = _openai_to_anthropic_body(body)
    headers = _build_anthropic_headers(decrypted_secret)

    if stream_requested:
        return await _proxy_anthropic_streaming(
            db=db,
            anthropic_body=anthropic_body,
            headers=headers,
            api_key_row=api_key_row,
            provider=provider,
            model=model,
        )
    return await _proxy_anthropic_non_streaming(
        db=db,
        anthropic_body=anthropic_body,
        headers=headers,
        api_key_row=api_key_row,
        provider=provider,
        model=model,
    )


async def _proxy_anthropic_non_streaming(
    *,
    db: AsyncSession,
    anthropic_body: dict[str, Any],
    headers: dict[str, str],
    api_key_row: ApiKey,
    provider: str,
    model: str,
) -> JSONResponse:
    start = time.monotonic()
    try:
        upstream = await _post_anthropic_chat(anthropic_body, headers)
    except httpx.HTTPError as exc:
        latency_ms = int((time.monotonic() - start) * 1000)
        logger.warning("inference_proxy anthropic HTTP error: %s", exc)
        await _persist_usage_event(
            db,
            _UsageOutcome(
                business_profile_id=api_key_row.business_profile_id,
                api_key_id=api_key_row.id,
                provider=provider,
                model=model,
                prompt_tokens=0,
                completion_tokens=0,
                cost_gbp=Decimal("0"),
                latency_ms=latency_ms,
                request_id=str(uuid4()),
                mode="byok",
                status="error",
            ),
        )
        await _bump_last_used(db, api_key_row.id)
        await db.commit()
        return _openai_error(502, str(exc), "upstream_error")

    latency_ms = int((time.monotonic() - start) * 1000)
    try:
        upstream_json = upstream.json()
    except (ValueError, TypeError):
        upstream_json = None

    if upstream.status_code >= 400 or not isinstance(upstream_json, dict):
        request_id = str(uuid4())
        await _persist_usage_event(
            db,
            _UsageOutcome(
                business_profile_id=api_key_row.business_profile_id,
                api_key_id=api_key_row.id,
                provider=provider,
                model=model,
                prompt_tokens=0,
                completion_tokens=0,
                cost_gbp=Decimal("0"),
                latency_ms=latency_ms,
                request_id=request_id,
                mode="byok",
                status="error",
            ),
        )
        await _bump_last_used(db, api_key_row.id)
        await db.commit()
        msg = "Anthropic upstream error."
        if isinstance(upstream_json, dict):
            err_obj = upstream_json.get("error")
            if isinstance(err_obj, dict) and isinstance(err_obj.get("message"), str):
                msg = err_obj["message"]
        return _openai_error(502, msg, "upstream_error")

    openai_shape = _anthropic_to_openai_response(upstream_json, fallback_model=model)
    usage = openai_shape.get("usage") or {}
    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    completion_tokens = int(usage.get("completion_tokens") or 0)
    cost_gbp = _compute_cost_gbp(provider, model, prompt_tokens, completion_tokens)

    await _persist_usage_event(
        db,
        _UsageOutcome(
            business_profile_id=api_key_row.business_profile_id,
            api_key_id=api_key_row.id,
            provider=provider,
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_gbp=cost_gbp,
            latency_ms=latency_ms,
            request_id=str(openai_shape.get("id") or uuid4()),
            mode="byok",
            status="success",
        ),
    )
    await _bump_last_used(db, api_key_row.id)
    await db.commit()
    return JSONResponse(status_code=200, content=openai_shape)


async def _proxy_anthropic_streaming(
    *,
    db: AsyncSession,
    anthropic_body: dict[str, Any],
    headers: dict[str, str],
    api_key_row: ApiKey,
    provider: str,
    model: str,
) -> StreamingResponse:
    start = time.monotonic()

    state: dict[str, Any] = {
        "response_id": _new_chatcmpl_id(),
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "status": "success",
        "model_out": model,
        "stop_reason": "end_turn",
    }
    include_usage = bool((anthropic_body.get("stream_options") or {}).get("include_usage")) or True

    async def _emit_chunk(delta: dict[str, Any], *, finish_reason: Optional[str] = None) -> bytes:
        chunk = {
            "id": state["response_id"],
            "object": "chat.completion.chunk",
            "created": _now_unix(),
            "model": state["model_out"],
            "choices": [
                {
                    "index": 0,
                    "delta": delta,
                    "finish_reason": finish_reason,
                }
            ],
        }
        return f"data: {json.dumps(chunk)}\n\n".encode("utf-8")

    async def _generator() -> AsyncIterator[bytes]:
        try:
            # Lead chunk with role=assistant (mirrors OpenAI behaviour).
            yield await _emit_chunk({"role": "assistant", "content": ""})

            async for event_name, data in _stream_anthropic_raw(anthropic_body, headers):
                if not data:
                    continue
                if event_name == "message_start":
                    msg = data.get("message") if isinstance(data.get("message"), dict) else {}
                    if isinstance(msg.get("model"), str):
                        state["model_out"] = msg["model"]
                    usage = msg.get("usage") if isinstance(msg.get("usage"), dict) else None
                    if usage:
                        state["prompt_tokens"] = int(usage.get("input_tokens") or 0)
                        state["completion_tokens"] = int(usage.get("output_tokens") or 0)
                    continue
                if event_name == "content_block_delta":
                    delta = data.get("delta") if isinstance(data.get("delta"), dict) else {}
                    if delta.get("type") == "text_delta":
                        text = delta.get("text")
                        if isinstance(text, str) and text:
                            yield await _emit_chunk({"content": text})
                    continue
                if event_name == "message_delta":
                    delta = data.get("delta") if isinstance(data.get("delta"), dict) else {}
                    if isinstance(delta.get("stop_reason"), str):
                        state["stop_reason"] = delta["stop_reason"]
                    usage = data.get("usage") if isinstance(data.get("usage"), dict) else None
                    if usage:
                        if usage.get("input_tokens") is not None:
                            state["prompt_tokens"] = int(usage["input_tokens"])
                        if usage.get("output_tokens") is not None:
                            state["completion_tokens"] = int(usage["output_tokens"])
                    continue
                # content_block_start / content_block_stop / message_stop / ping → no-op

            # Final chunk: empty delta + finish_reason mapped from stop_reason.
            finish_reason = _ANTHROPIC_STOP_REASON_MAP.get(str(state["stop_reason"]), "stop")
            yield await _emit_chunk({}, finish_reason=finish_reason)

            if include_usage:
                usage_chunk = {
                    "id": state["response_id"],
                    "object": "chat.completion.chunk",
                    "created": _now_unix(),
                    "model": state["model_out"],
                    "choices": [],
                    "usage": {
                        "prompt_tokens": state["prompt_tokens"],
                        "completion_tokens": state["completion_tokens"],
                        "total_tokens": state["prompt_tokens"] + state["completion_tokens"],
                    },
                }
                yield f"data: {json.dumps(usage_chunk)}\n\n".encode("utf-8")
            yield b"data: [DONE]\n\n"
        except httpx.HTTPError as exc:
            state["status"] = "error"
            logger.warning("inference_proxy anthropic stream error: %s", exc)
            err = json.dumps({"error": {"message": str(exc), "type": "upstream_error"}})
            yield f"data: {err}\n\n".encode("utf-8")
        finally:
            latency_ms = int((time.monotonic() - start) * 1000)
            cost_gbp = (
                _compute_cost_gbp(provider, model, state["prompt_tokens"], state["completion_tokens"])
                if state["status"] == "success"
                else Decimal("0")
            )
            try:
                await _persist_usage_event(
                    db,
                    _UsageOutcome(
                        business_profile_id=api_key_row.business_profile_id,
                        api_key_id=api_key_row.id,
                        provider=provider,
                        model=model,
                        prompt_tokens=state["prompt_tokens"],
                        completion_tokens=state["completion_tokens"],
                        cost_gbp=cost_gbp,
                        latency_ms=latency_ms,
                        request_id=state["response_id"],
                        mode="byok",
                        status=state["status"],
                    ),
                )
                await _bump_last_used(db, api_key_row.id)
                await db.commit()
            except Exception:  # noqa: BLE001
                logger.exception(
                    "inference_proxy anthropic streaming usage_event persist failed "
                    "business_profile_id=%s",
                    api_key_row.business_profile_id,
                )

    return StreamingResponse(_generator(), media_type="text/event-stream")


# ===========================================================================
# Google Gemini handler
# ===========================================================================


_GEMINI_FINISH_REASON_MAP: dict[str, str] = {
    "STOP": "stop",
    "MAX_TOKENS": "length",
    "SAFETY": "content_filter",
    "RECITATION": "content_filter",
    "OTHER": "stop",
}

_OPENAI_TO_GEMINI_ROLE: dict[str, str] = {
    "user": "user",
    "assistant": "model",
    "tool": "user",
}


def _openai_to_gemini_body(body: dict[str, Any]) -> dict[str, Any]:
    """Translate an OpenAI chat-completions body into a Gemini
    ``generateContent`` request body.
    """
    messages_in = body.get("messages") or []
    system_chunks: list[str] = []
    contents: list[dict[str, Any]] = []
    for msg in messages_in:
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "")
        raw_content = msg.get("content")
        text_pieces: list[str] = []
        if isinstance(raw_content, str):
            text_pieces.append(raw_content)
        elif isinstance(raw_content, list):
            for part in raw_content:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    text_pieces.append(part["text"])
        text = "".join(text_pieces)
        if role == "system":
            if text:
                system_chunks.append(text)
            continue
        gem_role = _OPENAI_TO_GEMINI_ROLE.get(role)
        if not gem_role:
            continue
        contents.append({"role": gem_role, "parts": [{"text": text}]})

    out: dict[str, Any] = {"contents": contents}
    if system_chunks:
        out["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_chunks)}]}

    gen_config: dict[str, Any] = {}
    if body.get("temperature") is not None:
        gen_config["temperature"] = body["temperature"]
    if body.get("top_p") is not None:
        gen_config["topP"] = body["top_p"]
    if body.get("top_k") is not None:
        gen_config["topK"] = body["top_k"]
    if body.get("max_tokens") is not None:
        gen_config["maxOutputTokens"] = int(body["max_tokens"])
    stop = body.get("stop")
    if stop is not None:
        gen_config["stopSequences"] = [stop] if isinstance(stop, str) else list(stop)
    if gen_config:
        out["generationConfig"] = gen_config

    return out


def _gemini_to_openai_response(
    upstream: dict[str, Any],
    *,
    fallback_model: str,
) -> dict[str, Any]:
    """Translate a Gemini non-streaming response into an OpenAI
    chat-completions response.
    """
    candidates = upstream.get("candidates") or []
    text_pieces: list[str] = []
    finish_reason_raw = "STOP"
    if isinstance(candidates, list) and candidates:
        first = candidates[0] if isinstance(candidates[0], dict) else {}
        if isinstance(first.get("finishReason"), str):
            finish_reason_raw = first["finishReason"]
        content = first.get("content") if isinstance(first.get("content"), dict) else {}
        for part in content.get("parts") or []:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                text_pieces.append(part["text"])

    usage_meta = upstream.get("usageMetadata") if isinstance(upstream.get("usageMetadata"), dict) else {}
    prompt_tokens = int(usage_meta.get("promptTokenCount") or 0)
    completion_tokens = int(usage_meta.get("candidatesTokenCount") or 0)
    total_tokens = int(usage_meta.get("totalTokenCount") or (prompt_tokens + completion_tokens))

    model_out = str(upstream.get("modelVersion") or fallback_model)

    return {
        "id": f"chatcmpl-{uuid4().hex}",
        "object": "chat.completion",
        "created": _now_unix(),
        "model": model_out,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "".join(text_pieces)},
                "finish_reason": _GEMINI_FINISH_REASON_MAP.get(finish_reason_raw, "stop"),
            }
        ],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
        },
    }


async def _post_gemini_chat(
    *,
    url: str,
    body: dict[str, Any],
    headers: dict[str, str],
) -> httpx.Response:
    """Non-streaming POST helper for Gemini. Module-level for monkeypatching."""
    async with httpx.AsyncClient(timeout=_UPSTREAM_TIMEOUT) as client:
        return await client.post(url, json=body, headers=headers)


async def _stream_gemini_raw(
    *,
    url: str,
    body: dict[str, Any],
    headers: dict[str, str],
) -> AsyncIterator[dict[str, Any]]:
    """Open the Gemini SSE stream and yield parsed JSON chunks."""
    async with httpx.AsyncClient(timeout=_STREAM_TIMEOUT) as client:
        async with client.stream("POST", url, json=body, headers=headers) as upstream:
            async for line in upstream.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if not payload or payload == "[DONE]":
                    continue
                try:
                    data = json.loads(payload)
                except (ValueError, TypeError):
                    continue
                if isinstance(data, dict):
                    yield data


async def _handle_gemini(
    *,
    db: AsyncSession,
    body: dict[str, Any],
    decrypted_secret: str,
    api_key_row: ApiKey,
    provider: str,
    model: str,
    request: Request,
) -> Any:
    stream_requested = bool(body.get("stream"))
    gemini_body = _openai_to_gemini_body(body)
    headers = _build_gemini_headers()
    safe_url = _gemini_log_url(model, stream=stream_requested)
    logger.debug("inference_proxy gemini dispatch path=%s stream=%s", safe_url, stream_requested)
    upstream_url = _gemini_url(model, decrypted_key=decrypted_secret, stream=stream_requested)

    if stream_requested:
        return await _proxy_gemini_streaming(
            db=db,
            url=upstream_url,
            safe_url=safe_url,
            body=gemini_body,
            headers=headers,
            api_key_row=api_key_row,
            provider=provider,
            model=model,
        )
    return await _proxy_gemini_non_streaming(
        db=db,
        url=upstream_url,
        safe_url=safe_url,
        body=gemini_body,
        headers=headers,
        api_key_row=api_key_row,
        provider=provider,
        model=model,
    )


async def _proxy_gemini_non_streaming(
    *,
    db: AsyncSession,
    url: str,
    safe_url: str,
    body: dict[str, Any],
    headers: dict[str, str],
    api_key_row: ApiKey,
    provider: str,
    model: str,
) -> JSONResponse:
    start = time.monotonic()
    try:
        upstream = await _post_gemini_chat(url=url, body=body, headers=headers)
    except httpx.HTTPError as exc:
        latency_ms = int((time.monotonic() - start) * 1000)
        detail = _scrub_sensitive_text(exc)
        logger.warning(
            "inference_proxy gemini HTTP error path=%s: %s",
            safe_url,
            detail,
        )
        await _persist_usage_event(
            db,
            _UsageOutcome(
                business_profile_id=api_key_row.business_profile_id,
                api_key_id=api_key_row.id,
                provider=provider,
                model=model,
                prompt_tokens=0,
                completion_tokens=0,
                cost_gbp=Decimal("0"),
                latency_ms=latency_ms,
                request_id=str(uuid4()),
                mode="byok",
                status="error",
            ),
        )
        await _bump_last_used(db, api_key_row.id)
        await db.commit()
        return _openai_error(502, detail, "upstream_error")

    latency_ms = int((time.monotonic() - start) * 1000)
    try:
        upstream_json = upstream.json()
    except (ValueError, TypeError):
        upstream_json = None

    if upstream.status_code >= 400 or not isinstance(upstream_json, dict):
        request_id = str(uuid4())
        await _persist_usage_event(
            db,
            _UsageOutcome(
                business_profile_id=api_key_row.business_profile_id,
                api_key_id=api_key_row.id,
                provider=provider,
                model=model,
                prompt_tokens=0,
                completion_tokens=0,
                cost_gbp=Decimal("0"),
                latency_ms=latency_ms,
                request_id=request_id,
                mode="byok",
                status="error",
            ),
        )
        await _bump_last_used(db, api_key_row.id)
        await db.commit()
        msg = "Gemini upstream error."
        if isinstance(upstream_json, dict):
            err_obj = upstream_json.get("error")
            if isinstance(err_obj, dict) and isinstance(err_obj.get("message"), str):
                msg = err_obj["message"]
        return _openai_error(502, msg, "upstream_error")

    openai_shape = _gemini_to_openai_response(upstream_json, fallback_model=model)
    usage = openai_shape.get("usage") or {}
    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    completion_tokens = int(usage.get("completion_tokens") or 0)
    cost_gbp = _compute_cost_gbp(provider, model, prompt_tokens, completion_tokens)

    await _persist_usage_event(
        db,
        _UsageOutcome(
            business_profile_id=api_key_row.business_profile_id,
            api_key_id=api_key_row.id,
            provider=provider,
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_gbp=cost_gbp,
            latency_ms=latency_ms,
            request_id=str(openai_shape.get("id") or uuid4()),
            mode="byok",
            status="success",
        ),
    )
    await _bump_last_used(db, api_key_row.id)
    await db.commit()
    return JSONResponse(status_code=200, content=openai_shape)


async def _proxy_gemini_streaming(
    *,
    db: AsyncSession,
    url: str,
    safe_url: str,
    body: dict[str, Any],
    headers: dict[str, str],
    api_key_row: ApiKey,
    provider: str,
    model: str,
) -> StreamingResponse:
    start = time.monotonic()
    response_id = _new_chatcmpl_id()
    state: dict[str, Any] = {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "status": "success",
        "model_out": model,
        "finish_reason_raw": "STOP",
    }

    async def _emit_chunk(delta: dict[str, Any], *, finish_reason: Optional[str] = None) -> bytes:
        chunk = {
            "id": response_id,
            "object": "chat.completion.chunk",
            "created": _now_unix(),
            "model": state["model_out"],
            "choices": [
                {
                    "index": 0,
                    "delta": delta,
                    "finish_reason": finish_reason,
                }
            ],
        }
        return f"data: {json.dumps(chunk)}\n\n".encode("utf-8")

    async def _generator() -> AsyncIterator[bytes]:
        try:
            yield await _emit_chunk({"role": "assistant", "content": ""})
            async for data in _stream_gemini_raw(url=url, body=body, headers=headers):
                if not isinstance(data, dict):
                    continue
                if isinstance(data.get("modelVersion"), str):
                    state["model_out"] = data["modelVersion"]
                candidates = data.get("candidates") or []
                if isinstance(candidates, list) and candidates:
                    first = candidates[0] if isinstance(candidates[0], dict) else {}
                    if isinstance(first.get("finishReason"), str):
                        state["finish_reason_raw"] = first["finishReason"]
                    content = first.get("content") if isinstance(first.get("content"), dict) else {}
                    for part in content.get("parts") or []:
                        if isinstance(part, dict) and isinstance(part.get("text"), str) and part["text"]:
                            yield await _emit_chunk({"content": part["text"]})
                usage_meta = data.get("usageMetadata")
                if isinstance(usage_meta, dict):
                    if usage_meta.get("promptTokenCount") is not None:
                        state["prompt_tokens"] = int(usage_meta["promptTokenCount"])
                    if usage_meta.get("candidatesTokenCount") is not None:
                        state["completion_tokens"] = int(usage_meta["candidatesTokenCount"])

            finish_reason = _GEMINI_FINISH_REASON_MAP.get(
                str(state["finish_reason_raw"]), "stop"
            )
            yield await _emit_chunk({}, finish_reason=finish_reason)

            usage_chunk = {
                "id": response_id,
                "object": "chat.completion.chunk",
                "created": _now_unix(),
                "model": state["model_out"],
                "choices": [],
                "usage": {
                    "prompt_tokens": state["prompt_tokens"],
                    "completion_tokens": state["completion_tokens"],
                    "total_tokens": state["prompt_tokens"] + state["completion_tokens"],
                },
            }
            yield f"data: {json.dumps(usage_chunk)}\n\n".encode("utf-8")
            yield b"data: [DONE]\n\n"
        except httpx.HTTPError as exc:
            state["status"] = "error"
            detail = _scrub_sensitive_text(exc)
            logger.warning(
                "inference_proxy gemini stream error path=%s: %s",
                safe_url,
                detail,
            )
            err = json.dumps(
                {"error": {"message": detail, "type": "upstream_error"}}
            )
            yield f"data: {err}\n\n".encode("utf-8")
        finally:
            latency_ms = int((time.monotonic() - start) * 1000)
            cost_gbp = (
                _compute_cost_gbp(provider, model, state["prompt_tokens"], state["completion_tokens"])
                if state["status"] == "success"
                else Decimal("0")
            )
            try:
                await _persist_usage_event(
                    db,
                    _UsageOutcome(
                        business_profile_id=api_key_row.business_profile_id,
                        api_key_id=api_key_row.id,
                        provider=provider,
                        model=model,
                        prompt_tokens=state["prompt_tokens"],
                        completion_tokens=state["completion_tokens"],
                        cost_gbp=cost_gbp,
                        latency_ms=latency_ms,
                        request_id=response_id,
                        mode="byok",
                        status=state["status"],
                    ),
                )
                await _bump_last_used(db, api_key_row.id)
                await db.commit()
            except Exception:  # noqa: BLE001
                logger.exception(
                    "inference_proxy gemini streaming usage_event persist failed "
                    "business_profile_id=%s",
                    api_key_row.business_profile_id,
                )

    return StreamingResponse(_generator(), media_type="text/event-stream")


# ===========================================================================
# Mistral handler — native OpenAI passthrough
# ===========================================================================


async def _post_mistral_chat(
    body: dict[str, Any],
    headers: dict[str, str],
) -> httpx.Response:
    """Non-streaming POST helper for Mistral. Module-level for monkeypatching."""
    async with httpx.AsyncClient(timeout=_UPSTREAM_TIMEOUT) as client:
        return await client.post(MISTRAL_BASE_URL, json=body, headers=headers)


async def _stream_mistral_chat(
    body: dict[str, Any],
    headers: dict[str, str],
) -> AsyncIterator[tuple[bytes, Optional[dict[str, Any]]]]:
    """Open the Mistral SSE stream — already OpenAI-shape, pass through."""
    async with httpx.AsyncClient(timeout=_STREAM_TIMEOUT) as client:
        async with client.stream("POST", MISTRAL_BASE_URL, json=body, headers=headers) as upstream:
            async for line in upstream.aiter_lines():
                if not line:
                    yield (b"\n", None)
                    continue
                payload_bytes = (line + "\n\n").encode("utf-8")
                event = _parse_sse_data_line(line) if line.startswith("data:") else None
                yield (payload_bytes, event)


async def _handle_mistral(
    *,
    db: AsyncSession,
    body: dict[str, Any],
    decrypted_secret: str,
    api_key_row: ApiKey,
    provider: str,
    model: str,
    request: Request,
) -> Any:
    headers = _build_mistral_headers(decrypted_secret)
    if bool(body.get("stream")):
        _ensure_stream_options_include_usage(body)
        return await _proxy_mistral_streaming(
            db=db,
            body=body,
            headers=headers,
            api_key_row=api_key_row,
            provider=provider,
            model=model,
        )
    return await _proxy_mistral_non_streaming(
        db=db,
        body=body,
        headers=headers,
        api_key_row=api_key_row,
        provider=provider,
        model=model,
    )


async def _proxy_mistral_non_streaming(
    *,
    db: AsyncSession,
    body: dict[str, Any],
    headers: dict[str, str],
    api_key_row: ApiKey,
    provider: str,
    model: str,
) -> JSONResponse:
    start = time.monotonic()
    try:
        upstream = await _post_mistral_chat(body, headers)
    except httpx.HTTPError as exc:
        latency_ms = int((time.monotonic() - start) * 1000)
        logger.warning("inference_proxy mistral HTTP error: %s", exc)
        await _persist_usage_event(
            db,
            _UsageOutcome(
                business_profile_id=api_key_row.business_profile_id,
                api_key_id=api_key_row.id,
                provider=provider,
                model=model,
                prompt_tokens=0,
                completion_tokens=0,
                cost_gbp=Decimal("0"),
                latency_ms=latency_ms,
                request_id=str(uuid4()),
                mode="byok",
                status="error",
            ),
        )
        await _bump_last_used(db, api_key_row.id)
        await db.commit()
        return _openai_error(502, str(exc), "upstream_error")

    latency_ms = int((time.monotonic() - start) * 1000)
    try:
        upstream_json = upstream.json()
    except (ValueError, TypeError):
        upstream_json = None

    response_id = ""
    prompt_tokens = 0
    completion_tokens = 0
    if isinstance(upstream_json, dict):
        response_id = str(upstream_json.get("id") or "") or ""
        usage = upstream_json.get("usage") if isinstance(upstream_json.get("usage"), dict) else None
        if usage:
            prompt_tokens = int(usage.get("prompt_tokens") or 0)
            completion_tokens = int(usage.get("completion_tokens") or 0)

    request_id = response_id or str(uuid4())
    status = "success" if upstream.status_code < 400 else "error"
    cost_gbp = (
        _compute_cost_gbp(provider, model, prompt_tokens, completion_tokens)
        if status == "success"
        else Decimal("0")
    )

    await _persist_usage_event(
        db,
        _UsageOutcome(
            business_profile_id=api_key_row.business_profile_id,
            api_key_id=api_key_row.id,
            provider=provider,
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_gbp=cost_gbp,
            latency_ms=latency_ms,
            request_id=request_id,
            mode="byok",
            status=status,
        ),
    )
    await _bump_last_used(db, api_key_row.id)
    await db.commit()

    if upstream_json is not None:
        return JSONResponse(status_code=upstream.status_code, content=upstream_json)
    return JSONResponse(
        status_code=upstream.status_code,
        content={"error": {"message": "Upstream returned non-JSON body.", "type": "upstream_error"}},
    )


async def _proxy_mistral_streaming(
    *,
    db: AsyncSession,
    body: dict[str, Any],
    headers: dict[str, str],
    api_key_row: ApiKey,
    provider: str,
    model: str,
) -> StreamingResponse:
    start = time.monotonic()
    state: dict[str, Any] = {
        "response_id": "",
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "status": "success",
        "errored": False,
    }

    async def _generator() -> AsyncIterator[bytes]:
        try:
            async for chunk_bytes, event in _stream_mistral_chat(body, headers):
                yield chunk_bytes
                if event is None:
                    continue
                if not state["response_id"]:
                    chunk_id = event.get("id")
                    if chunk_id:
                        state["response_id"] = str(chunk_id)
                usage = event.get("usage")
                if isinstance(usage, dict):
                    state["prompt_tokens"] = int(usage.get("prompt_tokens") or state["prompt_tokens"])
                    state["completion_tokens"] = int(
                        usage.get("completion_tokens") or state["completion_tokens"]
                    )
        except httpx.HTTPError as exc:
            state["status"] = "error"
            state["errored"] = True
            logger.warning("inference_proxy mistral stream error: %s", exc)
            err = json.dumps({"error": {"message": str(exc), "type": "upstream_error"}})
            yield f"data: {err}\n\n".encode("utf-8")
        finally:
            latency_ms = int((time.monotonic() - start) * 1000)
            cost_gbp = (
                _compute_cost_gbp(provider, model, state["prompt_tokens"], state["completion_tokens"])
                if state["status"] == "success"
                else Decimal("0")
            )
            request_id = state["response_id"] or str(uuid4())
            try:
                await _persist_usage_event(
                    db,
                    _UsageOutcome(
                        business_profile_id=api_key_row.business_profile_id,
                        api_key_id=api_key_row.id,
                        provider=provider,
                        model=model,
                        prompt_tokens=state["prompt_tokens"],
                        completion_tokens=state["completion_tokens"],
                        cost_gbp=cost_gbp,
                        latency_ms=latency_ms,
                        request_id=request_id,
                        mode="byok",
                        status=state["status"],
                    ),
                )
                await _bump_last_used(db, api_key_row.id)
                await db.commit()
            except Exception:  # noqa: BLE001
                logger.exception(
                    "inference_proxy mistral streaming usage_event persist failed "
                    "business_profile_id=%s",
                    api_key_row.business_profile_id,
                )

    return StreamingResponse(_generator(), media_type="text/event-stream")


# ===========================================================================
# Managed Inference (MI) handler — talks to the HybrIE engine direct.
#
# This is the billable path: usage_events rows write ``mode="mi"``, which
# tells ``hybrie_meter._emissions_for_event`` to fire the
# ``FEATURE_COST_PENCE`` track-feature against Autumn — the line item the
# customer is invoiced for under the £50/mo + per-token MI tier
# (HybrIE_Pricing_Analysis_v1.md §2.2 + §5.3).
#
# Streaming is intentionally returned as 501 until the HybrIE engine ships
# its streaming surface. The non-streaming happy path is enough to validate
# end-to-end billing today.
# ===========================================================================


def _get_hybrie_inference_client() -> HybrieInferenceClient:
    """Return a HybrIE inference client.

    Lifted to a module-level factory so tests can monkeypatch it without
    touching settings. The client is intentionally stateless beyond
    config; no pool to share.
    """
    return HybrieInferenceClient()


async def _proxy_mi_streaming(
    *,
    db: AsyncSession,
    body: dict[str, Any],
    api_key_row: ApiKey,
    provider: str,
    customer_model: str,
    upstream_api_key: str,
    upstream_base_url: str,
) -> StreamingResponse:
    """Stream MI chat completions by forwarding Nebius's OpenAI-compatible
    SSE response through.

    Mirrors ``_proxy_openai_streaming`` — the wire format is identical
    because Nebius is OpenAI-compatible — but with three differences:

      1. Upstream URL is the MI-resolved one (``upstream_base_url`` +
         ``/chat/completions``, with the ``_join_base_and_path`` helper
         to avoid the ``/v1/v1/`` doubling caught by the URL-join tests).
      2. usage_event records ``mode="mi"`` and ``model=customer_model``
         (the customer-visible string like ``hybrie-mid``, not the
         upstream model) — billing rate-card lookups use that key.
      3. Force ``stream_options.include_usage = True`` so the final SSE
         chunk carries token counts. Without this we have to estimate;
         with it billing is byte-accurate.

    The httpx client + response stay open via ``async with`` for the
    lifetime of the generator. usage_event + ``last_used_at`` write
    fire in ``finally`` so a customer disconnect mid-stream still
    bills for what was generated.
    """
    start = time.monotonic()

    # Force stream_options.include_usage so the terminal SSE chunk
    # includes ``usage`` token counts. Customer can override but we
    # default-on (mirrors ``_ensure_stream_options_include_usage``).
    if not isinstance(body.get("stream_options"), dict):
        body["stream_options"] = {"include_usage": True}
    else:
        body["stream_options"].setdefault("include_usage", True)

    upstream_url = _resolve_mi_chat_completions_url(upstream_base_url)
    headers = {
        "Authorization": f"Bearer {upstream_api_key}",
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
    }

    state: dict[str, Any] = {
        "response_id": "",
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "status": "success",
        "errored": False,
    }

    async def _generator() -> AsyncIterator[bytes]:
        try:
            async with httpx.AsyncClient(timeout=_STREAM_TIMEOUT) as client:
                async with client.stream(
                    "POST", upstream_url, json=body, headers=headers,
                ) as upstream:
                    if upstream.status_code >= 400:
                        # Surface the upstream error in OpenAI shape so
                        # the customer's SDK can parse it. Read the body
                        # (it's small for errors) and write it to the
                        # stream as a single SSE chunk.
                        state["status"] = "error"
                        state["errored"] = True
                        err_body = await upstream.aread()
                        err_text = err_body.decode("utf-8", errors="replace")
                        logger.warning(
                            "inference_proxy MI streaming upstream %s: %s",
                            upstream.status_code,
                            err_text[:500],
                        )
                        err_payload = json.dumps({
                            "error": {
                                "message": (
                                    f"MI upstream returned {upstream.status_code}: "
                                    f"{err_text[:500]}"
                                ),
                                "type": "upstream_error",
                            }
                        })
                        yield f"data: {err_payload}\n\n".encode("utf-8")
                        return
                    async for line in upstream.aiter_lines():
                        if not line:
                            yield b"\n"
                            continue
                        # Forward the raw SSE line verbatim — the customer's
                        # OpenAI SDK parses the same shape Nebius emits.
                        yield (line + "\n\n").encode("utf-8")
                        # Sniff the data line for usage / response id.
                        if not line.startswith("data:"):
                            continue
                        event = _parse_sse_data_line(line)
                        if event is None:
                            continue
                        if not state["response_id"]:
                            chunk_id = event.get("id")
                            if chunk_id:
                                state["response_id"] = str(chunk_id)
                        usage = event.get("usage")
                        if isinstance(usage, dict):
                            state["prompt_tokens"] = int(
                                usage.get("prompt_tokens") or state["prompt_tokens"]
                            )
                            state["completion_tokens"] = int(
                                usage.get("completion_tokens") or state["completion_tokens"]
                            )
        except httpx.HTTPError as exc:
            state["status"] = "error"
            state["errored"] = True
            logger.warning("inference_proxy MI streaming HTTP error: %s", exc)
            err = json.dumps({"error": {"message": str(exc), "type": "upstream_error"}})
            yield f"data: {err}\n\n".encode("utf-8")
        finally:
            latency_ms = int((time.monotonic() - start) * 1000)
            cost_gbp = (
                _compute_cost_gbp(
                    provider,
                    customer_model,
                    state["prompt_tokens"],
                    state["completion_tokens"],
                )
                if state["status"] == "success"
                else Decimal("0")
            )
            request_id = state["response_id"] or str(uuid4())
            try:
                await _persist_usage_event(
                    db,
                    _UsageOutcome(
                        business_profile_id=api_key_row.business_profile_id,
                        api_key_id=api_key_row.id,
                        provider=provider,
                        model=customer_model,
                        prompt_tokens=state["prompt_tokens"],
                        completion_tokens=state["completion_tokens"],
                        cost_gbp=cost_gbp,
                        latency_ms=latency_ms,
                        request_id=request_id,
                        mode="mi",
                        status=state["status"],
                    ),
                )
                await _bump_last_used(db, api_key_row.id)
                await db.commit()
                # Fire Autumn meter for the freshly-written usage_event
                # (matches the non-streaming MI flow's billing path).
                if not state["errored"]:
                    from sqlalchemy import select as _sa_select
                    from app.models.engineering_compute import UsageEvent as _UE
                    last = await db.execute(
                        _sa_select(_UE)
                        .where(_UE.request_id == request_id)
                        .limit(1)
                    )
                    row = last.scalar_one_or_none()
                    if row is not None:
                        await hybrie_meter.track_hybrie_batch(db, [row])
                        await db.commit()
            except Exception:  # noqa: BLE001 — billing never breaks the stream
                logger.exception(
                    "inference_proxy MI streaming usage_event persist failed "
                    "business_profile_id=%s",
                    api_key_row.business_profile_id,
                )

    return StreamingResponse(_generator(), media_type="text/event-stream")


def _resolve_mi_chat_completions_url(base_url: str) -> str:
    """Build the ``POST /chat/completions`` URL from the MI base, using the
    same idempotent /v1 join as ``HybrieInferenceClient._post_json``.

    Lifted out so tests can pin the URL-construction contract without
    standing up an httpx mock.
    """
    from app.services.hybrie_inference_client import _join_base_and_path
    return _join_base_and_path(base_url, "/v1/chat/completions")


async def _handle_mi(
    *,
    db: AsyncSession,
    body: dict[str, Any],
    decrypted_secret: Optional[str],
    api_key_row: ApiKey,
    provider: str,
    model: str,
    request: Request,
) -> Any:
    """Dispatch entrypoint for MI requests.

    ``decrypted_secret`` is None — there is no BYOK credential on the MI
    path. The signature mirrors the BYOK handlers so the dispatch table is
    uniform.

    ``provider`` is the MI slug (``hybrie_mi``); ``model`` is whatever
    the customer sent (which HybrIE resolves to an adapter pool
    internally).
    """
    _ = decrypted_secret  # explicitly unused on MI

    # Streaming dispatch.
    #
    # MI is OpenAI-compatible at the wire level (Nebius advertises
    # OpenAI-compat chat completions). We can therefore stream by
    # reusing the same SSE forwarder that BYOK OpenAI uses, with the
    # MI-resolved credential + Nebius base URL.
    #
    # This is the path workspace chat (Pi via local HybrIE) hits — Pi
    # always streams. Before this branch, Pi got 501 from us → HybrIE
    # wrapped as 502 → Pi emitted no text → "Pi completed without
    # visible output" surface error.
    if bool(body.get("stream")):
        resolved: ResolvedCredential | None = await get_managed_inference_credential(
            db, provider="nebius"
        )
        if resolved is None or not resolved.plaintext_secret:
            return _openai_error(
                503,
                "Managed Inference is unavailable: no active credential in "
                "platform_inference_config. Operator must provision one via "
                "Overlord → Managed Inference.",
                "server_error",
            )
        # Translate customer-visible model to the actual upstream model.
        upstream_model = _resolve_mi_upstream_model(model)
        # Borrow the OpenAI streaming pipeline. The upstream endpoint is
        # Nebius's OpenAI-compatible /chat/completions, so the SSE
        # framing the customer's SDK expects is identical.
        return await _proxy_mi_streaming(
            db=db,
            body={**body, "model": upstream_model},
            api_key_row=api_key_row,
            provider=provider,
            customer_model=model,
            upstream_api_key=resolved.plaintext_secret,
            upstream_base_url=resolved.base_url or "https://api.studio.nebius.com/v1",
        )

    messages = body.get("messages") or []
    if not isinstance(messages, list):
        return _openai_error(
            400,
            "messages must be a JSON array of role/content objects.",
            "invalid_request_error",
        )

    max_tokens = body.get("max_tokens")
    if max_tokens is not None:
        try:
            max_tokens = int(max_tokens)
        except (TypeError, ValueError):
            return _openai_error(400, "max_tokens must be an integer.", "invalid_request_error")

    temperature = body.get("temperature")
    if temperature is not None:
        try:
            temperature = float(temperature)
        except (TypeError, ValueError):
            return _openai_error(
                400,
                "temperature must be a number.",
                "invalid_request_error",
            )

    client = _get_hybrie_inference_client()
    request_id = str(uuid4())
    start = time.monotonic()

    # Resolve operator-managed upstream credential (60s cached). When no
    # active platform_inference_config row exists and no env-var fallback
    # is configured, ``resolved`` is None and we pass overrides through
    # as ``None`` -- the client falls back to its instance-level defaults
    # (preserving legacy behaviour for tests that monkeypatch the factory).
    resolved: ResolvedCredential | None = await get_managed_inference_credential(
        db, provider="nebius"
    )
    api_key_override = resolved.plaintext_secret if resolved else None
    base_url_override = resolved.base_url if resolved else None

    # Translate the customer-visible MI model string (``hybrie-small`` etc.)
    # to the actual upstream model name the operator-managed provider knows
    # about (e.g. ``meta-llama/Llama-3.3-70B-Instruct`` on Nebius). The
    # customer is still BILLED at the ``hybrie-*`` rate (see the rate-card
    # lookup above), so swapping the upstream adapter is a backend-only
    # decision. Strings we don't have a translation for pass through
    # unchanged — the upstream's own 404 gives the customer a cleaner
    # error than silently substituting the wrong model.
    upstream_model = _resolve_mi_upstream_model(model)
    if upstream_model != model:
        logger.info(
            "inference_proxy MI model translation: customer=%r upstream=%r bp=%s",
            model,
            upstream_model,
            api_key_row.business_profile_id,
        )

    try:
        result = await client.complete(
            model=upstream_model,
            messages=list(messages),
            max_tokens=max_tokens,
            temperature=temperature,
            stream=False,
            request_id=request_id,
            api_key_override=api_key_override,
            base_url_override=base_url_override,
        )
    except HybrieInferenceError as exc:
        # Write an error usage_event so the workspace's monthly request
        # count includes failed MI calls (matches the BYOK error path).
        latency_ms = int((time.monotonic() - start) * 1000)
        logger.warning(
            "inference_proxy MI upstream error business_profile_id=%s status=%s: %s",
            api_key_row.business_profile_id,
            exc.status_code,
            exc,
        )
        await _persist_usage_event(
            db,
            _UsageOutcome(
                business_profile_id=api_key_row.business_profile_id,
                api_key_id=api_key_row.id,
                provider=provider,
                model=model,
                prompt_tokens=0,
                completion_tokens=0,
                cost_gbp=Decimal("0"),
                latency_ms=latency_ms,
                request_id=request_id,
                mode="mi",
                status="error",
            ),
        )
        await _bump_last_used(db, api_key_row.id)
        await db.commit()
        return _openai_error(502, str(exc), "upstream_error")

    cost_gbp = _compute_cost_gbp(
        provider, model, result.input_tokens, result.output_tokens
    )
    response_id = result.response_id or f"chatcmpl-{request_id}"

    await _persist_usage_event(
        db,
        _UsageOutcome(
            business_profile_id=api_key_row.business_profile_id,
            api_key_id=api_key_row.id,
            provider=provider,
            model=model,
            prompt_tokens=result.input_tokens,
            completion_tokens=result.output_tokens,
            cost_gbp=cost_gbp,
            latency_ms=result.latency_ms,
            request_id=response_id,
            mode="mi",
            status="success",
        ),
    )
    await _bump_last_used(db, api_key_row.id)
    await db.commit()

    # Reuse the upstream OpenAI-shape body when present so customers see
    # the same envelope they expect. Only synthesise when the raw body
    # was missing pieces.
    payload: dict[str, Any]
    if result.raw and isinstance(result.raw, dict):
        payload = dict(result.raw)
        payload.setdefault("id", response_id)
        payload.setdefault("object", "chat.completion")
        payload.setdefault("created", _now_unix())
        payload.setdefault("model", model)
    else:
        payload = {
            "id": response_id,
            "object": "chat.completion",
            "created": _now_unix(),
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": result.content},
                    "finish_reason": result.finish_reason,
                }
            ],
            "usage": {
                "prompt_tokens": result.input_tokens,
                "completion_tokens": result.output_tokens,
                "total_tokens": result.input_tokens + result.output_tokens,
            },
        }
    return JSONResponse(status_code=200, content=payload)


# ---------------------------------------------------------------------------
# Provider handler dispatch table (must follow handler definitions)
# ---------------------------------------------------------------------------


PROVIDER_HANDLERS: dict[str, ProviderHandler] = {
    "openai": _handle_openai,
    "anthropic": _handle_anthropic,
    "google_gemini": _handle_gemini,
    "mistral": _handle_mistral,
    MI_PROVIDER_SLUG: _handle_mi,
}


# ---------------------------------------------------------------------------
# GET /models — OpenAI-shape list, filtered by active BYOK credentials
# ---------------------------------------------------------------------------


@router.get("/models")
async def list_models(
    authorization: Optional[str] = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    """Return the set of models the workspace can route to, given its
    active BYOK credentials. OpenAI ``{object: "list", data: [...]}`` shape.
    """
    presented = _extract_bearer(authorization)
    if not presented:
        return _openai_error(
            401,
            "Missing API key. Set Authorization: Bearer <stimulir_key>.",
            "authentication_error",
        )
    try:
        api_key_row = await _authenticate_api_key(db, presented)
    except HTTPException as exc:
        return _openai_error(exc.status_code, str(exc.detail), "authentication_error")

    result = await db.execute(
        select(ByokCredential.provider)
        .where(
            ByokCredential.business_profile_id == api_key_row.business_profile_id,
            ByokCredential.status == "active",
        )
        .distinct()
    )
    active_providers = {row[0] for row in result.all()}

    created_unix = _now_unix()
    data: list[dict[str, Any]] = []
    for provider_slug, provider_table in MODEL_RATES.items():
        if provider_slug not in active_providers:
            continue
        for model_id in provider_table.keys():
            data.append(
                {
                    "id": model_id,
                    "object": "model",
                    "created": created_unix,
                    "owned_by": provider_slug,
                }
            )

    return JSONResponse(status_code=200, content={"object": "list", "data": data})


__all__ = [
    "router",
    "MODEL_RATES",
    "FALLBACK_RATE",
    "USD_TO_GBP",
    "SUPPORTED_PROVIDERS",
    "IMPLEMENTED_PROVIDERS",
    "PROVIDER_HANDLERS",
    "MI_PROVIDER_SLUG",
    "HYBRIE_MODE_HEADER",
]
