from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.finance_documents import FinanceDocument
from app.models.ledger import (
    EconomicEvent,
    EconomicEventMember,
    JournalEntry,
    JournalLine,
    JournalProposal,
    LedgerAccount,
    MatchProposal,
    SourceObject,
    TaxCode,
)
from app.services.memory_projector import enqueue_memory_projection


async def sync_finance_semantic_memory(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
) -> dict[str, int]:
    source_objects = list(
        (
            await db.execute(
                select(SourceObject).where(SourceObject.business_profile_id == business_profile_id)
            )
        ).scalars().all()
    )
    journal_proposals = list(
        (
            await db.execute(
                select(JournalProposal).where(JournalProposal.business_profile_id == business_profile_id)
            )
        ).scalars().all()
    )
    journal_entries = list(
        (
            await db.execute(
                select(JournalEntry).where(JournalEntry.business_profile_id == business_profile_id)
            )
        ).scalars().all()
    )
    finance_documents = list(
        (
            await db.execute(
                select(FinanceDocument).where(FinanceDocument.business_profile_id == business_profile_id)
            )
        ).scalars().all()
    )

    economic_events = list(
        (
            await db.execute(
                select(EconomicEvent).where(EconomicEvent.business_profile_id == business_profile_id)
            )
        ).scalars().all()
    )
    economic_event_members = list(
        (
            await db.execute(
                select(EconomicEventMember, EconomicEvent)
                .join(EconomicEvent, EconomicEventMember.economic_event_id == EconomicEvent.id)
                .where(EconomicEvent.business_profile_id == business_profile_id)
            )
        ).all()
    )
    match_proposals = list(
        (
            await db.execute(
                select(MatchProposal).where(MatchProposal.business_profile_id == business_profile_id)
            )
        ).scalars().all()
    )
    ledger_accounts = list(
        (
            await db.execute(
                select(LedgerAccount).where(LedgerAccount.business_profile_id == business_profile_id)
            )
        ).scalars().all()
    )
    tax_codes = list(
        (
            await db.execute(
                select(TaxCode).where(TaxCode.business_profile_id == business_profile_id)
            )
        ).scalars().all()
    )
    journal_lines = list(
        (
            await db.execute(
                select(JournalLine, JournalEntry)
                .join(JournalEntry, JournalLine.journal_entry_id == JournalEntry.id)
                .where(JournalEntry.business_profile_id == business_profile_id)
            )
        ).all()
    )

    counts = {
        "source_objects": 0, "journal_proposals": 0, "journal_entries": 0, "evidence_docs": 0,
        "economic_events": 0, "match_proposals": 0, "ledger_accounts": 0, "tax_codes": 0, "journal_lines": 0,
    }

    for source_object in source_objects:
        observed_at = _dt(source_object.observed_at) or datetime.utcnow()
        await enqueue_memory_projection(
            db,
            entity_type="source_object",
            entity_id=str(source_object.id),
            event_type="upsert",
            idempotency_key=f"source_object:{source_object.id}:{int(observed_at.timestamp())}",
            payload={
                "id": str(source_object.id),
                "business_profile_id": str(business_profile_id),
                "provider": _text(source_object.provider),
                "object_type": _text(source_object.object_type),
                "external_id": _text(source_object.external_id),
                "description": _text(source_object.description),
                "currency": _text(source_object.currency),
                "amount": source_object.amount,
                "tax_code_hint": _text(source_object.tax_code_hint),
                "payload_hash": _text(source_object.payload_hash),
                "observed_at": _iso(source_object.observed_at),
            },
            business_profile_id=business_profile_id,
        )
        counts["source_objects"] += 1

    for proposal in journal_proposals:
        updated_at = _dt(proposal.updated_at) or _dt(proposal.created_at) or datetime.utcnow()
        await enqueue_memory_projection(
            db,
            entity_type="journal_proposal",
            entity_id=str(proposal.id),
            event_type="upsert",
            idempotency_key=f"journal_proposal:{proposal.id}:{int(updated_at.timestamp())}",
            payload={
                "id": str(proposal.id),
                "business_profile_id": str(business_profile_id),
                "source_object_id": str(proposal.source_object_id) if proposal.source_object_id else None,
                "summary": _text(proposal.summary),
                "status": _text(proposal.status),
                "confidence_score": proposal.confidence_score,
                "currency": _text(proposal.currency),
                "gross_amount": proposal.gross_amount,
                "net_amount": proposal.net_amount,
                "tax_amount": proposal.tax_amount,
                "task_id": str(proposal.task_id) if proposal.task_id else None,
                "approved_at": _iso(proposal.approved_at),
                "rejected_at": _iso(proposal.rejected_at),
            },
            business_profile_id=business_profile_id,
        )
        counts["journal_proposals"] += 1

    for entry in journal_entries:
        posted_at = _dt(entry.posted_at) or _dt(entry.created_at) or datetime.utcnow()
        await enqueue_memory_projection(
            db,
            entity_type="journal_entry",
            entity_id=str(entry.id),
            event_type="upsert",
            idempotency_key=f"journal_entry:{entry.id}:{int(posted_at.timestamp())}",
            payload={
                "id": str(entry.id),
                "business_profile_id": str(business_profile_id),
                "proposal_id": str(entry.proposal_id) if entry.proposal_id else None,
                "source_event_id": str(entry.source_event_id) if entry.source_event_id else None,
                "reversal_of_id": str(entry.reversal_of_id) if entry.reversal_of_id else None,
                "status": _text(entry.status),
                "entry_date": entry.entry_date.isoformat() if entry.entry_date else None,
                "memo": _text(entry.memo),
                "currency": _text(entry.currency),
                "posted_at": _iso(entry.posted_at),
            },
            business_profile_id=business_profile_id,
        )
        counts["journal_entries"] += 1

    for document in finance_documents:
        created_at = _dt(document.created_at) or datetime.utcnow()
        await enqueue_memory_projection(
            db,
            entity_type="evidence_doc",
            entity_id=str(document.id),
            event_type="upsert",
            idempotency_key=f"evidence_doc:{document.id}:{int(created_at.timestamp())}",
            payload={
                "id": str(document.id),
                "business_profile_id": str(business_profile_id),
                "task_id": str(document.task_id) if document.task_id else None,
                "bucket": _text(document.bucket),
                "storage_key": _text(document.storage_key),
                "document_kind": _text(document.document_kind),
                "content_type": _text(document.content_type),
                "size_bytes": int(document.size_bytes or 0),
                "sha256": _text(document.sha256),
                "source": _text(document.source),
                "created_at": _iso(document.created_at),
            },
            business_profile_id=business_profile_id,
        )
        counts["evidence_docs"] += 1

    for event in economic_events:
        created_at = _dt(event.created_at) or datetime.utcnow()
        members = [
            {"source_object_id": str(m.source_object_id), "role": _text(m.role)}
            for m, _ in economic_event_members
            if m.economic_event_id == event.id
        ]
        await enqueue_memory_projection(
            db,
            entity_type="economic_event",
            entity_id=str(event.id),
            event_type="upsert",
            idempotency_key=f"economic_event:{event.id}:{int(created_at.timestamp())}",
            payload={
                "id": str(event.id),
                "business_profile_id": str(business_profile_id),
                "event_key": _text(event.event_key),
                "summary": _text(event.summary),
                "members": members,
                "created_at": _iso(event.created_at),
            },
            business_profile_id=business_profile_id,
        )
        counts["economic_events"] += 1

    for mp in match_proposals:
        updated_at = _dt(mp.updated_at) or _dt(mp.created_at) or datetime.utcnow()
        await enqueue_memory_projection(
            db,
            entity_type="match_proposal",
            entity_id=str(mp.id),
            event_type="upsert",
            idempotency_key=f"match_proposal:{mp.id}:{int(updated_at.timestamp())}",
            payload={
                "id": str(mp.id),
                "business_profile_id": str(business_profile_id),
                "left_source_object_id": str(mp.left_source_object_id),
                "right_source_object_id": str(mp.right_source_object_id),
                "status": _text(mp.status),
                "confidence": float(mp.confidence or 0.0),
                "method": _text(mp.method),
                "explanation": mp.explanation if isinstance(mp.explanation, dict) else {},
                "updated_at": _iso(mp.updated_at),
            },
            business_profile_id=business_profile_id,
        )
        counts["match_proposals"] += 1

    for account in ledger_accounts:
        updated_at = _dt(account.updated_at) or _dt(account.created_at) or datetime.utcnow()
        await enqueue_memory_projection(
            db,
            entity_type="ledger_account",
            entity_id=str(account.id),
            event_type="upsert",
            idempotency_key=f"ledger_account:{account.id}:{int(updated_at.timestamp())}",
            payload={
                "id": str(account.id),
                "business_profile_id": str(business_profile_id),
                "code": _text(account.code),
                "name": _text(account.name),
                "account_type": _text(account.account_type),
                "default_tax_code": _text(account.default_tax_code),
                "normal_balance": _text(account.normal_balance),
                "reporting_group": _text(account.reporting_group),
                "currency": _text(account.currency),
                "active": bool(account.active),
                "updated_at": _iso(account.updated_at),
            },
            business_profile_id=business_profile_id,
        )
        counts["ledger_accounts"] += 1

    for tc in tax_codes:
        updated_at = _dt(tc.updated_at) or _dt(tc.created_at) or datetime.utcnow()
        await enqueue_memory_projection(
            db,
            entity_type="tax_code",
            entity_id=str(tc.id),
            event_type="upsert",
            idempotency_key=f"tax_code:{tc.id}:{int(updated_at.timestamp())}",
            payload={
                "id": str(tc.id),
                "business_profile_id": str(business_profile_id),
                "code": _text(tc.code),
                "name": _text(tc.name),
                "regime": _text(tc.regime),
                "direction": _text(tc.direction),
                "rate": float(tc.rate or 0.0),
                "price_basis": _text(tc.price_basis),
                "treatment_kind": _text(tc.treatment_kind),
                "recoverability": float(tc.recoverability or 1.0),
                "active": bool(tc.active),
                "updated_at": _iso(tc.updated_at),
            },
            business_profile_id=business_profile_id,
        )
        counts["tax_codes"] += 1

    for line, entry in journal_lines:
        created_at = _dt(line.created_at) or datetime.utcnow()
        await enqueue_memory_projection(
            db,
            entity_type="journal_line",
            entity_id=str(line.id),
            event_type="upsert",
            idempotency_key=f"journal_line:{line.id}:{int(created_at.timestamp())}",
            payload={
                "id": str(line.id),
                "business_profile_id": str(business_profile_id),
                "journal_entry_id": str(line.journal_entry_id),
                "line_number": int(line.line_number or 1),
                "account_id": str(line.account_id),
                "description": _text(line.description),
                "debit": float(line.debit or 0.0),
                "credit": float(line.credit or 0.0),
                "currency": _text(line.currency),
                "tax_code_id": str(line.tax_code_id) if line.tax_code_id else None,
                "taxable_amount": float(line.taxable_amount) if line.taxable_amount is not None else None,
                "tax_amount": float(line.tax_amount) if line.tax_amount is not None else None,
                "is_tax_inclusive": bool(line.is_tax_inclusive),
                "created_at": _iso(line.created_at),
            },
            business_profile_id=business_profile_id,
        )
        counts["journal_lines"] += 1

    return counts


def _text(value: Any) -> str:
    return str(value or "")


def _dt(value: Any) -> datetime | None:
    return value if isinstance(value, datetime) else None


def _iso(value: Any) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else None
