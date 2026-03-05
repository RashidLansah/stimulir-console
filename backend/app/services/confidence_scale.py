from __future__ import annotations

from typing import Any


def normalize_confidence_to_percent(value: Any) -> float:
    """
    Normalize confidence into 0-100 scale used by Task.confidence_score.

    Accepted inputs:
    - Fractional confidence (0-1)
    - Percentage confidence (0-100)
    - Numeric strings for either form
    """
    if value is None or isinstance(value, bool):
        return 0.0

    try:
        score = float(value)
    except (TypeError, ValueError):
        return 0.0

    if score < 0.0:
        return 0.0
    if score <= 1.0:
        return round(score * 100.0, 2)
    if score > 100.0:
        return 100.0
    return round(score, 2)

