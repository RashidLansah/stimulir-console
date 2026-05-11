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


_EXTRACTION_SYSTEM_PROMPT = """You are a financial-modeling assumption extractor. Your job is to read a user's modeling brief and produce a JSON object that follows the EXACT schema below — these key names are what the deterministic compiler reads. Do not rename, group, or paraphrase. Do not invent values. Do not interpolate. Do not guess.

Output rules:
- Output EXACTLY ONE raw JSON object. No prose, no code fences, no markdown.
- Set any field the user did not specify to null. Do not fill with placeholder numbers.
- Numbers that come with k / m suffixes expand: 5k → 5000, 1.2m → 1200000.
- Percentages stay as fractions: 75% → 0.75, 18% → 0.18.
- Currency: prefer the user's stated currency. If unspecified, leave currency as null.

Schema (use these exact keys; the compiler reads them as-is):

{
  "currency": "GBP" | "USD" | "EUR" | null,
  "timelineMonths": <integer 1..60> | null,
  "baseline": "start_fresh" | "use_finance_data" | null,
  "fiscalYearStart": "January" | "April" | ... | null,

  "startingRevenue": { "consulting": <number>, "saas": <number> } | null,
  "revenueTargets": { "m12": <number>, "m18": <number>, "m24": <number> } | null,
  "scenarios": {
    "bull": { "revenueTargets": { "m12": <number>, "m18": <number>, "m24": <number> } } | null,
    "bear": { "revenueTargets": { "m12": <number>, "m18": <number>, "m24": <number> } } | null
  } | null,

  "startingCash": <number> | null,
  "grossMargin": <fraction 0..1> | null,
  "saasInfrastructureCOGS": <fraction 0..1> | null,

  "fundraise": {
    "amount": <number> | null,
    "timingMonth": <integer 1..60> | null
  } | null,

  "preRaiseOpex": {
    "payroll": <number> | null,
    "nonPayroll": <number> | null,
    "total": <number> | null
  } | null,
  "preRaisePayroll": {
    "founder1": <number> | null,
    "founder2": <number> | null,
    "ghanaFTE": <number> | null
  } | null,
  "preRaiseNonPayrollOpEx": {
    "other": <number> | null
  } | null,

  "postRaisePayroll": {
    "founder1": <number> | null,
    "founder2": <number> | null,
    "fte": <number> | null,
    "additionalM7_12": <number> | null,
    "additionalM13_18": <number> | null,
    "additionalM19_24": <number> | null
  } | null,
  "postRaiseNonPayrollOpEx": {
    "marketing": <number> | null,
    "software": <number> | null,
    "legal": <number> | null,
    "office": <number> | null,
    "total": <number> | null
  } | null,

  "monthlyCapex": <number> | null,
  "capex": <number> | null,
  "capexSchedule": [
    { "month": <integer 1..60>, "amount": <number>, "label": <string> | null }
  ] | null
}

Mapping hints when the user uses different language:
- "MRR" or "ARR" or "monthly recurring revenue" → revenueTargets.m12 (extrapolate ARR to monthly only if user gives a clear monthly figure; otherwise prefer the literal target month).
- "engineers / contractors / hires" → if the user names them Founder 1 / Founder 2 / FTE, use those slots; otherwise put them in postRaisePayroll.fte (sum) and leave founder1/founder2 null.
- "marketing", "software", "tooling", "AWS", "legal", "office" → postRaiseNonPayrollOpEx.{marketing,software,legal,office}.
- A single "total opex" with no breakdown → postRaiseNonPayrollOpEx.total.
- "CAPEX: Month 1 equipment £5,000; Month 6 setup £10,000" → capexSchedule items with month and amount.
- "monthly capex £1,000" → monthlyCapex.
- "Bull / Bear / scenarios" without per-scenario numbers → leave scenarios null. Do not invent the bull/bear deltas.
- "Pre-raise" cost structure goes to preRaise* keys; everything default-post if the user doesn't say.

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


def _retry_metadata_for_supported_execution_mode(
    error_text: str,
    metadata: dict[str, Any],
) -> dict[str, Any] | None:
    """Retry with the execution mode HybrIE says is supported.

    The extractor is often run inside local Choreo where the reachable
    HybrIE may only expose the local lane. Keep the first request
    environment-driven, then adapt once from HybrIE's fail-closed error
    instead of hardcoding a lane.
    """
    try:
        payload = json.loads(str(error_text or ""))
    except Exception:
        return None
    error = payload.get("error") if isinstance(payload, dict) else None
    if not isinstance(error, dict):
        return None
    if str(error.get("field") or "").strip().lower() != "x-hybrie-execution-mode":
        return None
    supported = error.get("supported_execution_modes")
    if not isinstance(supported, list):
        return None
    current = str(metadata.get("execution_mode") or "").strip().lower()
    for candidate in supported:
        value = str(candidate or "").strip()
        if value and value.lower() != current:
            return {**metadata, "execution_mode": value}
    return None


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

    request_metadata = {"choreo_role": "financial_model_extraction"}

    def _build_request(metadata: dict[str, Any]) -> InferenceRequest:
        return InferenceRequest(
            messages=[
                {"role": "system", "content": _EXTRACTION_SYSTEM_PROMPT},
                {"role": "user", "content": "\n".join(user_lines)},
            ],
            model_hint=model_hint,
            max_tokens=max_tokens,
            temperature=0.1,  # deterministic-ish extraction
            response_format="json",
            metadata=metadata,
        )

    active_router = router if router is not None else get_inference_router()
    request = _build_request(request_metadata)
    response = await active_router.chat(request)

    if not getattr(response, "success", False):
        error_text = (
            getattr(response, "raw_error", "extraction LLM call failed")
            or "extraction LLM call failed"
        )
        retry_metadata = _retry_metadata_for_supported_execution_mode(
            error_text,
            request_metadata,
        )
        if retry_metadata is not None:
            logger.info(
                "financial_model_extraction: retrying with HybrIE-supported execution_mode=%s",
                retry_metadata.get("execution_mode"),
            )
            response = await active_router.chat(_build_request(retry_metadata))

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
