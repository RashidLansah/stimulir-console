"""Pin the MI size-bucket → upstream model mapping.

Background:
    Customers send our public MI strings (``hybrie-small`` / ``-mid`` /
    ``-large`` / ``-vision``). These are PRICING tiers — not real model
    names. The proxy translates them to the actual upstream model the
    operator-managed provider knows about.

    The CANONICAL choices across the Stimulir stack are MiniMax for text
    (``MiniMaxAI/MiniMax-M2.5`` — wired into CODE_RUNTIME_DEFAULT_MODEL,
    AGENT_OS_RUNTIME_MODEL, DEFAULT_AGENT_MODEL, BOOKKEEPER_AGENT_*_MODEL)
    and Qwen 2.5-VL for vision (``Qwen/Qwen2.5-VL-72B-Instruct`` — wired
    into DOCCLI_VISION_MODEL). The adaptive-execution base model is
    ``Qwen/Qwen3-4B-Instruct-2507`` — the small adaptive tier.

    These tests pin those choices so a refactor can't silently swap MI
    onto a different model class. If MI ever diverges from the stack-wide
    defaults, customers' local-dev tools and their MI API calls will
    silently disagree on outputs — exactly the breakage these tests
    prevent.

    Updating any mapping below requires a corresponding update to the
    stack-wide defaults in ``backend/app/core/config.py`` AND a release
    note. The test name itself is a beacon: anyone editing it should be
    aware they're touching a customer-visible contract.
"""

from __future__ import annotations

import os

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")

from app.api.v1.inference_proxy import (  # noqa: E402
    _MI_SIZE_BUCKET_TO_UPSTREAM_MODEL,
    _resolve_mi_upstream_model,
)


# ── Canonical text LLM: MiniMax-M2.5 ─────────────────────────────────────


def test_hybrie_mid_routes_to_minimax_m2_5():
    """The flagship text tier MUST route to the canonical MiniMax model
    that the rest of the Stimulir stack uses. Source-of-truth defaults:
        CODE_RUNTIME_DEFAULT_MODEL  = MiniMaxAI/MiniMax-M2.5
        AGENT_OS_RUNTIME_MODEL      = MiniMaxAI/MiniMax-M2.5
        DEFAULT_AGENT_MODEL         = MiniMaxAI/MiniMax-M2.5
        BOOKKEEPER_AGENT_*_MODEL    = MiniMaxAI/MiniMax-M2.5
    """
    assert _MI_SIZE_BUCKET_TO_UPSTREAM_MODEL["hybrie-mid"] == "MiniMaxAI/MiniMax-M2.5"
    assert _resolve_mi_upstream_model("hybrie-mid") == "MiniMaxAI/MiniMax-M2.5"


def test_hybrie_large_routes_to_minimax_m2_5_for_now():
    """Until a frontier-tier model lands on Nebius, ``hybrie-large`` shares
    MiniMax as the upstream — the rate-card carries the premium pricing.
    Customers pay more for the same adapter, expected to flip to a true
    frontier model later. Test pinned so a silent rename can't happen."""
    assert _MI_SIZE_BUCKET_TO_UPSTREAM_MODEL["hybrie-large"] == "MiniMaxAI/MiniMax-M2.5"
    assert _resolve_mi_upstream_model("hybrie-large") == "MiniMaxAI/MiniMax-M2.5"


# ── Small adaptive base: Qwen3-4B-Instruct-2507 ──────────────────────────


def test_hybrie_small_routes_to_adaptive_base_qwen3_4b():
    """The ``small`` tier matches the ADAPTIVE_EXECUTION_BASE_MODEL_ID
    default — the same model RL adapters fine-tune onto. Keeping these in
    sync means customers using ``hybrie-small`` get behaviour identical
    to the adaptive-execution path."""
    assert (
        _MI_SIZE_BUCKET_TO_UPSTREAM_MODEL["hybrie-small"]
        == "Qwen/Qwen3-4B-Instruct-2507"
    )
    assert _resolve_mi_upstream_model("hybrie-small") == "Qwen/Qwen3-4B-Instruct-2507"


# ── Vision-language: Qwen2.5-VL-72B ───────────────────────────────────────


def test_hybrie_vision_routes_to_qwen2_5_vl_72b():
    """The vision-language tier matches DOCCLI_VISION_MODEL — the same VLM
    used by the document-parsing tool. Customers calling ``hybrie-vision``
    via MI get the same OCR / document-understanding behaviour as the
    platform's own doccli."""
    assert (
        _MI_SIZE_BUCKET_TO_UPSTREAM_MODEL["hybrie-vision"]
        == "Qwen/Qwen2.5-VL-72B-Instruct"
    )
    assert _resolve_mi_upstream_model("hybrie-vision") == "Qwen/Qwen2.5-VL-72B-Instruct"


# ── Pass-through for upstream-native names ────────────────────────────────


def test_resolve_passes_through_unrecognised_upstream_names():
    """If a customer sends an already-native upstream name (e.g. directly
    referring to a Nebius SKU), the resolver passes it through unchanged.
    The upstream's own 404 then surfaces a cleaner error than silently
    substituting our default — which would hide the misconfiguration."""
    assert _resolve_mi_upstream_model("MiniMaxAI/MiniMax-M2.5") == "MiniMaxAI/MiniMax-M2.5"
    assert _resolve_mi_upstream_model("Qwen/Qwen2.5-VL-72B-Instruct") == "Qwen/Qwen2.5-VL-72B-Instruct"
    assert _resolve_mi_upstream_model("hybrie-unknown") == "hybrie-unknown"


def test_resolve_empty_string_falls_back_to_mid_tier():
    """Defensive: an empty model string falls back to the mid tier rather
    than 400-ing or letting an empty payload reach the upstream."""
    assert _resolve_mi_upstream_model("") == "MiniMaxAI/MiniMax-M2.5"
    assert _resolve_mi_upstream_model("   ") == "MiniMaxAI/MiniMax-M2.5"


def test_resolve_strips_surrounding_whitespace():
    """Customers sometimes paste model names with trailing whitespace —
    the resolver normalises before lookup."""
    assert _resolve_mi_upstream_model("  hybrie-mid  ") == "MiniMaxAI/MiniMax-M2.5"


# ── Stack-wide consistency guard ──────────────────────────────────────────


# ── Upstream-native names route to MI (workspace chat path) ─────────────


def test_minimax_native_name_routes_to_mi():
    """Workspace chat sends Pi's native ``MiniMaxAI/MiniMax-M2.5`` via
    HybrIE → cloud upstream → our proxy. Must route to MI so the request
    completes, not 404 with ``unknown_model``."""
    from app.api.v1.inference_proxy import MI_PROVIDER_SLUG, _derive_provider

    assert _derive_provider("MiniMaxAI/MiniMax-M2.5") == MI_PROVIDER_SLUG
    assert _derive_provider("MiniMaxAI/MiniMax-M2") == MI_PROVIDER_SLUG


def test_qwen_native_name_routes_to_mi():
    """Both Qwen text and Qwen VL native names route to MI. Covers the
    ``hybrie-vision`` flow (Qwen2.5-VL-72B-Instruct) and the small-tier
    adaptive base (Qwen3-4B-Instruct-2507)."""
    from app.api.v1.inference_proxy import MI_PROVIDER_SLUG, _derive_provider

    assert _derive_provider("Qwen/Qwen2.5-VL-72B-Instruct") == MI_PROVIDER_SLUG
    assert _derive_provider("Qwen/Qwen3-4B-Instruct-2507") == MI_PROVIDER_SLUG


def test_meta_llama_native_name_routes_to_mi():
    """If a future MI upstream adds a Llama variant, the native namespace
    still routes to MI. Keeps the upstream-native gate consistent across
    the three vendors Nebius hosts that we map MI to."""
    from app.api.v1.inference_proxy import MI_PROVIDER_SLUG, _derive_provider

    assert _derive_provider("meta-llama/Llama-3.3-70B-Instruct") == MI_PROVIDER_SLUG


def test_unknown_vendor_native_name_still_returns_none():
    """Defence: a random model name (no recognised vendor prefix or MI
    namespace) must still return None — not silently route to MI. That
    way a typo or non-MI model lands as a clean ``unknown_model`` 400."""
    from app.api.v1.inference_proxy import _derive_provider

    assert _derive_provider("acme/SuperLLM-7B") is None
    assert _derive_provider("random-model-name") is None


def test_size_bucket_keys_match_rate_card():
    """Every key in the size-bucket map MUST also be present in the
    `hybrie_mi` rate card. Otherwise customers can request a model that
    routes successfully but bills at the fallback "2x mid" rate — a
    silent overcharge."""
    from app.api.v1.inference_proxy import MODEL_RATES

    bucket_keys = set(_MI_SIZE_BUCKET_TO_UPSTREAM_MODEL.keys())
    rate_card_keys = set(MODEL_RATES["hybrie_mi"].keys())
    missing = bucket_keys - rate_card_keys
    assert not missing, (
        f"Size buckets without a rate-card entry — customer would be "
        f"silently overcharged: {sorted(missing)}"
    )
