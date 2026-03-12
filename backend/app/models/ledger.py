from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID

from app.core.database import Base


class LedgerAccountType(str, enum.Enum):
    ASSET = "asset"
    LIABILITY = "liability"
    EQUITY = "equity"
    REVENUE = "revenue"
    CONTRA_REVENUE = "contra_revenue"
    COST_OF_SALES = "cost_of_sales"
    COGS = "cogs"
    EXPENSE = "expense"
    TAX = "tax"


class LedgerProposalStatus(str, enum.Enum):
    PENDING = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    POSTED = "posted"


class LedgerEntryStatus(str, enum.Enum):
    DRAFT = "draft"
    POSTED = "posted"
    REVERSED = "reversed"


class LedgerSyncStatus(str, enum.Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


class LedgerDriftStatus(str, enum.Enum):
    OPEN = "open"
    RESOLVED = "resolved"
    IGNORED = "ignored"


class TaxReturnStatus(str, enum.Enum):
    DRAFT = "draft"
    APPROVED = "approved"
    FILED = "filed"


class TaxPeriodStatus(str, enum.Enum):
    OPEN = "open"
    DRAFTED = "drafted"
    APPROVED = "approved"
    FILED = "filed"


class LedgerEvent(Base):
    __tablename__ = "ledger_events"
    __table_args__ = (
        UniqueConstraint(
            "business_profile_id",
            "idempotency_key",
            name="uq_ledger_event_bp_idempotency",
        ),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    provider = Column(String, nullable=False, index=True)
    provider_account_id = Column(String, nullable=True)
    source = Column(String, nullable=False)
    event_type = Column(String, nullable=False)
    subject = Column(String, nullable=True)
    occurred_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)
    raw_headers = Column(JSON, default=dict, nullable=False)
    payload = Column(JSON, default=dict, nullable=False)
    signature_verified = Column(Boolean, default=False, nullable=False)
    idempotency_key = Column(String, nullable=False)
    sha256 = Column(String, nullable=False)
    ingested_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)


class SourceStream(Base):
    __tablename__ = "source_streams"
    __table_args__ = (
        UniqueConstraint(
            "business_profile_id",
            "provider",
            "external_stream_id",
            "kind",
            name="uq_source_stream_bp_provider_stream_kind",
        ),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    provider = Column(String, nullable=False, index=True)
    external_stream_id = Column(String, nullable=False)
    kind = Column(String, nullable=False)
    status = Column(String, nullable=False, default="active")
    historical_import_after = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class SourceObject(Base):
    __tablename__ = "source_objects"
    __table_args__ = (
        UniqueConstraint(
            "business_profile_id",
            "provider",
            "object_type",
            "external_id",
            name="uq_source_object_bp_provider_type_external",
        ),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    source_stream_id = Column(UUID(as_uuid=True), ForeignKey("source_streams.id"), nullable=True)
    provider = Column(String, nullable=False, index=True)
    object_type = Column(String, nullable=False, index=True)
    external_id = Column(String, nullable=False)
    provider_updated_at = Column(DateTime, nullable=True, index=True)
    observed_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)
    description = Column(Text, nullable=True)
    currency = Column(String, nullable=True)
    amount = Column(Float, nullable=True)
    tax_amount = Column(Float, nullable=True)
    tax_code_hint = Column(String, nullable=True)
    payload_hash = Column(String, nullable=False)
    payload = Column(JSON, default=dict, nullable=False)


class EconomicEvent(Base):
    __tablename__ = "economic_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    event_key = Column(String, nullable=False, index=True)
    summary = Column(String, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class EconomicEventMember(Base):
    __tablename__ = "economic_event_members"
    __table_args__ = (
        UniqueConstraint(
            "economic_event_id",
            "source_object_id",
            name="uq_economic_event_member",
        ),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    economic_event_id = Column(UUID(as_uuid=True), ForeignKey("economic_events.id"), nullable=False, index=True)
    source_object_id = Column(UUID(as_uuid=True), ForeignKey("source_objects.id"), nullable=False, index=True)
    role = Column(String, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class LedgerAccount(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        UniqueConstraint("business_profile_id", "code", name="uq_ledger_account_bp_code"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    code = Column(String, nullable=False)
    name = Column(String, nullable=False)
    account_type = Column(String, nullable=False, index=True)
    default_tax_code = Column(String, nullable=True)
    normal_balance = Column(String, nullable=True)
    reporting_group = Column(String, nullable=True)
    conversation_tags = Column(JSON, default=list, nullable=False)
    external_mappings = Column(JSON, default=dict, nullable=False)
    currency = Column(String, nullable=True)
    active = Column(Boolean, nullable=False, default=True)
    metadata_ = Column("metadata", JSON, default=dict, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class ExternalAccountMapping(Base):
    __tablename__ = "external_account_mappings"
    __table_args__ = (
        UniqueConstraint(
            "business_profile_id",
            "provider",
            "external_account_id",
            name="uq_external_account_mapping_provider_external",
        ),
        UniqueConstraint(
            "business_profile_id",
            "provider",
            "account_id",
            name="uq_external_account_mapping_provider_account",
        ),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    provider = Column(String, nullable=False, index=True)
    account_id = Column(UUID(as_uuid=True), ForeignKey("accounts.id"), nullable=False, index=True)
    external_account_id = Column(String, nullable=False)
    external_code = Column(String, nullable=True)
    external_name = Column(String, nullable=True)
    metadata_ = Column("metadata", JSON, default=dict, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class FxRate(Base):
    __tablename__ = "fx_rates"
    __table_args__ = (
        UniqueConstraint(
            "business_profile_id",
            "rate_date",
            "base_currency",
            "quote_currency",
            name="uq_fx_rate_bp_date_pair",
        ),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    rate_date = Column(Date, nullable=False)
    base_currency = Column(String, nullable=False)
    quote_currency = Column(String, nullable=False)
    rate = Column(Float, nullable=False)
    source = Column(String, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class MatchProposal(Base):
    __tablename__ = "match_proposals"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    left_source_object_id = Column(UUID(as_uuid=True), ForeignKey("source_objects.id"), nullable=False, index=True)
    right_source_object_id = Column(UUID(as_uuid=True), ForeignKey("source_objects.id"), nullable=False, index=True)
    status = Column(String, nullable=False, default="proposed")
    confidence = Column(Float, nullable=False, default=0.0)
    method = Column(String, nullable=False, default="rules")
    explanation = Column(JSON, default=dict, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class JournalProposal(Base):
    __tablename__ = "journal_proposals"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    source_object_id = Column(UUID(as_uuid=True), ForeignKey("source_objects.id"), nullable=True, index=True)
    provider = Column(String, nullable=True, index=True)
    summary = Column(String, nullable=False)
    status = Column(String, nullable=False, default=LedgerProposalStatus.PENDING.value, index=True)
    confidence_score = Column(Float, nullable=False, default=0.0)
    currency = Column(String, nullable=True)
    gross_amount = Column(Float, nullable=True)
    net_amount = Column(Float, nullable=True)
    tax_amount = Column(Float, nullable=True)
    explanation = Column(JSON, default=dict, nullable=False)
    proposed_entry = Column(JSON, default=dict, nullable=False)
    task_id = Column(UUID(as_uuid=True), ForeignKey("tasks.id"), nullable=True, index=True)
    approved_by = Column(UUID(as_uuid=True), nullable=True)
    approved_at = Column(DateTime, nullable=True)
    rejected_by = Column(UUID(as_uuid=True), nullable=True)
    rejected_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class PostingBatch(Base):
    __tablename__ = "posting_batches"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    created_by = Column(UUID(as_uuid=True), nullable=True)
    source = Column(String, nullable=False, default="ledger")
    metadata_ = Column("metadata", JSON, default=dict, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class JournalEntry(Base):
    __tablename__ = "journal_entries"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    posting_batch_id = Column(UUID(as_uuid=True), ForeignKey("posting_batches.id"), nullable=True, index=True)
    source_event_id = Column(UUID(as_uuid=True), ForeignKey("ledger_events.id"), nullable=True, index=True)
    proposal_id = Column(UUID(as_uuid=True), ForeignKey("journal_proposals.id"), nullable=True, index=True)
    reversal_of_id = Column(UUID(as_uuid=True), ForeignKey("journal_entries.id"), nullable=True, index=True)
    status = Column(String, nullable=False, default=LedgerEntryStatus.POSTED.value, index=True)
    entry_date = Column(Date, nullable=False, index=True)
    memo = Column(Text, nullable=True)
    currency = Column(String, nullable=True)
    created_by = Column(UUID(as_uuid=True), nullable=True)
    posted_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)


class JournalLine(Base):
    __tablename__ = "journal_lines"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    journal_entry_id = Column(UUID(as_uuid=True), ForeignKey("journal_entries.id"), nullable=False, index=True)
    line_number = Column(Integer, nullable=False, default=1)
    account_id = Column(UUID(as_uuid=True), ForeignKey("accounts.id"), nullable=False, index=True)
    description = Column(Text, nullable=True)
    debit = Column(Float, nullable=False, default=0.0)
    credit = Column(Float, nullable=False, default=0.0)
    currency = Column(String, nullable=True)
    tax_code_id = Column(UUID(as_uuid=True), ForeignKey("tax_codes.id"), nullable=True, index=True)
    tax_rate_version_id = Column(UUID(as_uuid=True), ForeignKey("tax_rate_versions.id"), nullable=True, index=True)
    taxable_amount = Column(Float, nullable=True)
    tax_amount = Column(Float, nullable=True)
    is_tax_inclusive = Column(Boolean, nullable=False, default=False)
    metadata_ = Column("metadata", JSON, default=dict, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class ExternalSyncOp(Base):
    __tablename__ = "external_sync_ops"
    __table_args__ = (
        UniqueConstraint(
            "business_profile_id",
            "provider",
            "request_idempotency_key",
            name="uq_external_sync_op_bp_provider_idempotency",
        ),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    provider = Column(String, nullable=False, index=True)
    direction = Column(String, nullable=False, default="outbound")
    operation = Column(String, nullable=False)
    request_idempotency_key = Column(String, nullable=False)
    status = Column(String, nullable=False, default=LedgerSyncStatus.QUEUED.value, index=True)
    request_payload = Column(JSON, default=dict, nullable=False)
    response_payload = Column(JSON, default=dict, nullable=False)
    retry_at = Column(DateTime, nullable=True)
    last_error = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class LedgerDriftCheck(Base):
    __tablename__ = "ledger_drift_checks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    provider = Column(String, nullable=False, index=True)
    status = Column(String, nullable=False, default="queued")
    summary = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)


class LedgerDriftItem(Base):
    __tablename__ = "ledger_drift_items"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    provider = Column(String, nullable=False, index=True)
    status = Column(String, nullable=False, default=LedgerDriftStatus.OPEN.value, index=True)
    drift_check_id = Column(UUID(as_uuid=True), ForeignKey("ledger_drift_checks.id"), nullable=True, index=True)
    external_reference = Column(String, nullable=True)
    summary = Column(String, nullable=False)
    details = Column(JSON, default=dict, nullable=False)
    resolved_at = Column(DateTime, nullable=True)
    resolved_by = Column(UUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class AuditChain(Base):
    __tablename__ = "audit_chain"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    event_id = Column(UUID(as_uuid=True), ForeignKey("ledger_events.id"), nullable=True, index=True)
    journal_entry_id = Column(UUID(as_uuid=True), ForeignKey("journal_entries.id"), nullable=True, index=True)
    prev_hash = Column(String, nullable=True)
    hash = Column(String, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)


class TaxRegistration(Base):
    __tablename__ = "tax_registrations"
    __table_args__ = (
        UniqueConstraint(
            "business_profile_id",
            "regime",
            name="uq_tax_registration_bp_regime",
        ),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    regime = Column(String, nullable=False, default="uk_vat")
    registration_number = Column(String, nullable=True)
    filing_cadence = Column(String, nullable=False, default="quarterly")
    jurisdiction = Column(String, nullable=False, default="GB")
    effective_from = Column(Date, nullable=True)
    effective_to = Column(Date, nullable=True)
    active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class TaxCode(Base):
    __tablename__ = "tax_codes"
    __table_args__ = (
        UniqueConstraint("business_profile_id", "code", name="uq_tax_code_bp_code"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    code = Column(String, nullable=False)
    name = Column(String, nullable=False)
    regime = Column(String, nullable=False, default="uk_vat")
    direction = Column(String, nullable=False, default="both")
    rate = Column(Float, nullable=False, default=0.0)
    price_basis = Column(String, nullable=False, default="exclusive")
    treatment_kind = Column(String, nullable=False)
    box_mapping = Column(JSON, default=dict, nullable=False)
    allowed_account_types = Column(JSON, default=list, nullable=False)
    posting_components = Column(JSON, default=list, nullable=False)
    recoverability = Column(Float, nullable=False, default=1.0)
    review_required = Column(Boolean, nullable=False, default=False)
    active = Column(Boolean, nullable=False, default=True)
    metadata_ = Column("metadata", JSON, default=dict, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class TaxRateVersion(Base):
    __tablename__ = "tax_rate_versions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tax_code_id = Column(UUID(as_uuid=True), ForeignKey("tax_codes.id"), nullable=False, index=True)
    effective_from = Column(Date, nullable=False, index=True)
    effective_to = Column(Date, nullable=True)
    rate = Column(Float, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class ExternalTaxMapping(Base):
    __tablename__ = "external_tax_mappings"
    __table_args__ = (
        UniqueConstraint(
            "business_profile_id",
            "provider",
            "external_tax_id",
            name="uq_external_tax_mapping_provider_external",
        ),
        UniqueConstraint(
            "business_profile_id",
            "provider",
            "tax_code_id",
            name="uq_external_tax_mapping_provider_tax_code",
        ),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    provider = Column(String, nullable=False, index=True)
    tax_code_id = Column(UUID(as_uuid=True), ForeignKey("tax_codes.id"), nullable=False, index=True)
    external_tax_id = Column(String, nullable=False)
    external_code = Column(String, nullable=True)
    external_name = Column(String, nullable=True)
    external_rate = Column(Float, nullable=True)
    metadata_ = Column("metadata", JSON, default=dict, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class TaxPeriod(Base):
    __tablename__ = "tax_periods"
    __table_args__ = (
        UniqueConstraint(
            "business_profile_id",
            "regime",
            "start_date",
            "end_date",
            name="uq_tax_period_bp_regime_range",
        ),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    regime = Column(String, nullable=False, default="uk_vat")
    start_date = Column(Date, nullable=False, index=True)
    end_date = Column(Date, nullable=False, index=True)
    due_date = Column(Date, nullable=True)
    status = Column(String, nullable=False, default=TaxPeriodStatus.OPEN.value, index=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class TaxReturn(Base):
    __tablename__ = "tax_returns"
    __table_args__ = (
        UniqueConstraint(
            "business_profile_id",
            "tax_period_id",
            name="uq_tax_return_bp_period",
        ),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    tax_period_id = Column(UUID(as_uuid=True), ForeignKey("tax_periods.id"), nullable=False, index=True)
    status = Column(String, nullable=False, default=TaxReturnStatus.DRAFT.value, index=True)
    summary = Column(JSON, default=dict, nullable=False)
    variance = Column(JSON, default=dict, nullable=False)
    task_id = Column(UUID(as_uuid=True), ForeignKey("tasks.id"), nullable=True, index=True)
    approved_by = Column(UUID(as_uuid=True), nullable=True)
    approved_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class TaxReturnLine(Base):
    __tablename__ = "tax_return_lines"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tax_return_id = Column(UUID(as_uuid=True), ForeignKey("tax_returns.id"), nullable=False, index=True)
    box_code = Column(String, nullable=False, index=True)
    amount = Column(Float, nullable=False, default=0.0)
    breakdown = Column(JSON, default=dict, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class LedgerProjectionCursor(Base):
    __tablename__ = "ledger_projection_cursors"
    __table_args__ = (
        UniqueConstraint(
            "business_profile_id",
            "consumer",
            name="uq_ledger_projection_cursor_bp_consumer",
        ),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(UUID(as_uuid=True), ForeignKey("business_profiles.id"), nullable=False, index=True)
    consumer = Column(String, nullable=False)
    cursor = Column(String, nullable=True)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
