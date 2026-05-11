from __future__ import annotations

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services import capabilities_gateway
from app.services.capabilities_gateway import CapabilityExecutionError, _handle_generate_financial_model_workbook
from app.services.context_studio_artifacts import WORKBOOK_ARTIFACT_TYPE, artifact_is_valid
from app.services.financial_model_workbook import (
    build_financial_model_workbook_artifact,
    financial_model_assumption_groups,
    has_structured_financial_model_assumptions,
)
from app.models.capability_invocation import CapabilityInvocation


FULL_ASSUMPTION_PROMPT = (
    "Start fresh. Do not use connected finance data. Build a 24-month GBP financial model. "
    "M12 revenue target £31,000/month, M18 revenue target £47,000/month, "
    "M24 revenue target £63,000/month. Recommended raise £3.5M. "
    "Starting consulting revenue £14,400/month. Starting SaaS revenue £0. "
    "Current cash £36,000. Fundraise month 6. Gross margin 75%. "
    "Pre-raise cost structure: Founder 1 salary £3,000/month, Founder 2 £0/month, "
    "Ghana FTE £1,600/month, Other OpEx £2,000/month, Total pre-raise OpEx £6,600/month. "
    "Post-raise payroll: Founder 1 £3,000/month, Founder 2 £1,500/month, Ghana FTE £2,500/month, "
    "Additional hires M7-M12 £5,000/month, M13-M18 £8,000/month, M19-M24 £12,000/month. "
    "Post-raise non-payroll OpEx: Marketing £1,000/month, Software/tools £500/month, "
    "Legal/compliance £500/month, Office/admin £500/month. No CAPEX planned."
)

FULL_STRUCTURED_ASSUMPTIONS = {
    "baseline": "start_fresh",
    "startingRevenue": {"consulting": 14_400, "saas": 0},
    "revenueTargets": {"m12": 31_000, "m18": 47_000, "m24": 63_000},
    "scenarios": {
        "bull": {"revenueTargets": {"m12": 34_000, "m18": 52_000, "m24": 70_000}},
        "bear": {"revenueTargets": {"m12": 28_000, "m18": 42_000, "m24": 56_000}},
    },
    "startingCash": 36_000,
    "grossMargin": 75,
    "fundraise": {"amount": 3_500_000, "timingMonth": 6},
    "preRaiseOpex": {"payroll": 4_600, "nonPayroll": 2_000, "total": 6_600},
    "postRaisePayroll": {
        "founder1": 3_000,
        "founder2": 1_500,
        "fte": 2_500,
        "additionalM7_12": 5_000,
        "additionalM13_18": 8_000,
        "additionalM19_24": 12_000,
    },
    "postRaiseNonPayroll": {"marketing": 1_000, "software": 500, "legal": 500, "office": 500},
    "capex": 0,
}


MIX_ONLY_SCENARIO_PROMPT = (
    "Start fresh. Do not use Stripe, bank, or connected accounting data. Build an editable Stimulir "
    "financial model workbook artifact for a 24-month projection in GBP. "
    "M12 revenue target: ~£31,000/month. M18 revenue target: ~£47,000/month. "
    "M24 revenue target: ~£63,000/month. Recommended raise case: £3.5M, supporting "
    "~£35K/month OpEx for 24 months. Timeline: 24 months. Currency: GBP. "
    "Starting monthly consulting revenue: £14,400. Starting SaaS revenue: £0 pre-raise. "
    "Current cash: treat as £36,000 unless model checks show otherwise. Fundraise timing: Month 6. "
    "Gross margin: 75%. SaaS infrastructure COGS: 25% of SaaS revenue. "
    "Pre-raise cost structure: Founder 1 salary: £3,000/month. Founder 2: £0/month pre-raise. "
    "Ghana FTE: £1,600/month. Other OpEx: £2,000/month. Total pre-raise OpEx: £6,600/month. "
    "Post-raise payroll: Founder 1: £3,000/month. Founder 2: £1,500/month. Ghana FTE: £2,500/month. "
    "Additional hires M7-M12: £5,000/month. Additional hires M13-M18: £8,000/month. "
    "Additional hires M19-M24: £12,000/month. Post-raise non-payroll OpEx: Marketing: £1,000/month initially. "
    "Software/tools: £500/month. Legal/compliance: £500/month. Office/admin: £500/month. "
    "Scale non-payroll OpEx with growth so total OpEx reaches roughly £20K/month by M12 and £30K/month by M24. "
    "Revenue scenario logic: Base: 80/20 consulting/SaaS mix. Bull: 70/30 consulting/SaaS mix. "
    "Bear: 60/40 consulting/SaaS mix. All scenarios should converge near £63K/month total revenue by Month 24, "
    "with different consulting/SaaS mixes. CAPEX: Month 1 development equipment: £5,000. "
    "Month 6 office setup: £10,000. Quarterly marketing assets: £2,500/quarter."
)


MIX_ONLY_STRUCTURED_ASSUMPTIONS = {
    key: value
    for key, value in FULL_STRUCTURED_ASSUMPTIONS.items()
    if key not in {"scenarios", "capex"}
}


def test_canonical_llm_assumption_keys_count_as_material_groups():
    assumptions = {
        "baseline": "start_fresh",
        "revenueTargets": {"m12": 31_000, "m18": 47_000, "m24": 63_000},
        "startingCash": 45_000,
        "grossMargin": 0.75,
        "fundraise": {"amount": 250_000, "timingMonth": 7},
        "preRaiseOpex": {"total": 18_000},
        "postRaiseNonPayrollOpEx": {"total": 38_000},
        "capexSchedule": [
            {"month": 1, "amount": 5_000, "label": "equipment"},
            {"month": 6, "amount": 10_000, "label": "office setup"},
        ],
    }

    groups = financial_model_assumption_groups({"assumptions": assumptions}, "")

    assert {"revenue", "cash", "margin", "raise", "opex", "capex"} <= groups
    assert has_structured_financial_model_assumptions({"assumptions": assumptions}) is True


def test_build_financial_model_workbook_artifact_from_skill_args_is_valid():
    artifact = build_financial_model_workbook_artifact(
        {
            "title": "Stimulir 24-Month Financial Model (GBP)",
            "currency": "GBP",
            "timelineMonths": 24,
            "sourcePrompt": FULL_ASSUMPTION_PROMPT,
            "assumptions": FULL_STRUCTURED_ASSUMPTIONS,
        },
        business_name="Stimulir",
        month_key="2026-04",
    )

    assert artifact["type"] == WORKBOOK_ARTIFACT_TYPE
    ok, reason = artifact_is_valid(WORKBOOK_ARTIFACT_TYPE, artifact["content"])
    assert ok is True, reason

    payload = json.loads(artifact["content"])
    sheets = payload["model"]["sheets"]
    assert [sheet["name"] for sheet in sheets] == [
        "Intro",
        "Settings",
        "Assumptions",
        "Dashboard",
        "Revenue",
        "COGS",
        "Payroll",
        "OpEx",
        "CAPEX",
        "FS-Month",
        "FS-Annual",
        "Scenario Comparison",
        "Checks",
    ]
    dashboard = next(sheet for sheet in sheets if sheet["id"] == "dashboard")
    assert dashboard["rows"][0]["m12"] == 31_000
    assert dashboard["rows"][0]["m18"] == 47_000
    assert dashboard["rows"][0]["m24"] == 63_000
    scenario_comparison = next(sheet for sheet in sheets if sheet["id"] == "scenario_comparison")
    assert scenario_comparison["rows"][1]["m12_revenue"] == 34_000
    assert scenario_comparison["rows"][2]["m12_revenue"] == 28_000
    assert "TBD" not in artifact["content"]
    assert "N/A" not in artifact["content"]
    assert "Founder planning" not in artifact["content"]
    assert "Generated by Financial Modeling skill" not in artifact["content"]
    assert "outstanding item" not in artifact["content"].lower()
    assert any(
        "!" in str(cell.get("formula") or "")
        for sheet in sheets
        for row in sheet.get("rows", [])
        for cell in row.values()
        if isinstance(cell, dict)
    )


def test_build_financial_model_accepts_prompt_scenario_mixes_without_bull_bear_targets():
    artifact = build_financial_model_workbook_artifact(
        {
            "title": "Stimulir 24-Month Financial Model (GBP)",
            "currency": "GBP",
            "timelineMonths": 24,
            "sourcePrompt": MIX_ONLY_SCENARIO_PROMPT,
            "assumptions": MIX_ONLY_STRUCTURED_ASSUMPTIONS,
        },
        business_name="Stimulir",
        month_key="2026-04",
    )

    payload = json.loads(artifact["content"])
    sheets = payload["model"]["sheets"]
    scenario_comparison = next(sheet for sheet in sheets if sheet["id"] == "scenario_comparison")
    assert scenario_comparison["rows"][1]["m12_revenue"] == 31_000
    assert scenario_comparison["rows"][1]["m24_revenue"] == 63_000
    assert scenario_comparison["rows"][2]["m12_revenue"] == 31_000
    assert scenario_comparison["rows"][2]["m24_revenue"] == 63_000

    revenue = next(sheet for sheet in sheets if sheet["id"] == "revenue")
    bull_consulting = next(row for row in revenue["rows"] if row["metric"] == "Bull consulting revenue")
    bear_saas = next(row for row in revenue["rows"] if row["metric"] == "Bear SaaS revenue")
    assert bull_consulting["m24"]["value"] == 44_100
    assert bear_saas["m24"]["value"] == 25_200

    dashboard = next(sheet for sheet in sheets if sheet["id"] == "dashboard")
    assert dashboard["rows"][1]["m12"] == 20_000
    assert dashboard["rows"][1]["m24"] == 30_000

    capex = next(sheet for sheet in sheets if sheet["id"] == "capex")
    capex_row = capex["rows"][0]
    assert capex_row["m1"] == 5_000
    assert capex_row["m3"] == 2_500
    assert capex_row["m6"] == 12_500


def test_build_financial_model_prefers_user_prompt_over_bad_compact_extraction_for_start_fresh():
    bad_compact_assumptions = {
        **MIX_ONLY_STRUCTURED_ASSUMPTIONS,
        "startingCash": 360,
        "saasInfrastructureCOGS": 0.07,
    }

    artifact = build_financial_model_workbook_artifact(
        {
            "title": "Stimulir 24-Month Financial Model (GBP)",
            "currency": "GBP",
            "timelineMonths": 24,
            "sourcePrompt": MIX_ONLY_SCENARIO_PROMPT,
            "assumptions": bad_compact_assumptions,
        },
        business_name="Stimulir",
        month_key="2026-04",
    )

    payload = json.loads(artifact["content"])
    settings = next(sheet for sheet in payload["model"]["sheets"] if sheet["id"] == "settings")

    def setting_value(label: str):
        row = next(row for row in settings["rows"] if row["setting"] == label)
        value = row["value"]
        return value["value"] if isinstance(value, dict) else value

    assert setting_value("Starting cash") == 36_000
    assert setting_value("COGS rate") == 0.25
    assert setting_value("Gross margin") == 0.75


def test_build_financial_model_prefers_start_fresh_prompt_targets_when_baseline_missing():
    compact_assumptions = {
        "currency": "GBP",
        "m12_revenue_target": 310,
        "m18_revenue_target": 470,
        "m24_revenue_target": 630,
        "recommended_raise": 3_500,
        "current_cash": 360,
        "gross_margin": 0.75,
        "starting_consulting_revenue": 14_400,
        "starting_saas_revenue": 0,
    }

    artifact = build_financial_model_workbook_artifact(
        {
            "title": "Stimulir 24-Month Financial Model (GBP)",
            "currency": "GBP",
            "timelineMonths": 24,
            "sourcePrompt": MIX_ONLY_SCENARIO_PROMPT,
            "assumptions": compact_assumptions,
        },
        business_name="Stimulir",
        month_key="2026-04",
    )

    payload = json.loads(artifact["content"])
    dashboard = next(sheet for sheet in payload["model"]["sheets"] if sheet["id"] == "dashboard")
    settings = next(sheet for sheet in payload["model"]["sheets"] if sheet["id"] == "settings")

    def setting_value(label: str):
        row = next(row for row in settings["rows"] if row["setting"] == label)
        value = row["value"]
        return value["value"] if isinstance(value, dict) else value

    assert dashboard["rows"][0]["m12"] == 31_000
    assert dashboard["rows"][0]["m18"] == 47_000
    assert dashboard["rows"][0]["m24"] == 63_000
    assert setting_value("Recommended raise") == 3_500_000
    assert setting_value("Starting cash") == 36_000


def test_build_financial_model_ignores_model_structure_numbers_for_margin_and_cogs():
    source_prompt = (
        "Start fresh. Build an editable Stimulir financial model workbook artifact for a "
        "24-month projection in GBP.\n"
        "Model structure:\n"
        "1. Intro / Executive Summary\n"
        "2. Settings\n"
        "3. Assumptions\n"
        "4. Dashboard\n"
        "5. Revenue by scenario\n"
        "6. COGS / Gross Margin\n"
        "7. Payroll\n"
        "Core assumptions:\n"
        "- M12 revenue target: ~£31,000/month\n"
        "- M18 revenue target: ~£47,000/month\n"
        "- M24 revenue target: ~£63,000/month\n"
        "- Current cash: treat as £36,000 unless model checks show otherwise\n"
        "- Recommended raise case: £3.5M\n"
        "- Fundraise timing: Month 6 / post-raise from Month 7\n"
        "- Gross margin: 75%\n"
        "- SaaS infrastructure COGS: 25% of SaaS revenue\n"
        "Pre-raise cost structure:\n"
        "- Founder 1 salary: £3,000/month\n"
        "- Founder 2: £0/month pre-raise\n"
        "- Ghana FTE: £1,600/month\n"
        "- Other OpEx: £2,000/month\n"
        "- Total pre-raise OpEx: £6,600/month\n"
        "Post-raise payroll:\n"
        "- Founder 1: £3,000/month\n"
        "- Founder 2: £1,500/month\n"
        "- Ghana FTE: £2,500/month\n"
        "- Additional hires M7-M12: £5,000/month\n"
        "- Additional hires M13-M18: £8,000/month\n"
        "- Additional hires M19-M24: £12,000/month\n"
        "Post-raise non-payroll OpEx:\n"
        "- Marketing: £1,000/month initially\n"
        "- Software/tools: £500/month\n"
        "- Legal/compliance: £500/month\n"
        "- Office/admin: £500/month\n"
        "CAPEX:\n"
        "- Month 1 development equipment: £5,000\n"
        "- Month 6 office setup: £10,000\n"
        "- Quarterly marketing assets: £2,500/quarter\n"
        "Revenue scenario logic:\n"
        "- Base: 80/20 consulting/SaaS mix\n"
        "- Bull: 70/30 consulting/SaaS mix\n"
        "- Bear: 60/40 consulting/SaaS mix\n"
        "- All scenarios should converge near £63K/month total revenue by Month 24\n"
    )
    compact_assumptions = {
        "currency": "GBP",
        "m12_revenue_target": 310,
        "m18_revenue_target": 470,
        "m24_revenue_target": 630,
        "recommended_raise": 3_500,
        "current_cash": 360,
        "gross_margin": 0.07,
        "sas_infrastructure_cogs_pct": 0.07,
        "starting_consulting_revenue": 14_400,
        "starting_saas_revenue": 0,
    }

    artifact = build_financial_model_workbook_artifact(
        {
            "title": "Stimulir 24-Month Financial Model (GBP)",
            "currency": "GBP",
            "timelineMonths": 24,
            "sourcePrompt": source_prompt,
            "assumptions": compact_assumptions,
        },
        business_name="Stimulir",
        month_key="2026-04",
    )

    payload = json.loads(artifact["content"])
    settings = next(sheet for sheet in payload["model"]["sheets"] if sheet["id"] == "settings")

    def setting_value(label: str):
        row = next(row for row in settings["rows"] if row["setting"] == label)
        value = row["value"]
        return value["value"] if isinstance(value, dict) else value

    assert setting_value("Gross margin") == 0.75
    assert setting_value("COGS rate") == 0.25


def test_build_financial_model_accepts_prod_top_level_tool_args_with_prompt_source():
    prod_like_args = {
        "title": "Stimulir 24-Month Financial Model",
        "currency": "GBP",
        "timelineMonths": 24,
        "sourcePrompt": MIX_ONLY_SCENARIO_PROMPT,
        "sourcePromptRef": "latest_user_message",
        "assumptions": {"baseline": "start_fresh"},
        "cash": {"starting": 360},
        "revenue": {
            "starting": {"consulting": 14_400, "sas": 0},
            "targets": {"m12": 310, "m18": 470, "m24": 630},
        },
        "fundraising": {"amount": 3_500, "timing": "month_6"},
        "costs": {"gross_margin": 0.75, "sas_infrastructure_cogs": 0.25},
        "payroll": {
            "pre_raise": {"founder1": 300, "founder2": 0, "fte_ghana": 160},
            "post_raise": {
                "founder1": 300,
                "founder2": 150,
                "fte_ghana": 250,
                "additional_m7_m12": 500,
                "additional_m13_m18": 800,
                "additional_m19_m24": 120,
            },
        },
        "opex": {
            "pre_raise_total": 660,
            "target_m12": 200,
            "target_m24": 300,
            "post_raise_non_payroll": {
                "marketing": 100,
                "software_tools": 500,
                "legal_compliance": 500,
                "office_admin": 500,
            },
        },
        "capex": {"month1_equipment": 500, "month6_office": 100, "quarterly_marketing": 250},
        "scenarios": ["base", "bull", "bear"],
    }

    artifact = build_financial_model_workbook_artifact(
        prod_like_args,
        business_name="Stimulir",
        month_key="2026-04",
    )

    payload = json.loads(artifact["content"])
    settings = next(sheet for sheet in payload["model"]["sheets"] if sheet["id"] == "settings")
    dashboard = next(sheet for sheet in payload["model"]["sheets"] if sheet["id"] == "dashboard")

    def setting_value(label: str):
        row = next(row for row in settings["rows"] if row["setting"] == label)
        value = row["value"]
        return value["value"] if isinstance(value, dict) else value

    assert setting_value("Starting cash") == 36_000
    assert setting_value("Recommended raise") == 3_500_000
    assert dashboard["rows"][0]["m12"] == 31_000
    assert dashboard["rows"][0]["m24"] == 63_000


def test_build_financial_model_workbook_rejects_baseline_only_prompt():
    with pytest.raises(ValueError, match="material user-provided assumptions"):
        build_financial_model_workbook_artifact(
            {
                "currency": "GBP",
                "timelineMonths": 24,
                "sourcePrompt": "Start fresh - build without using connected finance data",
                "assumptions": {"baseline": "start_fresh"},
            },
            business_name="Stimulir",
            month_key="2026-04",
        )


@pytest.mark.asyncio
async def test_generate_financial_model_workbook_resolves_latest_user_message_ref():
    result = await _handle_generate_financial_model_workbook(
        scope={
            "monthKey": "2026-04",
            "latestUserMessage": FULL_ASSUMPTION_PROMPT,
        },
        args={
            "title": "Stimulir Financial Model",
            "currency": "GBP",
            "timelineMonths": 24,
            "sourcePromptRef": "latest_user_message",
            "assumptions": FULL_STRUCTURED_ASSUMPTIONS,
        },
        authorized_scope=SimpleNamespace(profile=SimpleNamespace(name="Stimulir")),
    )

    artifact = result["artifactPayload"]
    assert artifact["title"] == "Stimulir Financial Model"
    ok, reason = artifact_is_valid(WORKBOOK_ARTIFACT_TYPE, artifact["content"])
    assert ok is True, reason
    payload = json.loads(artifact["content"])
    dashboard = next(sheet for sheet in payload["model"]["sheets"] if sheet["id"] == "dashboard")
    assert dashboard["rows"][0]["m12"] == 31_000
    assert dashboard["rows"][0]["m18"] == 47_000
    assert dashboard["rows"][0]["m24"] == 63_000


@pytest.mark.asyncio
async def test_generate_financial_model_workbook_rejects_thin_prompt(monkeypatch):
    """A thin prompt (no real modeling intent) is rejected because the
    LLM extractor returns nothing usable and the compiler then fails
    its has_financial_model_generation_inputs gate. The error surfaces
    as a CapabilityExecutionError; exact wording depends on whether
    the extractor or the compiler raised."""
    from app.services.financial_model_extraction import (
        FinancialModelExtractionError,
    )

    async def thin_extractor(**_kwargs):
        raise FinancialModelExtractionError("no meaningful assumptions in prompt")

    monkeypatch.setattr(
        "app.services.capabilities_gateway.extract_financial_model_assumptions",
        thin_extractor,
        raising=False,
    )
    # capabilities_gateway imports the extractor lazily inside the handler,
    # so patch the source module too.
    monkeypatch.setattr(
        "app.services.financial_model_extraction.extract_financial_model_assumptions",
        thin_extractor,
    )

    with pytest.raises(CapabilityExecutionError, match="extraction failed"):
        await _handle_generate_financial_model_workbook(
            scope={
                "monthKey": "2026-04",
                "latestUserMessage": "Start fresh - build without using connected finance data",
            },
            args={
                "currency": "GBP",
                "timelineMonths": 24,
                "sourcePromptRef": "latest_user_message",
                "assumptions": {"baseline": "start_fresh"},
            },
            authorized_scope=SimpleNamespace(profile=SimpleNamespace(name="Stimulir")),
        )


@pytest.mark.asyncio
async def test_generate_financial_model_workbook_accepts_llm_extracted_assumptions(monkeypatch):
    """The handler runs the LLM extractor on a sourcePrompt, merges the
    structured output into args.assumptions, and the deterministic
    compiler builds the workbook from those structured assumptions
    only (sourcePrompt is blanked before reaching the compiler)."""

    async def fake_extractor(*, source_prompt, currency=None, timeline_months=None, **_kwargs):
        # Return a structured assumptions dict using the exact nested
        # keys the compiler reads from args (postRaiseNonPayrollOpEx,
        # not postRaiseNonPayroll). With the regex fallback removed,
        # the LLM extractor MUST emit the compiler's canonical shape
        # — there's no longer a regex path to reconcile alternate
        # naming behind the scenes.
        fixed = dict(FULL_STRUCTURED_ASSUMPTIONS)
        # Rename key the compiler actually reads via _amount_from_args
        if "postRaiseNonPayroll" in fixed:
            fixed["postRaiseNonPayrollOpEx"] = fixed.pop("postRaiseNonPayroll")
        return fixed

    monkeypatch.setattr(
        "app.services.financial_model_extraction.extract_financial_model_assumptions",
        fake_extractor,
    )

    result = await _handle_generate_financial_model_workbook(
        scope={
            "monthKey": "2026-04",
            "latestUserMessage": MIX_ONLY_SCENARIO_PROMPT,
        },
        args={"sourcePromptRef": "latest_user_message", "currency": "GBP", "timelineMonths": 24},
        authorized_scope=SimpleNamespace(profile=SimpleNamespace(name="Stimulir")),
    )

    artifact = result["artifactPayload"]
    ok, reason = artifact_is_valid(WORKBOOK_ARTIFACT_TYPE, artifact["content"])
    assert ok is True, reason
    payload = json.loads(artifact["content"])
    dashboard = next(sheet for sheet in payload["model"]["sheets"] if sheet["id"] == "dashboard")
    assert dashboard["rows"][0]["m12"] == 31_000
    assert dashboard["rows"][0]["m24"] == 63_000


@pytest.mark.asyncio
async def test_generate_financial_model_workbook_blanks_source_prompt_after_extraction(monkeypatch):
    """Once the LLM has extracted structured assumptions, sourcePrompt
    must be empty before the compiler runs — otherwise the compiler's
    legacy regex code would silently re-extract from the prompt and
    contradict the LLM. This test pins the no-fallback contract."""
    captured: dict = {}

    async def fake_extractor(*, source_prompt, **_kwargs):
        return dict(FULL_STRUCTURED_ASSUMPTIONS)

    def fake_build(args, **_kwargs):
        captured["sourcePrompt"] = args.get("sourcePrompt")
        captured["assumptions"] = args.get("assumptions")
        # Return a minimal valid artifact so the handler completes.
        return {
            "title": "x",
            "type": WORKBOOK_ARTIFACT_TYPE,
            "content": json.dumps({"model": {"sheets": []}}),
        }

    monkeypatch.setattr(
        "app.services.financial_model_extraction.extract_financial_model_assumptions",
        fake_extractor,
    )
    monkeypatch.setattr(
        "app.services.financial_model_workbook.build_financial_model_workbook_artifact",
        fake_build,
    )

    await _handle_generate_financial_model_workbook(
        scope={"latestUserMessage": MIX_ONLY_SCENARIO_PROMPT},
        args={"sourcePromptRef": "latest_user_message", "currency": "GBP", "timelineMonths": 24},
        authorized_scope=SimpleNamespace(profile=SimpleNamespace(name="Stimulir")),
    )

    assert captured["sourcePrompt"] == "", (
        "sourcePrompt must be blanked before the compiler runs so it "
        "can't silently re-extract via regex behind the LLM's back"
    )
    assert captured["assumptions"] == FULL_STRUCTURED_ASSUMPTIONS


@pytest.mark.asyncio
async def test_generate_financial_model_workbook_passes_configured_model_to_extractor(monkeypatch):
    captured: dict[str, object] = {}

    async def fake_extractor(*, model_hint=None, **_kwargs):
        captured["model_hint"] = model_hint
        return dict(FULL_STRUCTURED_ASSUMPTIONS)

    def fake_build(args, **_kwargs):
        return {
            "title": "x",
            "type": WORKBOOK_ARTIFACT_TYPE,
            "content": json.dumps({"model": {"sheets": []}}),
        }

    monkeypatch.setattr(
        capabilities_gateway.settings,
        "DEFAULT_AGENT_MODEL",
        "MiniMaxAI/MiniMax-M2.5",
        raising=False,
    )
    monkeypatch.setattr(
        "app.services.financial_model_extraction.extract_financial_model_assumptions",
        fake_extractor,
    )
    monkeypatch.setattr(
        "app.services.financial_model_workbook.build_financial_model_workbook_artifact",
        fake_build,
    )

    await _handle_generate_financial_model_workbook(
        scope={"latestUserMessage": MIX_ONLY_SCENARIO_PROMPT},
        args={"sourcePromptRef": "latest_user_message", "currency": "GBP", "timelineMonths": 24},
        authorized_scope=SimpleNamespace(profile=SimpleNamespace(name="Stimulir")),
    )

    assert captured["model_hint"] == "MiniMaxAI/MiniMax-M2.5"


@pytest.mark.asyncio
async def test_generate_financial_model_workbook_persists_resolved_source_prompt_for_queue(monkeypatch):
    captured: dict[str, object] = {}

    def fake_schedule(**kwargs):
        captured.update(kwargs)
        return True

    invocation = CapabilityInvocation(
        id=uuid4(),
        capability_key="generate_financial_model_workbook",
        scope={},
        args={"sourcePromptRef": "latest_user_message"},
        status="running",
        ui_state={},
        result={},
    )
    monkeypatch.setattr(capabilities_gateway, "_schedule_financial_model_workbook_generation", fake_schedule)

    result = await _handle_generate_financial_model_workbook(
        scope={
            "monthKey": "2026-04",
            "latestUserMessage": MIX_ONLY_SCENARIO_PROMPT,
        },
        args={
            "sourcePromptRef": "latest_user_message",
            "currency": "GBP",
            "timelineMonths": 24,
            "assumptions": {"baseline": "start_fresh"},
        },
        authorized_scope=SimpleNamespace(profile=SimpleNamespace(name="Stimulir")),
        invocation=invocation,
    )

    assert result["cards"][0]["status"] == "in_progress"
    assert invocation.args["sourcePrompt"] == MIX_ONLY_SCENARIO_PROMPT
    assert captured["resolved_args"]["sourcePrompt"] == MIX_ONLY_SCENARIO_PROMPT


@pytest.mark.asyncio
async def test_execute_financial_model_workbook_preserves_latest_user_message_for_handler(monkeypatch):
    persisted_scopes: list[dict[str, object]] = []

    async def fake_create_invocation(**kwargs):
        persisted_scopes.append(dict(kwargs["scope"]))
        return SimpleNamespace(
            id=uuid4(),
            capability_key=kwargs["capability_key"],
            scope=kwargs["scope"],
            args=kwargs["args"],
            status="running",
            ui_state={},
            result={},
            completed_at=None,
        )

    class FakeDB:
        async def flush(self):
            return None

    latest_message = (
        "Build an editable Stimulir financial model in GBP. "
        f"{FULL_ASSUMPTION_PROMPT}"
    )
    monkeypatch.setattr(capabilities_gateway, "_create_invocation", fake_create_invocation)

    _, result = await capabilities_gateway.execute_capability(
        db=FakeDB(),
        request=SimpleNamespace(),
        current_user={"id": str(uuid4()), "email": "test@example.com"},
        key="generate_financial_model_workbook",
        scope={
            "businessProfileId": str(uuid4()),
            "monthKey": "2026-04",
            "latestUserMessage": latest_message,
        },
        args={"sourcePromptRef": "latest_user_message", "assumptions": FULL_STRUCTURED_ASSUMPTIONS},
        authorized_scope=SimpleNamespace(profile=SimpleNamespace(name="Acme Corporation")),
    )

    assert persisted_scopes
    assert "latestUserMessage" not in persisted_scopes[0]
    artifact = result["artifactPayload"]
    assert artifact["title"] == "Stimulir 24-Month Financial Model (GBP)"
    ok, reason = artifact_is_valid(WORKBOOK_ARTIFACT_TYPE, artifact["content"])
    assert ok is True, reason
    payload = json.loads(artifact["content"])
    dashboard = next(sheet for sheet in payload["model"]["sheets"] if sheet["id"] == "dashboard")
    assert dashboard["rows"][0]["m12"] == 31_000
    assert dashboard["rows"][0]["m18"] == 47_000
    assert dashboard["rows"][0]["m24"] == 63_000
