"""Pin the URL-join contract for ``HybrieInferenceClient._post_json``.

Background:
    Two OpenAI-compatible base-URL conventions exist in the wild:

      A. Path-suffixed:   ``https://api.example.com/v1`` + ``/chat/completions``
                          → ``https://api.example.com/v1/chat/completions``
                          (OpenAI / Nebius / OpenRouter / tradewatch / rl-env)

      B. Bare host:       ``http://hybrie:8080`` + ``/v1/chat/completions``
                          → ``http://hybrie:8080/v1/chat/completions``
                          (our local HybrIE rust container's convention)

    Operators store the upstream URL in
    ``platform_inference_config.upstream_base_url``. They legitimately
    use either convention. Before this guard the client appended
    ``/v1/chat/completions`` blindly, producing ``/v1/v1/chat/completions``
    for convention A — which Nebius and friends reject with 404 (the
    customer-facing symptom: "HybrIE inference rejected request (404)").

    ``_join_base_and_path`` makes the join idempotent: when the base
    ends in ``/v1`` and the path starts with ``/v1/``, the leading
    ``/v1`` in the path is dropped so we never double it.
"""

from __future__ import annotations

import os

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")

from app.services.hybrie_inference_client import _join_base_and_path  # noqa: E402


# ── Convention A: base URL includes /v1 (Nebius / OpenAI / tradewatch) ──


def test_join_strips_duplicate_v1_when_base_ends_with_v1():
    """The bug we shipped today — base URL with /v1 must not produce /v1/v1."""
    assert (
        _join_base_and_path(
            "https://api.studio.nebius.com/v1", "/v1/chat/completions"
        )
        == "https://api.studio.nebius.com/v1/chat/completions"
    )


def test_join_handles_trailing_slash_on_base():
    assert (
        _join_base_and_path("https://api.example.com/v1/", "/v1/chat/completions")
        == "https://api.example.com/v1/chat/completions"
    )


def test_join_handles_double_trailing_slash():
    assert (
        _join_base_and_path("https://api.example.com/v1//", "/v1/chat/completions")
        == "https://api.example.com/v1/chat/completions"
    )


def test_join_handles_openai_base():
    """OpenAI's canonical base URL — exercise it explicitly to pin the contract."""
    assert (
        _join_base_and_path("https://api.openai.com/v1", "/v1/chat/completions")
        == "https://api.openai.com/v1/chat/completions"
    )


# ── Convention B: bare host (local HybrIE) ────────────────────────────────


def test_join_preserves_local_hybrie_convention():
    """Local HybrIE rust container expects base URL without /v1 — must keep
    working unchanged. Regression guard for the existing wire-up."""
    assert (
        _join_base_and_path("http://hybrie:8080", "/v1/chat/completions")
        == "http://hybrie:8080/v1/chat/completions"
    )


def test_join_handles_localhost_default():
    assert (
        _join_base_and_path("http://localhost:8011", "/v1/chat/completions")
        == "http://localhost:8011/v1/chat/completions"
    )


# ── Edge cases ────────────────────────────────────────────────────────────


def test_join_does_not_strip_v1_when_path_is_not_v1_prefixed():
    """If the path happens not to start with /v1/, leave it alone — the
    base's /v1 is intentional and the path is for a different resource."""
    assert (
        _join_base_and_path("https://api.example.com/v1", "/models")
        == "https://api.example.com/v1/models"
    )


def test_join_does_not_strip_v1_when_base_does_not_end_with_v1():
    """If the base doesn't end in /v1, never strip the path's /v1 — even
    when the path has it. Avoids over-aggressive deduplication."""
    assert (
        _join_base_and_path("https://api.example.com", "/v1/chat/completions")
        == "https://api.example.com/v1/chat/completions"
    )


def test_join_handles_v1_substring_but_not_suffix():
    """Defence: a base like ``.../v10`` ends in '0', not '/v1' — the path's
    /v1 must NOT be stripped. The endswith check guards against this."""
    assert (
        _join_base_and_path("https://api.example.com/v10", "/v1/chat/completions")
        == "https://api.example.com/v10/v1/chat/completions"
    )


def test_join_idempotent_on_double_call():
    """Composing the helper twice yields the same result — important for
    any future caller that pre-joins then re-joins."""
    once = _join_base_and_path(
        "https://api.studio.nebius.com/v1", "/v1/chat/completions"
    )
    # Trying to "re-join" by passing the already-resolved URL as base and an
    # empty path should be a no-op.
    twice = _join_base_and_path(once, "")
    assert once == twice == "https://api.studio.nebius.com/v1/chat/completions"
