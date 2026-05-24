"""HybrIE inference meter — reports usage_events to Autumn for billing.

Direct sibling of ``app.services.credit_meter`` and the
``tasks_per_agent`` track-feature pattern at
``backend/app/api/v1/tasks.py:683-696``.

Per-event reporting cadence: each ``usage_event`` row produces one
``track_feature`` call per ``FEATURE_IDS`` entry. Feature gating by
mode:

- ``mi``    → billable features (tokens + cost) + per-mode request counter
- ``byok``  → ``hybrie_byok_requests`` only; cost is paid direct by the
              customer to the vendor, so we don't bill cost here. Used
              for quota tracking against ``License.monthly_request_quota``
              and ``License.byok_overage_pct``.
- ``byoc``  → ``hybrie_byoc_requests`` only; same reasoning as BYOK.

Costs are emitted in **pence** (``int(round(cost_gbp * 100))``) because
Autumn's ``track_feature.value`` is an int. The model column stays in
GBP (``Numeric(12,6)``) so we don't lose precision in the DB.

Idempotency: each successful ``track_feature`` call for an event sets
``usage_events.metered_at``; the helper skips any row that already has
it set. Failed calls record ``metered_error_at`` so the backfill can
retry later. The ingest path is fire-and-forget — never blocks the
SDK callback request on Autumn availability.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.engineering_compute import UsageEvent
from app.services.autumn import AutumnError, autumn_service

logger = logging.getLogger(__name__)


# Autumn feature ids. The corresponding features must be defined in the
# Autumn dashboard (one-time operator action) before tracking will have
# any billing effect — ``track_feature`` accepts unknown feature ids
# silently otherwise.
FEATURE_INPUT_TOKENS = "hybrie_input_tokens"
FEATURE_OUTPUT_TOKENS = "hybrie_output_tokens"
FEATURE_CACHED_TOKENS = "hybrie_cached_tokens"
FEATURE_VOICE_MINUTES = "hybrie_voice_minutes"
FEATURE_COST_PENCE = "hybrie_cost_pence"  # billable: customer is billed in pence
FEATURE_REQUESTS_MI = "hybrie_mi_requests"
FEATURE_REQUESTS_BYOK = "hybrie_byok_requests"
FEATURE_REQUESTS_BYOC = "hybrie_byoc_requests"

# Public for tests so the shape is documented.
ALL_FEATURE_IDS = (
    FEATURE_INPUT_TOKENS,
    FEATURE_OUTPUT_TOKENS,
    FEATURE_CACHED_TOKENS,
    FEATURE_VOICE_MINUTES,
    FEATURE_COST_PENCE,
    FEATURE_REQUESTS_MI,
    FEATURE_REQUESTS_BYOK,
    FEATURE_REQUESTS_BYOC,
)


@dataclass(slots=True)
class MeterResult:
    """Aggregate outcome of metering a batch — useful for the backfill CLI."""

    attempted: int = 0
    metered: int = 0
    skipped_already_metered: int = 0
    skipped_invalid: int = 0
    failed: int = 0
    last_error: str | None = None


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _gbp_to_pence(value: Any) -> int:
    """Convert a GBP decimal/float to integer pence, clamped to >= 0."""
    if value is None:
        return 0
    try:
        as_float = float(value)
    except (TypeError, ValueError):
        return 0
    if as_float <= 0:
        return 0
    return int(round(as_float * 100))


def _int_value(value: Any) -> int:
    if value is None:
        return 0
    try:
        return max(int(value), 0)
    except (TypeError, ValueError):
        return 0


def _voice_minutes_thousandths(value: Any) -> int:
    """Encode voice minutes as integer thousandths (1 minute → 1000) so
    Autumn's int-only ``value`` field can represent sub-minute usage.
    """
    if value is None:
        return 0
    try:
        as_float = float(value)
    except (TypeError, ValueError):
        return 0
    if as_float <= 0:
        return 0
    return int(round(as_float * 1000))


def _emissions_for_event(event: UsageEvent) -> list[tuple[str, int]]:
    """Return the (feature_id, value) pairs to emit for one event.

    Returns an empty list for events that produce nothing billable (e.g.,
    a failed status with zero tokens — we still want to count them as a
    request, so we emit the per-mode requests counter).
    """
    mode = str(event.mode or "").strip().lower()
    emissions: list[tuple[str, int]] = []

    if mode == "mi":
        emissions.append((FEATURE_REQUESTS_MI, 1))
        emissions.append((FEATURE_INPUT_TOKENS, _int_value(event.input_tokens)))
        emissions.append((FEATURE_OUTPUT_TOKENS, _int_value(event.output_tokens)))
        emissions.append((FEATURE_CACHED_TOKENS, _int_value(event.cached_tokens)))
        emissions.append((FEATURE_VOICE_MINUTES, _voice_minutes_thousandths(event.minutes_voice)))
        emissions.append((FEATURE_COST_PENCE, _gbp_to_pence(event.cost_gbp)))
    elif mode == "byok":
        # No billable cost — customer pays vendor direct (pricing doc §3).
        # We track requests for License.monthly_request_quota +
        # byok_overage_pct enforcement.
        emissions.append((FEATURE_REQUESTS_BYOK, 1))
    elif mode == "byoc":
        # Same reasoning as BYOK — pays cloud vendor direct.
        emissions.append((FEATURE_REQUESTS_BYOC, 1))
    else:
        # Unknown mode — nothing to emit, but the row was inserted so the
        # caller can surface it in dashboards via direct DB queries.
        pass

    # Drop zero-value pairs to minimize Autumn API calls; Autumn's
    # ``/track`` is a no-op for value=0 either way, but skipping saves a
    # round-trip.
    return [(fid, val) for fid, val in emissions if val > 0]


def build_customer_data(
    *,
    business_name: str | None = None,
    owner_email: str | None = None,
) -> dict[str, str]:
    """Mirror of ``credit_meter.build_customer_data_from_user`` —
    optional fields passed to Autumn so the customer record carries
    human-readable name/email if it auto-bootstraps.
    """
    out: dict[str, str] = {}
    if isinstance(business_name, str) and business_name.strip():
        out["name"] = business_name.strip()
    if isinstance(owner_email, str) and owner_email.strip():
        out["email"] = owner_email.strip()
    return out


def _event_log_context(event: UsageEvent) -> dict[str, Any]:
    """Best-effort meter context; tests may pass partial event shims."""
    return {
        "workspace_id": getattr(event, "business_profile_id", None),
        "event_id": getattr(event, "id", None),
        "provider": getattr(event, "provider", None),
        "model": getattr(event, "model", None),
        "mode": getattr(event, "mode", None),
        "input_tokens": getattr(event, "input_tokens", None),
        "output_tokens": getattr(event, "output_tokens", None),
    }


async def track_hybrie_usage(
    event: UsageEvent,
    *,
    customer_data: Mapping[str, str] | None = None,
) -> bool:
    """Emit one event's feature set to Autumn.

    Returns ``True`` on full success (all emissions accepted),
    ``False`` on any failure. The caller is responsible for persisting
    ``metered_at`` / ``metered_error_at`` (this helper does not touch the
    DB — keeps it composable with the bulk path).

    Raises nothing; logs errors on Autumn failure.
    """
    if event.metered_at is not None:
        return False

    customer_id = str(event.business_profile_id or "").strip()
    if not customer_id:
        logger.warning("hybrie_meter: skipping event %s with no business_profile_id", event.id)
        return False

    emissions = _emissions_for_event(event)
    if not emissions:
        # Nothing billable + nothing to count → treat as a no-op success
        # so the row gets stamped and we never revisit it.
        return True

    for feature_id, value in emissions:
        payload: dict[str, Any] = {
            "customer_id": customer_id,
            "feature_id": feature_id,
            "value": value,
        }
        if customer_data:
            payload["customer_data"] = dict(customer_data)
        try:
            await autumn_service.track_feature(payload)
        except AutumnError as exc:
            context = _event_log_context(event)
            logger.error(
                "hybrie_meter: track_feature failed workspace_id=%s event_id=%s "
                "provider=%s model=%s mode=%s input_tokens=%s output_tokens=%s "
                "feature=%s value=%s: %s",
                context["workspace_id"],
                context["event_id"],
                context["provider"],
                context["model"],
                context["mode"],
                context["input_tokens"],
                context["output_tokens"],
                feature_id,
                value,
                exc.message,
            )
            return False
    return True


async def track_hybrie_batch(
    db: AsyncSession,
    events: Iterable[UsageEvent],
    *,
    customer_data: Mapping[str, str] | None = None,
) -> MeterResult:
    """Meter a batch of events. Sets ``metered_at`` for successes and
    ``metered_error_at`` for failures, all in one DB transaction.

    Caller is expected to ``commit()`` after this returns. Idempotent —
    already-metered events are skipped without an Autumn call.
    """
    result = MeterResult()
    now = _now_utc()

    succeeded_ids: list[UUID] = []
    failed_ids: list[UUID] = []

    for event in events:
        result.attempted += 1
        if event.metered_at is not None:
            result.skipped_already_metered += 1
            continue
        if event.business_profile_id is None:
            result.skipped_invalid += 1
            continue
        try:
            ok = await track_hybrie_usage(event, customer_data=customer_data)
        except Exception as exc:  # safety net — track_hybrie_usage should not raise
            context = _event_log_context(event)
            logger.exception(
                "hybrie_meter: unexpected error metering event_id=%s "
                "workspace_id=%s provider=%s model=%s mode=%s input_tokens=%s "
                "output_tokens=%s",
                context["event_id"],
                context["workspace_id"],
                context["provider"],
                context["model"],
                context["mode"],
                context["input_tokens"],
                context["output_tokens"],
            )
            result.failed += 1
            result.last_error = str(exc)
            failed_ids.append(event.id)
            continue

        if ok:
            result.metered += 1
            event.metered_at = now
            succeeded_ids.append(event.id)
        else:
            result.failed += 1
            event.metered_error_at = now
            failed_ids.append(event.id)

    # Persist the metered_at / metered_error_at stamps in bulk. The
    # individual event attribute assignments above also dirty the
    # session, so this is belt-and-braces — explicit UPDATEs are cheaper
    # than ORM dirty tracking on large batches.
    if succeeded_ids:
        await db.execute(
            update(UsageEvent)
            .where(UsageEvent.id.in_(succeeded_ids))
            .values(metered_at=now)
        )
    if failed_ids:
        await db.execute(
            update(UsageEvent)
            .where(UsageEvent.id.in_(failed_ids))
            .values(metered_error_at=now)
        )

    return result
