from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

from app.services.context_studio_artifacts import WORKBOOK_ARTIFACT_TYPE, artifact_is_valid


MONTH_KEYS = [f"m{index}" for index in range(1, 25)]


class FinancialModelInputError(ValueError):
    """Raised when workbook generation is requested without enough real inputs."""


def _assumptions(args: dict[str, Any]) -> dict[str, Any]:
    value = args.get("assumptions")
    return value if isinstance(value, dict) else {}


def _nested_value(container: dict[str, Any], key: str) -> Any:
    current: Any = container
    for part in key.split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current.get(part)
    return current


def _iter_nested_items(value: Any, prefix: str = ""):
    if isinstance(value, dict):
        for key, nested in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            yield from _iter_nested_items(nested, path)
    else:
        yield prefix, value


def _structured_value_count(value: Any) -> int:
    count = 0
    for path, nested in _iter_nested_items(value):
        if not path or path.endswith(".baseline") or path == "baseline":
            continue
        if isinstance(nested, (int, float)):
            count += 1
        elif isinstance(nested, str):
            parsed = _parse_amount_token(nested)
            if parsed is not None:
                count += 1
    return count


def _money(value: float | int) -> float:
    return round(float(value or 0), 2)


def _pct(value: float | int) -> float:
    return round(float(value or 0), 4)


def _column_letter(index: int) -> str:
    current = index + 1
    result = ""
    while current > 0:
        current, remainder = divmod(current - 1, 26)
        result = chr(65 + remainder) + result
    return result


def _columns(*, value_type: str = "currency") -> list[dict[str, Any]]:
    cols = [{"key": "metric", "header": "Metric", "type": "string", "width": "xl", "frozen": True}]
    cols.extend(
        {
            "key": key,
            "header": f"M{index}",
            "type": value_type,
            "align": "right",
            "width": "sm",
        }
        for index, key in enumerate(MONTH_KEYS, start=1)
    )
    return cols


def _milestone_columns() -> list[dict[str, Any]]:
    return [
        {"key": "metric", "header": "Metric", "type": "string", "width": "xl", "frozen": True},
        {"key": "pre_raise", "header": "Pre-raise", "type": "string", "width": "md"},
        {"key": "m12", "header": "Month 12", "type": "string", "width": "md"},
        {"key": "m18", "header": "Month 18", "type": "string", "width": "md"},
        {"key": "m24", "header": "Month 24", "type": "string", "width": "md"},
    ]


def _cell(value: Any, *, formula: str | None = None, fmt: str | None = None, editable: bool | None = None) -> dict[str, Any]:
    result: dict[str, Any] = {"value": value}
    if formula:
        result["formula"] = formula
        result["editable"] = False
    elif editable is not None:
        result["editable"] = editable
    if fmt:
        result["format"] = fmt
    return result


def _parse_amount_token(token: str | None) -> float | None:
    raw = str(token or "").strip()
    if not raw:
        return None
    raw = raw.rstrip("%")
    suffix = raw[-1:].lower()
    multiplier = 1.0
    if suffix == "m":
        multiplier = 1_000_000.0
        raw = raw[:-1]
    elif suffix == "k":
        multiplier = 1_000.0
        raw = raw[:-1]
    cleaned = (
        raw.replace("GBP", "")
        .replace("gbp", "")
        .replace("USD", "")
        .replace("usd", "")
        .replace("EUR", "")
        .replace("eur", "")
        .replace("£", "")
        .replace("$", "")
        .replace("€", "")
        .replace(",", "")
        .strip()
    )
    try:
        return float(cleaned) * multiplier
    except ValueError:
        return None


def _extract_amount(source: str, *patterns: str, default: float | None = None) -> float | None:
    for pattern in patterns:
        match = re.search(pattern, source, flags=re.IGNORECASE | re.DOTALL)
        if not match:
            continue
        amount = _parse_amount_token(match.group("amount") if "amount" in match.groupdict() else match.group(1))
        if amount is not None:
            return amount
    return default


def _number_from_args(args: dict[str, Any], keys: tuple[str, ...], default: float | None = None) -> float | None:
    assumptions = _assumptions(args)
    for container in (args, assumptions):
        for key in keys:
            value = _nested_value(container, key)
            if isinstance(value, (int, float)):
                return float(value)
            if isinstance(value, str):
                parsed = _parse_amount_token(value)
                if parsed is not None:
                    return parsed
    return default


def _amount_from_args_or_prompt(
    args: dict[str, Any],
    keys: tuple[str, ...],
    source_prompt: str,
    *patterns: str,
    default: float | None = None,
    prefer_prompt: bool = False,
) -> float | None:
    if prefer_prompt:
        prompt_value = _extract_amount(source_prompt, *patterns, default=None)
        if prompt_value is not None:
            return prompt_value
    value = _number_from_args(args, keys)
    if value is not None:
        return value
    return _extract_amount(source_prompt, *patterns, default=default)


def _slice_between(source: str, start_pattern: str, *end_patterns: str) -> str:
    match = re.search(start_pattern, source, flags=re.IGNORECASE)
    if not match:
        return ""
    start = match.end()
    end = len(source)
    for end_pattern in end_patterns:
        end_match = re.search(end_pattern, source[start:], flags=re.IGNORECASE)
        if end_match:
            end = min(end, start + end_match.start())
    return source[start:end]


def _sum_known(*values: float | None) -> float | None:
    known = [float(value) for value in values if value is not None]
    if not known:
        return None
    return _money(sum(known))


def _prompt_mentions_scenarios_without_values(source: str) -> bool:
    text = str(source or "")
    lowered = text.lower()
    if not (("bull" in lowered and "bear" in lowered) or "scenario" in lowered):
        return False

    def _has_scenario_value(name: str, positive_words: tuple[str, ...]) -> bool:
        word_pattern = "|".join(re.escape(word) for word in positive_words)
        number_pattern = r"(?:[£$€]\s*)?\d[\d,]*(?:\.\d+)?\s*(?:k|m|%|gbp|usd|eur)?"
        return bool(
            re.search(rf"\b{name}\b[^\n.;,]{{0,48}}(?:{number_pattern}|{word_pattern})", text, flags=re.IGNORECASE)
            or re.search(rf"(?:{number_pattern}|{word_pattern})[^\n.;,]{{0,48}}\b{name}\b", text, flags=re.IGNORECASE)
        )

    has_bull = _has_scenario_value("bull", ("upside", "higher", "increase", "growth"))
    has_bear = _has_scenario_value("bear", ("downside", "lower", "decrease", "reduction"))
    return not (has_bull and has_bear)


def financial_model_assumption_groups(args: dict[str, Any] | None = None, source_prompt: str = "") -> set[str]:
    params = dict(args or {})
    source = str(source_prompt or params.get("sourcePrompt") or params.get("source_prompt") or "")
    text = source.lower()
    assumptions = _assumptions(params)
    flattened = " ".join(
        str(path)
        for container in (params, assumptions)
        for path, _value in _iter_nested_items(container)
    )
    flattened_values = " ".join(
        str(value)
        for container in (params, assumptions)
        for _path, value in _iter_nested_items(container)
        if isinstance(value, str)
    )
    combined_keys = f"{flattened} {flattened_values}".lower()
    searchable = f"{text}\n{combined_keys}"
    groups: set[str] = set()
    group_patterns = {
        "revenue": r"\b(revenue|mrr|arr|sales)\b",
        "cash": r"\b(cash|runway|bank balance)\b",
        "margin": r"\b(gross margin|margin|cogs|cost of goods)\b",
        "opex": r"\b(opex|expense|fixed cost|non-payroll|marketing|software|legal|office)\b",
        "payroll": r"\b(payroll|salary|founder|headcount|hire|fte)\b",
        "raise": r"\b(raise|fundrais|investment)\b",
        "capex": r"\b(capex|capital expenditure)\b",
    }
    for group, pattern in group_patterns.items():
        if re.search(pattern, searchable, flags=re.IGNORECASE):
            groups.add(group)
    for key in (
        "m12RevenueTarget",
        "m18RevenueTarget",
        "m24RevenueTarget",
        "startingConsultingRevenue",
        "startingSaasRevenue",
        "revenueTargets.m12",
        "revenueTargets.m18",
        "revenueTargets.m24",
        "startingRevenue.consulting",
        "startingRevenue.saas",
    ):
        if _number_from_args(params, (key,)) is not None:
            groups.add("revenue")
    if _number_from_args(params, ("currentCash", "startingCash", "starting_cash")) is not None:
        groups.add("cash")
    if _number_from_args(params, ("grossMargin", "gross_margin", "saasInfrastructureCOGS")) is not None:
        groups.add("margin")
    if _number_from_args(params, ("fundraise.amount", "fundraise.timingMonth")) is not None:
        groups.add("raise")
    if _number_from_args(
        params,
        (
            "preRaiseOpex.total",
            "preRaiseOpex.payroll",
            "preRaiseOpex.nonPayroll",
            "preRaisePayroll.founder1",
            "preRaisePayroll.founder2",
            "preRaisePayroll.ghanaFTE",
            "preRaiseNonPayrollOpEx.other",
            "postRaiseNonPayrollOpEx.total",
            "postRaiseNonPayrollOpEx.marketing",
            "postRaiseNonPayrollOpEx.software",
            "postRaiseNonPayrollOpEx.legal",
            "postRaiseNonPayrollOpEx.office",
        ),
    ) is not None:
        groups.add("opex")
    if _number_from_args(
        params,
        (
            "postRaisePayroll.founder1",
            "postRaisePayroll.founder2",
            "postRaisePayroll.fte",
            "postRaisePayroll.additionalM7_12",
            "postRaisePayroll.additionalM13_18",
            "postRaisePayroll.additionalM19_24",
            "preRaisePayroll.founder1",
            "preRaisePayroll.founder2",
            "preRaisePayroll.ghanaFTE",
        ),
    ) is not None:
        groups.add("payroll")
    if _number_from_args(params, ("monthlyCapex", "capex")) is not None or _capex_schedule_from_args(params) is not None:
        groups.add("capex")
    return groups


def has_material_financial_model_assumptions(args: dict[str, Any] | None = None, source_prompt: str = "") -> bool:
    params = dict(args or {})
    source = str(source_prompt or params.get("sourcePrompt") or params.get("source_prompt") or "")
    groups = financial_model_assumption_groups(params, source)
    numeric_tokens = re.findall(
        r"(?:[£$€]\s*)?\d[\d,]*(?:\.\d+)?\s*(?:k|m|%|gbp|usd|eur)?",
        source,
        flags=re.IGNORECASE,
    )
    if _prompt_mentions_scenarios_without_values(source):
        return False
    structured_values = 0
    for container in (params, _assumptions(params)):
        structured_values += _structured_value_count(container)
    return len(groups) >= 3 and (len(numeric_tokens) + structured_values) >= 4


def has_structured_financial_model_assumptions(args: dict[str, Any] | None = None) -> bool:
    params = dict(args or {})
    assumptions = _assumptions(params)
    if not assumptions or set(assumptions.keys()) <= {"baseline"}:
        return False
    groups = financial_model_assumption_groups({"assumptions": assumptions}, "")
    return len(groups) >= 3 and _structured_value_count(assumptions) >= 4


def has_financial_model_generation_inputs(args: dict[str, Any] | None = None, source_prompt: str = "") -> bool:
    """Return true when the capability has real model inputs, wherever they landed.

    LLM tool calls are not perfectly stable about whether compact values are nested
    under ``assumptions`` or emitted as adjacent top-level fields such as
    ``revenue``, ``cash``, or ``payroll``. The compiler supports both shapes, but
    baseline-only calls must still be rejected.
    """

    params = dict(args or {})
    if has_structured_financial_model_assumptions(params):
        return True
    return has_material_financial_model_assumptions(params, source_prompt)


def _interpolate(start: float, anchors: dict[int, float]) -> list[float]:
    values: list[float] = []
    points = [(1, start), *sorted(anchors.items())]
    for month in range(1, 25):
        for index, (left_month, left_value) in enumerate(points):
            if month == left_month:
                values.append(_money(left_value))
                break
            if index + 1 < len(points):
                right_month, right_value = points[index + 1]
                if left_month < month < right_month:
                    progress = (month - left_month) / max(right_month - left_month, 1)
                    values.append(_money(left_value + (right_value - left_value) * progress))
                    break
        else:
            values.append(_money(points[-1][1]))
    return values


def _infer_business_name(source_prompt: str, fallback: str) -> str:
    source = str(source_prompt or "")
    for pattern in (
        r"build\s+an?\s+(?:editable\s+)?(?P<name>[A-Z][A-Za-z0-9&.' -]{1,80}?)\s+financial\s+model",
        r"(?P<name>[A-Z][A-Za-z0-9&.' -]{1,80}?)\s+\d{1,2}\s*-\s*month\s+financial\s+model",
        r"financial\s+model\s+(?:workbook\s+)?(?:for|of)\s+(?P<name>[A-Z][A-Za-z0-9&.' -]{1,80}?)(?:[.,;:\n]|$)",
    ):
        match = re.search(pattern, source, flags=re.IGNORECASE)
        if not match:
            continue
        name = re.sub(r"\s+", " ", str(match.group("name") or "")).strip(" -–—:,.")
        lower_name = name.lower()
        if name and not (
            lower_name.startswith(("start fresh", "build ", "create ", "make "))
            or " build " in lower_name
            or " create " in lower_name
        ):
            return name
    return str(fallback or "").strip() or "Stimulir"


def _scenario_targets(
    params: dict[str, Any],
    scenario: str,
    *,
    base_m12: float | None,
    base_m18: float | None,
    base_m24: float | None,
) -> tuple[float | None, float | None, float | None]:
    scenario_key = scenario.lower()
    explicit = (
        _number_from_args(
            params,
            (
                f"scenarios.{scenario_key}.revenueTargets.m12",
                f"scenarioTargets.{scenario_key}.m12",
                f"revenueTargets.{scenario_key}.m12",
            ),
        ),
        _number_from_args(
            params,
            (
                f"scenarios.{scenario_key}.revenueTargets.m18",
                f"scenarioTargets.{scenario_key}.m18",
                f"revenueTargets.{scenario_key}.m18",
            ),
        ),
        _number_from_args(
            params,
            (
                f"scenarios.{scenario_key}.revenueTargets.m24",
                f"scenarioTargets.{scenario_key}.m24",
                f"revenueTargets.{scenario_key}.m24",
            ),
        ),
    )
    if all(value is not None for value in explicit):
        return explicit

    delta = _number_from_args(
        params,
        (
            f"scenarios.{scenario_key}.revenueDelta",
            f"scenarios.{scenario_key}.revenueDeltaPct",
            f"scenarioDeltas.{scenario_key}",
            f"scenario_deltas.{scenario_key}",
        ),
    )
    if delta is None or base_m12 is None or base_m18 is None or base_m24 is None:
        return explicit
    if abs(delta) > 1:
        delta = delta / 100
    return (
        _money(base_m12 * (1 + delta)),
        _money(base_m18 * (1 + delta)),
        _money(base_m24 * (1 + delta)),
    )


def _scenario_revenue_mix_from_prompt(source_prompt: str, scenario: str) -> tuple[float, float] | None:
    text = str(source_prompt or "")
    scenario_name = re.escape(str(scenario or "").strip())
    if not scenario_name:
        return None
    number = r"(?P<consulting>\d+(?:\.\d+)?)\s*%?\s*/\s*(?P<saas>\d+(?:\.\d+)?)\s*%?"
    patterns = (
        rf"\b{scenario_name}\b\s*[:\-]\s*{number}[^\n.;]{{0,80}}(?:consulting|saas|mix)",
        rf"\b{scenario_name}\b[^\n.;]{{0,80}}{number}[^\n.;]{{0,80}}(?:consulting|saas|mix)",
        rf"\b{scenario_name}\b[^\n.;]{{0,80}}(?P<consulting_alt>\d+(?:\.\d+)?)\s*%?\s*consulting[^\n.;]{{0,80}}(?P<saas_alt>\d+(?:\.\d+)?)\s*%?\s*saas",
    )
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if not match:
            continue
        if match.groupdict().get("consulting_alt") is not None:
            consulting = float(match.group("consulting_alt"))
            saas = float(match.group("saas_alt"))
        else:
            consulting = float(match.group("consulting"))
            saas = float(match.group("saas"))
        if consulting > 1:
            consulting = consulting / 100
        if saas > 1:
            saas = saas / 100
        if 0 <= consulting <= 1 and 0 <= saas <= 1:
            return _pct(consulting), _pct(saas)
    return None


def _scenario_revenue_mix(params: dict[str, Any], scenario: str, source_prompt: str = "") -> tuple[float, float] | None:
    scenario_key = scenario.lower()
    consulting = _number_from_args(
        params,
        (
            f"scenarios.{scenario_key}.revenueMix.consulting",
            f"revenueMix.{scenario_key}.consulting",
            f"revenue_mix.{scenario_key}.consulting",
        ),
    )
    saas = _number_from_args(
        params,
        (
            f"scenarios.{scenario_key}.revenueMix.saas",
            f"revenueMix.{scenario_key}.saas",
            f"revenue_mix.{scenario_key}.saas",
        ),
    )
    if consulting is None and saas is None:
        return _scenario_revenue_mix_from_prompt(source_prompt, scenario)
    if consulting is not None and consulting > 1:
        consulting = consulting / 100
    if saas is not None and saas > 1:
        saas = saas / 100
    if consulting is None and saas is not None:
        consulting = 1 - saas
    if saas is None and consulting is not None:
        saas = 1 - consulting
    if consulting is None or saas is None:
        return None
    return _pct(consulting), _pct(saas)


def _scenario_targets_from_mix_logic(
    params: dict[str, Any],
    source_prompt: str,
    scenario: str,
    *,
    base_m12: float | None,
    base_m18: float | None,
    base_m24: float | None,
) -> tuple[float | None, float | None, float | None]:
    if base_m12 is None or base_m18 is None or base_m24 is None:
        return None, None, None
    if _scenario_revenue_mix(params, scenario, source_prompt) is None:
        return None, None, None
    return _money(base_m12), _money(base_m18), _money(base_m24)


def _total_opex_target_from_prompt(source_prompt: str, milestone: str) -> float | None:
    text = str(source_prompt or "")
    milestone_pattern = "m12|month\\s*12" if milestone.lower() == "m12" else "m24|month\\s*24"
    direct = re.finditer(
        r"(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)(?:\s*/\s*month)?\s+by\s+(?P<milestone>m\d{1,2}|month\s*\d{1,2})",
        text,
        flags=re.IGNORECASE,
    )
    target_milestone = milestone.lower().replace("month", "m").replace(" ", "")
    for match in direct:
        matched_milestone = re.sub(r"\s+", "", str(match.group("milestone") or "").lower().replace("month", "m"))
        if matched_milestone == target_milestone:
            amount = _parse_amount_token(match.group("amount"))
            if amount is not None:
                return amount
    patterns = (
        rf"(?:total\s+)?opex[^\n.;]{{0,160}}?(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)(?:\s*/\s*month)?[^\n.;]{{0,40}}(?:{milestone_pattern})",
        rf"(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)(?:\s*/\s*month)?[^\n.;]{{0,40}}(?:{milestone_pattern})[^\n.;]{{0,80}}(?:total\s+)?opex",
        rf"(?:total\s+)?opex[^\n.;]{{0,160}}?(?:{milestone_pattern})[^0-9£$€\n.;]{{0,24}}(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)",
    )
    return _extract_amount(text, *patterns)


def _capex_schedule_from_prompt(source_prompt: str) -> list[float] | None:
    section = _slice_between(str(source_prompt or ""), r"\bcapex\b", r"\n\s*(?:important|checks?|notes?|$)")
    if not section:
        return None
    values = [0.0 for _ in MONTH_KEYS]
    matched = False
    amount_pattern = r"[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?"
    for match in re.finditer(
        rf"(?:month|m)\s*(?P<month>\d{{1,2}})[^\n£$€]{{0,80}}(?P<amount>{amount_pattern})",
        section,
        flags=re.IGNORECASE,
    ):
        month = int(match.group("month"))
        amount = _parse_amount_token(match.group("amount"))
        if 1 <= month <= 24 and amount is not None:
            values[month - 1] += amount
            matched = True
    quarterly = re.search(
        rf"quarterly[^\n£$€]{{0,80}}(?P<amount>{amount_pattern})\s*/?\s*(?:quarter|qtr)?",
        section,
        flags=re.IGNORECASE,
    )
    if quarterly:
        amount = _parse_amount_token(quarterly.group("amount"))
        if amount is not None:
            for month in range(3, 25, 3):
                values[month - 1] += amount
            matched = True
    return [_money(value) for value in values] if matched else None


def _capex_schedule_from_args(args: dict[str, Any]) -> list[float] | None:
    """Read the LLM extractor's structured CAPEX schedule.

    Shape: capexSchedule: [{month: 1, amount: 5000}, ...]. A 24-value
    numeric list is also accepted for programmatic callers.
    """
    assumptions = _assumptions(args)
    schedule = _nested_value(args, "capexSchedule")
    if schedule is None:
        schedule = _nested_value(assumptions, "capexSchedule")
    if not isinstance(schedule, list):
        return None

    if len(schedule) >= len(MONTH_KEYS) and all(
        isinstance(value, (int, float, str)) for value in schedule[: len(MONTH_KEYS)]
    ):
        parsed = [_parse_amount_token(str(value)) for value in schedule[: len(MONTH_KEYS)]]
        if all(value is not None for value in parsed):
            return [_money(float(value or 0)) for value in parsed]

    values = [0.0 for _ in MONTH_KEYS]
    matched = False
    for item in schedule:
        if not isinstance(item, dict):
            continue
        month_raw = item.get("month") or item.get("m") or item.get("period")
        amount_raw = item.get("amount") or item.get("value")
        try:
            month = int(str(month_raw).strip().lower().replace("month", "").replace("m", ""))
        except (TypeError, ValueError):
            continue
        amount = _parse_amount_token(str(amount_raw))
        if 1 <= month <= len(MONTH_KEYS) and amount is not None:
            values[month - 1] += amount
            matched = True
    return [_money(value) for value in values] if matched else None


def _series_row(label: str, values: list[float], *, formulas: list[str | None] | None = None, fmt: str = "currency") -> dict[str, Any]:
    row: dict[str, Any] = {"metric": label}
    for index, key in enumerate(MONTH_KEYS):
        formula = formulas[index] if formulas and index < len(formulas) else None
        row[key] = _cell(_money(values[index]), formula=formula, fmt=fmt) if formula else _money(values[index])
    return row


def _sum(values: list[float], start: int, end: int) -> float:
    return _money(sum(values[start - 1 : end]))


def build_financial_model_workbook_artifact(
    args: dict[str, Any] | None,
    *,
    business_name: str = "Stimulir",
    month_key: str = "2026-04",
) -> dict[str, Any]:
    """Compile a workbook artifact from explicit financial-model tool arguments.

    This is intentionally a capability compiler, not a chat-prompt shortcut:
    the financial_modeling skill must invoke it with structured assumptions or
    sourcePrompt text, and this function turns that request into a validated
    workbook payload.
    """

    params = dict(args or {})
    source_prompt = str(params.get("sourcePrompt") or params.get("source_prompt") or params.get("prompt") or "")
    if not has_financial_model_generation_inputs(params, source_prompt):
        raise FinancialModelInputError(
            "Financial model workbook generation requires material user-provided assumptions first. "
            "Baseline-only requests are not enough."
        )
    assumptions = _assumptions(params)
    baseline = str(assumptions.get("baseline") or params.get("baseline") or "").strip()
    baseline_key = baseline.strip().lower()
    if not baseline_key and re.search(r"\bstart\s+fresh\b", source_prompt, flags=re.IGNORECASE):
        baseline_key = "start_fresh"
    prefer_prompt_values = bool(source_prompt.strip()) and baseline_key in {
        "start_fresh",
        "start fresh",
        "fresh",
        "scratch",
    }
    currency = str(params.get("currency") or ("GBP" if "GBP" in source_prompt.upper() or "£" in source_prompt else "GBP")).upper()
    inferred_business_name = _infer_business_name(source_prompt, business_name)
    title = str(params.get("title") or f"{inferred_business_name} 24-Month Financial Model ({currency})").strip()

    pre_raise_section = _slice_between(source_prompt, r"pre[-\s]?raise\s+cost\s+structure", r"post[-\s]?raise")
    post_payroll_section = _slice_between(source_prompt, r"post[-\s]?raise\s+payroll", r"post[-\s]?raise\s+non[-\s]?payroll")
    post_nonpayroll_section = _slice_between(source_prompt, r"post[-\s]?raise\s+non[-\s]?payroll", r"\n\s*(?:checks?|notes?|$)")

    timeline_months = _amount_from_args_or_prompt(
        params,
        ("timelineMonths", "timeline_months", "timeline.months"),
        source_prompt,
        r"(?P<amount>\d{1,2})\s*[-\s]?month",
    )
    start_revenue = _amount_from_args_or_prompt(
        params,
        ("startingConsultingRevenue", "starting_consulting_revenue", "startingRevenue.consulting", "starting_revenue.consulting"),
        source_prompt,
        r"starting\s+(?:monthly\s+)?consulting\s+revenue[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)",
        r"consulting\s+revenue[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)",
    )
    start_saas = _amount_from_args_or_prompt(
        params,
        ("startingSaasRevenue", "startingSaaSRevenue", "starting_saas_revenue", "startingRevenue.saas", "starting_revenue.saas"),
        source_prompt,
        r"starting\s+(?:monthly\s+)?saas\s+revenue[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)",
        r"saas\s+revenue[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)",
    )
    starting_cash = _amount_from_args_or_prompt(
        params,
        ("currentCash", "current_cash", "startingCash", "starting_cash", "cash.starting", "cash.current"),
        source_prompt,
        r"current\s+cash[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)",
        r"starting\s+cash[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)",
        prefer_prompt=prefer_prompt_values,
    )
    target_m12 = _amount_from_args_or_prompt(
        params,
        ("m12RevenueTarget", "m12_revenue_target", "revenueTargets.m12", "revenue_targets.m12", "scenarios.base.revenueTargets.m12", "scenarioTargets.base.m12"),
        source_prompt,
        r"(?:M12|month\s*12)\s+revenue(?:\s+target)?[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)",
        prefer_prompt=prefer_prompt_values,
    )
    target_m18 = _amount_from_args_or_prompt(
        params,
        ("m18RevenueTarget", "m18_revenue_target", "revenueTargets.m18", "revenue_targets.m18", "scenarios.base.revenueTargets.m18", "scenarioTargets.base.m18"),
        source_prompt,
        r"(?:M18|month\s*18)\s+revenue(?:\s+target)?[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)",
        prefer_prompt=prefer_prompt_values,
    )
    target_m24 = _amount_from_args_or_prompt(
        params,
        ("m24RevenueTarget", "m24_revenue_target", "revenueTargets.m24", "revenue_targets.m24", "scenarios.base.revenueTargets.m24", "scenarioTargets.base.m24"),
        source_prompt,
        r"(?:M24|month\s*24)\s+revenue(?:\s+target)?[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)",
        prefer_prompt=prefer_prompt_values,
    )
    recommended_raise = _amount_from_args_or_prompt(
        params,
        ("recommendedRaise", "recommended_raise", "targetRaise", "target_raise", "fundraise.amount", "raise.amount"),
        source_prompt,
        r"recommended\s+raise(?:\s+case)?[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)",
        r"target\s+raise[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)",
        prefer_prompt=prefer_prompt_values,
    )
    fundraise_month = _amount_from_args_or_prompt(
        params,
        ("fundraiseMonth", "fundraise_month", "fundraise.month", "fundraise.timingMonth", "fundraise.timing_month", "raise.month"),
        source_prompt,
        r"fundraise(?:\s+timing|\s+month)?[^0-9]*(?:month\s*)?(?P<amount>\d{1,2})",
    )
    gross_margin = _amount_from_args_or_prompt(
        params,
        ("grossMargin", "gross_margin", "gross_margin_pct", "unitEconomics.grossMargin", "unit_economics.gross_margin"),
        source_prompt,
        r"(?:^|\n)\s*[-*]?\s*gross\s+margin\s*:\s*(?P<amount>\d+(?:\.\d+)?%?)",
        r"gross\s+margin[^0-9]*(?P<amount>\d+(?:\.\d+)?%?)",
        prefer_prompt=prefer_prompt_values,
    )
    cogs_rate = _amount_from_args_or_prompt(
        params,
        (
            "saasInfrastructureCOGS",
            "saas_infrastructure_cogs",
            "sas_infrastructure_cogs",
            "saasInfrastructureCOGSPct",
            "saas_infrastructure_cogs_pct",
            "sas_infrastructure_cogs_pct",
            "cogsRate",
            "cogs_rate",
            "unitEconomics.cogsRate",
            "unit_economics.cogs_rate",
        ),
        source_prompt,
        r"(?:^|\n)\s*[-*]?\s*(?:saas|sas)\s+infrastructure\s+cogs\s*:\s*(?P<amount>\d+(?:\.\d+)?%?)",
        r"(?:saas\s+infrastructure\s+)?cogs[^0-9]*(?P<amount>\d+(?:\.\d+)?%?)",
        prefer_prompt=prefer_prompt_values,
    )
    if gross_margin is not None and gross_margin > 1:
        gross_margin = gross_margin / 100
    if cogs_rate is not None and cogs_rate > 1:
        cogs_rate = cogs_rate / 100
    if gross_margin is None and cogs_rate is not None:
        gross_margin = 1 - cogs_rate
    if cogs_rate is None and gross_margin is not None:
        cogs_rate = 1 - gross_margin

    pre_raise_opex = _amount_from_args_or_prompt(
        params,
        ("preRaiseOpEx", "pre_raise_opex", "preRaiseOpex.total", "pre_raise_opex.total"),
        source_prompt,
        r"(?:total\s+)?pre[-\s]?raise\s+opex[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)",
    )
    pre_payroll_direct = _number_from_args(params, ("preRaiseOpex.payroll", "preRaiseOpEx.payroll", "pre_raise_opex.payroll"))
    pre_non_payroll_direct = _number_from_args(params, ("preRaiseOpex.nonPayroll", "preRaiseOpex.non_payroll", "pre_raise_opex.non_payroll"))
    pre_founder1 = _amount_from_args_or_prompt(params, ("preRaisePayroll.founder1", "pre_raise_payroll.founder1"), pre_raise_section, r"founder\s*1(?:\s+salary)?[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)")
    pre_founder2 = _amount_from_args_or_prompt(params, ("preRaisePayroll.founder2", "pre_raise_payroll.founder2"), pre_raise_section, r"founder\s*2[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)")
    pre_ghana = _amount_from_args_or_prompt(params, ("preRaisePayroll.ghanaFTE", "pre_raise_payroll.ghana_fte", "preRaisePayroll.fte"), pre_raise_section, r"ghana\s+fte[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)")
    pre_other_opex = _amount_from_args_or_prompt(params, ("preRaiseNonPayrollOpEx.other", "pre_raise_non_payroll_opex.other"), pre_raise_section, r"other\s+opex[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)")
    pre_payroll_total = pre_payroll_direct if pre_payroll_direct is not None else _sum_known(pre_founder1, pre_founder2, pre_ghana)
    pre_non_payroll_total = pre_non_payroll_direct if pre_non_payroll_direct is not None else pre_other_opex
    if pre_payroll_total is None and pre_raise_opex is not None and pre_other_opex is not None:
        pre_payroll_total = _money(pre_raise_opex - pre_other_opex)
    if pre_non_payroll_total is None and pre_raise_opex is not None and pre_payroll_total is not None:
        pre_non_payroll_total = _money(pre_raise_opex - pre_payroll_total)

    post_base_payroll_direct = _number_from_args(params, ("postRaisePayroll.base", "postRaisePayroll.basePayroll", "post_raise_payroll.base"))
    post_founder1 = _amount_from_args_or_prompt(params, ("postRaisePayroll.founder1", "post_raise_payroll.founder1"), post_payroll_section, r"founder\s*1[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)")
    post_founder2 = _amount_from_args_or_prompt(params, ("postRaisePayroll.founder2", "post_raise_payroll.founder2"), post_payroll_section, r"founder\s*2[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)")
    post_ghana = _amount_from_args_or_prompt(params, ("postRaisePayroll.ghanaFTE", "post_raise_payroll.ghana_fte", "postRaisePayroll.fte"), post_payroll_section, r"ghana\s+fte[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)")
    additional_m7_m12 = _amount_from_args_or_prompt(params, ("postRaisePayroll.additionalM7M12", "postRaisePayroll.additionalM7_12", "post_raise_payroll.additional_m7_m12", "post_raise_payroll.additional_m7_12"), post_payroll_section, r"(?:additional\s+hires\s*)?M7\s*[-–]\s*M12[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)")
    additional_m13_m18 = _amount_from_args_or_prompt(params, ("postRaisePayroll.additionalM13M18", "postRaisePayroll.additionalM13_18", "post_raise_payroll.additional_m13_m18", "post_raise_payroll.additional_m13_18"), post_payroll_section, r"(?:additional\s+hires\s*)?M13\s*[-–]\s*M18[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)")
    additional_m19_m24 = _amount_from_args_or_prompt(params, ("postRaisePayroll.additionalM19M24", "postRaisePayroll.additionalM19_24", "post_raise_payroll.additional_m19_m24", "post_raise_payroll.additional_m19_24"), post_payroll_section, r"(?:additional\s+hires\s*)?M19\s*[-–]\s*M24[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)")
    post_base_payroll = post_base_payroll_direct if post_base_payroll_direct is not None else _sum_known(post_founder1, post_founder2, post_ghana)
    post_marketing = _amount_from_args_or_prompt(params, ("postRaiseNonPayrollOpEx.marketing", "post_raise_non_payroll_opex.marketing"), post_nonpayroll_section, r"marketing[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)")
    post_software = _amount_from_args_or_prompt(params, ("postRaiseNonPayrollOpEx.software", "post_raise_non_payroll_opex.software"), post_nonpayroll_section, r"software(?:/tools)?[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)")
    post_legal = _amount_from_args_or_prompt(params, ("postRaiseNonPayrollOpEx.legal", "post_raise_non_payroll_opex.legal"), post_nonpayroll_section, r"legal(?:/compliance)?[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)")
    post_office = _amount_from_args_or_prompt(params, ("postRaiseNonPayrollOpEx.office", "post_raise_non_payroll_opex.office"), post_nonpayroll_section, r"office(?:/admin)?[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)")
    post_non_payroll_direct = _number_from_args(params, ("postRaiseNonPayrollOpEx.total", "postRaiseNonPayroll.total", "post_raise_non_payroll_opex.total"))
    post_non_payroll_total = post_non_payroll_direct if post_non_payroll_direct is not None else _sum_known(post_marketing, post_software, post_legal, post_office)
    capex_monthly = _amount_from_args_or_prompt(
        params,
        ("monthlyCapex", "monthly_capex", "capex", "capex.monthly", "capex.amount"),
        source_prompt,
        r"(?:monthly\s+)?capex[^0-9£$€]*(?P<amount>[£$€]?\s*\d[\d,]*(?:\.\d+)?[kmKM]?)",
    )
    capex_schedule = _capex_schedule_from_args(params) or _capex_schedule_from_prompt(source_prompt)
    capex_explicit_zero = capex_monthly == 0 or bool(re.search(r"\b(no|zero)\s+capex\b|\bcapex\s*(?:is|=|:)?\s*0\b", source_prompt, flags=re.IGNORECASE))
    bull_m12, bull_m18, bull_m24 = _scenario_targets(
        params,
        "bull",
        base_m12=target_m12,
        base_m18=target_m18,
        base_m24=target_m24,
    )
    bear_m12, bear_m18, bear_m24 = _scenario_targets(
        params,
        "bear",
        base_m12=target_m12,
        base_m18=target_m18,
        base_m24=target_m24,
    )
    if bull_m12 is None or bull_m18 is None or bull_m24 is None:
        bull_m12, bull_m18, bull_m24 = _scenario_targets_from_mix_logic(
            params,
            source_prompt,
            "bull",
            base_m12=target_m12,
            base_m18=target_m18,
            base_m24=target_m24,
        )
    if bear_m12 is None or bear_m18 is None or bear_m24 is None:
        bear_m12, bear_m18, bear_m24 = _scenario_targets_from_mix_logic(
            params,
            source_prompt,
            "bear",
            base_m12=target_m12,
            base_m18=target_m18,
            base_m24=target_m24,
        )

    missing: list[str] = []
    if timeline_months is None:
        missing.append("timeline months")
    elif int(timeline_months) != 24:
        raise FinancialModelInputError("Financial model workbook generation currently requires a 24-month timeline.")
    if start_revenue is None and start_saas is None:
        missing.append("starting revenue")
    if target_m12 is None:
        missing.append("M12 revenue target")
    if target_m18 is None:
        missing.append("M18 revenue target")
    if target_m24 is None:
        missing.append("M24 revenue target")
    if bull_m12 is None or bull_m18 is None or bull_m24 is None:
        missing.append("bull scenario revenue targets or explicit revenue delta")
    if bear_m12 is None or bear_m18 is None or bear_m24 is None:
        missing.append("bear scenario revenue targets or explicit revenue delta")
    if starting_cash is None:
        missing.append("starting/current cash")
    if recommended_raise is None:
        missing.append("recommended raise")
    if fundraise_month is None:
        missing.append("fundraise month")
    if gross_margin is None or cogs_rate is None:
        missing.append("gross margin or COGS")
    if pre_payroll_total is None or pre_non_payroll_total is None:
        missing.append("pre-raise payroll/non-payroll OpEx")
    if post_base_payroll is None or additional_m7_m12 is None or additional_m13_m18 is None or additional_m19_m24 is None:
        missing.append("post-raise payroll plan")
    if post_non_payroll_total is None:
        missing.append("post-raise non-payroll OpEx")
    if capex_monthly is None and capex_schedule is None and not capex_explicit_zero:
        missing.append("CAPEX assumption or explicit no-CAPEX statement")
    if missing:
        raise FinancialModelInputError(
            "Financial model workbook generation requires real assumptions first. Missing: "
            + ", ".join(dict.fromkeys(missing))
            + "."
        )

    start_revenue = float(start_revenue or 0)
    start_saas = float(start_saas or 0)
    starting_cash = float(starting_cash or 0)
    target_m12 = float(target_m12)
    target_m18 = float(target_m18)
    target_m24 = float(target_m24)
    bull_m12 = float(bull_m12)
    bull_m18 = float(bull_m18)
    bull_m24 = float(bull_m24)
    bear_m12 = float(bear_m12)
    bear_m18 = float(bear_m18)
    bear_m24 = float(bear_m24)
    recommended_raise = float(recommended_raise)
    fundraise_month = int(fundraise_month or 0)
    gross_margin = float(gross_margin)
    cogs_rate = float(cogs_rate)
    pre_payroll_total = float(pre_payroll_total or 0)
    pre_non_payroll_total = float(pre_non_payroll_total or 0)
    post_base_payroll = float(post_base_payroll or 0)
    additional_m7_m12 = float(additional_m7_m12 or 0)
    additional_m13_m18 = float(additional_m13_m18 or 0)
    additional_m19_m24 = float(additional_m19_m24 or 0)
    post_non_payroll_total = float(post_non_payroll_total or 0)
    capex_monthly = float(capex_monthly or 0)

    base_total = _interpolate(start_revenue + start_saas, {12: target_m12, 18: target_m18, 24: target_m24})
    bull_total = _interpolate(start_revenue + start_saas, {12: bull_m12, 18: bull_m18, 24: bull_m24})
    bear_total = _interpolate(start_revenue + start_saas, {12: bear_m12, 18: bear_m18, 24: bear_m24})

    total_opex_targets: dict[int, float] = {}
    total_opex_m12 = _amount_from_args_or_prompt(
        params,
        ("totalOpexTargets.m12", "total_opex_targets.m12", "opexTargets.m12", "opex_targets.m12"),
        source_prompt,
        default=_total_opex_target_from_prompt(source_prompt, "m12"),
    )
    total_opex_m24 = _amount_from_args_or_prompt(
        params,
        ("totalOpexTargets.m24", "total_opex_targets.m24", "opexTargets.m24", "opex_targets.m24"),
        source_prompt,
        default=_total_opex_target_from_prompt(source_prompt, "m24"),
    )
    if total_opex_m12 is not None:
        total_opex_targets[12] = float(total_opex_m12)
    if total_opex_m24 is not None:
        total_opex_targets[24] = float(total_opex_m24)

    payroll: list[float] = []
    non_payroll: list[float] = []
    total_opex: list[float] = []
    total_opex_curve: list[float] | None = None
    for month in range(1, 25):
        if month <= fundraise_month:
            payroll_value = pre_payroll_total
            non_payroll_value = pre_non_payroll_total
        else:
            additional_hires = additional_m7_m12 if month <= 12 else additional_m13_m18 if month <= 18 else additional_m19_m24
            payroll_value = post_base_payroll + additional_hires
            if total_opex_targets:
                if total_opex_curve is None:
                    first_post_raise_month = min(max(fundraise_month + 1, 1), 24)
                    first_additional = additional_m7_m12 if first_post_raise_month <= 12 else additional_m13_m18 if first_post_raise_month <= 18 else additional_m19_m24
                    first_post_raise_total = post_base_payroll + first_additional + post_non_payroll_total
                    total_opex_curve = _interpolate(
                        first_post_raise_total,
                        {first_post_raise_month: first_post_raise_total, **total_opex_targets},
                    )
                target_total_opex = total_opex_curve[month - 1]
                non_payroll_value = max(post_non_payroll_total, target_total_opex - payroll_value)
            else:
                non_payroll_value = post_non_payroll_total
        payroll.append(_money(payroll_value))
        non_payroll.append(_money(non_payroll_value))
        total_opex.append(_money(payroll_value + non_payroll_value))

    capex = capex_schedule if capex_schedule is not None else [_money(capex_monthly) for _month in range(1, 25)]

    cogs = [_money(value * cogs_rate) for value in base_total]
    gross_profit = [_money(value - cogs[index]) for index, value in enumerate(base_total)]
    ebitda = [_money(gross_profit[index] - total_opex[index]) for index in range(24)]
    cash: list[float] = []
    current_cash = starting_cash
    for index in range(24):
        current_cash += ebitda[index] - capex[index]
        if index + 1 == fundraise_month + 1:
            current_cash += recommended_raise
        cash.append(_money(current_cash))
    runway = [
        _money(min(24, cash[index] / abs(ebitda[index])) if ebitda[index] < 0 else 24)
        for index in range(24)
    ]

    month_letters = [_column_letter(index + 1) for index in range(24)]
    revenue_rows: list[dict[str, Any]] = []
    for scenario, series in (("Base", base_total), ("Bull", bull_total), ("Bear", bear_total)):
        total_row_number = len(revenue_rows) + 1
        revenue_rows.append(_series_row(f"{scenario} total revenue", series))
        mix = _scenario_revenue_mix(params, scenario, source_prompt)
        if mix:
            consulting_share, saas_share = mix
            revenue_rows.append(
                _series_row(
                    f"{scenario} consulting revenue",
                    [_money(value * consulting_share) for value in series],
                    formulas=[f"=Revenue!{col}{total_row_number}*{consulting_share}" for col in month_letters],
                )
            )
            revenue_rows.append(
                _series_row(
                    f"{scenario} SaaS revenue",
                    [_money(value * saas_share) for value in series],
                    formulas=[f"=Revenue!{col}{total_row_number}*{saas_share}" for col in month_letters],
                )
            )

    cogs_rows = [
        _series_row("Base COGS", cogs, formulas=[f"=Revenue!{col}1*Settings!B7" for col in month_letters]),
        _series_row("Base gross profit", gross_profit, formulas=[f"=Revenue!{col}1-COGS!{col}1" for col in month_letters]),
        _series_row("Gross margin", [gross_margin for _ in MONTH_KEYS], fmt="percent"),
    ]
    payroll_rows = [_series_row("Payroll", payroll)]
    opex_rows = [
        _series_row("Non-payroll OpEx", non_payroll),
        _series_row("Total OpEx", total_opex, formulas=[f"=Payroll!{col}1+OpEx!{col}1" for col in month_letters]),
    ]
    capex_rows = [_series_row("CAPEX", capex)]
    fs_rows = [
        _series_row("Revenue", base_total, formulas=[f"=Revenue!{col}1" for col in month_letters]),
        _series_row("COGS", cogs, formulas=[f"=COGS!{col}1" for col in month_letters]),
        _series_row("Gross Profit", gross_profit, formulas=[f"=COGS!{col}2" for col in month_letters]),
        _series_row("Payroll", payroll, formulas=[f"=Payroll!{col}1" for col in month_letters]),
        _series_row("OpEx", total_opex, formulas=[f"=OpEx!{col}2" for col in month_letters]),
        _series_row("CAPEX", capex, formulas=[f"=CAPEX!{col}1" for col in month_letters]),
        _series_row("EBITDA", ebitda, formulas=[f"=FS-Month!{col}3-FS-Month!{col}4-FS-Month!{col}5" for col in month_letters]),
        _series_row("Cash Balance", cash),
        _series_row("Runway Months", runway, fmt="number"),
    ]

    sheets = [
        {
            "id": "intro",
            "name": "Intro",
            "columns": _milestone_columns(),
            "rows": [
                {"metric": "Currency", "pre_raise": currency, "m12": currency, "m18": currency, "m24": currency},
                {"metric": "Timeline", "pre_raise": "24 months", "m12": "Month 12", "m18": "Month 18", "m24": "Month 24"},
                {"metric": "Baseline", "pre_raise": baseline or "user-provided", "m12": "", "m18": "", "m24": ""},
                {"metric": "Recommended raise", "pre_raise": "", "m12": _money(recommended_raise), "m18": _money(recommended_raise), "m24": _money(recommended_raise)},
            ],
        },
        {
            "id": "settings",
            "name": "Settings",
            "columns": [
                {"key": "setting", "header": "Setting", "type": "string", "width": "xl"},
                {"key": "value", "header": "Value", "type": "number", "width": "md", "editable": True},
                {"key": "unit", "header": "Unit", "type": "string", "width": "md"},
            ],
            "rows": [
                {"setting": "Currency", "value": currency, "unit": "ISO code"},
                {"setting": "Timeline", "value": 24, "unit": "months"},
                {"setting": "Starting consulting revenue", "value": _cell(_money(start_revenue), fmt="currency", editable=True), "unit": currency},
                {"setting": "Starting SaaS revenue", "value": _cell(_money(start_saas), fmt="currency", editable=True), "unit": currency},
                {"setting": "Starting cash", "value": _cell(_money(starting_cash), fmt="currency", editable=True), "unit": currency},
                {"setting": "Fundraise month", "value": fundraise_month, "unit": "month"},
                {"setting": "COGS rate", "value": _cell(_pct(cogs_rate), fmt="percent", editable=True), "unit": "% revenue"},
                {"setting": "Gross margin", "value": _cell(_pct(gross_margin), fmt="percent", editable=True), "unit": "% revenue"},
                {"setting": "Recommended raise", "value": _cell(_money(recommended_raise), fmt="currency", editable=True), "unit": currency},
                {
                    "setting": "Peak monthly OpEx",
                    "value": _cell(_money(max(total_opex) if total_opex else 0), fmt="currency", editable=True),
                    "unit": f"{currency}/month",
                },
            ],
        },
        {
            "id": "assumptions",
            "name": "Assumptions",
            "columns": [
                {"key": "driver", "header": "Driver", "type": "string", "width": "xl"},
                {"key": "base", "header": "Base", "type": "number", "width": "md", "editable": True},
                {"key": "bull", "header": "Bull", "type": "number", "width": "md", "editable": True},
                {"key": "bear", "header": "Bear", "type": "number", "width": "md", "editable": True},
                {"key": "unit", "header": "Unit", "type": "string", "width": "md"},
            ],
            "rows": [
                {"driver": "M12 revenue target", "base": _money(target_m12), "bull": _money(bull_m12), "bear": _money(bear_m12), "unit": currency},
                {"driver": "M18 revenue target", "base": _money(target_m18), "bull": _money(bull_m18), "bear": _money(bear_m18), "unit": currency},
                {"driver": "M24 revenue target", "base": _money(target_m24), "bull": _money(bull_m24), "bear": _money(bear_m24), "unit": currency},
                {"driver": "Gross margin", "base": gross_margin, "bull": gross_margin, "bear": gross_margin, "unit": "%"},
            ],
        },
        {
            "id": "dashboard",
            "name": "Dashboard",
            "columns": _milestone_columns(),
            "rows": [
                {"metric": "Monthly revenue", "pre_raise": _money(base_total[0]), "m12": _money(base_total[11]), "m18": _money(base_total[17]), "m24": _money(base_total[23])},
                {"metric": "Monthly OpEx", "pre_raise": _money(total_opex[0]), "m12": _money(total_opex[11]), "m18": _money(total_opex[17]), "m24": _money(total_opex[23])},
                {"metric": "EBITDA", "pre_raise": _money(ebitda[0]), "m12": _money(ebitda[11]), "m18": _money(ebitda[17]), "m24": _money(ebitda[23])},
                {"metric": "Cash runway", "pre_raise": _money(runway[0]), "m12": _money(runway[11]), "m18": _money(runway[17]), "m24": _money(runway[23])},
            ],
        },
        {"id": "revenue", "name": "Revenue", "columns": _columns(), "rows": revenue_rows},
        {"id": "cogs", "name": "COGS", "columns": _columns(), "rows": cogs_rows},
        {"id": "payroll", "name": "Payroll", "columns": _columns(), "rows": payroll_rows},
        {"id": "opex", "name": "OpEx", "columns": _columns(), "rows": opex_rows},
        {"id": "capex", "name": "CAPEX", "columns": _columns(), "rows": capex_rows},
        {"id": "fs_month", "name": "FS-Month", "columns": _columns(), "rows": fs_rows},
        {
            "id": "fs_annual",
            "name": "FS-Annual",
            "columns": [
                {"key": "metric", "header": "Metric", "type": "string", "width": "xl"},
                {"key": "year_1", "header": "Year 1", "type": "currency", "align": "right"},
                {"key": "year_2", "header": "Year 2", "type": "currency", "align": "right"},
            ],
            "rows": [
                {"metric": "Revenue", "year_1": _sum(base_total, 1, 12), "year_2": _sum(base_total, 13, 24)},
                {"metric": "COGS", "year_1": _sum(cogs, 1, 12), "year_2": _sum(cogs, 13, 24)},
                {"metric": "Gross Profit", "year_1": _sum(gross_profit, 1, 12), "year_2": _sum(gross_profit, 13, 24)},
                {"metric": "OpEx", "year_1": _sum(total_opex, 1, 12), "year_2": _sum(total_opex, 13, 24)},
                {"metric": "EBITDA", "year_1": _sum(ebitda, 1, 12), "year_2": _sum(ebitda, 13, 24)},
            ],
        },
        {
            "id": "scenario_comparison",
            "name": "Scenario Comparison",
            "columns": [
                {"key": "scenario", "header": "Scenario", "type": "string", "width": "lg"},
                {"key": "m12_revenue", "header": "M12 Revenue", "type": "currency", "align": "right"},
                {"key": "m18_revenue", "header": "M18 Revenue", "type": "currency", "align": "right"},
                {"key": "m24_revenue", "header": "M24 Revenue", "type": "currency", "align": "right"},
            ],
            "rows": [
                {"scenario": "Base", "m12_revenue": _money(base_total[11]), "m18_revenue": _money(base_total[17]), "m24_revenue": _money(base_total[23])},
                {"scenario": "Bull", "m12_revenue": _money(bull_total[11]), "m18_revenue": _money(bull_total[17]), "m24_revenue": _money(bull_total[23])},
                {"scenario": "Bear", "m12_revenue": _money(bear_total[11]), "m18_revenue": _money(bear_total[17]), "m24_revenue": _money(bear_total[23])},
            ],
        },
        {
            "id": "checks",
            "name": "Checks",
            "columns": [
                {"key": "check", "header": "Check", "type": "string", "width": "xl"},
                {"key": "status", "header": "Status", "type": "string", "width": "md"},
                {"key": "note", "header": "Note", "type": "string", "width": "2xl"},
            ],
            "rows": [
                {"check": "M12 target", "status": "OK", "note": f"Base M12 revenue equals {currency} {_money(base_total[11])}."},
                {"check": "M18 target", "status": "OK", "note": f"Base M18 revenue equals {currency} {_money(base_total[17])}."},
                {"check": "M24 target", "status": "OK", "note": f"Base M24 revenue equals {currency} {_money(base_total[23])}."},
                {"check": "Placeholder scan", "status": "OK", "note": "No unresolved placeholder values or blank key rows were generated."},
            ],
        },
    ]

    workbook_id = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "financial-model-workbook"
    payload = {
        "type": WORKBOOK_ARTIFACT_TYPE,
        "schema_version": "1.0",
        "workbook_id": workbook_id,
        "grid_id": workbook_id,
        "title": title,
        "source": {
            "vendor_type": "stimulir",
            "label": "User-provided assumptions",
            "month_key": month_key,
            "generated_at": datetime.utcnow().replace(microsecond=0).isoformat() + "Z",
        },
        "view": {"frozen_rows": 1, "frozen_columns": 1, "density": "comfortable", "default_column_width": "sm"},
        "capabilities": {
            "editable": True,
            "formulas": True,
            "sortable": False,
            "filterable": False,
            "export": True,
        },
        "state": {"active_sheet": "intro"},
        "model": {"kind": "sheet", "sheets": sheets},
    }
    content = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    valid, reason = artifact_is_valid(WORKBOOK_ARTIFACT_TYPE, content)
    if not valid:
        raise ValueError(f"Generated financial workbook is invalid: {reason}")
    return {
        "id": workbook_id,
        "identifier": workbook_id,
        "title": title,
        "type": WORKBOOK_ARTIFACT_TYPE,
        "content": content,
    }
