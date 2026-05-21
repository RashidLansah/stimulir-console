"""UTC-bounded window math for MCP observability tools.

Reimplemented locally (rather than imported from :mod:`app.api.v1.billing`) so
the stdio MCP processes don't have to pull FastAPI / Autumn / PostHog into
memory at startup. The "month" calculation matches ``billing._current_month_window``.

Three windows are supported, all anchored at UTC midnight and returning a
half-open ``[start, end)`` interval (``end`` is exclusive):

- ``day``   — today (00:00 UTC) to tomorrow (00:00 UTC).
- ``week``  — exactly 7 days back from today's UTC midnight to today's UTC midnight.
- ``month`` — first day of the current calendar month (00:00 UTC) to the first day
  of the next calendar month (00:00 UTC).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal

WindowKey = Literal["day", "week", "month"]


def resolve_window(window: WindowKey, *, now: datetime | None = None) -> tuple[datetime, datetime]:
    """Return ``(period_start, period_end)`` for the named window.

    ``now`` is overridable for tests; it defaults to :func:`datetime.now` in UTC.
    If a naive datetime is supplied it is interpreted as UTC.
    """
    current = now if now is not None else datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)

    today_midnight = current.replace(hour=0, minute=0, second=0, microsecond=0)

    if window == "day":
        return today_midnight, today_midnight + timedelta(days=1)

    if window == "week":
        return today_midnight - timedelta(days=7), today_midnight

    if window == "month":
        start = today_midnight.replace(day=1)
        if start.month == 12:
            end = start.replace(year=start.year + 1, month=1)
        else:
            end = start.replace(month=start.month + 1)
        return start, end

    raise ValueError(f"Unsupported window: {window!r}")


__all__ = ["WindowKey", "resolve_window"]
