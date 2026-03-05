from app.services import research_prompts


def test_enforce_research_prompt_guardrails_adds_auth_contract_for_google_steps():
    base_prompt = "Search Gmail for matching invoice."

    guarded = research_prompts._enforce_research_prompt_guardrails(
        "gmail_invoice_search",
        base_prompt,
    )

    assert "AUTHENTICATION GUARDRAILS (MANDATORY)" in guarded
    assert "NEVER attempt to sign in" in guarded
    assert '"needs_reauth": true' in guarded
    assert '"blocked_reason": "login_wall"' in guarded
    assert '"reason": "auth_wall_detected"' in guarded


def test_enforce_research_prompt_guardrails_noop_for_non_google_steps():
    base_prompt = "Search general web context."

    guarded = research_prompts._enforce_research_prompt_guardrails(
        "vendor_search",
        base_prompt,
    )

    assert guarded == base_prompt


def test_enforce_research_prompt_guardrails_is_idempotent():
    base_prompt = "Search Gmail for matching invoice."

    first = research_prompts._enforce_research_prompt_guardrails(
        "gmail_invoice_search",
        base_prompt,
    )
    second = research_prompts._enforce_research_prompt_guardrails(
        "gmail_invoice_search",
        first,
    )

    assert second.count("AUTHENTICATION GUARDRAILS (MANDATORY)") == 1


def test_get_research_prompts_applies_guardrails_to_cached_templates(monkeypatch):
    monkeypatch.setattr(research_prompts, "_DB_CACHE_LOADED", True)
    monkeypatch.setattr(
        research_prompts,
        "_DB_PROMPTS_CACHE",
        {
            "gmail_invoice_search": "Invoice step for {{vendor_name}}",
            "gmail_context_search": "Context step for {{vendor_name}}",
            "calendar_event_search": "Calendar step for {{vendor_name}}",
        },
    )

    prompts = research_prompts.get_research_prompts(
        {
            "vendor_name": "Acme",
            "amount": "150.00",
            "currency": "GBP",
            "transaction_date": "2026-03-01T10:00:00",
            "category": "travel",
        }
    )

    prompts_by_name = {prompt.name: prompt.prompt for prompt in prompts}
    assert set(prompts_by_name) == {
        "gmail_invoice_search",
        "gmail_context_search",
        "calendar_event_search",
    }
    for prompt_text in prompts_by_name.values():
        assert "AUTHENTICATION GUARDRAILS (MANDATORY)" in prompt_text
        assert '"needs_reauth": true' in prompt_text


def test_try_parse_json_normalizes_camel_case_invoice_detail_fields():
    parsed = research_prompts._try_parse_json(
        """
        {
          "gmailInvoiceSearch": {
            "foundInvoice": true,
            "invoiceDetails": {
              "invoiceNumber": "INV-123",
              "dueOn": "2026-01-31",
              "accountCode": "400",
              "accountName": "Software subscriptions",
              "taxCode": "OUTPUT2",
              "vatNumber": "VAT-GB-12345",
              "vendorName": "Supabase"
            }
          }
        }
        """
    )

    assert isinstance(parsed, dict)
    invoice_step = parsed["gmail_invoice_search"]
    assert invoice_step["found_invoice"] is True
    details = invoice_step["invoice_details"]
    assert details["invoice_number"] == "INV-123"
    assert details["due_on"] == "2026-01-31"
    assert details["account_code"] == "400"
    assert details["account_name"] == "Software subscriptions"
    assert details["tax_code"] == "OUTPUT2"
    assert details["vat_number"] == "VAT-GB-12345"
    assert details["vendor_name"] == "Supabase"
