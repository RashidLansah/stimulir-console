from app.services.finance_ingestion import (
    _build_ingestion_decision,
    _build_mail_query_plan,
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


def test_mail_query_plan_includes_prompt_context_and_multiple_anchors():
    plan = _build_mail_query_plan(
        {
            "vendor_name": "Supabase Pte. Ltd.",
            "reference": "MZDVRE-00014",
            "description": "Supabase monthly billing invoice",
            "amount": "25.00",
            "currency": "USD",
            "date": "2025-12-28",
        }
    )

    assert plan["persona"] == "forensic_invoice_retrieval"
    assert plan["mode"] == "prompt_scaffold_deterministic"
    assert "forensic" in str(plan["prompt"]).lower()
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
