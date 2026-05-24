"""Push unmetered HybrIE ``usage_events`` rows through Autumn billing.

This is the one-off operator CLI used to drain rows that the SDK-callback
ingest path failed to meter (Autumn outage, network blip, code bug, ...).
The "meter" step is the same helper the live ingest uses —
``app.services.hybrie_meter.track_hybrie_batch`` — so this script is
just a thin SQL + loop wrapper around it.

Lives at ``scripts/backfill_hybrie_meter.py`` so it ships with the repo
and matches the structure of ``scripts/seed_mock_usage.py`` (sys.path
bootstrap, deferred ``app.*`` imports, asyncio.run entry).

Examples
--------

  # Dry-run every unmetered row from the last 30 days (default).
  python scripts/backfill_hybrie_meter.py --dry-run

  # Backfill for a single workspace, last 14 days, batches of 500.
  python scripts/backfill_hybrie_meter.py \\
      --business-profile-id 987961b7-e901-40aa-b574-95dc87683330 \\
      --since 2026-05-07T00:00:00Z \\
      --limit 500

  # Per-event detail. Loud but useful for first run after an outage.
  python scripts/backfill_hybrie_meter.py --dry-run --verbose

The script exits 0 even when nothing was metered (idempotent — safe to
schedule as a cron/CI smoke run).
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

# ── sys.path bootstrap ────────────────────────────────────────────────
# Same trick as scripts/seed_mock_usage.py — script lives at
# <repo>/scripts/ but needs to import ``app.*`` from <repo>/backend.
_REPO_ROOT = Path(__file__).resolve().parent.parent
_BACKEND_DIR = _REPO_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))


# ── logging ──────────────────────────────────────────────────────────
# All progress goes to stderr; stdout is reserved for the final summary
# so the operator can pipe to grep/jq if needed.
logging.basicConfig(
    stream=sys.stderr,
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("backfill_hybrie_meter")


# ── aggregate result (mirrors MeterResult fields + a cost roll-up) ───
@dataclass(slots=True)
class WorkspaceSummary:
    business_profile_id: uuid.UUID
    attempted: int = 0
    metered: int = 0
    skipped_already_metered: int = 0
    skipped_invalid: int = 0
    failed: int = 0
    cost_pence: int = 0
    last_error: str | None = None


@dataclass(slots=True)
class RunSummary:
    workspaces: list[WorkspaceSummary] = field(default_factory=list)

    @property
    def total_attempted(self) -> int:
        return sum(w.attempted for w in self.workspaces)

    @property
    def total_metered(self) -> int:
        return sum(w.metered for w in self.workspaces)

    @property
    def total_skipped_already_metered(self) -> int:
        return sum(w.skipped_already_metered for w in self.workspaces)

    @property
    def total_failed(self) -> int:
        return sum(w.failed for w in self.workspaces)

    @property
    def total_cost_pence(self) -> int:
        return sum(w.cost_pence for w in self.workspaces)


# ── CLI argument parsing ─────────────────────────────────────────────
def _parse_args(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Backfill unmetered usage_events through Autumn billing. "
            "Idempotent — already-metered rows are skipped."
        ),
    )
    parser.add_argument(
        "--business-profile-id",
        type=str,
        default=None,
        help=(
            "UUID of a single workspace to backfill. If omitted, the "
            "script runs across every workspace that has unmetered rows "
            "in the window."
        ),
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=1000,
        help=(
            "Max events to process per workspace per run (default: 1000). "
            "Lets operators drain in small batches without overwhelming "
            "Autumn's per-second budget."
        ),
    )
    parser.add_argument(
        "--since",
        type=str,
        default=None,
        help=(
            "Process rows with ts >= this ISO-8601 timestamp. "
            "Default: 30 days ago. UTC if no tz suffix."
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "Read the unmetered rows, but do not call Autumn or write "
            "metered_at. Prints what would be metered and exits."
        ),
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print per-event outcomes (event id, mode, cost_pence).",
    )
    return parser.parse_args(argv if argv is None else list(argv))


def _validate_uuid(raw: str, *, label: str) -> uuid.UUID:
    try:
        return uuid.UUID(raw)
    except (TypeError, ValueError) as exc:
        raise SystemExit(f"invalid --{label}: {raw!r} ({exc})") from exc


def _parse_since(raw: str | None) -> datetime:
    """ISO-8601 parser. Returns 30 days ago when ``raw`` is None.

    Accepts 'Z' suffix (UTC) by replacing with '+00:00' before parsing —
    ``datetime.fromisoformat`` only accepts the offset form natively.
    """
    if raw is None:
        return datetime.now(timezone.utc) - timedelta(days=30)
    raw = raw.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise SystemExit(f"invalid --since: {raw!r} ({exc})") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


# ── DB queries ───────────────────────────────────────────────────────
async def _list_workspaces_with_unmetered_rows(
    session, *, since: datetime
) -> list[uuid.UUID]:
    """SELECT DISTINCT business_profile_id FROM usage_events
       WHERE metered_at IS NULL AND ts >= :since;

    Imported lazily so ``--help`` works on machines without ``.env`` set.
    """
    from sqlalchemy import select

    from app.models.engineering_compute import UsageEvent

    stmt = (
        select(UsageEvent.business_profile_id)
        .where(UsageEvent.metered_at.is_(None), UsageEvent.ts >= since)
        .distinct()
    )
    result = await session.execute(stmt)
    rows = result.scalars().all()
    return [bp for bp in rows if bp is not None]


async def _fetch_unmetered_events_for_workspace(
    session,
    *,
    business_profile_id: uuid.UUID,
    since: datetime,
    limit: int,
):
    """Pull up to ``limit`` rows ordered by ts ASC.

    ASC so the oldest unmetered rows go first — if Autumn rate-limits us
    mid-run, we make forward progress on the part of the window the
    customer is most likely to be reconciling.
    """
    from sqlalchemy import select

    from app.models.engineering_compute import UsageEvent

    stmt = (
        select(UsageEvent)
        .where(
            UsageEvent.business_profile_id == business_profile_id,
            UsageEvent.metered_at.is_(None),
            UsageEvent.ts >= since,
        )
        .order_by(UsageEvent.ts.asc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def _resolve_workspace_customer_data(session, *, business_profile_id: uuid.UUID):
    """Best-effort lookup of the workspace's display name + owner email so
    Autumn customer records auto-bootstrap with sensible values.

    Returns an empty dict if the workspace or its owner can't be resolved
    — the meter helper will still emit the per-feature track calls, just
    without the optional ``customer_data`` enrichment block.
    """
    from sqlalchemy import select

    from app.models.task import BusinessProfile
    from app.models.user import ProfileMember, User, UserRole
    from app.services import hybrie_meter

    bp_row = (
        await session.execute(
            select(BusinessProfile).where(BusinessProfile.id == business_profile_id)
        )
    ).scalar_one_or_none()
    if bp_row is None:
        return {}

    owner_email_row = (
        await session.execute(
            select(User.email)
            .join(ProfileMember, ProfileMember.user_id == User.id)
            .where(
                ProfileMember.profile_id == business_profile_id,
                ProfileMember.role == UserRole.OWNER.value,
            )
            .order_by(ProfileMember.joined_at.asc())
            .limit(1)
        )
    ).scalar_one_or_none()

    return hybrie_meter.build_customer_data(
        business_name=getattr(bp_row, "name", None),
        owner_email=owner_email_row,
    )


# ── per-workspace meter loop ─────────────────────────────────────────
def _cost_pence(event) -> int:
    """Read the cost_pence the helper would emit. Re-uses the same
    ``_gbp_to_pence`` so the summary matches what Autumn actually saw.
    """
    from app.services import hybrie_meter as _meter

    return _meter._gbp_to_pence(getattr(event, "cost_gbp", 0))


async def _process_workspace(
    session,
    *,
    business_profile_id: uuid.UUID,
    since: datetime,
    limit: int,
    dry_run: bool,
    verbose: bool,
) -> WorkspaceSummary:
    """Drain unmetered events for one workspace. Returns the summary
    so the operator can see per-workspace + roll-up counts.
    """
    from app.services import hybrie_meter

    summary = WorkspaceSummary(business_profile_id=business_profile_id)

    events = await _fetch_unmetered_events_for_workspace(
        session,
        business_profile_id=business_profile_id,
        since=since,
        limit=limit,
    )

    if not events:
        logger.info("workspace %s: no unmetered rows in window", business_profile_id)
        return summary

    logger.info(
        "workspace %s: %d unmetered rows queued (dry_run=%s)",
        business_profile_id,
        len(events),
        dry_run,
    )

    if verbose:
        for ev in events:
            logger.info(
                "  - event %s mode=%s cost_gbp=%s cost_pence=%s",
                ev.id,
                ev.mode,
                ev.cost_gbp,
                _cost_pence(ev),
            )

    if dry_run:
        # Tally what would have happened without touching Autumn / DB.
        summary.attempted = len(events)
        summary.metered = sum(1 for ev in events if ev.business_profile_id)
        summary.skipped_invalid = len(events) - summary.metered
        summary.cost_pence = sum(_cost_pence(ev) for ev in events)
        return summary

    customer_data = await _resolve_workspace_customer_data(
        session, business_profile_id=business_profile_id
    )

    result = await hybrie_meter.track_hybrie_batch(
        session,
        events,
        customer_data=customer_data or None,
    )

    # Successful rows are stamped in-place by track_hybrie_batch; cost
    # totals come from those same row objects.
    summary.attempted = result.attempted
    summary.metered = result.metered
    summary.skipped_already_metered = result.skipped_already_metered
    summary.skipped_invalid = result.skipped_invalid
    summary.failed = result.failed
    summary.last_error = result.last_error
    summary.cost_pence = sum(
        _cost_pence(ev)
        for ev in events
        if ev.metered_at is not None  # successful rows only
    )

    await session.commit()
    return summary


# ── orchestration ────────────────────────────────────────────────────
async def main_async(args: argparse.Namespace) -> int:
    since = _parse_since(args.since)
    target_bp = (
        _validate_uuid(args.business_profile_id, label="business-profile-id")
        if args.business_profile_id
        else None
    )

    if args.limit <= 0:
        raise SystemExit("--limit must be > 0")

    logger.info(
        "backfill_hybrie_meter starting since=%s target_workspace=%s limit=%d dry_run=%s",
        since.isoformat(),
        target_bp or "<all>",
        args.limit,
        args.dry_run,
    )

    # Lazy imports keep ``--help`` working without a configured ``.env``.
    from app.core.database import get_async_session

    run_summary = RunSummary()

    async with get_async_session() as session:
        if target_bp is None:
            workspace_ids = await _list_workspaces_with_unmetered_rows(
                session, since=since
            )
            logger.info("discovered %d workspaces with unmetered rows", len(workspace_ids))
        else:
            workspace_ids = [target_bp]

        for bp_id in workspace_ids:
            try:
                ws_summary = await _process_workspace(
                    session,
                    business_profile_id=bp_id,
                    since=since,
                    limit=args.limit,
                    dry_run=args.dry_run,
                    verbose=args.verbose,
                )
            except Exception as exc:  # noqa: BLE001
                # One workspace failing should not abort the rest of the
                # run. Log + record + carry on.
                logger.exception(
                    "workspace %s: backfill raised — continuing with next",
                    bp_id,
                )
                run_summary.workspaces.append(
                    WorkspaceSummary(
                        business_profile_id=bp_id,
                        failed=1,
                        last_error=str(exc),
                    )
                )
                continue
            run_summary.workspaces.append(ws_summary)

    _print_summary(run_summary, dry_run=args.dry_run)
    return 0


def _print_summary(run: RunSummary, *, dry_run: bool) -> None:
    """Final human-readable summary on stdout — pipeable to logs."""
    mode_label = "dry-run" if dry_run else "committed"
    print()
    print(f"  ── backfill_hybrie_meter summary ({mode_label}) ──")
    print(f"  Workspaces processed         : {len(run.workspaces):,}")
    print(f"  Total events attempted       : {run.total_attempted:,}")
    print(f"  Total metered                : {run.total_metered:,}")
    print(f"  Total skipped (already)      : {run.total_skipped_already_metered:,}")
    print(f"  Total failed                 : {run.total_failed:,}")
    print(f"  Total cost reported (pence)  : {run.total_cost_pence:,}")
    if not run.workspaces:
        return
    print("  Per-workspace breakdown:")
    for ws in run.workspaces:
        print(
            f"    {ws.business_profile_id} "
            f"attempted={ws.attempted} "
            f"metered={ws.metered} "
            f"skip_already={ws.skipped_already_metered} "
            f"failed={ws.failed} "
            f"cost_pence={ws.cost_pence}"
            + (f" last_error={ws.last_error}" if ws.last_error else "")
        )


def main(argv: Iterable[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        return asyncio.run(main_async(args))
    except SystemExit:
        raise
    except KeyboardInterrupt:
        logger.warning("interrupted; some workspaces may already have committed")
        return 130
    except Exception:  # noqa: BLE001
        logger.exception("backfill_hybrie_meter failed")
        return 1


if __name__ == "__main__":
    sys.exit(main())
