"""Response quality scoring for chat completions.

Implements a 3-axis scoring system (relevance, factuality, helpfulness) with
both heuristic and LLM-based evaluation modes. Heuristic mode is used for
real-time scoring; LLM mode for async quality audits.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ResponseScore:
    """Quality score for a single chat response."""

    relevance: float = 0.0
    factuality: float = 0.0
    helpfulness: float = 0.0
    overall: float = 0.0
    method: str = "heuristic"  # "heuristic" or "llm"
    details: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.overall = round(
            self.relevance * 0.4
            + self.factuality * 0.35
            + self.helpfulness * 0.25,
            3,
        )


# ── Heuristic scoring (fast, no LLM call) ───────────────────────────────

_VAGUE_PATTERNS = re.compile(
    r"\b(it depends|generally speaking|in general|typically|usually|it varies)\b",
    re.IGNORECASE,
)
_UNCERTAINTY_PATTERNS = re.compile(
    r"\b(i'?m not sure|i don'?t know|i can'?t determine|unclear|uncertain)\b",
    re.IGNORECASE,
)
_ACTIONABLE_PATTERNS = re.compile(
    r"\b(you should|next step|recommend|action|consider|try|start by|first)\b",
    re.IGNORECASE,
)
_DATA_SIGNAL_PATTERNS = re.compile(
    r"(\d+%|\$[\d,]+|£[\d,]+|€[\d,]+|\d+\.\d+|\d{1,3}(,\d{3})+)",
)
_STRUCTURE_PATTERNS = re.compile(
    r"^(\s*[-*]\s|\s*\d+\.\s|#{1,3}\s|\|)", re.MULTILINE
)


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def score_heuristic(
    *,
    user_message: str,
    response: str,
    context_keys: list[str] | None = None,
    tool_calls_made: int = 0,
) -> ResponseScore:
    """Fast heuristic scoring without LLM calls.

    Args:
        user_message: The user's input message.
        response: The assistant's response text.
        context_keys: Keys of context sections that were available.
        tool_calls_made: Number of tool/capability calls during this turn.
    """
    if not response.strip():
        return ResponseScore(method="heuristic")

    user_tokens = set(user_message.lower().split())
    response_tokens = set(response.lower().split())
    response_lower = response.lower()

    # ── Relevance ────────────────────────────────────────────────────
    overlap = len(user_tokens & response_tokens) / max(len(user_tokens), 1)
    relevance = _clamp(overlap * 0.6 + 0.4)  # Base 0.4, up to 1.0

    # ── Factuality ───────────────────────────────────────────────────
    factuality = 0.35  # Base
    if _DATA_SIGNAL_PATTERNS.search(response):
        factuality += 0.15
    if tool_calls_made > 0:
        factuality += min(0.2, tool_calls_made * 0.1)
    if context_keys:
        factuality += min(0.15, len(context_keys) * 0.03)
    if _VAGUE_PATTERNS.search(response):
        factuality -= 0.1
    if _UNCERTAINTY_PATTERNS.search(response):
        factuality -= 0.15
    factuality = _clamp(factuality)

    # ── Helpfulness ──────────────────────────────────────────────────
    length = len(response)
    if length < 50:
        helpfulness = 0.2
    elif length < 200:
        helpfulness = 0.4
    elif length < 800:
        helpfulness = 0.6
    else:
        helpfulness = 0.7

    if _STRUCTURE_PATTERNS.search(response):
        helpfulness += 0.1
    if _ACTIONABLE_PATTERNS.search(response):
        helpfulness += 0.1
    if "don't know" in response_lower or "cannot" in response_lower:
        helpfulness -= 0.15
    helpfulness = _clamp(helpfulness)

    return ResponseScore(
        relevance=round(relevance, 3),
        factuality=round(factuality, 3),
        helpfulness=round(helpfulness, 3),
        method="heuristic",
        details={
            "keyword_overlap": round(overlap, 3),
            "tool_calls": tool_calls_made,
            "response_length": length,
            "has_data_signals": bool(_DATA_SIGNAL_PATTERNS.search(response)),
            "has_structure": bool(_STRUCTURE_PATTERNS.search(response)),
            "has_actionable": bool(_ACTIONABLE_PATTERNS.search(response)),
        },
    )


# ── LLM-as-judge scoring prompts ────────────────────────────────────────

RELEVANCE_JUDGE_PROMPT = """Score how directly the response answers the user's question.
1.0 = Directly answers the request with specific information
0.5 = Partially answers but misses important parts
0.0 = Deflects, dodges, or answers a different question

User question: {user_message}
Response: {response}

Score (0.0-1.0):"""

FACTUALITY_JUDGE_PROMPT = """Score how well the response is grounded in the provided context and tool output.
Penalize unsupported claims. Absence of evidence is not neutral.
1.0 = All claims supported by context
0.5 = Some claims supported, some unsupported
0.0 = Key claims unsupported or contradicted

Context available: {context_summary}
Tool outputs: {tool_outputs}
Response: {response}

Score (0.0-1.0):"""

HELPFULNESS_JUDGE_PROMPT = """Score how useful the response is for the user's actual request.
Penalize unverifiable, misleading, or confidently wrong responses.
1.0 = Resolves request clearly with useful next guidance
0.5 = Partially useful but missing key actionable information
0.0 = Unhelpful, misleading, or confidently wrong

User question: {user_message}
Response: {response}

Score (0.0-1.0):"""
