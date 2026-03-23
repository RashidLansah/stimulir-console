from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.autonomy import (
    AutonomyIntent,
    AutonomyIntentStatus,
    HeartbeatCheck,
    HeartbeatCheckStatus,
    HeartbeatRun,
    HeartbeatRunStatus,
    HeartbeatSeverity,
)
from app.models.daily_memory import KnowledgeSnapshot, KnowledgeSnapshotStatus
from app.models.ledger import JournalProposal, LedgerDriftItem, LedgerDriftStatus, SourceObject
from app.models.task import Task, TaskStatus
from app.core.config import settings
from app.services.daily_notes_service import DailyNotesService
from app.services.memory_projector import enqueue_memory_projection
from app.services.memory_projection_dispatcher import emit_memory_projection_dispatch_event

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FinanceHeartbeatSnapshot:
    pending_approvals: int
    stale_bookkeeping_tasks: int
    needs_context_queue: int
    stale_source_streams: int
    open_drift_items: int
    stale_knowledge_snapshots: int


@dataclass(frozen=True)
class FinanceHeartbeatCheckDraft:
    check_type: str
    status: str
    severity: str
    detail: str
    recommended_action: str | None = None
    payload: dict[str, Any] | None = None


def build_finance_heartbeat_checks(snapshot: FinanceHeartbeatSnapshot) -> list[FinanceHeartbeatCheckDraft]:
    checks: list[FinanceHeartbeatCheckDraft] = []
    checks.append(
        FinanceHeartbeatCheckDraft(
            check_type="pending_approvals",
            status=HeartbeatCheckStatus.ACTION_NEEDED.value if snapshot.pending_approvals else HeartbeatCheckStatus.OK.value,
            severity=HeartbeatSeverity.WARN.value if snapshot.pending_approvals else HeartbeatSeverity.INFO.value,
            detail=(
                f"{snapshot.pending_approvals} journal proposals await approval."
                if snapshot.pending_approvals
                else "No finance approvals are waiting."
            ),
            recommended_action="review the approval queue" if snapshot.pending_approvals else None,
            payload={"count": snapshot.pending_approvals},
        )
    )
    checks.append(
        FinanceHeartbeatCheckDraft(
            check_type="stale_bookkeeping_tasks",
            status=HeartbeatCheckStatus.WARN.value if snapshot.stale_bookkeeping_tasks else HeartbeatCheckStatus.OK.value,
            severity=HeartbeatSeverity.WARN.value if snapshot.stale_bookkeeping_tasks else HeartbeatSeverity.INFO.value,
            detail=(
                f"{snapshot.stale_bookkeeping_tasks} bookkeeping tasks look stale."
                if snapshot.stale_bookkeeping_tasks
                else "No stale bookkeeping tasks detected."
            ),
            recommended_action="inspect stale bookkeeping tasks" if snapshot.stale_bookkeeping_tasks else None,
            payload={"count": snapshot.stale_bookkeeping_tasks},
        )
    )
    checks.append(
        FinanceHeartbeatCheckDraft(
            check_type="needs_context_queue",
            status=HeartbeatCheckStatus.WARN.value if snapshot.needs_context_queue else HeartbeatCheckStatus.OK.value,
            severity=HeartbeatSeverity.WARN.value if snapshot.needs_context_queue else HeartbeatSeverity.INFO.value,
            detail=(
                f"{snapshot.needs_context_queue} finance tasks need operator context."
                if snapshot.needs_context_queue
                else "No finance tasks are blocked on missing context."
            ),
            recommended_action="resolve needs-context tasks" if snapshot.needs_context_queue else None,
            payload={"count": snapshot.needs_context_queue},
        )
    )
    checks.append(
        FinanceHeartbeatCheckDraft(
            check_type="source_freshness",
            status=HeartbeatCheckStatus.WARN.value if snapshot.stale_source_streams else HeartbeatCheckStatus.OK.value,
            severity=HeartbeatSeverity.WARN.value if snapshot.stale_source_streams else HeartbeatSeverity.INFO.value,
            detail=(
                f"{snapshot.stale_source_streams} finance source streams look stale."
                if snapshot.stale_source_streams
                else "Recent finance source objects are present."
            ),
            recommended_action="refresh finance ingestion" if snapshot.stale_source_streams else None,
            payload={"count": snapshot.stale_source_streams},
        )
    )
    checks.append(
        FinanceHeartbeatCheckDraft(
            check_type="sync_drift",
            status=HeartbeatCheckStatus.WARN.value if snapshot.open_drift_items else HeartbeatCheckStatus.OK.value,
            severity=HeartbeatSeverity.WARN.value if snapshot.open_drift_items else HeartbeatSeverity.INFO.value,
            detail=(
                f"{snapshot.open_drift_items} ledger drift items remain open."
                if snapshot.open_drift_items
                else "No open ledger drift issues detected."
            ),
            recommended_action="review ledger drift" if snapshot.open_drift_items else None,
            payload={"count": snapshot.open_drift_items},
        )
    )
    close_blockers = snapshot.pending_approvals + snapshot.stale_bookkeeping_tasks + snapshot.open_drift_items
    checks.append(
        FinanceHeartbeatCheckDraft(
            check_type="close_blockers",
            status=HeartbeatCheckStatus.ACTION_NEEDED.value if close_blockers else HeartbeatCheckStatus.OK.value,
            severity=HeartbeatSeverity.CRITICAL.value if close_blockers else HeartbeatSeverity.INFO.value,
            detail=(
                f"{close_blockers} finance blockers could delay close."
                if close_blockers
                else "No material close blockers are visible."
            ),
            recommended_action="clear finance blockers before close" if close_blockers else None,
            payload={"count": close_blockers},
        )
    )
    checks.append(
        FinanceHeartbeatCheckDraft(
            check_type="knowledge_freshness",
            status=HeartbeatCheckStatus.WARN.value if snapshot.stale_knowledge_snapshots else HeartbeatCheckStatus.OK.value,
            severity=HeartbeatSeverity.WARN.value if snapshot.stale_knowledge_snapshots else HeartbeatSeverity.INFO.value,
            detail=(
                "Finance knowledge snapshots look stale."
                if snapshot.stale_knowledge_snapshots
                else "Finance knowledge snapshots are fresh enough."
            ),
            recommended_action="run finance knowledge rebuild" if snapshot.stale_knowledge_snapshots else None,
            payload={"count": snapshot.stale_knowledge_snapshots},
        )
    )
    return checks


def build_finance_heartbeat_summary(checks: list[FinanceHeartbeatCheckDraft]) -> str:
    action_needed = [check for check in checks if check.status == HeartbeatCheckStatus.ACTION_NEEDED.value]
    warnings = [check for check in checks if check.status == HeartbeatCheckStatus.WARN.value]
    if not action_needed and not warnings:
        return "Finance Pulse is healthy with no active blockers."
    parts: list[str] = []
    if action_needed:
        parts.append(f"{len(action_needed)} action-needed checks")
    if warnings:
        parts.append(f"{len(warnings)} warning checks")
    return "Finance Pulse detected " + " and ".join(parts) + "."


class AutonomyHeartbeatService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def run_finance_heartbeat(self, *, business_profile_id: UUID, reason: str = "manual") -> HeartbeatRun:
        run = HeartbeatRun(
            business_profile_id=business_profile_id,
            ops_domain="finance",
            run_reason=reason,
            status=HeartbeatRunStatus.RUNNING.value,
        )
        self.db.add(run)
        await self.db.flush()

        started_at = datetime.utcnow()
        snapshot = await self._load_snapshot(business_profile_id=business_profile_id)
        drafts = build_finance_heartbeat_checks(snapshot)

        for draft in drafts:
            check = HeartbeatCheck(
                heartbeat_run_id=run.id,
                business_profile_id=business_profile_id,
                check_type=draft.check_type,
                status=draft.status,
                severity=draft.severity,
                detail=draft.detail,
                recommended_action=draft.recommended_action,
                payload=draft.payload or {},
            )
            self.db.add(check)
            await self.db.flush()
            check_created_at = check.created_at or datetime.utcnow()
            await enqueue_memory_projection(
                self.db,
                entity_type="heartbeat_check",
                entity_id=str(check.id),
                event_type="upsert",
                idempotency_key=f"heartbeat_check:{check.id}:{int(check_created_at.timestamp())}",
                payload={
                    "id": str(check.id),
                    "business_profile_id": str(business_profile_id),
                    "check_type": check.check_type,
                    "status": check.status,
                    "severity": check.severity,
                    "detail": check.detail,
                    "recommended_action": check.recommended_action,
                    "affected_entities": [],
                },
                business_profile_id=business_profile_id,
            )
            if draft.status in {HeartbeatCheckStatus.WARN.value, HeartbeatCheckStatus.ACTION_NEEDED.value}:
                intent = AutonomyIntent(
                    business_profile_id=business_profile_id,
                    source_check_id=check.id,
                    intent_type="surface_finance_issue",
                    status=AutonomyIntentStatus.OPEN.value,
                    summary=draft.detail,
                    payload={
                        "check_type": draft.check_type,
                        "recommended_action": draft.recommended_action,
                    },
                )
                self.db.add(intent)
                await self.db.flush()
                intent_created_at = intent.created_at or datetime.utcnow()
                await enqueue_memory_projection(
                    self.db,
                    entity_type="autonomy_intent",
                    entity_id=str(intent.id),
                    event_type="upsert",
                    idempotency_key=f"autonomy_intent:{intent.id}:{int(intent_created_at.timestamp())}",
                    payload={
                        "id": str(intent.id),
                        "business_profile_id": str(business_profile_id),
                        "intent_type": intent.intent_type,
                        "status": intent.status,
                        "summary": intent.summary,
                    },
                    business_profile_id=business_profile_id,
                )

        run.summary = build_finance_heartbeat_summary(drafts)
        run.status = HeartbeatRunStatus.COMPLETED.value
        run.completed_at = datetime.utcnow()
        run.duration_ms = int((run.completed_at - started_at).total_seconds() * 1000)
        await self.db.flush()
        await DailyNotesService(self.db).refresh_finance_daily_note(
            business_profile_id=business_profile_id,
            note_date=run.completed_at.date(),
        )
        await self.db.commit()
        if settings.CHOREO_ENABLED:
            try:
                await emit_memory_projection_dispatch_event(batch_size=10)
            except Exception:
                logger.debug("Failed to emit memory projection dispatch after finance pulse", exc_info=True)
        return run

    async def _load_snapshot(self, *, business_profile_id: UUID) -> FinanceHeartbeatSnapshot:
        stale_before = datetime.utcnow() - timedelta(hours=6)
        source_stale_before = datetime.utcnow() - timedelta(days=2)
        knowledge_stale_before = datetime.utcnow() - timedelta(days=1)

        pending_approvals = await self._count(
            select(func.count()).select_from(JournalProposal).where(
                JournalProposal.business_profile_id == business_profile_id,
                JournalProposal.status == "pending_approval",
            )
        )
        stale_bookkeeping_tasks = await self._count(
            select(func.count()).select_from(Task).where(
                Task.business_profile_id == business_profile_id,
                Task.deleted_at.is_(None),
                Task.status.in_([TaskStatus.BOOKKEEPING.value, TaskStatus.LEASED.value]),
                func.coalesce(Task.last_attempt_at, Task.leased_at, Task.created_at) < stale_before,
            )
        )
        needs_context_queue = await self._count(
            select(func.count()).select_from(Task).where(
                Task.business_profile_id == business_profile_id,
                Task.deleted_at.is_(None),
                Task.status == TaskStatus.NEEDS_CONTEXT.value,
            )
        )
        recent_source_objects = await self._count(
            select(func.count()).select_from(SourceObject).where(
                SourceObject.business_profile_id == business_profile_id,
                SourceObject.observed_at >= source_stale_before,
            )
        )
        open_drift_items = await self._count(
            select(func.count()).select_from(LedgerDriftItem).where(
                LedgerDriftItem.business_profile_id == business_profile_id,
                LedgerDriftItem.status == LedgerDriftStatus.OPEN.value,
            )
        )
        fresh_knowledge = await self._count(
            select(func.count()).select_from(KnowledgeSnapshot).where(
                KnowledgeSnapshot.business_profile_id == business_profile_id,
                KnowledgeSnapshot.status == KnowledgeSnapshotStatus.COMPLETED.value,
                KnowledgeSnapshot.created_at >= knowledge_stale_before,
            )
        )

        return FinanceHeartbeatSnapshot(
            pending_approvals=pending_approvals,
            stale_bookkeeping_tasks=stale_bookkeeping_tasks,
            needs_context_queue=needs_context_queue,
            stale_source_streams=0 if recent_source_objects else 1,
            open_drift_items=open_drift_items,
            stale_knowledge_snapshots=0 if fresh_knowledge else 1,
        )

    async def _count(self, stmt) -> int:
        return int((await self.db.execute(stmt)).scalar_one() or 0)
