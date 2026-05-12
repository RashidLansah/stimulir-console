from pathlib import Path
import subprocess
import sys

import pytest

from app.services import skill_loader
from app.services.skill_loader import (
    SkillDefinition,
    detect_forced_skill_id_from_messages,
    get_skill_context_block,
    match_skill,
    match_and_format_skill,
    restore_skill_from_context,
)


def test_get_skill_context_block_degrades_inline_widget_for_slack():
    skill = SkillDefinition(
        schema={
            "id": "finance_close_tracker",
            "name": "Finance Close Tracker",
            "domain": "finance_ops",
            "output_format": "inline_widget",
            "inline": True,
        },
        skill_md=(
            "# Finance Close Tracker\n\n"
            "## Output format\n"
            "Generate raw HTML widgets between prose paragraphs.\n"
        ),
    )

    block = get_skill_context_block(skill, response_surface="slack")

    assert 'format="slack_text"' in block
    assert "Do NOT output HTML" in block
    assert "<div" not in block
    assert "sendPrompt(" not in block


def test_restore_skill_from_context_rehydrates_known_skill(monkeypatch):
    skill = SkillDefinition(
        schema={
            "id": "finance_close_tracker",
            "name": "Finance Close Tracker",
            "domain": "finance_ops",
            "version": "1.4.0",
            "output_format": "inline_widget",
            "inline": True,
        },
        skill_md="# Finance Close Tracker\n\nUse the close widget.",
    )
    monkeypatch.setattr(skill_loader, "get_skill_definition", lambda skill_id: skill if skill_id == "finance_close_tracker" else None)

    block, metadata = restore_skill_from_context(
        {"_active_skill": {"skill_id": "finance_close_tracker"}},
        domain="finance_ops",
    )

    assert 'active_skill id="finance_close_tracker"' in (block or "")
    assert metadata == {
      "skill_id": "finance_close_tracker",
      "skill_name": "Finance Close Tracker",
      "skill_version": "1.4.0",
      "output_format": "inline_widget",
      "inline": True,
      "widget_type": "",
      "primary_capability": "",
      "primary_capability_args": {},
    }


def test_restore_skill_from_context_ignores_domain_mismatch(monkeypatch):
    skill = SkillDefinition(
        schema={
            "id": "finance_close_tracker",
            "name": "Finance Close Tracker",
            "domain": "finance_ops",
        },
        skill_md="# Finance Close Tracker",
    )
    monkeypatch.setattr(skill_loader, "get_skill_definition", lambda skill_id: skill if skill_id == "finance_close_tracker" else None)

    block, metadata = restore_skill_from_context(
        {"_active_skill": {"skill_id": "finance_close_tracker"}},
        domain="engineering_ops",
    )

    assert block is None
    assert metadata is None


def test_detect_forced_skill_id_from_messages_prefers_send_email_pinned_intent():
    forced_skill_id = detect_forced_skill_id_from_messages(
        [
            {
                "role": "system",
                "content": '{"attachments":[{"type":"artifact","metadata":{"intent":"send_email"}}]}',
            }
        ]
    )

    assert forced_skill_id == "send_via_email"


@pytest.mark.asyncio
async def test_match_and_format_skill_prefers_calendar_invite_skill_for_one_off_invites():
    block, metadata = await match_and_format_skill(
        "Can you schedule a meeting with lansah@stimulir.com at 5pm",
        domain="finance_ops",
        runtime_context=None,
    )

    assert metadata is not None
    assert metadata["skill_id"] == "calendar_invite"
    assert 'active_skill id="calendar_invite"' in (block or "")


@pytest.mark.asyncio
async def test_match_and_format_skill_still_matches_schedule_for_recurring_requests():
    block, metadata = await match_and_format_skill(
        "Schedule this chase every month on the 1st",
        domain="finance_ops",
        runtime_context=None,
    )

    assert metadata is not None
    assert metadata["skill_id"] == "schedule"
    assert 'active_skill id="schedule"' in (block or "")


@pytest.mark.asyncio
async def test_match_and_format_skill_prefers_send_via_email_for_follow_up_email_requests():
    block, metadata = await match_and_format_skill(
        "Can you follow up by email with Arthur and send that email when it's ready?",
        domain="growth_ops",
        runtime_context=None,
    )

    assert metadata is not None
    assert metadata["skill_id"] == "send_via_email"
    assert 'active_skill id="send_via_email"' in (block or "")
    assert "For normal send/reply/follow-up emails, DO NOT include `artifact_content`." in (block or "")
    assert "Always include the artifact content" not in (block or "")


@pytest.mark.asyncio
async def test_match_and_format_skill_prefers_bank_statement_intake_for_statement_import_requests():
    block, metadata = await match_and_format_skill(
        "Create new bank transactions for bank reconciliation from this attached statement",
        domain="finance_ops",
        runtime_context=None,
    )

    assert metadata is not None
    assert metadata["skill_id"] == "bank_statement_intake"
    assert 'active_skill id="bank_statement_intake"' in (block or "")
    assert "ingest_bank_statement" in (block or "")


@pytest.mark.asyncio
async def test_match_skill_does_not_treat_ar_as_substring_inside_onboarding():
    skill = await match_skill(
        "Help me complete onboarding by confirming my business profile and choosing what I want to do first.",
        domain="finance_ops",
    )

    assert skill is None or skill.id not in {"accounts_receivable", "calendar_invite", "integration_setup"}


@pytest.mark.asyncio
async def test_match_skill_still_matches_accounts_receivable_for_standalone_ar():
    skill = skill_loader.get_skill_definition("accounts_receivable")

    assert skill is not None
    assert skill.matches_intent(
        "Show me our AR aging and tell me who owes us money.",
        domain="finance_ops",
    ) >= 0.25


@pytest.mark.asyncio
async def test_match_skill_still_matches_integration_setup_for_explicit_connection_requests():
    skill = await match_skill(
        "What integrations do I have connected right now?",
        domain="finance_ops",
    )

    assert skill is not None
    assert skill.id == "integration_setup"


@pytest.mark.asyncio
async def test_match_skill_prefers_finance_task_status_for_status_summary_prompt():
    skill = await match_skill(
        "Show me the current finance task status and call out anything blocked, overdue, or waiting on review.",
        domain="finance_ops",
    )

    assert skill is not None
    assert skill.id == "finance_task_status"


def test_growth_content_chain_skill_is_registered_for_growth_ops():
    skill_loader.reload_skills()
    skills = {row["id"]: row for row in skill_loader.list_skills()}

    skill = skills.get("growth_content_chain")

    assert skill is not None
    assert skill["domain"] == "growth_ops"
    assert skill["output_format"] == "tool_intents"
    assert skill["primary_capability"] == "run_choreo_growth_content_chain"
    assert "content engine" in skill["trigger_patterns"]


def test_company_research_skill_is_registered_for_growth_ops():
    skill_loader.reload_skills()
    skills = {row["id"]: row for row in skill_loader.list_skills()}

    skill = skills.get("research_company")

    assert skill is not None
    assert skill["domain"] == "growth_ops"
    assert skill["output_format"] == "tool_intents"
    assert skill["primary_capability"] == "run_choreo_growth_research"
    assert "company research" in skill["trigger_patterns"]


def test_hybrie_engineering_skills_are_registered():
    skill_loader.reload_skills()
    skills = {row["id"]: row for row in skill_loader.list_skills()}

    integration = skills.get("hybrie_multimodal_integration")
    calculator = skills.get("hybrie_usage_economics_calculator")
    pricing = skills.get("ai_pricing_analysis")

    assert integration is not None
    assert integration["domain"] == "engineering_ops"
    assert integration["output_format"] == "prose"
    assert "integrate hybrie" in integration["trigger_patterns"]

    assert calculator is not None
    assert calculator["domain"] == "engineering_ops"
    assert calculator["output_format"] == "prose"
    assert "token calculator" in calculator["trigger_patterns"]

    assert pricing is not None
    assert pricing["domain"] == "engineering_ops"
    assert pricing["output_format"] == "prose"
    assert "ai pricing analysis" in pricing["trigger_patterns"]

    pricing_definition = skill_loader.get_skill_definition("ai_pricing_analysis")
    assert pricing_definition is not None
    assert pricing_definition.schema["resource_paths"]["runner"] == "scripts/run_analysis.py"
    assert pricing_definition.schema["artifact_outputs"] == [
        "text/markdown",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ]


@pytest.mark.asyncio
async def test_match_skill_routes_content_engine_requests_to_growth_content_chain():
    skill_loader.reload_skills()

    skill = await match_skill(
        "Take the content engine for a spin and make a Substack and LinkedIn content chain.",
        domain="growth_ops",
        use_semantic=False,
    )

    assert skill is not None
    assert skill.id == "growth_content_chain"


@pytest.mark.asyncio
async def test_match_skill_routes_company_research_requests_to_research_worker():
    skill_loader.reload_skills()

    skill = await match_skill(
        "Research prospects and create a target company list for this ICP.",
        domain="growth_ops",
        use_semantic=False,
    )

    assert skill is not None
    assert skill.id == "research_company"


@pytest.mark.asyncio
async def test_match_skill_routes_hybrie_integration_requests_to_multimodal_skill():
    skill_loader.reload_skills()

    skill = await match_skill(
        "Can you integrate Hybrie with multimodal support and gRPC/P2P routing?",
        domain="engineering_ops",
        use_semantic=False,
    )

    assert skill is not None
    assert skill.id == "hybrie_multimodal_integration"


@pytest.mark.asyncio
async def test_match_skill_routes_hybrie_cost_requests_to_economics_calculator():
    skill_loader.reload_skills()

    skill = await match_skill(
        "Build a token calculator for Hybrie pricing and BYOK cost projection.",
        domain="engineering_ops",
        use_semantic=False,
    )

    assert skill is not None
    assert skill.id == "hybrie_usage_economics_calculator"


@pytest.mark.asyncio
async def test_match_skill_routes_ai_pricing_pack_requests_to_ai_pricing_analysis():
    skill_loader.reload_skills()

    skill = await match_skill(
        "Build an AI pricing analysis cost model for a voice agent and compare OpenAI, Gemini, Azure, AWS Bedrock, and HybrIE adaptive routing.",
        domain="engineering_ops",
        use_semantic=False,
    )

    assert skill is not None
    assert skill.id == "ai_pricing_analysis"


def test_ai_pricing_analysis_example_harness_runs(tmp_path):
    skill_loader.reload_skills()
    skill_dir = Path(__file__).resolve().parents[2] / "skills" / "ai_pricing_analysis"

    proc = subprocess.run(
        [
            sys.executable,
            str(skill_dir / "scripts" / "run_analysis.py"),
            str(skill_dir / "examples" / "naars_workload.json"),
            str(tmp_path),
            "--no-hybrie",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert proc.returncode == 0, proc.stderr
    assert '"status": "ok"' in proc.stdout
    assert (tmp_path / "naars_voice_cost_model.xlsx").exists()
    assert (tmp_path / "naars_voice_analysis.md").exists()
