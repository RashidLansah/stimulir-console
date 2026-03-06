import pytest
import httpx
from uuid import uuid4
from unittest.mock import AsyncMock

from app.services import finance_ingestion
from app.services.finance_ingestion import (
    _build_mail_invoice_details_candidate,
    _build_mail_planner_context,
    _extract_bucket_key_from_storage_url,
    _extract_date_hints_from_query_text,
    _extract_invoice_details,
    _build_ingestion_decision,
    _is_placeholder_reference_token,
    _match_accounting_invoice_rows,
    _resolve_mail_owner_user_id,
    _should_reuse_cached_ingestion_run,
    _should_skip_planner_query,
    _summarize_mail_provider_matches,
)


class _ScalarResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


class _FakeDb:
    def __init__(self, values):
        self._values = list(values)
        self.calls = 0

    async def execute(self, _query):
        idx = self.calls
        self.calls += 1
        value = self._values[idx] if idx < len(self._values) else None
        return _ScalarResult(value)


class _FakeConnection:
    def __init__(self, connection_id: str):
        self.connection_id = connection_id


def test_resolve_mail_owner_user_id_uses_accounting_context_trace_fallback():
    owner_user_id = str(uuid4())
    extracted = {
        "accounting_context": {
            "trace": {
                "source_connection_user_id": owner_user_id,
            }
        }
    }

    assert _resolve_mail_owner_user_id(extracted=extracted) == owner_user_id


def test_mail_summary_counts_url_attachments_and_detects_fx_signal():
    extracted = {
        "amount": "14.70",
        "currency": "GBP",
    }
    matches = [
        {
            "provider_message_id": "m-1",
            "subject": "Invoice from Supabase",
            "snippet": "Invoice amount USD 18.56 due now",
            "attachments": [
                {
                    "filename": "Invoice-MZDVRE-00014.pdf",
                    "url": "https://example.test/invoice.pdf",
                    "document_id": None,
                }
            ],
        }
    ]

    summary = _summarize_mail_provider_matches(
        extracted=extracted,
        provider="gmail",
        matches=matches,
    )

    assert summary["matches"] == 1
    assert summary["attachments"] == 1
    assert summary["relevant_matches"] == 1
    assert summary["relevant_attachments"] == 1
    assert len(summary["fx_instances"]) == 1
    assert summary["fx_instances"][0]["expected_currency"] == "GBP"
    assert summary["fx_instances"][0]["observed_currency"] == "USD"
    assert 18.56 in summary["candidate_amounts"]


def test_placeholder_reference_token_detection():
    assert _is_placeholder_reference_token("TEST-AB541670") is True
    assert _is_placeholder_reference_token("demo_123") is True
    assert _is_placeholder_reference_token("MZDVRE-00014") is False


def test_build_mail_planner_context_ignores_placeholder_reference():
    context = _build_mail_planner_context(
        {
            "vendor": "Anthropic, PBC",
            "reference": "TEST-REF-2",
            "description": "Claude.ai Max plan subscription",
        }
    )
    assert context["reference"] is None
    assert context["vendor"] == "Anthropic, PBC"


def test_should_skip_planner_query_rejects_placeholder_tokens():
    assert _should_skip_planner_query("TEST-AB541670 invoice after:2025/12/22 before:2025/12/28") is True
    assert _should_skip_planner_query("Anthropic invoice after:2025/12/22 before:2025/12/28") is False


def test_should_reuse_cached_ingestion_run_for_completed_status():
    assert _should_reuse_cached_ingestion_run("completed", {}) is True


def test_should_reuse_cached_ingestion_run_for_clean_no_match():
    assert _should_reuse_cached_ingestion_run("no_match", {"mail_infra_error": False}) is True


def test_should_not_reuse_cached_ingestion_run_when_no_match_had_mail_infra():
    assert _should_reuse_cached_ingestion_run("no_match", {"mail_infra_error": True}) is False
    assert _should_reuse_cached_ingestion_run("no_match", {"mail_infra_hard_error": True}) is False


def test_build_mail_invoice_details_candidate_extracts_invoice_number_from_attachment_filename():
    extracted = {
        "vendor_name": "Anthropic, PBC",
        "amount": "90.00",
        "currency": "GBP",
    }
    match = {
        "provider_message_id": "m-1",
        "subject": "Your receipt from Anthropic, PBC #2317-3913-2530",
        "snippet": "Thanks for your payment",
        "received_at": "1766625952000",
        "attachments": [
            {
                "filename": "Invoice-NOWKFMFY-0007.pdf",
                "content_type": "application/pdf",
            }
        ],
    }
    relevance = finance_ingestion._mail_match_relevance(
        extracted=extracted,
        provider="gmail",
        match=match,
    )

    details = _build_mail_invoice_details_candidate(
        extracted=extracted,
        match=match,
        relevance=relevance,
    )

    assert details["invoice_number"] == "NOWKFMFY-0007"
    assert details["vendor_name"] == "Anthropic, PBC"
    assert details["currency"] == "GBP"
    assert details["amount_found"] == 90.0
    assert isinstance(details.get("attachments"), list)


def test_mail_summary_uses_email_body_for_amount_and_relevance_without_attachment():
    extracted = {
        "vendor_name": "Apple",
        "amount": "49.99",
        "currency": "GBP",
    }
    matches = [
        {
            "provider_message_id": "m-body-1",
            "subject": "Invoice for Apple LinkedIn Premium",
            "snippet": "Your Apple invoice is available",
            "body_text": "Invoice amount GBP 49.99. Invoice number APL-INV-4999.",
            "attachments": [],
        }
    ]

    summary = _summarize_mail_provider_matches(
        extracted=extracted,
        provider="gmail",
        matches=matches,
    )

    assert summary["matches"] == 1
    assert summary["attachments"] == 0
    assert summary["relevant_matches"] == 1
    assert summary["relevant_attachments"] == 0
    assert 49.99 in summary["candidate_amounts"]


def test_mail_summary_allows_body_only_vendor_invoice_when_amount_not_present_in_text():
    extracted = {
        "vendor_name": "Apple",
        "amount": "49.99",
        "currency": "GBP",
    }
    matches = [
        {
            "provider_message_id": "m-body-2",
            "subject": "Apple invoice for LinkedIn Premium",
            "snippet": "Invoice generated and ready to view online.",
            "attachments": [],
        }
    ]

    summary = _summarize_mail_provider_matches(
        extracted=extracted,
        provider="gmail",
        matches=matches,
    )

    assert summary["matches"] == 1
    assert summary["attachments"] == 0
    assert summary["relevant_matches"] == 1
    assert summary["relevant_attachments"] == 0


def test_mail_message_evidence_pdf_renders_valid_pdf_header():
    pdf = finance_ingestion._mail_message_evidence_pdf(
        {
            "provider_message_id": "m-pdf",
            "subject": "Invoice for Apple",
            "snippet": "Invoice amount GBP 49.99",
            "body_text": "Invoice number APL-INV-4999",
        },
        provider="gmail",
        provider_message_id="m-pdf",
    )
    assert isinstance(pdf, bytes)
    assert pdf.startswith(b"%PDF-")


def test_build_mail_invoice_details_candidate_extracts_tax_fields_from_email_body():
    extracted = {
        "vendor_name": "Acme Ltd",
        "amount": "120.00",
        "currency": "GBP",
    }
    match = {
        "provider_message_id": "m-tax",
        "subject": "Invoice INV-120 from Acme",
        "snippet": "Please find your invoice",
        "body_text": (
            "Invoice number INV-120. VAT Number: GB123456789. "
            "Tax code: OUTPUT2. Tax amount GBP 20.00."
        ),
        "attachments": [],
    }
    relevance = finance_ingestion._mail_match_relevance(
        extracted=extracted,
        provider="gmail",
        match=match,
    )

    details = _build_mail_invoice_details_candidate(
        extracted=extracted,
        match=match,
        relevance=relevance,
    )

    assert details["tax"] == 20.0
    assert details["tax_code"] == "OUTPUT2"
    assert details["vat_number"] == "GB123456789"


def test_build_mail_invoice_details_candidate_does_not_reuse_stale_tax_fields_when_email_has_none():
    extracted = {
        "vendor_name": "Acme Ltd",
        "amount": "120.00",
        "currency": "GBP",
        "tax": 20.0,
        "tax_code": "OUTPUT2",
        "vat_number": "GB123456789",
    }
    match = {
        "provider_message_id": "m-no-tax",
        "subject": "Invoice INV-120 from Acme",
        "snippet": "Please find your invoice",
        "body_text": "Invoice number INV-120. Amount GBP 120.00.",
        "attachments": [],
    }
    relevance = finance_ingestion._mail_match_relevance(
        extracted=extracted,
        provider="gmail",
        match=match,
    )

    details = _build_mail_invoice_details_candidate(
        extracted=extracted,
        match=match,
        relevance=relevance,
    )

    assert "tax" not in details
    assert "tax_code" not in details
    assert "vat_number" not in details


def test_merge_invoice_details_with_mail_candidate_clears_stale_non_authoritative_fields():
    existing = {
        "invoice_number": "OLD-0001",
        "tax": 12.5,
        "tax_code": "OUTPUT",
        "vat_number": "GB000000",
        "account_code": "463",
        "category": "Software",
        "source": "accounting_sync",
    }
    candidate = {
        "invoice_number": "NEW-123",
        "vendor_name": "Supabase",
        "amount_found": 25.0,
        "currency": "USD",
        "source": "mail_match",
    }

    merged = finance_ingestion._merge_invoice_details_with_mail_candidate(existing, candidate)

    assert merged["invoice_number"] == "NEW-123"
    assert merged["vendor_name"] == "Supabase"
    assert merged["source"] == "mail_match"
    assert "tax" not in merged
    assert "tax_code" not in merged
    assert "vat_number" not in merged
    assert "account_code" not in merged
    assert "category" not in merged


def test_build_mail_invoice_details_candidate_extracts_due_on_from_email_body():
    extracted = {
        "vendor_name": "Acme Ltd",
        "amount": "120.00",
        "currency": "GBP",
    }
    match = {
        "provider_message_id": "m-due",
        "subject": "Invoice INV-120 from Acme",
        "snippet": "Please find your invoice",
        "body_text": "Invoice number INV-120. Due date: Dec 28, 2025.",
        "attachments": [],
    }
    relevance = finance_ingestion._mail_match_relevance(
        extracted=extracted,
        provider="gmail",
        match=match,
    )

    details = _build_mail_invoice_details_candidate(
        extracted=extracted,
        match=match,
        relevance=relevance,
    )

    assert details["due_on"] == "2025-12-28"


def test_build_mail_invoice_details_candidate_extracts_gst_number_from_email_text():
    extracted = {
        "vendor_name": "Supabase Pte. Ltd.",
        "amount": "25.00",
        "currency": "USD",
    }
    match = {
        "provider_message_id": "m-gst",
        "subject": "New invoice from Supabase Pte. Ltd. (#MZDVRE-00014)",
        "snippet": (
            "Invoice from Supabase Pte. Ltd.: $25.00 due Dec 28, 2025. "
            "Memo: All prices are GST inclusive Singapore GST No: 202005760H"
        ),
        "attachments": [],
    }
    relevance = finance_ingestion._mail_match_relevance(
        extracted=extracted,
        provider="gmail",
        match=match,
    )

    details = _build_mail_invoice_details_candidate(
        extracted=extracted,
        match=match,
        relevance=relevance,
    )

    assert details["vat_number"] == "202005760H"


def test_apply_accounting_context_sets_trace_statuses_in_result_meta():
    extracted: dict[str, object] = {}
    result_meta = {"accounting": {"provider": "xero", "matched": False, "invoice_matched": False}}
    ctx = {
        "provider": "xero",
        "matched": False,
        "invoice_matched": False,
        "account_code_catalog_count": 0,
        "tax_code_catalog_count": 0,
        "account_code_catalog_source": None,
        "tax_code_catalog_source": None,
        "account_code_catalog_error": None,
        "tax_code_catalog_error": None,
        "trace": {
            "account_code_catalog": "catalog_unavailable",
            "tax_code_catalog": "catalog_empty",
            "invoice": "invoice_empty",
            "invoice_count": 0,
            "invoice_error": None,
        },
    }

    finance_ingestion._apply_accounting_context(
        extracted=extracted,
        result_meta=result_meta,
        ctx=ctx,
        evidence_doc_ids=[],
    )

    accounting_meta = result_meta["accounting"]
    assert accounting_meta["account_code_catalog_status"] == "catalog_unavailable"
    assert accounting_meta["tax_code_catalog_status"] == "catalog_empty"
    assert accounting_meta["invoice_status"] == "invoice_empty"
    assert accounting_meta["trace"]["invoice_count"] == 0


@pytest.mark.asyncio
async def test_resolve_active_nango_connection_uses_preferred_connection_when_available():
    preferred_id = str(uuid4())
    db = _FakeDb([_FakeConnection(preferred_id)])

    result = await finance_ingestion._resolve_active_nango_connection_id(
        db,
        business_profile_id=str(uuid4()),
        provider="xero",
        preferred_connection_uuid=uuid4(),
    )

    assert result == preferred_id
    assert db.calls == 1


@pytest.mark.asyncio
async def test_resolve_active_nango_connection_skips_tool_accounting_id_without_fallback():
    db = _FakeDb([_FakeConnection("tool_accounting:xero"), _FakeConnection("nango-live-123")])

    result = await finance_ingestion._resolve_active_nango_connection_id(
        db,
        business_profile_id=str(uuid4()),
        provider="xero",
        preferred_connection_uuid=uuid4(),
    )

    assert result is None
    assert db.calls == 1


@pytest.mark.asyncio
async def test_nango_xero_rows_records_auth_state_when_xero_returns_authentication_unsuccessful(monkeypatch):
    class _FakeNangoService:
        async def get_xero_accounts(self, connection_id: str):
            raise RuntimeError("403 Forbidden AuthenticationUnsuccessful")

        async def get_xero_tax_rates(self, connection_id: str):
            raise RuntimeError("403 Forbidden AuthenticationUnsuccessful")

        async def get_xero_invoices(self, connection_id: str, page: int = 1):
            raise RuntimeError("403 Forbidden AuthenticationUnsuccessful")

        async def get_xero_authorized_tenants(self, connection_id: str):
            return {
                "configured_tenant_id": "tenant-123",
                "tenants": [],
            }

    monkeypatch.setattr(finance_ingestion, "nango_service", _FakeNangoService())

    account_rows, tax_rows, invoice_rows, diagnostics = await finance_ingestion._nango_xero_rows(
        connection_id="nango-connection-1"
    )

    assert account_rows == []
    assert tax_rows == []
    assert invoice_rows == []
    assert diagnostics["auth_state"] == "no_authorized_tenants"
    assert diagnostics["configured_tenant_id"] == "tenant-123"
    assert diagnostics["authorized_tenants_count"] == 0


def test_normalize_account_code_catalog_handles_xero_pascal_case_fields():
    rows = [
        {
            "Code": "400",
            "Name": "Sales",
            "Type": "REVENUE",
            "AccountID": "acc-400",
        }
    ]
    normalized = finance_ingestion._normalize_account_code_catalog(rows)
    assert len(normalized) == 1
    assert normalized[0]["code"] == "400"
    assert normalized[0]["name"] == "Sales"


def test_normalize_tax_code_catalog_handles_xero_pascal_case_fields():
    rows = [
        {
            "TaxType": "OUTPUT2",
            "Name": "20% VAT on Income",
            "DisplayTaxRate": "20.0",
            "TaxTypeID": "tax-output2",
        }
    ]
    normalized = finance_ingestion._normalize_tax_code_catalog(rows)
    assert len(normalized) == 1
    assert normalized[0]["code"] == "OUTPUT2"
    assert normalized[0]["name"] == "20% VAT on Income"
    assert normalized[0]["rate"] == 20.0


def test_ingestion_decision_skips_research_when_invoice_attachment_and_amount_match_present():
    result_meta = {
        "mail": {
            "providers": {
                "gmail": {
                    "matches": 2,
                    "attachments": 2,
                    "relevant_matches": 2,
                    "relevant_attachments": 2,
                    "amount_exact_matches": 1,
                    "amount_near_matches": 0,
                    "candidate_amounts": [25.0],
                    "fx_instances": [],
                }
            }
        },
        "accounting": {"matched": False},
        "doccli": {"found": False},
    }
    decision = _build_ingestion_decision(
        extracted={"amount": "25.00", "currency": "USD"},
        result_meta=result_meta,
        evidence_doc_ids=[],
    )

    assert decision["invoice_found"] is True
    assert decision["invoice_extracted"] is True
    assert decision["skip_research"] is True
    assert decision["confidence_score"] >= 0.75
    assert decision["aggregated_result"]["match_quality"] == "exact"
    assert decision["mail_attachments"] == 2


def test_ingestion_decision_marks_currency_adjusted_match_when_fx_candidates_exist():
    fx_instances = [
        {
            "provider": "gmail",
            "provider_message_id": "m-2",
            "subject": "Invoice from Vendor",
            "expected_currency": "GBP",
            "observed_currency": "USD",
            "expected_amount": 14.7,
            "observed_amount": 18.56,
            "relative_gap": 0.2626,
        }
    ]
    result_meta = {
        "mail": {
            "providers": {
                "gmail": {
                    "matches": 1,
                    "attachments": 1,
                    "relevant_matches": 1,
                    "relevant_attachments": 1,
                    "amount_exact_matches": 0,
                    "amount_near_matches": 0,
                    "candidate_amounts": [18.56],
                    "fx_instances": fx_instances,
                }
            }
        },
        "accounting": {"matched": False},
        "doccli": {"found": False},
    }
    decision = _build_ingestion_decision(
        extracted={"amount": "14.70", "currency": "GBP"},
        result_meta=result_meta,
        evidence_doc_ids=[],
    )

    assert decision["invoice_found"] is True
    assert decision["invoice_extracted"] is True
    assert decision["skip_research"] is True
    assert decision["confidence_score"] >= 0.6
    assert decision["aggregated_result"]["match_quality"] == "currency_adjusted"
    assert "currency_adjusted_match" in decision["aggregated_result"]["suggested_tags"]
    assert len(decision["fx_instances"]) == 1


def test_ingestion_decision_does_not_skip_research_for_near_only_signal():
    result_meta = {
        "mail": {
            "providers": {
                "gmail": {
                    "matches": 1,
                    "attachments": 1,
                    "relevant_matches": 1,
                    "relevant_attachments": 1,
                    "amount_exact_matches": 0,
                    "amount_near_matches": 1,
                    "candidate_amounts": [120.0],
                    "fx_instances": [],
                }
            }
        },
        "accounting": {"matched": False},
        "doccli": {"found": False},
    }
    decision = _build_ingestion_decision(
        extracted={"amount": "100.00", "currency": "USD"},
        result_meta=result_meta,
        evidence_doc_ids=[],
    )

    assert decision["invoice_found"] is True
    assert decision["invoice_extracted"] is True
    assert decision["skip_research"] is False


def test_mail_summary_drops_unrelated_attachment_only_matches():
    extracted = {
        "vendor_name": "Supabase",
        "amount": "25.00",
        "currency": "USD",
    }
    matches = [
        {
            "provider_message_id": "m-irrelevant",
            "subject": "Tenancy agreement signed",
            "snippet": "Please see attached lease addendum",
            "attachments": [{"filename": "lease-addendum.pdf"}],
        },
        {
            "provider_message_id": "m-relevant",
            "subject": "Invoice MZDVRE-00014 from Supabase",
            "snippet": "Amount due USD 25.00",
            "attachments": [{"filename": "Invoice-MZDVRE-00014.pdf"}],
        },
    ]

    summary = _summarize_mail_provider_matches(
        extracted=extracted,
        provider="gmail",
        matches=matches,
    )

    assert summary["matches"] == 2
    assert summary["attachments"] == 2
    assert summary["relevant_matches"] == 1
    assert summary["relevant_attachments"] == 1
    assert summary["amount_exact_matches"] == 1
    assert 25.0 in summary["candidate_amounts"]


def test_ingestion_decision_does_not_fallback_to_non_relevant_attachment_counts():
    result_meta = {
        "mail": {
            "providers": {
                "gmail": {
                    "matches": 3,
                    "attachments": 3,
                    "relevant_matches": 0,
                    "relevant_attachments": 0,
                    "amount_exact_matches": 0,
                    "amount_near_matches": 0,
                    "candidate_amounts": [],
                    "fx_instances": [],
                }
            }
        },
        "accounting": {"matched": False},
        "doccli": {"found": False},
    }
    decision = _build_ingestion_decision(
        extracted={"amount": "25.00", "currency": "USD"},
        result_meta=result_meta,
        evidence_doc_ids=[],
    )

    assert decision["mail_matches"] == 0
    assert decision["mail_attachments"] == 0
    assert decision["invoice_found"] is False
    assert decision["invoice_extracted"] is False


def test_mail_summary_excludes_invoice_like_pdf_without_corroboration_when_amount_present():
    extracted = {
        "amount": "18.56",
        "currency": "GBP",
    }
    matches = [
        {
            "provider_message_id": "m-1",
            "subject": "Supabase receipt",
            "snippet": "Thanks for your payment",
            "attachments": [{"filename": "Receipt-MZDVRE-00013.pdf"}],
        }
    ]

    summary = _summarize_mail_provider_matches(
        extracted=extracted,
        provider="gmail",
        matches=matches,
    )

    assert summary["matches"] == 1
    assert summary["attachments"] == 1
    assert summary["relevant_matches"] == 0
    assert summary["relevant_attachments"] == 0
    assert summary["amount_exact_matches"] == 0
    assert summary["amount_near_matches"] == 0


def test_mail_summary_keeps_vendor_invoice_pdf_when_amount_not_present_in_email_text():
    extracted = {
        "vendor_name": "Anthropic, PBC",
        "amount": "90.00",
        "currency": "GBP",
    }
    matches = [
        {
            "provider_message_id": "m-1",
            "subject": "Your receipt from Anthropic, PBC #2317-3913-2530",
            "snippet": "Your receipt from Anthropic, PBC",
            "attachments": [{"filename": "Invoice-NOWKFMFY-0007.pdf"}],
        }
    ]

    summary = _summarize_mail_provider_matches(
        extracted=extracted,
        provider="gmail",
        matches=matches,
    )

    assert summary["matches"] == 1
    assert summary["attachments"] == 1
    assert summary["relevant_matches"] == 1
    assert summary["relevant_attachments"] == 1
    assert summary["amount_exact_matches"] == 0
    assert summary["amount_near_matches"] == 0


def test_mail_summary_keeps_only_fx_correlated_invoice_when_multiple_vendor_invoices_present():
    extracted = {
        "vendor_name": "Supabase",
        "amount": "18.56",
        "currency": "GBP",
    }
    matches = [
        {
            "provider_message_id": "m-14",
            "subject": "New invoice from Supabase Pte. Ltd. (#MZDVRE-00014)",
            "snippet": "Invoice amount USD 25.00 due Dec 28, 2025",
            "attachments": [{"filename": "Invoice-MZDVRE-00014.pdf"}],
        },
        {
            "provider_message_id": "m-13",
            "subject": "Payment received for Supabase invoice (#MZDVRE-00013)",
            "snippet": "Invoice amount USD 13.73 paid",
            "attachments": [{"filename": "Invoice-MZDVRE-00013.pdf"}],
        },
        {
            "provider_message_id": "m-11",
            "subject": "Credit note issued for Supabase invoice (#MZDVRE-00011)",
            "snippet": "Invoice amount USD 49.81",
            "attachments": [{"filename": "Invoice-MZDVRE-00011.pdf"}],
        },
    ]

    summary = _summarize_mail_provider_matches(
        extracted=extracted,
        provider="gmail",
        matches=matches,
    )

    assert summary["matches"] == 3
    assert summary["attachments"] == 3
    assert summary["relevant_matches"] == 1
    assert summary["relevant_attachments"] == 1
    assert summary["amount_exact_matches"] == 0
    assert summary["amount_near_matches"] == 0
    assert summary["candidate_amounts"] == [25.0]
    assert len(summary["fx_instances"]) == 1


def test_ingestion_decision_requires_strong_signal_for_invoice_extracted():
    result_meta = {
        "mail": {
            "providers": {
                "gmail": {
                    "matches": 1,
                    "attachments": 2,
                    "relevant_matches": 1,
                    "relevant_attachments": 2,
                    "amount_exact_matches": 0,
                    "amount_near_matches": 0,
                    "candidate_amounts": [13.73, 49.81],
                    "fx_instances": [],
                }
            }
        },
        "accounting": {"matched": False},
        "doccli": {"found": False},
    }
    decision = _build_ingestion_decision(
        extracted={"amount": "18.56", "currency": "GBP"},
        result_meta=result_meta,
        evidence_doc_ids=[],
    )

    assert decision["invoice_found"] is True
    assert decision["invoice_extracted"] is False
    assert decision["skip_research"] is False


@pytest.mark.asyncio
async def test_mail_query_plan_includes_prompt_context_and_multiple_anchors(monkeypatch):
    class _FakePromptManager:
        def __init__(self, db):
            self.db = db

        async def load_and_render(self, *_args, **_kwargs):
            return "planner task prompt"

    async def _fake_assemble_prompt(*_args, **_kwargs):
        return "planner system prompt"

    class _FakeLLM:
        def is_configured(self):
            return True

        async def generate(self, **_kwargs):
            return {
                "success": True,
                "content": {
                    "queries": [
                        {"query": 'from:supabase "MZDVRE-00014" invoice', "reason": "vendor_reference"},
                        {"query": '"Supabase" invoice "25.00" "USD"', "reason": "amount_currency"},
                    ]
                },
                "model": "fake-model",
                "provider": "fake-provider",
            }

    monkeypatch.setattr(finance_ingestion, "PromptManager", _FakePromptManager)
    monkeypatch.setattr(finance_ingestion, "assemble_prompt", _fake_assemble_prompt)
    monkeypatch.setattr(finance_ingestion, "get_growth_llm", lambda: _FakeLLM())

    class _FakeSession:
        async def commit(self):
            return None

    fake_db = _FakeSession()

    planner_round = await finance_ingestion._build_mail_query_plan(
        fake_db,
        extracted={
            "vendor_name": "Supabase Pte. Ltd.",
            "reference": "MZDVRE-00014",
            "description": "Supabase monthly billing invoice",
            "amount": "25.00",
            "currency": "USD",
            "date": "2025-12-28",
        },
        task_summary="Bank transaction needs invoice evidence",
    )
    assert planner_round["ok"] is True
    plan = planner_round["plan"]
    assert str(plan["persona"]).startswith("forensic_invoice_retrieval")
    assert plan["mode"] == "managed_prompt_llm"
    assert "supabase" in str(plan["context"]).lower()
    assert isinstance(plan["queries"], list)
    assert len(plan["queries"]) >= 2
    queries = [q["query"].lower() for q in plan["queries"]]
    assert any("supabase" in q for q in queries)
    assert any("invoice" in q for q in queries)


def test_accounting_invoice_match_prefers_reference_amount_vendor_alignment():
    rows = [
        {
            "InvoiceID": "inv-a",
            "InvoiceNumber": "MZDVRE-00014",
            "Reference": "SUB-2025-12",
            "Total": 18.56,
            "CurrencyCode": "USD",
            "Date": "2025-12-27",
            "DueDate": "2025-12-30",
            "TotalTax": 3.12,
            "Status": "AUTHORISED",
            "Contact": {"Name": "Supabase, Inc.", "TaxNumber": "VAT-GB-12345"},
            "LineItems": [
                {
                    "Description": "Supabase Pro Plan",
                    "AccountCode": "400",
                    "TaxAmount": 3.12,
                }
            ],
        },
        {
            "InvoiceID": "inv-b",
            "InvoiceNumber": "OTHER-001",
            "Total": 180.56,
            "CurrencyCode": "USD",
            "Date": "2025-12-01",
            "Status": "DRAFT",
            "Contact": {"Name": "Different Vendor"},
        },
    ]
    extracted = {
        "reference": "MZDVRE-00014",
        "amount": "18.56",
        "currency": "USD",
        "date": "2025-12-28",
        "vendor_name": "Supabase",
    }

    match = _match_accounting_invoice_rows(
        rows=rows,
        extracted=extracted,
        provider="xero",
    )

    assert match["matched"] is True
    assert match["best_match"]["invoice_id"] == "inv-a"
    assert match["best_match"]["invoice_number"] == "MZDVRE-00014"
    assert match["best_match"]["category"] == "400"
    assert match["best_match"]["tax"] == 3.12
    assert match["best_match"]["due_on"] == "2025-12-30"
    assert match["best_match"]["vat_number"] == "VAT-GB-12345"
    assert match["best_match"]["match_score"] >= 0.55
    assert "reference_match" in (match["best_match"]["match_reasons"] or [])


def test_apply_invoice_fields_to_extracted_data_projects_required_sync_fields():
    extracted = {
        "reference": "MZDVRE-00014",
        "amount": "18.56",
        "currency": "USD",
    }
    invoice_details = {
        "invoice_number": "MZDVRE-00014",
        "due_on": "2025-12-30",
        "account_code": "400",
        "account_name": "Software subscriptions",
        "tax": 3.12,
        "vat_number": "VAT-GB-12345",
        "vendor_name": "Supabase",
        "line_items": [{"description": "Supabase Pro Plan"}],
    }

    finance_ingestion._apply_invoice_fields_to_extracted_data(extracted, invoice_details)

    assert extracted["invoice_number"] == "MZDVRE-00014"
    assert extracted["due_on"] == "2025-12-30"
    assert extracted["account_code"] == "400"
    assert extracted["category"] == "Software subscriptions"
    assert extracted["account_name"] == "Software subscriptions"
    assert extracted["tax"] == 3.12
    assert extracted["vat_number"] == "VAT-GB-12345"
    assert extracted["vendor"] == "Supabase"
    assert extracted["vendor_name"] == "Supabase"
    assert isinstance(extracted["line_items"], list)


def test_apply_invoice_fields_to_extracted_data_accepts_camel_case_invoice_fields():
    extracted = {
        "reference": "MZDVRE-00014",
        "amount": "18.56",
        "currency": "USD",
    }
    invoice_details = {
        "invoiceNumber": "MZDVRE-00014",
        "dueOn": "2025-12-30",
        "accountCode": "400",
        "accountName": "Software subscriptions",
        "taxCode": "OUTPUT2",
        "vatNumber": "VAT-GB-12345",
        "vendorName": "Supabase",
        "lineItems": [{"description": "Supabase Pro Plan"}],
    }

    finance_ingestion._apply_invoice_fields_to_extracted_data(extracted, invoice_details)

    assert extracted["invoice_number"] == "MZDVRE-00014"
    assert extracted["due_on"] == "2025-12-30"
    assert extracted["account_code"] == "400"
    assert extracted["category"] == "Software subscriptions"
    assert extracted["account_name"] == "Software subscriptions"
    assert extracted["tax_code"] == "OUTPUT2"
    assert extracted["vat_number"] == "VAT-GB-12345"
    assert extracted["vendor"] == "Supabase"
    assert extracted["vendor_name"] == "Supabase"
    assert isinstance(extracted["line_items"], list)


def test_normalize_account_code_catalog_preserves_default_tax_metadata():
    rows = [
        {
            "Code": "463",
            "Name": "IT Software and Consumables",
            "TaxType": "NONE",
            "TaxName": "No VAT",
            "TaxRate": 0,
        }
    ]

    normalized = finance_ingestion._normalize_account_code_catalog(rows)

    assert normalized == [
        {
            "code": "463",
            "name": "IT Software and Consumables",
            "platform_record_id": None,
            "default_tax_code": "NONE",
            "default_tax_name": "No VAT",
            "default_tax_rate": 0.0,
            "raw": rows[0],
        }
    ]


def test_apply_invoice_fields_to_extracted_data_uses_root_line_items_when_invoice_line_items_missing():
    extracted = {
        "category": "Software",
        "line_items": [
            {
                "description": "Claude.ai Max plan subscription",
                "amount": 90.0,
                "account_code": "463",
                "tax_type": "OUTPUT",
            }
        ],
        "ingestion_result_meta": {
            "accounting": {
                "account_code_catalog": [
                    {
                        "code": "463",
                        "name": "IT Software and Consumables",
                        "default_tax_code": "NONE",
                        "default_tax_name": "No VAT",
                        "default_tax_rate": 0.0,
                    }
                ],
                "tax_code_catalog": [
                    {"code": "OUTPUT", "name": "Output VAT"},
                    {"code": "NONE", "name": "No VAT", "rate": 0.0},
                ],
            }
        },
    }
    invoice_details = {
        "invoice_number": "2317-3913-2530",
        "vendor_name": "Anthropic, PBC",
    }

    finance_ingestion._apply_invoice_fields_to_extracted_data(extracted, invoice_details)

    assert extracted["invoice_number"] == "2317-3913-2530"
    assert extracted["account_code"] == "463"
    assert "tax_code" not in extracted
    assert extracted["account_default_tax_code"] == "NONE"
    assert extracted["account_default_tax_name"] == "No VAT"
    assert extracted["account_default_tax_rate"] == 0.0
    assert extracted["category"] == "IT Software and Consumables"
    assert extracted["account_name"] == "IT Software and Consumables"
    assert extracted["description"] == "Claude.ai Max plan subscription"
    assert extracted["vendor"] == "Anthropic, PBC"


def test_apply_invoice_fields_prefers_expense_tax_code_when_invoice_tax_missing():
    extracted = {
        "amount": "49.99",
        "line_items": [
            {
                "description": "LinkedIn Premium Business subscription",
                "amount": 49.99,
                "tax_type": "OUTPUT",
            }
        ],
        "ingestion_result_meta": {
            "accounting": {
                "tax_code_catalog": [
                    {"code": "OUTPUT", "name": "Output VAT", "rate": 20.0},
                    {"code": "NONE", "name": "No VAT", "rate": 0.0},
                ],
            }
        },
    }
    invoice_details = {
        "invoice_number": "INV-49",
        "vendor_name": "Apple",
    }

    finance_ingestion._apply_invoice_fields_to_extracted_data(extracted, invoice_details)

    assert extracted["invoice_number"] == "INV-49"
    assert extracted["tax_code"] == "NONE"


def test_extract_invoice_details_uses_accounting_invoice_context_when_explicit_invoice_missing():
    extracted = {
        "accounting_invoice_context": {
            "invoice_number": "MZDVRE-00014",
            "due_on": "2025-12-30",
            "tax": 3.12,
            "tax_code": "OUTPUT2",
            "vat_number": "VAT-GB-12345",
            "vendor_name": "Supabase",
            "line_items": [{"description": "Supabase Pro Plan"}],
        }
    }

    details = _extract_invoice_details(extracted)

    assert details is not None
    assert details["invoice_number"] == "MZDVRE-00014"
    assert details["due_on"] == "2025-12-30"
    assert details["tax_code"] == "OUTPUT2"
    assert details["vat_number"] == "VAT-GB-12345"


def test_extract_invoice_details_builds_from_flattened_line_items_when_description_missing():
    extracted = {
        "invoice_number": "MZDVRE-00014",
        "line_items": [{"description": "Claude.ai Max plan subscription"}],
        "tax": 3.12,
    }

    details = _extract_invoice_details(extracted)

    assert details is not None
    assert details["invoice_number"] == "MZDVRE-00014"
    assert details["tax"] == 3.12
    assert details["description"] == "Claude.ai Max plan subscription"


def test_accounting_invoice_match_uses_catalogs_for_account_and_tax_selection():
    rows = [
        {
            "InvoiceID": "inv-a",
            "InvoiceNumber": "MZDVRE-00015",
            "Total": 25.00,
            "CurrencyCode": "USD",
            "Date": "2025-12-29",
            "Status": "AUTHORISED",
            "LineItems": [
                {
                    "Description": "Supabase Pro Plan",
                    "Category": "Software subscriptions",
                    "TaxType": "OUTPUT2",
                }
            ],
        }
    ]
    account_codes = [
        {"code": "400", "name": "Software subscriptions", "platform_record_id": "acc-400"}
    ]
    tax_codes = [
        {"code": "OUTPUT2", "name": "Output VAT 20%", "rate": 20.0, "platform_record_id": "tax-20"}
    ]
    extracted = {
        "reference": "MZDVRE-00015",
        "amount": "25.00",
        "currency": "USD",
        "date": "2025-12-29",
        "vendor_name": "Supabase",
    }

    match = _match_accounting_invoice_rows(
        rows=rows,
        extracted=extracted,
        provider="xero",
        account_codes=account_codes,
        tax_codes=tax_codes,
    )

    assert match["matched"] is True
    assert match["best_match"]["category"] == "Software subscriptions"
    assert match["best_match"]["account_name"] == "Software subscriptions"
    assert match["best_match"]["tax_code"] == "OUTPUT2"
    assert match["best_match"]["tax_rate"] == 20.0


def test_extract_bucket_key_from_supabase_storage_public_url():
    bucket, key = _extract_bucket_key_from_storage_url(
        "https://zyyghatmavsrouddltkp.supabase.co/storage/v1/object/public/"
        "session-recordings/tool-artifacts/24c7a1f8-485e-4053-ad69-5adacc95e6d1/gmail/1772609047_Invoice.pdf"
    )
    assert bucket == "session-recordings"
    assert (
        key
        == "tool-artifacts/24c7a1f8-485e-4053-ad69-5adacc95e6d1/gmail/1772609047_Invoice.pdf"
    )


def test_extract_bucket_key_from_signed_storage_url():
    bucket, key = _extract_bucket_key_from_storage_url(
        "https://zyyghatmavsrouddltkp.supabase.co/storage/v1/object/sign/"
        "session-recordings/tool-artifacts/abc/doc.pdf?token=abc123"
    )
    assert bucket == "session-recordings"
    assert key == "tool-artifacts/abc/doc.pdf"


def test_extract_bucket_key_from_invalid_url_returns_none():
    bucket, key = _extract_bucket_key_from_storage_url("https://example.com/not-storage-path")
    assert bucket is None
    assert key is None


def test_extract_date_hints_from_query_text_parses_after_before_tokens():
    date_from, date_to = _extract_date_hints_from_query_text(
        "supabase invoice after:2025/12/25 before:2025/12/29"
    )
    assert date_from == "2025/12/25"
    assert date_to == "2025/12/29"


def test_extract_date_hints_from_query_text_returns_none_when_missing():
    date_from, date_to = _extract_date_hints_from_query_text("supabase invoice")
    assert date_from is None
    assert date_to is None


def test_ingestion_decision_skips_research_when_accounting_invoice_is_matched():
    result_meta = {
        "mail": {"providers": {}},
        "accounting": {"matched": False, "invoice_matched": True},
        "doccli": {"found": False},
    }
    decision = _build_ingestion_decision(
        extracted={
            "amount": "18.56",
            "currency": "USD",
            "matched_invoice": {"invoice_number": "MZDVRE-00014"},
        },
        result_meta=result_meta,
        evidence_doc_ids=[],
    )

    assert decision["invoice_found"] is True
    assert decision["invoice_extracted"] is True
    assert decision["skip_research"] is True
    assert decision["confidence_score"] >= 0.75


@pytest.mark.asyncio
async def test_mail_search_retries_transient_502_then_succeeds(monkeypatch):
    request = httpx.Request("POST", "http://mailcli/internal/mail/search")
    responses = [
        httpx.Response(502, request=request, text="bad gateway"),
        httpx.Response(
            200,
            request=request,
            json={"provider": "gmail", "status": "ok", "matches": [{"provider_message_id": "m-1"}]},
        ),
    ]

    class _FakeClient:
        def __init__(self, shared_responses):
            self._shared = shared_responses

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, *_args, **_kwargs):
            return self._shared.pop(0)

    fake_sleep = AsyncMock()
    monkeypatch.setattr(finance_ingestion.settings, "MAILCLI_URL", "http://mailcli:8001")
    monkeypatch.setattr(finance_ingestion, "resolve_tool_base_url", lambda _v: "http://mailcli")
    monkeypatch.setattr(finance_ingestion.httpx, "AsyncClient", lambda *args, **kwargs: _FakeClient(responses))
    monkeypatch.setattr(finance_ingestion.asyncio, "sleep", fake_sleep)

    result = await finance_ingestion._mail_search(
        business_profile_id=str(uuid4()),
        owner_user_id=str(uuid4()),
        provider="gmail",
        query="Supabase invoice after:2025/12/25 before:2025/12/31",
        from_ts=1766620800,
        to_ts=1767225599,
    )

    assert result["status"] == "ok"
    assert len(result.get("matches") or []) == 1
    fake_sleep.assert_awaited_once()


@pytest.mark.asyncio
async def test_mail_search_returns_infra_error_after_retry_exhausted(monkeypatch):
    request = httpx.Request("POST", "http://mailcli/internal/mail/search")
    responses = [
        httpx.Response(502, request=request, text="bad gateway"),
        httpx.Response(502, request=request, text="bad gateway"),
        httpx.Response(502, request=request, text="bad gateway"),
    ]

    class _FakeClient:
        def __init__(self, shared_responses):
            self._shared = shared_responses

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, *_args, **_kwargs):
            return self._shared.pop(0)

    fake_sleep = AsyncMock()
    monkeypatch.setattr(finance_ingestion.settings, "MAILCLI_URL", "http://mailcli:8001")
    monkeypatch.setattr(finance_ingestion, "resolve_tool_base_url", lambda _v: "http://mailcli")
    monkeypatch.setattr(finance_ingestion.httpx, "AsyncClient", lambda *args, **kwargs: _FakeClient(responses))
    monkeypatch.setattr(finance_ingestion.asyncio, "sleep", fake_sleep)

    result = await finance_ingestion._mail_search(
        business_profile_id=str(uuid4()),
        owner_user_id=str(uuid4()),
        provider="gmail",
        query="Anthropic invoice after:2025/12/22 before:2025/12/28",
        from_ts=1766361600,
        to_ts=1766966399,
    )

    assert result["status"] == "infra_error"
    assert result["blocked_reason"] == "mail_search_unavailable"
    assert result["retry_attempts"] == 3
    assert len(result.get("matches") or []) == 0
    assert fake_sleep.await_count == 2


@pytest.mark.asyncio
async def test_mail_search_fails_closed_without_owner_user_id(monkeypatch):
    monkeypatch.setattr(finance_ingestion.settings, "MAILCLI_URL", "http://mailcli:8001")
    monkeypatch.setattr(finance_ingestion, "resolve_tool_base_url", lambda _v: "http://mailcli")

    result = await finance_ingestion._mail_search(
        business_profile_id=str(uuid4()),
        owner_user_id=None,
        provider="gmail",
        query="invoice",
        from_ts=None,
        to_ts=None,
    )

    assert result["status"] == "forbidden"
    assert result["blocked_reason"] == "owner_user_required"
    assert len(result.get("matches") or []) == 0


def test_ingestion_decision_marks_mail_infra_error_as_retryable_signal():
    result_meta = {
        "mail": {
            "providers": {
                "gmail": {
                    "status": "infra_error",
                    "matches": 0,
                    "attachments": 0,
                    "relevant_matches": 0,
                    "relevant_attachments": 0,
                    "amount_exact_matches": 0,
                    "amount_near_matches": 0,
                    "candidate_amounts": [],
                    "fx_instances": [],
                    "query_attempts": [
                        {
                            "status": "infra_error",
                            "error": "HTTP/1.1 502 Bad Gateway",
                        }
                    ],
                }
            }
        },
        "accounting": {"matched": False},
        "doccli": {"found": False},
    }

    decision = _build_ingestion_decision(
        extracted={"amount": "90.00", "currency": "GBP"},
        result_meta=result_meta,
        evidence_doc_ids=[],
    )

    assert decision["mail_infra_error"] is True
    assert decision["mail_infra_hard_error"] is True
    assert "mail_infra_error" in decision["decision_reason"]
    assert "mail_infra_hard" in decision["decision_reason"]
    assert decision["invoice_found"] is False
    assert "ingestion_retryable_error" in decision["aggregated_result"]["suggested_tags"]


def test_ingestion_decision_does_not_mark_retryable_when_mail_has_successful_attempt():
    result_meta = {
        "mail": {
            "providers": {
                "gmail": {
                    "status": "infra_error",
                    "matches": 0,
                    "attachments": 0,
                    "relevant_matches": 0,
                    "relevant_attachments": 0,
                    "amount_exact_matches": 0,
                    "amount_near_matches": 0,
                    "candidate_amounts": [],
                    "fx_instances": [],
                    "query_attempts": [
                        {
                            "status": "ok",
                            "matches": 0,
                        },
                        {
                            "status": "infra_error",
                            "error": "HTTP/1.1 502 Bad Gateway",
                        },
                    ],
                }
            }
        },
        "accounting": {"matched": False},
        "doccli": {"found": False},
    }

    decision = _build_ingestion_decision(
        extracted={"amount": "90.00", "currency": "GBP"},
        result_meta=result_meta,
        evidence_doc_ids=[],
    )

    assert decision["mail_infra_error"] is True
    assert decision["mail_infra_hard_error"] is False
    assert "mail_infra_error" in decision["decision_reason"]
    assert "mail_infra_hard" not in decision["decision_reason"]
    assert "ingestion_retryable_error" not in decision["aggregated_result"]["suggested_tags"]
