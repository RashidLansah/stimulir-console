"""Tests for the LLM-driven financial-model assumption extractor.

The extractor's contract is small but strict:
  - Calls the inference router with a JSON-only system prompt.
  - Returns a structured assumptions dict the deterministic compiler
    can consume (matches the `args["assumptions"]` shape).
  - Prunes nulls so absent fields don't masquerade as present-but-empty.
  - Raises FinancialModelExtractionError on empty / non-JSON output.
"""
from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services.financial_model_extraction import (
    FinancialModelExtractionError,
    _drop_nulls,
    _parse_json_response,
    _strip_fences,
    extract_financial_model_assumptions,
)


# --------------------------- pure helpers ---------------------------


def test_strip_fences_removes_code_fence_wrappers():
    text = "```json\n{\"foo\": 1}\n```"
    assert _strip_fences(text) == '{"foo": 1}'


def test_strip_fences_handles_plain_json():
    text = '{"foo": 1}'
    assert _strip_fences(text) == '{"foo": 1}'


def test_parse_json_response_returns_dict():
    out = _parse_json_response('{"currency": "GBP", "timelineMonths": 24}')
    assert out == {"currency": "GBP", "timelineMonths": 24}


def test_parse_json_response_raises_on_empty_text():
    with pytest.raises(FinancialModelExtractionError, match="empty text"):
        _parse_json_response("   ")


def test_parse_json_response_raises_on_invalid_json():
    with pytest.raises(FinancialModelExtractionError, match="not valid JSON"):
        _parse_json_response("{not valid json")


def test_parse_json_response_raises_on_non_object_root():
    with pytest.raises(FinancialModelExtractionError, match="expected dict"):
        _parse_json_response("[1, 2, 3]")


def test_drop_nulls_recursively_prunes_none_and_empty():
    raw = {
        "currency": "GBP",
        "timelineMonths": None,
        "revenue": {
            "startingMRR": 5000,
            "startingARR": None,
            "consultingSaaSMix": None,
        },
        "payroll": {
            "founders": None,
            "preRaiseHires": [],
        },
        "scenarios": ["Base", None, "Bull"],
    }
    cleaned = _drop_nulls(raw)
    assert cleaned == {
        "currency": "GBP",
        "revenue": {"startingMRR": 5000},
        "scenarios": ["Base", "Bull"],
    }


# --------------------------- extractor (mocked router) ---------------------------


def _success_response(text: str) -> object:
    resp = MagicMock()
    resp.success = True
    resp.text = text
    resp.raw_error = None
    return resp


def _failure_response(error: str) -> object:
    resp = MagicMock()
    resp.success = False
    resp.text = ""
    resp.raw_error = error
    return resp


@pytest.mark.asyncio
async def test_extract_calls_router_with_json_system_prompt():
    captured: dict = {}

    async def chat(request):
        captured["messages"] = request.messages
        captured["temperature"] = request.temperature
        captured["response_format"] = request.response_format
        return _success_response(
            json.dumps({"currency": "GBP", "timelineMonths": 24})
        )

    fake_router = MagicMock()
    fake_router.chat = chat

    out = await extract_financial_model_assumptions(
        source_prompt="Build a 24m model in GBP",
        currency="GBP",
        timeline_months=24,
        router=fake_router,
    )

    assert out == {"currency": "GBP", "timelineMonths": 24}
    sys_msg = captured["messages"][0]
    assert sys_msg["role"] == "system"
    assert "JSON" in sys_msg["content"]
    assert "regex" not in sys_msg["content"].lower()  # this is the LLM-not-regex path
    user_msg = captured["messages"][1]
    assert "Build a 24m model" in user_msg["content"]
    assert "Inline structured hints" in user_msg["content"]
    assert "GBP" in user_msg["content"]
    # Deterministic-ish extraction
    assert captured["temperature"] == pytest.approx(0.1)
    assert captured["response_format"] == "json"


@pytest.mark.asyncio
async def test_extract_returns_pruned_assumptions_dict():
    payload = {
        "currency": "GBP",
        "timelineMonths": 24,
        "revenue": {
            "startingMRR": 5000,
            "monthlyGrowthRate": 0.18,
            "startingARR": None,
            "m24Target": 600000,
        },
        "payroll": None,
        "opex": {"marketingMonthly": 2000, "softwareMonthly": 800, "officeMonthly": None},
        "fundraise": {"amount": 500000, "timingMonth": 6, "cases": None},
        "grossMargin": 0.75,
    }

    async def chat(_request):
        return _success_response(json.dumps(payload))

    fake_router = MagicMock()
    fake_router.chat = chat

    out = await extract_financial_model_assumptions(
        source_prompt="Pre-seed B2B SaaS, MRR £5k growing 18% MoM, M24 ARR £600k",
        router=fake_router,
    )

    # Top-level nulls dropped; nested nulls dropped; nested non-nulls preserved.
    assert "payroll" not in out
    assert out["revenue"] == {
        "startingMRR": 5000,
        "monthlyGrowthRate": 0.18,
        "m24Target": 600000,
    }
    assert out["opex"] == {"marketingMonthly": 2000, "softwareMonthly": 800}
    assert out["fundraise"] == {"amount": 500000, "timingMonth": 6}
    assert out["grossMargin"] == 0.75


@pytest.mark.asyncio
async def test_extract_strips_code_fences_from_response():
    fenced = '```json\n{"currency": "GBP"}\n```'

    async def chat(_request):
        return _success_response(fenced)

    fake_router = MagicMock()
    fake_router.chat = chat

    out = await extract_financial_model_assumptions(
        source_prompt="x",
        router=fake_router,
    )
    assert out == {"currency": "GBP"}


@pytest.mark.asyncio
async def test_extract_raises_on_router_failure():
    fake_router = MagicMock()
    fake_router.chat = AsyncMock(return_value=_failure_response("upstream rate limit"))
    with pytest.raises(FinancialModelExtractionError, match="upstream rate limit"):
        await extract_financial_model_assumptions(
            source_prompt="x", router=fake_router
        )


@pytest.mark.asyncio
async def test_extract_retries_with_hybrie_supported_execution_mode():
    calls = []

    async def chat(request):
        calls.append(request.metadata)
        if len(calls) == 1:
            return _failure_response(
                json.dumps(
                    {
                        "error": {
                            "type": "invalid_request",
                            "field": "x-hybrie-execution-mode",
                            "message": "execution mode 'cloud' is not allowed",
                            "supported_execution_modes": ["local"],
                        }
                    }
                )
            )
        return _success_response(json.dumps({"currency": "GBP", "timelineMonths": 24}))

    fake_router = MagicMock()
    fake_router.chat = chat

    out = await extract_financial_model_assumptions(
        source_prompt="Build a 24-month GBP model",
        router=fake_router,
    )

    assert out == {"currency": "GBP", "timelineMonths": 24}
    assert calls == [
        {"choreo_role": "financial_model_extraction", "reasoning_effort": "minimal"},
        {
            "choreo_role": "financial_model_extraction",
            "reasoning_effort": "minimal",
            "execution_mode": "local",
        },
    ]


@pytest.mark.asyncio
async def test_extract_raises_on_invalid_json_response():
    fake_router = MagicMock()
    fake_router.chat = AsyncMock(return_value=_success_response("here is the JSON: {nope"))
    with pytest.raises(FinancialModelExtractionError, match="not valid JSON"):
        await extract_financial_model_assumptions(
            source_prompt="x", router=fake_router
        )


@pytest.mark.asyncio
async def test_extract_raises_when_source_prompt_missing():
    fake_router = MagicMock()
    fake_router.chat = AsyncMock(return_value=_success_response("{}"))
    with pytest.raises(FinancialModelExtractionError, match="source_prompt is required"):
        await extract_financial_model_assumptions(source_prompt="", router=fake_router)


@pytest.mark.asyncio
async def test_extract_does_not_inject_hints_when_caller_omits_them():
    captured: dict = {}

    async def chat(request):
        captured["user"] = request.messages[1]["content"]
        return _success_response("{}")

    fake_router = MagicMock()
    fake_router.chat = chat

    await extract_financial_model_assumptions(
        source_prompt="Build a model",
        router=fake_router,
    )
    assert "Inline structured hints" not in captured["user"]
