"""Strict response quality gate for chat/artifact outputs."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import re
from difflib import SequenceMatcher
from typing import Any, Dict, List, Mapping, Optional


class QualityFailureCode(str, Enum):
    CHAT_REQUIRED_MISSING = "chat_required_missing"
    STANCE_MISSING = "stance_missing"
    BUSINESS_STAKE_MISSING = "business_stake_missing"
    CONFIDENCE_REASON_MISSING = "confidence_reason_missing"
    NEXT_ACTION_MISSING = "next_action_missing"
    GENERIC_TEMPLATE_LANGUAGE = "generic_template_language"
    CHAT_ARTIFACT_DUPLICATION = "chat_artifact_duplication"
    ARTIFACT_CONTRACT_VIOLATION = "artifact_contract_violation"


@dataclass(frozen=True)
class QualityGateResult:
    passed: bool
    failures: List[QualityFailureCode]


class QualityGateError(RuntimeError):
    def __init__(self, failures: List[QualityFailureCode]):
        self.failures = failures
        super().__init__(
            "response_quality_gate_failed:" + ",".join(f.value for f in failures)
        )


_GENERIC_PHRASES = [
    r"\bbased on the (provided|information|data)\b",
    r"\bhere is (a|the) (summary|analysis|response)\b",
    r"\bin conclusion\b",
    r"\bas requested\b",
    r"\bi hope this helps\b",
]

_STANCE_PATTERNS = [
    r"\b(clear|at[- ]risk|blocked|ready|not ready|escalate|hold|ship|pause|go/no-go|recommend)\b",
    r"\b(my call|bottom line|stance|decision)\b",
    r"\b(done|complete(?:d)?|reconciled|on track|off track|blocked close|clear to close)\b",
    r"\b(?:all|overall)\b.{0,32}\b(pending|completed?|clear(?:\s+to\s+close)?|at[- ]risk|blocked)\b",
]

_STAKE_PATTERNS = [
    r"\b(cash|runway|revenue|margin|burn|budget|risk|exposure|deadline|sla|pipeline|conversion|customer impact)\b",
    r"[£$€]\s?\d",
    r"\b(?:usd|gbp|eur|cad|aud|jpy)\s?\d",
    r"\b(total|pending|unresolved)\s+(?:exposure|amount|value|risk)\b",
    r"\b\d+(?:\.\d+)?%\b",
]

_CONFIDENCE_REASON_PATTERNS = [
    r"\bconfidence\b.{0,80}\b(because|due to|based on|driven by|from)\b",
    r"\bconfidence\s*(?:reason|rationale)\b.{0,160}\b(match(?:ed|es)?|aligned|verified|sourc(?:e|ed)|evidence|anomal(?:y|ies)|variance|line|record|item|task|complete(?:ness)?|coverage|gap(?:s)?|missing\s+fields?)\b",
    r"\b(we|i)\s+have\s+\d+\s+(signals|records|matches|items)\b",
    r"\bconfidence\b.{0,120}\b(on|across)\b.{0,40}\b(line|lines|record|records|item|items|task|tasks|transaction|transactions|match(?:ed|es)?)\b",
    r"\bconfidence\b.{0,120}\b(no|zero|without)\b.{0,30}\b(anomal(?:y|ies)|variance|duplicate(?:s)?|error(?:s)?)\b",
    r"\bconfidence\b.{0,120}\b(?:\d{1,3}(?:\.\d+)?%|0\.\d{1,3})\b.{0,120}\b(match(?:ed|es)?|source|record|line|task|complete|coverage|anomal(?:y|ies)|variance|missing)\b",
    r"\bconfidence\s+(?:score|scores|range)\b.{0,80}\b(?:\d{1,3}(?:\.\d+)?%|0\.\d{1,3})\b",
]

_NEXT_ACTION_PATTERNS = [
    r"\bnext action\b",
    r"\bnext step\b",
    r"\b(i recommend|recommend|mark|archive|escalate|ship|open|review|run|close|assign|notify)\b",
]

_PLAIN_SECTION_HEADINGS = {
    "situation",
    "stance",
    "business stake",
    "confidence",
    "confidence reason",
    "next action",
    "next move",
    "decision",
    "bottom line",
}
_PLAIN_SECTION_LABEL_RE = re.compile(
    r"\b(situation|stance|business stake|confidence(?: reason)?|next action|next move|decision|bottom line)\b\s*:",
    flags=re.IGNORECASE,
)


def _normalize_text(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", value or "")
    text = re.sub(r"```[\s\S]*?```", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip().lower()


def _has_markdown_structure(value: str) -> bool:
    text = str(value or "")
    if not text.strip():
        return False

    if "**" in text or "__" in text:
        return True

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return False

    for line in lines:
        if line.startswith("#"):
            return True
        if re.match(r"^[-*]\s+\S+", line):
            return True
        if re.match(r"^\d+\.\s+\S+", line):
            return True
        if "|" in line and line.count("|") >= 2:
            return True
    return False


def _has_plain_section_structure(value: str) -> bool:
    text = str(value or "")
    if not text.strip():
        return False

    label_hits = {
        re.sub(r"\s+", " ", match.group(1).strip().lower())
        for match in _PLAIN_SECTION_LABEL_RE.finditer(text)
    }
    if len(label_hits) >= 2:
        return True

    heading_hits = 0
    for raw_line in text.splitlines():
        line = raw_line.strip().lower().rstrip(":")
        if not line:
            continue
        # Remove common markdown-ish prefix chars if model omitted proper markdown syntax.
        line = re.sub(r"^[>\-*#\d\.\)\s]+", "", line).strip()
        line = re.sub(r"\s+", " ", line)
        if line in _PLAIN_SECTION_HEADINGS:
            heading_hits += 1
        if heading_hits >= 2:
            return True
    return False


def _chat_artifact_duplicate(chat_text: str, artifact_content: str) -> bool:
    c = _normalize_text(chat_text)
    a = _normalize_text(artifact_content)
    if not c or not a:
        return False
    if len(c) < 80 or len(a) < 80:
        return False
    if c in a or a in c:
        return True
    ratio = SequenceMatcher(None, c, a).ratio()
    return ratio >= 0.82


def evaluate_quality(
    *,
    chat_text: str,
    artifact: Optional[Dict[str, Any]],
    artifact_required: bool,
    artifact_allowed: bool,
    enforce_required_signals: bool = True,
    structured_signals: Optional[Mapping[str, str]] = None,
) -> QualityGateResult:
    failures: List[QualityFailureCode] = []
    normalized_chat = _normalize_text(chat_text)
    artifact_content = str((artifact or {}).get("content") or "")
    normalized_artifact = _normalize_text(artifact_content)
    signal_text = normalized_chat
    if artifact_required and normalized_artifact:
        # In artifact-required flows, required signals can live in chat or the deliverable body.
        signal_text = f"{normalized_chat} {normalized_artifact}".strip()
    elif artifact and not normalized_chat and normalized_artifact:
        signal_text = normalized_artifact

    if artifact_required and not artifact:
        failures.append(QualityFailureCode.ARTIFACT_CONTRACT_VIOLATION)

    if artifact_required and not normalized_chat:
        failures.append(QualityFailureCode.CHAT_REQUIRED_MISSING)

    if artifact and not artifact_allowed:
        failures.append(QualityFailureCode.ARTIFACT_CONTRACT_VIOLATION)

    if artifact and not str(artifact.get("content") or "").strip():
        failures.append(QualityFailureCode.ARTIFACT_CONTRACT_VIOLATION)

    if enforce_required_signals:
        if structured_signals:
            stance = str(structured_signals.get("stance") or "").strip()
            business_stake = str(structured_signals.get("business_stake") or "").strip()
            confidence_reason = str(structured_signals.get("confidence_reason") or "").strip()
            next_action = str(structured_signals.get("next_action") or "").strip()

            if not stance:
                failures.append(QualityFailureCode.STANCE_MISSING)
            if not business_stake:
                failures.append(QualityFailureCode.BUSINESS_STAKE_MISSING)
            if not confidence_reason:
                failures.append(QualityFailureCode.CONFIDENCE_REASON_MISSING)
            if not next_action:
                failures.append(QualityFailureCode.NEXT_ACTION_MISSING)
        else:
            if not any(re.search(pattern, signal_text, flags=re.IGNORECASE) for pattern in _STANCE_PATTERNS):
                failures.append(QualityFailureCode.STANCE_MISSING)
            if not any(re.search(pattern, signal_text, flags=re.IGNORECASE) for pattern in _STAKE_PATTERNS):
                failures.append(QualityFailureCode.BUSINESS_STAKE_MISSING)
            if not any(re.search(pattern, signal_text, flags=re.IGNORECASE) for pattern in _CONFIDENCE_REASON_PATTERNS):
                failures.append(QualityFailureCode.CONFIDENCE_REASON_MISSING)
            if not any(re.search(pattern, signal_text, flags=re.IGNORECASE) for pattern in _NEXT_ACTION_PATTERNS):
                failures.append(QualityFailureCode.NEXT_ACTION_MISSING)

    # Style heuristics should only apply on substantive analysis turns.
    # Trivial/conversational turns intentionally skip strict signal enforcement and must
    # not be blocked by generic-template style checks.
    if enforce_required_signals:
        if any(re.search(pattern, normalized_chat, flags=re.IGNORECASE) for pattern in _GENERIC_PHRASES):
            failures.append(QualityFailureCode.GENERIC_TEMPLATE_LANGUAGE)
        elif (
            len(normalized_chat) >= 220
            and not _has_markdown_structure(chat_text)
            and not _has_plain_section_structure(chat_text)
        ):
            # Long plain blocks feel robotic and hard to scan in Context Studio.
            failures.append(QualityFailureCode.GENERIC_TEMPLATE_LANGUAGE)

    if artifact and _chat_artifact_duplicate(chat_text, str(artifact.get("content") or "")):
        failures.append(QualityFailureCode.CHAT_ARTIFACT_DUPLICATION)

    unique_failures = list(dict.fromkeys(failures))
    return QualityGateResult(passed=not unique_failures, failures=unique_failures)


def enforce_quality(
    *,
    chat_text: str,
    artifact: Optional[Dict[str, Any]],
    artifact_required: bool,
    artifact_allowed: bool,
    enforce_required_signals: bool = True,
    structured_signals: Optional[Mapping[str, str]] = None,
) -> QualityGateResult:
    result = evaluate_quality(
        chat_text=chat_text,
        artifact=artifact,
        artifact_required=artifact_required,
        artifact_allowed=artifact_allowed,
        enforce_required_signals=enforce_required_signals,
        structured_signals=structured_signals,
    )
    if not result.passed:
        raise QualityGateError(result.failures)
    return result
