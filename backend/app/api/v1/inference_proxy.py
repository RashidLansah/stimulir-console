"""OpenAI-compatible inference proxy — the OpenRouter-equivalent surface.

Customers point their existing OpenAI client at
``https://api.stimulir.com/api/v1/inference/v1`` with a Stimulir-issued
``hyb_*`` key. We authenticate the bearer against ``api_keys.api_key_hash``,
look up the workspace's BYOK credential for the derived provider, decrypt
it, and forward the request to the vendor with the customer's secret.

Per ``docs/ENGINEERING_COMPUTE_PLATFORM_PLAN.md`` §4 the routing decision
is revised in P0.7 to proxy through us rather than direct from the customer
SDK. The "your keys your control" promise from pricing doc §3 is preserved
at the *billing* flow: cost is paid customer-to-vendor on the BYOK cred,
not through Stimulir.

P0.7 ships OpenAI proxying only. Anthropic / Gemini / Mistral land in P0.8
and currently return 501 with the BYOK lookup still validated so operators
can confirm their credential exists end-to-end.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, AsyncIterator, Optional
from uuid import UUID, uuid4

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models.engineering_compute import ApiKey, ByokCredential, UsageEvent
from app.services import api_key_factory, hybrie_meter
from app.services.autumn import AutumnError
from app.services.integration_crypto import decrypt_secret

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/inference/v1", tags=["inference-proxy"])


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


# BYOK provider allowlist — subset that has a configured proxy implementation
# or a deliberate "coming soon" 501.
SUPPORTED_PROVIDERS: frozenset[str] = frozenset(
    {"openai", "anthropic", "google_gemini", "mistral"}
)

# Only providers in this set have an actual proxy implementation. The others
# return 501 but still validate the BYOK credential so operators can confirm
# their key registered.
IMPLEMENTED_PROVIDERS: frozenset[str] = frozenset({"openai"})

OPENAI_BASE_URL = "https://api.openai.com/v1/chat/completions"

# USD-per-1M tokens, kept inline because the rate card is small + the
# pricing doc commits to a quarterly refresh anyway. When the vendor_rates
# JSON skill bundle ships server-side this should source from there.
MODEL_RATES: dict[str, dict[str, float]] = {
    # openai chat models
    "gpt-4o": {"input_per_1m_usd": 2.50, "output_per_1m_usd": 10.00},
    "gpt-4o-mini": {"input_per_1m_usd": 0.15, "output_per_1m_usd": 0.60},
    "gpt-4o-realtime": {"input_per_1m_usd": 5.00, "output_per_1m_usd": 20.00},
    "o1": {"input_per_1m_usd": 15.00, "output_per_1m_usd": 60.00},
    "o1-mini": {"input_per_1m_usd": 3.00, "output_per_1m_usd": 12.00},
    "o3-mini": {"input_per_1m_usd": 3.00, "output_per_1m_usd": 12.00},
}

# 2x gpt-4o-mini — pessimistic fallback for unknown models to overstate
# rather than understate. Operators see "fallback rate applied" in the log.
FALLBACK_RATE: dict[str, float] = {
    "input_per_1m_usd": 0.30,
    "output_per_1m_usd": 1.20,
}

USD_TO_GBP: float = 0.79

# Trailing -YYYY-MM-DD strip pattern so dated model variants like
# ``gpt-4o-2024-08-06`` fall back to ``gpt-4o`` in the rate card.
_DATE_SUFFIX_RE = re.compile(r"-\d{4}-\d{2}-\d{2}$")

# Default upstream timeout. Streams set their own (longer) timeout below.
_UPSTREAM_TIMEOUT = httpx.Timeout(connect=10.0, read=300.0, write=30.0, pool=10.0)


# ---------------------------------------------------------------------------
# Routing helpers
# ---------------------------------------------------------------------------


def _derive_provider(model: str) -> Optional[str]:
    """Map a model string to a provider slug. Returns None if unknown.

    Mirrors the dispatch in the spec — embedding models intentionally route
    to ``openai`` so the chat-completions handler can reject them with a 400
    of its own.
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
    if m.startswith("mistral-") or m.startswith("codestral-"):
        return "mistral"
    return None


def _resolve_rate(model: str) -> tuple[dict[str, float], bool]:
    """Return (rate, is_fallback) for ``model``.

    Exact match → strip trailing -YYYY-MM-DD → fallback. The second return
    tells the caller whether to log a warning.
    """
    if model in MODEL_RATES:
        return MODEL_RATES[model], False
    stripped = _DATE_SUFFIX_RE.sub("", model)
    if stripped != model and stripped in MODEL_RATES:
        return MODEL_RATES[stripped], False
    return FALLBACK_RATE, True


def _compute_cost_gbp(model: str, prompt_tokens: int, completion_tokens: int) -> Decimal:
    rate, is_fallback = _resolve_rate(model)
    if is_fallback:
        logger.warning(
            "inference_proxy: applied fallback rate for unknown model model=%s",
            model,
        )
    cost_usd = (
        (max(prompt_tokens, 0) / 1_000_000.0) * float(rate["input_per_1m_usd"])
        + (max(completion_tokens, 0) / 1_000_000.0) * float(rate["output_per_1m_usd"])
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
        mode="byok",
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
        logger.warning(
            "inference_proxy meter call failed business_profile_id=%s: %s",
            outcome.business_profile_id,
            exc.message,
        )
        await db.commit()
    except Exception:  # noqa: BLE001 — never bubble billing failures to the customer
        logger.exception(
            "inference_proxy meter dispatch unexpectedly failed business_profile_id=%s",
            outcome.business_profile_id,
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
    if provider is None or provider not in SUPPORTED_PROVIDERS:
        return _openai_error(
            400,
            f"unknown_model: {model!r}. Stimulir routes models by prefix; "
            f"supported providers: {sorted(SUPPORTED_PROVIDERS)}.",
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

    # ---- 3. BYOK lookup --------------------------------------------------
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

    # ---- 4. Implemented provider gate ------------------------------------
    if provider not in IMPLEMENTED_PROVIDERS:
        return _openai_error(
            501,
            f"provider {provider} proxy not yet implemented in P0.7; coming in P0.8",
            "server_error",
        )

    # ---- 5. Decrypt + forward -------------------------------------------
    try:
        secret = decrypt_secret(cred.encrypted_secret)
    except Exception:
        logger.exception(
            "inference_proxy failed to decrypt BYOK secret credential_id=%s",
            cred.id,
        )
        return _openai_error(500, "Server failed to decrypt BYOK credential.", "server_error")

    headers = _build_openai_headers(secret, request)

    stream_requested = bool(body.get("stream"))
    if stream_requested:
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


# ---------------------------------------------------------------------------
# Non-streaming path
# ---------------------------------------------------------------------------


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
        _compute_cost_gbp(model, prompt_tokens, completion_tokens)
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
            status=status,
        ),
    )
    await _bump_last_used(db, api_key_row.id)
    await db.commit()

    # Forward upstream body + status verbatim. If JSON parsing failed earlier
    # we still surface the upstream payload as best we can.
    if upstream_json is not None:
        return JSONResponse(status_code=upstream.status_code, content=upstream_json)
    return JSONResponse(
        status_code=upstream.status_code,
        content={"error": {"message": "Upstream returned non-JSON body.", "type": "upstream_error"}},
    )


# ---------------------------------------------------------------------------
# Streaming path
# ---------------------------------------------------------------------------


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
    timeout = httpx.Timeout(connect=10.0, read=600.0, write=30.0, pool=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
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
                # OpenAI streams put the id on every chunk; capture once.
                if not state["response_id"]:
                    chunk_id = event.get("id")
                    if chunk_id:
                        state["response_id"] = str(chunk_id)
                # The final chunk (with stream_options.include_usage=True)
                # carries a populated `usage` block; intermediate chunks
                # send `usage=null`.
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
                _compute_cost_gbp(model, state["prompt_tokens"], state["completion_tokens"])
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

    # Workspace's active BYOK providers
    result = await db.execute(
        select(ByokCredential.provider)
        .where(
            ByokCredential.business_profile_id == api_key_row.business_profile_id,
            ByokCredential.status == "active",
        )
        .distinct()
    )
    active_providers = {row[0] for row in result.all()}

    created_unix = int(datetime.now(timezone.utc).timestamp())
    data: list[dict[str, Any]] = []
    for model_id, _rate in MODEL_RATES.items():
        derived = _derive_provider(model_id)
        if derived is None or derived not in active_providers:
            continue
        data.append(
            {
                "id": model_id,
                "object": "model",
                "created": created_unix,
                "owned_by": derived,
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
]
