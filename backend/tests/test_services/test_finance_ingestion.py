import pytest

from app.services import finance_ingestion
from app.services.finance_ingestion import (
    _extract_bucket_key_from_storage_url,
    _extract_date_hints_from_query_text,
    _build_ingestion_decision,
    _match_accounting_invoice_rows,
    _summarize_mail_provider_matches,
)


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
    assert decision["aggregated_result"]["match_quality"] == "currency_adjusted"
    assert "currency_adjusted_match" in decision["aggregated_result"]["suggested_tags"]
    assert len(decision["fx_instances"]) == 1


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
            "Status": "AUTHORISED",
            "Contact": {"Name": "Supabase, Inc."},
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
    assert match["best_match"]["match_score"] >= 0.55
    assert "reference_match" in (match["best_match"]["match_reasons"] or [])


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
