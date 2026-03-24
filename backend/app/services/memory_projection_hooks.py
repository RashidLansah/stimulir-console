"""
Event-driven memory projection hooks.

Call these after creating/updating finance entities in Postgres.
They enqueue projections to the outbox for delivery to hybrie-memory.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.memory_projector import enqueue_memory_projection


def _text(value: Any) -> str:
    return str(value or "")


def _iso(value: Any) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else None


async def project_source_object(db: AsyncSession, source_object: Any) -> None:
    observed_at = source_object.observed_at or datetime.utcnow()
    await enqueue_memory_projection(
        db,
        entity_type="source_object",
        entity_id=str(source_object.id),
        event_type="upsert",
        idempotency_key=f"source_object:{source_object.id}:{int(observed_at.timestamp())}",
        payload={
            "id": str(source_object.id),
            "business_profile_id": str(source_object.business_profile_id),
            "provider": _text(source_object.provider),
            "object_type": _text(source_object.object_type),
            "external_id": _text(source_object.external_id),
            "description": _text(source_object.description),
            "currency": _text(source_object.currency),
            "amount": source_object.amount,
            "observed_at": _iso(source_object.observed_at),
        },
        business_profile_id=source_object.business_profile_id,
    )


async def project_journal_proposal(db: AsyncSession, proposal: Any) -> None:
    updated_at = proposal.updated_at or proposal.created_at or datetime.utcnow()
    await enqueue_memory_projection(
        db,
        entity_type="journal_proposal",
        entity_id=str(proposal.id),
        event_type="upsert",
        idempotency_key=f"journal_proposal:{proposal.id}:{int(updated_at.timestamp())}",
        payload={
            "id": str(proposal.id),
            "business_profile_id": str(proposal.business_profile_id),
            "source_object_id": str(proposal.source_object_id) if proposal.source_object_id else None,
            "summary": _text(proposal.summary),
            "status": _text(proposal.status),
            "confidence_score": proposal.confidence_score,
        },
        business_profile_id=proposal.business_profile_id,
    )


async def project_journal_entry(db: AsyncSession, entry: Any, business_profile_id: UUID) -> None:
    posted_at = entry.posted_at or entry.created_at or datetime.utcnow()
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
            "status": _text(entry.status),
            "memo": _text(entry.memo),
            "posted_at": _iso(entry.posted_at),
        },
        business_profile_id=business_profile_id,
    )


async def project_journal_line(db: AsyncSession, line: Any, business_profile_id: UUID) -> None:
    created_at = line.created_at or datetime.utcnow()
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
            "account_id": str(line.account_id),
            "debit": float(line.debit or 0.0),
            "credit": float(line.credit or 0.0),
            "tax_code_id": str(line.tax_code_id) if line.tax_code_id else None,
        },
        business_profile_id=business_profile_id,
    )


async def project_ledger_account(db: AsyncSession, account: Any) -> None:
    updated_at = account.updated_at or account.created_at or datetime.utcnow()
    await enqueue_memory_projection(
        db,
        entity_type="ledger_account",
        entity_id=str(account.id),
        event_type="upsert",
        idempotency_key=f"ledger_account:{account.id}:{int(updated_at.timestamp())}",
        payload={
            "id": str(account.id),
            "business_profile_id": str(account.business_profile_id),
            "code": _text(account.code),
            "name": _text(account.name),
            "account_type": _text(account.account_type),
            "active": bool(account.active),
        },
        business_profile_id=account.business_profile_id,
    )


async def project_tax_code(db: AsyncSession, tax_code: Any) -> None:
    updated_at = tax_code.updated_at or tax_code.created_at or datetime.utcnow()
    await enqueue_memory_projection(
        db,
        entity_type="tax_code",
        entity_id=str(tax_code.id),
        event_type="upsert",
        idempotency_key=f"tax_code:{tax_code.id}:{int(updated_at.timestamp())}",
        payload={
            "id": str(tax_code.id),
            "business_profile_id": str(tax_code.business_profile_id),
            "code": _text(tax_code.code),
            "name": _text(tax_code.name),
            "rate": float(tax_code.rate or 0.0),
            "active": bool(tax_code.active),
        },
        business_profile_id=tax_code.business_profile_id,
    )
