"""Database cleanup script — run periodically to manage DB size and egress.

Usage:
    cd backend
    python -m app.scripts.db_cleanup          # Dry run (show what would be deleted)
    python -m app.scripts.db_cleanup --apply  # Actually delete
    python -m app.scripts.db_cleanup --apply --vacuum  # Delete + VACUUM ANALYZE

Designed to run as a cron job or post-deployment hook.
Safe for both dev and prod — respects FK constraints and uses retention windows.
"""

import asyncio
import argparse
import logging
from datetime import datetime

from app.core.database import AsyncSessionLocal, engine
from sqlalchemy import text

logger = logging.getLogger(__name__)

# Retention windows (days) per table category
RETENTION = {
    "query_invocations": 3,       # list_tasks, get_task, etc.
    "action_invocations": 30,     # approve, connect, etc.
    "debug_logs": 7,
    "notification_outbox": 7,
    "notification_delivery": 7,
    "durable_events": 14,
    "integration_audit": 14,
    "ingestion_runs": 14,
    "growth_workers": 14,
    "browser_contexts": 14,
    "analytics": 30,
    "soft_deleted_tasks": 30,
}

# Query-only capabilities that generate high-volume invocations
QUERY_CAPABILITIES = [
    "list_tasks", "get_task", "list_notifications", "get_notification_unread_count",
    "get_worker_status", "list_integrations", "list_finance_oauth_connections",
    "get_mail_oauth_status", "get_dashboard_summary", "list_business_profiles",
    "get_billing_status", "list_growth_signals", "get_growth_signal",
    "list_growth_leads", "get_growth_lead",
]


async def run_cleanup(apply: bool = False, vacuum: bool = False):
    """Run the full cleanup routine."""
    mode = "APPLY" if apply else "DRY RUN"
    print(f"\n{'='*60}")
    print(f"  DB Cleanup — {mode} — {datetime.utcnow().isoformat()}")
    print(f"{'='*60}\n")

    async with AsyncSessionLocal() as db:
        total_deleted = 0

        # Order matters for FK constraints
        cleanup_steps = [
            (
                "Query-only capability invocations",
                f"DELETE FROM capability_invocations "
                f"WHERE capability_key IN ({','.join(repr(k) for k in QUERY_CAPABILITIES)}) "
                f"AND created_at < NOW() - INTERVAL '{RETENTION['query_invocations']} days'",
            ),
            (
                "Old action invocations",
                f"DELETE FROM capability_invocations "
                f"WHERE capability_key NOT IN ({','.join(repr(k) for k in QUERY_CAPABILITIES)}) "
                f"AND created_at < NOW() - INTERVAL '{RETENTION['action_invocations']} days'",
            ),
            (
                "Agent debug logs",
                f"DELETE FROM agent_debug_logs WHERE created_at < NOW() - INTERVAL '{RETENTION['debug_logs']} days'",
            ),
            (
                "Notification delivery attempts",
                f"DELETE FROM notification_delivery_attempts WHERE created_at < NOW() - INTERVAL '{RETENTION['notification_delivery']} days'",
            ),
            (
                "Notification outbox",
                f"DELETE FROM notification_outbox WHERE created_at < NOW() - INTERVAL '{RETENTION['notification_outbox']} days'",
            ),
            (
                "Durable session events",
                f"DELETE FROM durable_session_events WHERE created_at < NOW() - INTERVAL '{RETENTION['durable_events']} days'",
            ),
            (
                "Integration audit logs",
                f"DELETE FROM integration_audit_logs WHERE created_at < NOW() - INTERVAL '{RETENTION['integration_audit']} days'",
            ),
            (
                "Ingestion runs",
                f"DELETE FROM ingestion_runs WHERE created_at < NOW() - INTERVAL '{RETENTION['ingestion_runs']} days'",
            ),
            (
                "Growth worker tasks",
                f"DELETE FROM growth_worker_tasks WHERE created_at < NOW() - INTERVAL '{RETENTION['growth_workers']} days'",
            ),
            (
                "Stored browser contexts",
                f"DELETE FROM stored_browser_contexts WHERE created_at < NOW() - INTERVAL '{RETENTION['browser_contexts']} days'",
            ),
            (
                "Analytics events",
                f"DELETE FROM stimulir_analytics WHERE created_at < NOW() - INTERVAL '{RETENTION['analytics']} days'",
            ),
            (
                "Soft-deleted tasks (hard delete)",
                f"DELETE FROM tasks WHERE deleted_at IS NOT NULL AND deleted_at < NOW() - INTERVAL '{RETENTION['soft_deleted_tasks']} days'",
            ),
        ]

        for label, sql in cleanup_steps:
            try:
                if apply:
                    r = await db.execute(text(sql))
                    count = r.rowcount
                    total_deleted += count
                    print(f"  ✓ {label}: {count:,} rows deleted")
                else:
                    # Count what would be deleted
                    count_sql = sql.replace("DELETE FROM", "SELECT COUNT(*) FROM", 1)
                    r = await db.execute(text(count_sql))
                    count = r.scalar() or 0
                    print(f"  ~ {label}: {count:,} rows would be deleted")
            except Exception as e:
                print(f"  ✗ {label}: {e}")

        if apply:
            await db.commit()
            print(f"\n  Total rows deleted: {total_deleted:,}")

    # VACUUM
    if apply and vacuum:
        print("\n  Running VACUUM ANALYZE...")
        async with engine.connect() as conn:
            await conn.execution_options(isolation_level="AUTOCOMMIT")
            await conn.execute(text("VACUUM ANALYZE"))
        print("  VACUUM ANALYZE complete")

    # Final stats
    async with AsyncSessionLocal() as db:
        r = await db.execute(text(
            "SELECT pg_size_pretty(pg_database_size(current_database()))"
        ))
        print(f"\n  Database size: {r.scalar()}")


def main():
    parser = argparse.ArgumentParser(description="Database cleanup")
    parser.add_argument("--apply", action="store_true", help="Actually delete rows (default is dry run)")
    parser.add_argument("--vacuum", action="store_true", help="Run VACUUM ANALYZE after cleanup")
    args = parser.parse_args()
    asyncio.run(run_cleanup(apply=args.apply, vacuum=args.vacuum))


if __name__ == "__main__":
    main()
