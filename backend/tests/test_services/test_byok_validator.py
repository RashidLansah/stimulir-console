"""Tests for ``app.services.byok_validator``.

Each provider is exercised via ``httpx.MockTransport`` — we never reach
out to the real vendor APIs. The monkeypatch on ``httpx.AsyncClient``
follows the existing pattern in ``test_agent_ping_client.py``.

Covered cases:

- openai valid (200) and invalid (401)
- anthropic valid and invalid
- google_gemini valid + assertion that ``?key=`` never appears in logs
- mistral valid and invalid
- unknown provider returns ``valid=False`` with the spec'd detail string
- timeout → ``valid=False`` with detail containing "timeout"
- generic network error → ``valid=False``
"""

from __future__ import annotations

import logging

import httpx
import pytest

from app.services import byok_validator
from app.services.byok_validator import ValidationResult, validate_byok_key


def _install_mock_transport(monkeypatch, handler) -> list[httpx.Request]:
    """Swap in a ``MockTransport`` so every ``httpx.AsyncClient`` instance
    inside the validator routes through ``handler``. Returns the list the
    handler will append requests to (caller passes the same list to its
    handler closure to avoid double bookkeeping).
    """
    captured: list[httpx.Request] = []

    def _capture(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return handler(request)

    transport = httpx.MockTransport(_capture)
    original_init = httpx.AsyncClient.__init__

    def _patched_init(self, *args, **kwargs):
        kwargs["transport"] = transport
        original_init(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", _patched_init)
    return captured


# ---------------------------------------------------------------------------
# OpenAI
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_openai_valid_200(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.openai.com"
        assert request.headers["Authorization"] == "Bearer sk-test-good"
        return httpx.Response(200, json={"data": []})

    _install_mock_transport(monkeypatch, handler)

    result = await validate_byok_key(provider="openai", plaintext_secret="sk-test-good")

    assert isinstance(result, ValidationResult)
    assert result.valid is True
    assert result.detail is None
    assert result.checked_at.tzinfo is not None


@pytest.mark.asyncio
async def test_openai_invalid_401(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "Invalid API key"})

    _install_mock_transport(monkeypatch, handler)

    result = await validate_byok_key(provider="openai", plaintext_secret="sk-bad")

    assert result.valid is False
    assert "401" in (result.detail or "")


# ---------------------------------------------------------------------------
# Anthropic
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_anthropic_valid_200(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.anthropic.com"
        assert request.headers["x-api-key"] == "ant-good"
        assert request.headers["anthropic-version"] == "2023-06-01"
        return httpx.Response(200, json={"data": []})

    _install_mock_transport(monkeypatch, handler)

    result = await validate_byok_key(provider="anthropic", plaintext_secret="ant-good")

    assert result.valid is True
    assert result.detail is None


@pytest.mark.asyncio
async def test_anthropic_invalid_401(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"type": "authentication_error"}})

    _install_mock_transport(monkeypatch, handler)

    result = await validate_byok_key(provider="anthropic", plaintext_secret="ant-bad")

    assert result.valid is False
    assert "401" in (result.detail or "")


# ---------------------------------------------------------------------------
# Google Gemini — URL scrubbing is the security-critical assertion here
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_google_gemini_valid_and_url_is_scrubbed_in_logs(monkeypatch, caplog):
    secret = "gemini-super-secret-XYZ"

    def handler(request: httpx.Request) -> httpx.Response:
        # The real request URL must carry the key (Gemini auth contract);
        # we just need to make sure it doesn't end up in logs.
        assert request.url.host == "generativelanguage.googleapis.com"
        assert request.url.query.decode("ascii") == f"key={secret}"
        return httpx.Response(200, json={"models": []})

    _install_mock_transport(monkeypatch, handler)

    caplog.set_level(logging.DEBUG, logger="app.services.byok_validator")

    result = await validate_byok_key(
        provider="google_gemini", plaintext_secret=secret
    )

    assert result.valid is True

    # Critical security invariant: the secret never appears in any log.
    assert "?key=" not in caplog.text
    assert secret not in caplog.text
    for record in caplog.records:
        assert "?key=" not in record.getMessage()
        assert secret not in record.getMessage()


@pytest.mark.asyncio
async def test_google_gemini_invalid_400_does_not_leak_key(monkeypatch, caplog):
    secret = "leaky-key"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": "API key not valid"}})

    _install_mock_transport(monkeypatch, handler)
    caplog.set_level(logging.DEBUG, logger="app.services.byok_validator")

    result = await validate_byok_key(
        provider="google_gemini", plaintext_secret=secret
    )

    assert result.valid is False
    # Even on the failure path, the URL must not appear in logs.
    assert secret not in caplog.text
    assert "?key=" not in caplog.text


@pytest.mark.asyncio
async def test_google_gemini_network_error_does_not_leak_key(monkeypatch, caplog):
    secret = "leaky-network-key"

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(
            f"boom contacting {request.url}",
            request=request,
        )

    _install_mock_transport(monkeypatch, handler)
    caplog.set_level(logging.INFO, logger="app.services.byok_validator")

    result = await validate_byok_key(
        provider="google_gemini", plaintext_secret=secret
    )

    assert result.valid is False
    assert result.detail is not None
    assert secret not in result.detail
    assert "?key=" not in result.detail
    assert secret not in caplog.text
    assert "?key=" not in caplog.text


# ---------------------------------------------------------------------------
# Mistral
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_mistral_valid_200(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.mistral.ai"
        assert request.headers["Authorization"] == "Bearer mst-good"
        return httpx.Response(200, json={"data": []})

    _install_mock_transport(monkeypatch, handler)

    result = await validate_byok_key(provider="mistral", plaintext_secret="mst-good")

    assert result.valid is True


@pytest.mark.asyncio
async def test_mistral_invalid_401(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "Unauthorized"})

    _install_mock_transport(monkeypatch, handler)

    result = await validate_byok_key(provider="mistral", plaintext_secret="mst-bad")

    assert result.valid is False
    assert "401" in (result.detail or "")


# ---------------------------------------------------------------------------
# Unknown provider, timeouts, network failures
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_unknown_provider_returns_unsupported_detail():
    result = await validate_byok_key(
        provider="some_new_vendor", plaintext_secret="whatever"
    )

    assert result.valid is False
    assert result.detail == "provider not supported for health check"
    assert result.checked_at.tzinfo is not None


@pytest.mark.asyncio
async def test_timeout_returns_invalid_with_timeout_detail(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Read timed out", request=request)

    _install_mock_transport(monkeypatch, handler)

    result = await validate_byok_key(
        provider="openai", plaintext_secret="sk-test", timeout_seconds=0.5
    )

    assert result.valid is False
    assert "timeout" in (result.detail or "").lower()


@pytest.mark.asyncio
async def test_network_error_returns_invalid(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    _install_mock_transport(monkeypatch, handler)

    result = await validate_byok_key(provider="openai", plaintext_secret="sk-test")

    assert result.valid is False
    assert result.detail is not None
    assert "connection refused" in result.detail


@pytest.mark.asyncio
async def test_empty_secret_returns_invalid():
    result = await validate_byok_key(provider="openai", plaintext_secret="")

    assert result.valid is False
    assert result.detail == "missing secret"


@pytest.mark.asyncio
async def test_provider_normalisation_strips_whitespace_and_case(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": []})

    _install_mock_transport(monkeypatch, handler)

    result = await validate_byok_key(provider="  OpenAI  ", plaintext_secret="sk-test")

    assert result.valid is True


def test_scrub_url_strips_query_string_only():
    # Defensive direct unit test on the helper — guard against regressions.
    assert (
        byok_validator._scrub_url("https://x.example/v1?key=secret")
        == "https://x.example/v1"
    )
    assert byok_validator._scrub_url("https://x.example/v1") == "https://x.example/v1"
    assert byok_validator._scrub_url("") == ""
