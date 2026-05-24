"""Seed the ``usage_events`` table with realistic mock telemetry for local
chart-rendering tests — no real HybrIE SDK in the loop.

Lives at ``scripts/seed_mock_usage.py`` so it ships with the repo and is
runnable from the project root. Imports the backend's
``app.core.database.get_async_session`` to reuse the same engine + pool
config the API uses.

# Populate ~6,000 events over the last 30 days for a workspace, clearing any
# existing rows in that window first:
#
#   python scripts/seed_mock_usage.py \
#       --business-profile-id 987961b7-e901-40aa-b574-95dc87683330 \
#       --days 30 --events-per-day 200 --clear
#
# Tighter window for chart smoke-test:
#   python scripts/seed_mock_usage.py --business-profile-id ... --days 7 --events-per-day 50
#
# Pinning randomness for reproducible local fixtures:
#   python scripts/seed_mock_usage.py --business-profile-id ... --seed 42
#
# Operator: pick a workspace id from the local DB —
#   SELECT id FROM business_profiles WHERE name = '<your workspace name>';
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import math
import random
import statistics
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

# ── sys.path bootstrap ────────────────────────────────────────────────
# This script lives at <repo>/scripts/seed_mock_usage.py but needs to import
# ``app.core.database`` from the backend package. The existing scripts under
# ``backend/app/scripts/`` get this for free by being inside the package and
# being invoked with ``python -m app.scripts.X`` from ``backend/``. We don't
# have that luxury here, so we prepend ``<repo>/backend`` to sys.path before
# any ``app.*`` import. Real imports happen lazily inside the DB-using code
# path so ``--dry-run`` still works on a machine with no ``.env`` configured.
_REPO_ROOT = Path(__file__).resolve().parent.parent
_BACKEND_DIR = _REPO_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))


# ── logging ──────────────────────────────────────────────────────────
# All non-output text goes to stderr; ``print()`` is reserved for the final
# human-facing summary block.
logging.basicConfig(
    stream=sys.stderr,
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("seed_mock_usage")


# ── distributions (per task spec) ────────────────────────────────────
PROVIDER_WEIGHTS: dict[str, float] = {
    "openai": 0.30,
    "anthropic": 0.25,
    "google_gemini": 0.25,
    "mistral": 0.10,
    "aws_bedrock": 0.05,
    "azure_openai": 0.05,
}

MODELS_BY_PROVIDER: dict[str, list[str]] = {
    "openai": ["gpt-4o-mini", "gpt-4o", "gpt-4o-mini-realtime"],
    "anthropic": ["claude-haiku-4.5", "claude-sonnet-4.6"],
    "google_gemini": ["gemini-2.5-flash", "gemini-3.1-flash-live"],
    "mistral": ["mistral-medium-3.1", "mistral-small-3.2"],
    # P1 vendors — small representative model set, kept in the script so we
    # don't hit ``vendor_rates.json`` from the seed path.
    "aws_bedrock": ["bedrock-claude-haiku-4.5", "bedrock-mistral-medium-3.1"],
    "azure_openai": ["azure-gpt-4o-mini", "azure-gpt-4o"],
}

MODE_WEIGHTS: dict[str, float] = {"mi": 0.60, "byok": 0.35, "byoc": 0.05}

STATUS_WEIGHTS: dict[str, float] = {"success": 0.97, "error": 0.025, "timeout": 0.005}


# ── built-in rate card (USD per 1k tokens, then ×0.79 → GBP) ────────
# Kept self-contained per spec — do not import ``vendor_rates.json``.
# Values are reasonable approximations as of pricing doc §3; refresh on
# vendor card updates. Cached input is priced at ~10% of regular input,
# matching the typical OpenAI / Anthropic prompt-caching multiplier.
USD_TO_GBP = 0.79

# (input_usd_per_1k, output_usd_per_1k)
RATE_CARD: dict[str, tuple[float, float]] = {
    # OpenAI
    "gpt-4o-mini": (0.00015, 0.00060),
    "gpt-4o": (0.0025, 0.0100),
    "gpt-4o-mini-realtime": (0.0006, 0.0024),
    # Anthropic
    "claude-haiku-4.5": (0.0008, 0.0040),
    "claude-sonnet-4.6": (0.0030, 0.0150),
    # Google
    "gemini-2.5-flash": (0.000075, 0.00030),
    "gemini-3.1-flash-live": (0.00015, 0.00060),
    # Mistral
    "mistral-medium-3.1": (0.0027, 0.0081),
    "mistral-small-3.2": (0.0002, 0.0006),
    # AWS Bedrock (passthrough markup not modelled here)
    "bedrock-claude-haiku-4.5": (0.0008, 0.0040),
    "bedrock-mistral-medium-3.1": (0.0027, 0.0081),
    # Azure OpenAI
    "azure-gpt-4o-mini": (0.00015, 0.00060),
    "azure-gpt-4o": (0.0025, 0.0100),
}
_FALLBACK_RATE = (0.001, 0.003)  # neutral default if a model slips through


# ── diurnal hour weighting (UTC hours) ───────────────────────────────
# Weighted toward 09:00-18:00 working hours; mild shoulder around the work
# block; very low overnight. This is fine for "shape of a usage chart"
# without modelling timezones — most workspaces look like a sine wave.
_HOUR_WEIGHTS: list[float] = [
    0.20, 0.15, 0.15, 0.15, 0.15, 0.20,  # 00-05
    0.40, 0.80, 1.50, 3.00, 3.00, 3.00,  # 06-11
    3.00, 3.00, 3.00, 3.00, 3.00, 3.00,  # 12-17
    2.00, 1.50, 1.00, 0.60, 0.35, 0.25,  # 18-23
]


# ── parametrised dataclass for an event row ──────────────────────────
@dataclass(slots=True)
class MockEvent:
    ts: datetime
    provider: str
    model: str
    mode: str
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    cost_gbp: float
    latency_ms: int
    status: str
    request_id: str
    adapter_id: str | None
    adapter_coverage_pct: float | None
    route_decision: str | None


# ── helpers ──────────────────────────────────────────────────────────
def _weighted_pick(rng: random.Random, weights: dict[str, float]) -> str:
    """Sample a single key from a weights dict.

    ``random.choices`` accepts an iterable of weights so we keep the dict
    ordering deterministic via insertion order (Python 3.7+).
    """
    keys = list(weights.keys())
    pop = list(weights.values())
    return rng.choices(keys, weights=pop, k=1)[0]


def _lognormal_clamped(
    rng: random.Random,
    *,
    median: float,
    sigma: float,
    floor: float,
    ceil: float,
) -> float:
    """Lognormal sample with hard clamp.

    ``random.lognormvariate(mu, sigma)`` takes the underlying normal's
    location parameter, so ``mu = ln(median)`` produces a distribution
    whose median (not mean) is ``median``. That's fine for seed data — we
    don't need an exact mean, just a realistic shape.
    """
    value = rng.lognormvariate(math.log(median), sigma)
    return max(floor, min(ceil, value))


def _pick_timestamp(rng: random.Random, day_start: datetime) -> datetime:
    """Pick a within-day timestamp with diurnal weighting."""
    hour = rng.choices(range(24), weights=_HOUR_WEIGHTS, k=1)[0]
    minute = rng.randrange(60)
    second = rng.randrange(60)
    micro = rng.randrange(1_000_000)
    return day_start + timedelta(
        hours=hour, minutes=minute, seconds=second, microseconds=micro
    )


def _compute_cost_gbp(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int,
) -> float:
    """Per-1k token rate card, USD → GBP at a fixed conversion."""
    rate_in_usd, rate_out_usd = RATE_CARD.get(model, _FALLBACK_RATE)
    billable_input = max(0, input_tokens - cached_tokens)
    # Cached tokens billed at ~10% of input rate (vendor norm).
    input_usd = (billable_input * rate_in_usd / 1000.0) + (
        cached_tokens * rate_in_usd * 0.10 / 1000.0
    )
    output_usd = output_tokens * rate_out_usd / 1000.0
    return round((input_usd + output_usd) * USD_TO_GBP, 6)


def _adapter_coverage_for_day(day_offset_from_start: int, total_days: int) -> float:
    """Linear ramp 0 → ~12% over the window, matching pricing doc §5.3 shape.

    ``day_offset_from_start`` is 0 for the oldest day in the window and
    ``total_days - 1`` for today, so coverage grows with time.
    """
    if total_days <= 1:
        return 0.0
    # 12% at the most-recent day for a 90-day window; scale to whatever the
    # caller picked. month_1 → 0%, month_2 → ~8%, month_3 → ~12% per spec.
    progress = day_offset_from_start / (total_days - 1)
    return round(progress * 12.0, 2)


# ── generator ────────────────────────────────────────────────────────
def generate_events(
    *,
    rng: random.Random,
    business_profile_id: uuid.UUID,
    api_key_id: uuid.UUID | None,
    days: int,
    events_per_day: int,
    now: datetime,
) -> list[MockEvent]:
    """Generate the full event list in memory.

    Cheap enough for the order-of-magnitude sizes we expect
    (~10k events at worst) and lets us print accurate aggregates.
    """
    events: list[MockEvent] = []
    window_start_day = (now - timedelta(days=days - 1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    for day_offset in range(days):
        day_start = window_start_day + timedelta(days=day_offset)
        coverage_today = _adapter_coverage_for_day(day_offset, days)

        for _ in range(events_per_day):
            provider = _weighted_pick(rng, PROVIDER_WEIGHTS)
            model = rng.choice(MODELS_BY_PROVIDER[provider])
            mode = _weighted_pick(rng, MODE_WEIGHTS)

            input_tokens = int(
                _lognormal_clamped(
                    rng, median=2000.0, sigma=0.6, floor=50, ceil=50_000
                )
            )
            output_tokens = int(
                _lognormal_clamped(
                    rng, median=600.0, sigma=0.5, floor=10, ceil=10_000
                )
            )
            # ~15% of requests have a non-trivial cached chunk.
            if rng.random() < 0.15:
                cached_tokens = int(input_tokens * rng.uniform(0.10, 0.60))
            else:
                cached_tokens = 0

            latency = _lognormal_clamped(
                rng, median=850.0, sigma=0.5, floor=100, ceil=30_000
            )
            # 2% chance of a slow request (×4 latency, still capped).
            if rng.random() < 0.02:
                latency = min(30_000.0, latency * 4)
            latency_ms = int(latency)

            status = _weighted_pick(rng, STATUS_WEIGHTS)

            cost_gbp = _compute_cost_gbp(model, input_tokens, output_tokens, cached_tokens)

            # MI-only adapter telemetry.
            if mode == "mi":
                adapter_id = f"adapter-{model}"
                adapter_coverage_pct = coverage_today
                route_decision = "mi:adapter_hit" if coverage_today > 0 else "mi:cold"
            else:
                adapter_id = None
                adapter_coverage_pct = None
                route_decision = f"{mode}:direct"

            events.append(
                MockEvent(
                    ts=_pick_timestamp(rng, day_start),
                    provider=provider,
                    model=model,
                    mode=mode,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    cached_tokens=cached_tokens,
                    cost_gbp=cost_gbp,
                    latency_ms=latency_ms,
                    status=status,
                    request_id=str(uuid.uuid4()),
                    adapter_id=adapter_id,
                    adapter_coverage_pct=adapter_coverage_pct,
                    route_decision=route_decision,
                )
            )

    return events


# ── summary printing ─────────────────────────────────────────────────
def _print_summary(events: list[MockEvent], *, mode_label: str) -> None:
    total = len(events)
    print()
    print(f"  ── seed_mock_usage summary ({mode_label}) ──")
    print(f"  Total events           : {total:,}")

    if total == 0:
        return

    # Breakdown by provider × status.
    by_provider: dict[str, int] = {}
    by_status: dict[str, int] = {}
    by_mode: dict[str, int] = {}
    latencies: list[int] = []
    total_cost = 0.0
    for ev in events:
        by_provider[ev.provider] = by_provider.get(ev.provider, 0) + 1
        by_status[ev.status] = by_status.get(ev.status, 0) + 1
        by_mode[ev.mode] = by_mode.get(ev.mode, 0) + 1
        latencies.append(ev.latency_ms)
        total_cost += float(ev.cost_gbp)

    print("  By provider            :")
    for k, v in sorted(by_provider.items(), key=lambda kv: -kv[1]):
        print(f"    {k:<14} {v:>8,}  ({v / total * 100:5.1f}%)")

    print("  By mode                :")
    for k, v in sorted(by_mode.items(), key=lambda kv: -kv[1]):
        print(f"    {k:<14} {v:>8,}  ({v / total * 100:5.1f}%)")

    print("  By status              :")
    for k, v in sorted(by_status.items(), key=lambda kv: -kv[1]):
        print(f"    {k:<14} {v:>8,}  ({v / total * 100:5.1f}%)")

    sorted_lat = sorted(latencies)
    p50 = sorted_lat[int(len(sorted_lat) * 0.50)]
    p95 = sorted_lat[int(len(sorted_lat) * 0.95)]
    # Stdlib mean — cheap and matches statistics-module style.
    mean_lat = statistics.fmean(latencies)
    print(f"  Latency P50/P95/mean ms: {p50:,} / {p95:,} / {mean_lat:.0f}")
    print(f"  Total cost (GBP)       : £{total_cost:,.2f}")


# ── async DB plumbing ────────────────────────────────────────────────
# All ``app.*`` imports happen lazily inside this function so ``--dry-run``
# works on a machine without ``.env`` / DATABASE_URL set.
async def write_events(
    *,
    business_profile_id: uuid.UUID,
    api_key_id_override: uuid.UUID | None,
    events: list[MockEvent],
    clear_window: tuple[datetime, datetime] | None,
) -> int:
    """Write events to PostgreSQL. Returns number of rows inserted."""
    from sqlalchemy import delete, select

    from app.core.database import get_async_session
    from app.models.engineering_compute import ApiKey, UsageEvent

    inserted = 0
    async with get_async_session() as session:
        # 1) Optionally clear the same window first (idempotency switch).
        if clear_window is not None:
            window_start, window_end = clear_window
            result = await session.execute(
                delete(UsageEvent).where(
                    UsageEvent.business_profile_id == business_profile_id,
                    UsageEvent.ts >= window_start,
                    UsageEvent.ts <= window_end,
                )
            )
            logger.info(
                "cleared %d existing usage_events rows in window %s..%s",
                result.rowcount or 0,
                window_start.isoformat(),
                window_end.isoformat(),
            )

        # 2) Resolve api_key_id once: explicit override > newest non-revoked > NULL.
        resolved_key_id: uuid.UUID | None
        if api_key_id_override is not None:
            resolved_key_id = api_key_id_override
            logger.info("using provided --api-key-id %s", api_key_id_override)
        else:
            stmt = (
                select(ApiKey.id)
                .where(
                    ApiKey.business_profile_id == business_profile_id,
                    ApiKey.revoked_at.is_(None),
                )
                .order_by(ApiKey.created_at.desc())
                .limit(1)
            )
            row = (await session.execute(stmt)).scalar_one_or_none()
            if row is not None:
                resolved_key_id = row
                logger.info("auto-picked newest non-revoked api_key %s", row)
            else:
                resolved_key_id = None
                logger.info(
                    "no api_keys found for workspace; usage_events.api_key_id will be NULL"
                )

        # 3) Bulk-insert in batches of 500.
        BATCH_SIZE = 500
        batch: list[UsageEvent] = []
        for ev in events:
            batch.append(
                UsageEvent(
                    id=uuid.uuid4(),
                    business_profile_id=business_profile_id,
                    ts=ev.ts,
                    api_key_id=resolved_key_id,
                    provider=ev.provider,
                    model=ev.model,
                    mode=ev.mode,
                    input_tokens=ev.input_tokens,
                    output_tokens=ev.output_tokens,
                    cached_tokens=ev.cached_tokens,
                    minutes_voice=0,
                    cost_gbp=ev.cost_gbp,
                    latency_ms=ev.latency_ms,
                    status=ev.status,
                    route_decision=ev.route_decision,
                    adapter_id=ev.adapter_id,
                    adapter_coverage_pct=ev.adapter_coverage_pct,
                    request_id=ev.request_id,
                    extra_metadata={"source": "seed_mock_usage"},
                )
            )
            if len(batch) >= BATCH_SIZE:
                session.add_all(batch)
                await session.commit()
                inserted += len(batch)
                logger.info("inserted batch %d/%d", inserted, len(events))
                batch = []

        if batch:
            session.add_all(batch)
            await session.commit()
            inserted += len(batch)
            logger.info("inserted final batch %d/%d", inserted, len(events))

    return inserted


# ── CLI entrypoint ───────────────────────────────────────────────────
def _parse_args(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Populate usage_events with realistic mock telemetry for local "
            "chart-rendering tests — see scripts/seed_mock_usage.py docstring."
        ),
    )
    parser.add_argument(
        "--business-profile-id",
        required=True,
        type=str,
        help="UUID of the workspace to seed (required).",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=30,
        help="Number of days of history to generate (default: 30).",
    )
    parser.add_argument(
        "--events-per-day",
        type=int,
        default=200,
        help="Events generated per day (default: 200).",
    )
    parser.add_argument(
        "--api-key-id",
        type=str,
        default=None,
        help=(
            "Attach all events to this api_key. Defaults to the newest "
            "non-revoked api_key for the workspace; falls back to NULL."
        ),
    )
    parser.add_argument(
        "--clear",
        action="store_true",
        help=(
            "Delete existing usage_events for this workspace inside the same "
            "window before seeding. Use this to keep the script idempotent."
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the summary; do not write to the database.",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="Seed the PRNG for reproducible runs.",
    )
    return parser.parse_args(argv if argv is None else list(argv))


def _validate_uuid(raw: str, *, label: str) -> uuid.UUID:
    try:
        return uuid.UUID(raw)
    except (TypeError, ValueError) as exc:
        raise SystemExit(f"invalid --{label}: {raw!r} ({exc})") from exc


async def main_async(args: argparse.Namespace) -> int:
    business_profile_id = _validate_uuid(args.business_profile_id, label="business-profile-id")
    api_key_id_override = (
        _validate_uuid(args.api_key_id, label="api-key-id") if args.api_key_id else None
    )

    if args.days <= 0:
        raise SystemExit("--days must be > 0")
    if args.events_per_day <= 0:
        raise SystemExit("--events-per-day must be > 0")

    rng = random.Random(args.seed)
    now = datetime.now(timezone.utc)
    window_start = (now - timedelta(days=args.days - 1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    window_end = now

    logger.info(
        "generating ~%d events across %d days (workspace=%s, seed=%s)",
        args.days * args.events_per_day,
        args.days,
        business_profile_id,
        args.seed,
    )

    events = generate_events(
        rng=rng,
        business_profile_id=business_profile_id,
        api_key_id=api_key_id_override,
        days=args.days,
        events_per_day=args.events_per_day,
        now=now,
    )
    logger.info("generated %d events in memory", len(events))

    if args.dry_run:
        _print_summary(events, mode_label="dry-run")
        return 0

    clear_window = (window_start, window_end) if args.clear else None
    inserted = await write_events(
        business_profile_id=business_profile_id,
        api_key_id_override=api_key_id_override,
        events=events,
        clear_window=clear_window,
    )

    logger.info("inserted %d usage_events rows", inserted)
    _print_summary(events, mode_label="committed")
    return 0


def main(argv: Iterable[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        return asyncio.run(main_async(args))
    except SystemExit:
        raise
    except KeyboardInterrupt:
        logger.warning("interrupted; some batches may have committed already")
        return 130
    except Exception:  # noqa: BLE001
        logger.exception("seed_mock_usage failed")
        return 1


if __name__ == "__main__":
    sys.exit(main())
