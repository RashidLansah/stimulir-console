from __future__ import annotations

from app.services.workspace_runtime_identity import (
    build_engineering_advisory_skill_runtime_contract,
    build_workspace_coding_prompt_pack,
    build_workspace_runtime_identity_block,
    infer_engineering_coding_intent,
    is_engineering_advisory_skill,
    looks_like_engineering_workspace_prompt,
    resolve_engineering_chat_mode,
)


def test_workspace_prompt_detection_prefers_repo_analysis_requests():
    assert looks_like_engineering_workspace_prompt(
        "Read the Context Studio chat pipeline and identify the root cause by file."
    )
    assert looks_like_engineering_workspace_prompt(
        "Patch this bug in the renderer and run the relevant tests."
    )
    assert looks_like_engineering_workspace_prompt(
        "Open the Linear task STM-12, implement it in README.md only, show me the diff, commit only the README change, and open a draft PR."
    )
    assert looks_like_engineering_workspace_prompt(
        "Commit the PR please."
    )
    assert looks_like_engineering_workspace_prompt(
        "work on this task"
    )
    assert not looks_like_engineering_workspace_prompt(
        "Give me an engineering overview of GitHub and Linear."
    )


def test_workspace_identity_block_includes_real_skill_path():
    block = build_workspace_runtime_identity_block(context={})
    assert "workspace mode" in block
    assert "backend/skills" in block
    assert "sessions_spawn" in block
    assert "Prefer programmatic tool execution" in block
    assert "Work the task through to a concrete result" in block


def test_workspace_mode_resolution_and_coding_intent_inference():
    assert resolve_engineering_chat_mode("Read the repo and explain the root cause by file.") == "workspace"
    assert (
        resolve_engineering_chat_mode(
            "Open the Linear task STM-12, implement it in README.md only, show me the diff, commit only the README change, and open a draft PR."
        )
        == "workspace"
    )
    assert resolve_engineering_chat_mode("Commit the PR please.") == "workspace"
    assert resolve_engineering_chat_mode("Give me an engineering overview.") == "ops"
    assert resolve_engineering_chat_mode("Give me an engineering overview.", explicit_mode="workspace") == "workspace"
    assert infer_engineering_coding_intent("Run the relevant tests and verify the fix.") == "test_and_verify"
    assert (
        infer_engineering_coding_intent(
            "Work on this task. Update src/pages/apply/apply-status-page.tsx, implement the copy change, and run npm run typecheck."
        )
        == "implementation"
    )
    assert infer_engineering_coding_intent("Refactor the renderer state machine.") == "refactor"
    assert infer_engineering_coding_intent("Inspect the repo root and orient me.") == "repo_orientation"
    assert (
        infer_engineering_coding_intent(
            "List the engineering integrations connected for this workspace and show the result as an inline card."
        )
        == "connector_use"
    )
    assert (
        infer_engineering_coding_intent(
            "Check Google Workspace status for this workspace and show any reconnect/permission card if needed."
        )
        == "connector_use"
    )
    assert (
        infer_engineering_coding_intent(
            "Open the Linear task STM-12, implement it in README.md only, show me the diff, commit only the README change, and open a draft PR."
        )
        == "implementation"
    )
    assert (
        infer_engineering_coding_intent(
            "Can you work on ticket [SBCCI] FE-1: Frontend Setup, let start coding and commit to the branch as required, then create a draft PR"
        )
        == "implementation"
    )
    assert infer_engineering_coding_intent("work on this task") == "implementation"
    assert (
        infer_engineering_coding_intent("Run the relevant tests, then commit and open a PR.")
        == "test_and_verify"
    )
    assert infer_engineering_coding_intent("Commit the PR please.") == "git_delivery"


def test_workspace_prompt_pack_selection_matches_coding_intent():
    implementation_pack = build_workspace_coding_prompt_pack("implementation")
    assert "name=\"developer_worker_runtime\"" in implementation_pack
    assert "Start with `TodoWrite`" in implementation_pack
    assert "STATUS: completed" in implementation_pack
    assert "name=\"implementation\"" in implementation_pack

    assert "name=\"root_cause_analysis\"" in build_workspace_coding_prompt_pack("root_cause_analysis")
    assert "name=\"repo_orientation\"" in build_workspace_coding_prompt_pack("repo_orientation")
    assert "name=\"refactor\"" in build_workspace_coding_prompt_pack("refactor")
    assert "name=\"test_and_verify\"" in build_workspace_coding_prompt_pack("test_and_verify")
    assert "name=\"review_and_diff\"" in build_workspace_coding_prompt_pack("review_and_diff")
    assert "name=\"git_delivery\"" in build_workspace_coding_prompt_pack("git_delivery")
    assert "name=\"connector_use\"" in build_workspace_coding_prompt_pack("connector_use")


def test_hybrie_prose_skills_are_advisory_runtime_tasks():
    skill_meta = {
        "skill_id": "hybrie_usage_economics_calculator",
        "skill_name": "Hybrie Usage Economics Calculator",
        "output_format": "prose",
    }

    assert is_engineering_advisory_skill(skill_meta)
    contract = build_engineering_advisory_skill_runtime_contract(skill_meta)
    assert "workspace_advisory_skill_contract" in contract
    assert "not a repository implementation task" in contract
    assert "Do NOT run bash/shell commands" in contract
    assert "visible assistant prose" in contract

    script_meta = {
        "skill_id": "ai_pricing_analysis",
        "skill_name": "AI Pricing Analysis",
        "output_format": "prose",
    }

    assert is_engineering_advisory_skill(script_meta)
    script_contract = build_engineering_advisory_skill_runtime_contract(script_meta)
    assert "script-backed" in script_contract
    assert "run_analysis.py" in script_contract
    assert "Keep shell/file access scoped" in script_contract
    assert "Do NOT run bash/shell commands" not in script_contract

    assert not is_engineering_advisory_skill(
        {
            "skill_id": "implementation",
            "skill_name": "Implementation",
            "output_format": "prose",
        }
    )
    assert not build_engineering_advisory_skill_runtime_contract(
        {
            "skill_id": "engineering_integrations",
            "skill_name": "Engineering Integrations",
            "output_format": "tool_intents",
        }
    )
