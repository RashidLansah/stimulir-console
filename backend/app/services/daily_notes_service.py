from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.autonomy import HeartbeatCheck, HeartbeatCheckStatus
from app.models.daily_memory import (
    DailyNote,
    DailyNoteEntry,
    DailyNoteFreshness,
    DailyNoteSeverity,
)
from app.models.ledger import JournalProposal, LedgerDriftItem, LedgerDriftStatus
from app.models.task import Task, TaskStatus
from app.core.config import settings
from app.services.memory_projector import enqueue_memory_projection
from app.services.memory_projection_dispatcher import emit_memory_projection_dispatch_event


@dataclass(frozen=True)
class FinanceDailyNoteSnapshot:
    pending_approvals: int
    stale_bookkeeping_tasks: int
    needs_context_tasks: int
    open_drift_items: int
    posted_today: int
    rejected_today: int
    heartbeat_alerts: int


@dataclass(frozen=True)
class FinanceDailyNoteEntryDraft:
    entry_type: str
    severity: str
    title: str
    body: str
    source_kind: str
    source_id: str
    recommended_action: str | None = None
    payload: dict[str, Any] | None = None


def build_finance_daily_note_summary(snapshot: FinanceDailyNoteSnapshot) -> str:
    parts: list[str] = []
    if snapshot.pending_approvals:
        parts.append(f"{snapshot.pending_approvals} approvals pending")
    if snapshot.stale_bookkeeping_tasks:
        parts.append(f"{snapshot.stale_bookkeeping_tasks} stale bookkeeping tasks")
    if snapshot.needs_context_tasks:
        parts.append(f"{snapshot.needs_context_tasks} needs-context items")
    if snapshot.open_drift_items:
        parts.append(f"{snapshot.open_drift_items} open drift issues")
    if snapshot.heartbeat_alerts:
        parts.append(f"{snapshot.heartbeat_alerts} active heartbeat alerts")
    if snapshot.posted_today:
        parts.append(f"{snapshot.posted_today} proposals posted today")
    if snapshot.rejected_today:
        parts.append(f"{snapshot.rejected_today} proposals rejected today")
    if not parts:
        return "Finance operations are clear today with no open blockers."
    return "; ".join(parts) + "."


def build_finance_daily_note_entries(snapshot: FinanceDailyNoteSnapshot) -> list[FinanceDailyNoteEntryDraft]:
    entries: list[FinanceDailyNoteEntryDraft] = []
    if snapshot.pending_approvals:
        entries.append(
            FinanceDailyNoteEntryDraft(
                entry_type="approval",
                severity=DailyNoteSeverity.ACTION_NEEDED.value,
                title="Pending approvals",
                body=f"{snapshot.pending_approvals} finance journal proposals are still awaiting approval.",
                source_kind="system",
                source_id="pending_approvals",
                recommended_action="review the approval queue",
                payload={"count": snapshot.pending_approvals},
            )
        )
    if snapshot.stale_bookkeeping_tasks:
        entries.append(
            FinanceDailyNoteEntryDraft(
                entry_type="task",
                severity=DailyNoteSeverity.WARN.value,
                title="Stale bookkeeping tasks",
                body=f"{snapshot.stale_bookkeeping_tasks} bookkeeping tasks look stale and may need retry or review.",
                source_kind="system",
                source_id="stale_bookkeeping",
                recommended_action="inspect long-running bookkeeping tasks",
                payload={"count": snapshot.stale_bookkeeping_tasks},
            )
        )
    if snapshot.needs_context_tasks:
        entries.append(
            FinanceDailyNoteEntryDraft(
                entry_type="task",
                severity=DailyNoteSeverity.WARN.value,
                title="Needs-context queue",
                body=f"{snapshot.needs_context_tasks} finance tasks are waiting on operator context before Stimulir can proceed.",
                source_kind="system",
                source_id="needs_context",
                recommended_action="resolve missing finance context",
                payload={"count": snapshot.needs_context_tasks},
            )
        )
    if snapshot.open_drift_items:
        entries.append(
            FinanceDailyNoteEntryDraft(
                entry_type="sync_issue",
                severity=DailyNoteSeverity.WARN.value,
                title="Ledger drift open",
                body=f"{snapshot.open_drift_items} ledger drift items remain unresolved.",
                source_kind="system",
                source_id="open_drift_items",
                recommended_action="review ledger drift before close",
                payload={"count": snapshot.open_drift_items},
            )
        )
    if snapshot.posted_today or snapshot.rejected_today:
        entries.append(
            FinanceDailyNoteEntryDraft(
                entry_type="journal_proposal",
                severity=DailyNoteSeverity.INFO.value,
                title="Proposal decisions today",
                body=(
                    f"{snapshot.posted_today} proposals posted and {snapshot.rejected_today} rejected today."
                ),
                source_kind="system",
                source_id="proposal_decisions_today",
                payload={"posted_today": snapshot.posted_today, "rejected_today": snapshot.rejected_today},
            )
        )
    if snapshot.heartbeat_alerts:
        entries.append(
            FinanceDailyNoteEntryDraft(
                entry_type="heartbeat",
                severity=DailyNoteSeverity.WARN.value,
                title="Heartbeat alerts",
                body=f"{snapshot.heartbeat_alerts} active finance heartbeat alerts require attention.",
                source_kind="system",
                source_id="heartbeat_alerts",
                recommended_action="review automated finance checks",
                payload={"count": snapshot.heartbeat_alerts},
            )
        )
    if not entries:
        entries.append(
            FinanceDailyNoteEntryDraft(
                entry_type="status",
                severity=DailyNoteSeverity.INFO.value,
                title="Clear runway",
                body="No finance blockers are currently visible for today.",
                source_kind="system",
                source_id="clear_runway",
                payload={},
            )
        )
    return entries


class DailyNotesService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def refresh_finance_daily_note(
        self,
        *,
        business_profile_id: UUID,
        note_date: date | None = None,
    ) -> DailyNote:
        resolved_date = note_date or date.today()
        snapshot = await self._load_finance_snapshot(business_profile_id=business_profile_id, note_date=resolved_date)
        summary = build_finance_daily_note_summary(snapshot)
        source_counts = {
            "pending_approvals": snapshot.pending_approvals,
            "stale_bookkeeping_tasks": snapshot.stale_bookkeeping_tasks,
            "needs_context_tasks": snapshot.needs_context_tasks,
            "open_drift_items": snapshot.open_drift_items,
            "posted_today": snapshot.posted_today,
            "rejected_today": snapshot.rejected_today,
            "heartbeat_alerts": snapshot.heartbeat_alerts,
        }

        note = (
            await self.db.execute(
                select(DailyNote).where(
                    DailyNote.business_profile_id == business_profile_id,
                    DailyNote.ops_domain == "finance",
                    DailyNote.note_date == resolved_date,
                )
            )
        ).scalar_one_or_none()

        if note is None:
            note = DailyNote(
                business_profile_id=business_profile_id,
                ops_domain="finance",
                note_date=resolved_date,
                title="Finance Daily Brief",
            )
            self.db.add(note)
            await self.db.flush()

        note.summary = summary
        note.freshness_status = DailyNoteFreshness.FRESH.value
        note.source_counts = source_counts
        note.updated_at = datetime.utcnow()
        updated_at = note.updated_at or datetime.utcnow()

        await self.db.execute(delete(DailyNoteEntry).where(DailyNoteEntry.daily_note_id == note.id))
        for draft in build_finance_daily_note_entries(snapshot):
            self.db.add(
                DailyNoteEntry(
                    daily_note_id=note.id,
                    business_profile_id=business_profile_id,
                    entry_type=draft.entry_type,
                    severity=draft.severity,
                    title=draft.title,
                    body=draft.body,
                    source_kind=draft.source_kind,
                    source_id=draft.source_id,
                    recommended_action=draft.recommended_action,
                    payload=draft.payload or {},
                )
            )

        await self.db.flush()
        await enqueue_memory_projection(
            self.db,
            entity_type="daily_note",
            entity_id=str(note.id),
            event_type="upsert",
            idempotency_key=f"daily_note:{note.id}:{int(updated_at.timestamp())}",
            payload={
                "id": str(note.id),
                "business_profile_id": str(business_profile_id),
                "ops_domain": note.ops_domain,
                "note_date": resolved_date.isoformat(),
                "summary": note.summary,
                "freshness_status": note.freshness_status,
                "source_counts": source_counts,
            },
            business_profile_id=business_profile_id,
        )
        await self.db.commit()
        if settings.CHOREO_ENABLED:
            try:
                await emit_memory_projection_dispatch_event(batch_size=10)
            except Exception:
                pass
        await self.db.refresh(note)
        return note

    async def _load_finance_snapshot(self, *, business_profile_id: UUID, note_date: date) -> FinanceDailyNoteSnapshot:
        start_at = datetime.combine(note_date, time.min)
        end_at = start_at + timedelta(days=1)
        stale_before = datetime.utcnow() - timedelta(hours=6)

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
        needs_context_tasks = await self._count(
            select(func.count()).select_from(Task).where(
                Task.business_profile_id == business_profile_id,
                Task.deleted_at.is_(None),
                Task.status == TaskStatus.NEEDS_CONTEXT.value,
            )
        )
        open_drift_items = await self._count(
            select(func.count()).select_from(LedgerDriftItem).where(
                LedgerDriftItem.business_profile_id == business_profile_id,
                LedgerDriftItem.status == LedgerDriftStatus.OPEN.value,
            )
        )
        posted_today = await self._count(
            select(func.count()).select_from(JournalProposal).where(
                JournalProposal.business_profile_id == business_profile_id,
                JournalProposal.status == "posted",
                JournalProposal.updated_at >= start_at,
                JournalProposal.updated_at < end_at,
            )
        )
        rejected_today = await self._count(
            select(func.count()).select_from(JournalProposal).where(
                JournalProposal.business_profile_id == business_profile_id,
                JournalProposal.status == "rejected",
                JournalProposal.updated_at >= start_at,
                JournalProposal.updated_at < end_at,
            )
        )
        heartbeat_alerts = await self._count(
            select(func.count()).select_from(HeartbeatCheck).where(
                HeartbeatCheck.business_profile_id == business_profile_id,
                HeartbeatCheck.created_at >= start_at,
                HeartbeatCheck.created_at < end_at,
                HeartbeatCheck.status.in_([
                    HeartbeatCheckStatus.WARN.value,
                    HeartbeatCheckStatus.ACTION_NEEDED.value,
                    HeartbeatCheckStatus.FAILED.value,
                ]),
            )
        )

        return FinanceDailyNoteSnapshot(
            pending_approvals=pending_approvals,
            stale_bookkeeping_tasks=stale_bookkeeping_tasks,
            needs_context_tasks=needs_context_tasks,
            open_drift_items=open_drift_items,
            posted_today=posted_today,
            rejected_today=rejected_today,
            heartbeat_alerts=heartbeat_alerts,
        )

    async def _count(self, stmt) -> int:
        return int((await self.db.execute(stmt)).scalar_one() or 0)
