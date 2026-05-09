"""LLM-driven extraction of financial model assumptions from a free-text prompt.

Replaces the regex-and-templating extraction inside
`build_financial_model_workbook_artifact` for the primary path. The
contract is deliberately narrow:

  - Input: the user's natural-language modeling brief (sourcePrompt) +
    the few structured fields they may have set inline
    (currency / timelineMonths / title).
  - Output: a structured `assumptions` dict matching the shape the
    deterministic compiler already accepts.
  - No interpolation, no defaults, no inference. Fields the prompt
    didn't specify come back as null.

The compiler's existing regex code stays in place as a strict fallback
for callers that bypass this extractor (legacy direct-dispatch from
non-choreo callers). The choreo flow now always extracts here first
so what reaches the compiler is structured input the compiler can
walk deterministically.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from app.services.inference.router import InferenceRequest, get_inference_router

logger = logging.getLogger(__name__)


_EXTRACTION_SYSTEM_PROMPT = """You are a financial-modeling assumption extractor. Your job is to read a user's modeling brief and produce a JSON object that follows the schema below. Do not invent values. Do not interpolate. Do not guess.

Output rules:
- Output EXACTLY ONE raw JSON object. No prose, no code fences, no markdown.
- Set any field the user did not specify to null. Do not fill with placeholder numbers.
- Numbers that come with k / m suffixes expand: 5k → 5000, 1.2m → 1200000.
- Percentages stay as fractions: 75% → 0.75, 18% → 0.18.
- Currency: prefer the user's stated currency. If unspecified, leave currency as null.

Schema:

{
  "currency": "GBP" | "USD" | "EUR" | null,
  "timelineMonths": <integer 1..60> | null,
  "fiscalYearStart": "January" | "April" | ... | null,
  "scenarios": ["Base", "Bull", "Bear"] | null,
  "startingCash": <number> | null,
  "revenue": {
    "startingMRR": <number> | null,
    "startingARR": <number> | null,
    "startingConsultingRevenue": <number> | null,
    "startingSaaSRevenue": <number> | null,
    "monthlyGrowthRate": <fraction> | null,
    "m12Target": <number> | null,
    "m18Target": <number> | null,
    "m24Target": <number> | null,
    "consultingSaaSMix": null
  },
  "grossMargin": <fraction 0..1> | null,
  "saasInfrastructureCOGS": <fraction 0..1> | null,
  "fundraise": {
    "amount": <number> | null,
    "timingMonth": <integer 1..60> | null,
    "postRaiseStartMonth": <integer 1..60> | null,
    "cases": [<number>, ...] | null
  },
  "payroll": {
    "founders": [{ "title": <string>, "monthly": <number> }, ...] | null,
    "preRaiseHires": [{ "role": <string>, "monthly": <number>, "count": <integer> }, ...] | null,
    "postRaiseHires": [{ "role": <string>, "monthly": <number>, "startMonth": <integer> }, ...] | null
  },
  "opex": {
    "marketingMonthly": <number> | null,
    "softwareMonthly": <number> | null,
    "legalMonthly": <number> | null,
    "officeMonthly": <number> | null,
    "otherMonthly": <number> | null
  }
}

That is the entire response. Just the JSON object."""


# Tolerant fence stripper: the inference router's output may wrap the
# JSON in ```json ... ``` despite the system prompt forbidding it.
_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*\n?|\n?```\s*$", re.IGNORECASE | re.MULTILINE)


class FinancialModelExtractionError(RuntimeError):
    """Raised when the LLM extractor cannot produce parseable JSON."""


def _strip_fences(text: str) -> str:
    return _FENCE_RE.sub("", text).strip()


def _parse_json_response(text: str) -> dict[str, Any]:
    cleaned = _strip_fences(text)
    if not cleaned:
        raise FinancialModelExtractionError("extractor returned empty text")
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise FinancialModelExtractionError(
            f"extractor output not valid JSON: {exc.msg} at pos {exc.pos}"
        ) from exc
    if not isinstance(parsed, dict):
        raise FinancialModelExtractionError(
            f"extractor returned {type(parsed).__name__}, expected dict"
        )
    return parsed


def _drop_nulls(value: Any) -> Any:
    """Recursively prune None values + empty dicts so the compiler's
    `_assumptions(params)` path doesn't see {"startingCash": null}
    shape and treat it as a present-but-empty field."""
    if isinstance(value, dict):
        cleaned = {k: _drop_nulls(v) for k, v in value.items()}
        return {k: v for k, v in cleaned.items() if v is not None and v != {} and v != []}
    if isinstance(value, list):
        cleaned = [_drop_nulls(item) for item in value]
        return [item for item in cleaned if item is not None]
    return value


async def extract_financial_model_assumptions(
    *,
    source_prompt: str,
    currency: str | None = None,
    timeline_months: int | None = None,
    title: str | None = None,
    router=None,
    model_hint: str | None = None,
    max_tokens: int = 2048,
) -> dict[str, Any]:
    """Run the LLM extractor and return a structured assumptions dict.

    The returned shape is what the deterministic compiler's
    `args["assumptions"]` slot expects. Null fields are pruned so
    downstream code sees absence cleanly.

    Raises FinancialModelExtractionError on empty / invalid responses.
    """
    if not source_prompt or not source_prompt.strip():
        raise FinancialModelExtractionError("source_prompt is required")

    user_lines = [source_prompt.strip()]
    hint_lines: list[str] = []
    if currency:
        hint_lines.append(f"User-stated currency: {currency}")
    if timeline_months:
        hint_lines.append(f"User-stated timeline: {timeline_months} months")
    if title:
        hint_lines.append(f"User-stated title: {title}")
    if hint_lines:
        user_lines.append("")
        user_lines.append("Inline structured hints (already captured by the caller):")
        user_lines.extend(hint_lines)

    request = InferenceRequest(
        messages=[
            {"role": "system", "content": _EXTRACTION_SYSTEM_PROMPT},
            {"role": "user", "content": "\n".join(user_lines)},
        ],
        model_hint=model_hint,
        max_tokens=max_tokens,
        temperature=0.1,  # deterministic-ish extraction
        response_format="json",
        metadata={"choreo_role": "financial_model_extraction"},
    )

    active_router = router if router is not None else get_inference_router()
    response = await active_router.chat(request)

    if not getattr(response, "success", False):
        raise FinancialModelExtractionError(
            getattr(response, "raw_error", "extraction LLM call failed")
            or "extraction LLM call failed"
        )

    text = getattr(response, "text", "") or ""
    raw = _parse_json_response(text)
    cleaned = _drop_nulls(raw)
    logger.info(
        "financial_model_extraction: produced %d top-level keys "
        "(currency=%s, timelineMonths=%s)",
        len(cleaned),
        cleaned.get("currency"),
        cleaned.get("timelineMonths"),
    )
    return cleaned
