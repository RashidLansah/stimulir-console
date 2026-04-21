"""Prompt assembly structural tests and capability registry validation.

Tests are split into groups:
- Pure-function tests (no heavy imports): token budget, scoring, diagnostics, policy
- Gateway tests (requires full app imports): capability registry, manifest, scoping
"""

from pathlib import Path

import pytest
import yaml

from app.services.prompt_assembly import (
    truncate_to_budget,
    estimate_tokens,
)
from app.services.response_scorer import score_heuristic
from app.services.diagnostic_completeness import (
    assess_task_query,
    assess_mutation,
)
from app.services.runtime_policy import (
    get_runtime_policy,
    is_sandbox_allowed,
)

# ── Lazy imports to handle missing optional deps ─────────────────────────

def _import_gateway():
    """Import gateway module — may fail if posthog etc. not installed."""
    from app.services.capabilities_gateway import (
        CAPABILITY_REGISTRY,
        list_capability_definitions,
        serialize_definition,
        export_tool_definitions,
    )
    return CAPABILITY_REGISTRY, list_capability_definitions, serialize_definition, export_tool_definitions


def _import_manifest():
    from app.services.chat_capability_manifest import build_capability_scope, render_capability_manifest
    return build_capability_scope, render_capability_manifest

# Mark gateway tests to skip if imports fail
_gateway_available = False
try:
    _gw = _import_gateway()
    CAPABILITY_REGISTRY, list_capability_definitions, serialize_definition, export_tool_definitions = _gw
    build_capability_scope, render_capability_manifest = _import_manifest()
    _gateway_available = True
except Exception:
    pass

needs_gateway = pytest.mark.skipif(not _gateway_available, reason="Gateway imports unavailable (missing deps)")


# ── Capability scope builder ─────────────────────────────────────────────


@needs_gateway
def test_build_capability_scope_normalizes_filters():
    ctx = {"statuses": ["pending", "completed"], "task_types": ["invoice"]}
    scope = build_capability_scope(
        context=ctx,
        business_profile_id="test-bp-id",
        ops_domain="finance_ops",
    )
    assert scope["filters"]["statuses"] == ["pending", "completed"]
    assert scope["filters"]["taskTypes"] == ["invoice"]
    assert scope["businessProfileId"] == "test-bp-id"
    assert scope["opsDomain"] == "finance_ops"
    assert scope["mode"] == "chat"


@needs_gateway
def test_build_capability_scope_defaults():
    scope = build_capability_scope(context=None, business_profile_id=None, ops_domain="growth_ops")
    assert scope["opsDomain"] == "growth_ops"
    assert scope["mode"] == "chat"
    assert scope["modeContext"] == "workspace"
    assert scope["filters"]["statuses"] == []


# ── Capability manifest ──────────────────────────────────────────────────


@needs_gateway
def test_render_capability_manifest_xml_structure():
    mock_user = {"id": "test-user", "email": "test@example.com"}
    scope = {"opsDomain": "finance_ops", "mode": "chat"}
    manifest = render_capability_manifest(scope=scope, current_user=mock_user)
    assert "<available_capabilities>" in manifest
    assert "</available_capabilities>" in manifest
    assert "list_tasks" in manifest


@needs_gateway
def test_render_capability_manifest_empty_scope():
    mock_user = {"id": "test-user", "email": "test@example.com"}
    manifest = render_capability_manifest(scope={}, current_user=mock_user)
    assert "<available_capabilities>" in manifest


# ── Capability registry ──────────────────────────────────────────────────


@needs_gateway
def test_all_capabilities_have_valid_schemas():
    for key, defn in CAPABILITY_REGISTRY.items():
        assert defn.key == key, f"Key mismatch for {key}"
        assert defn.kind in ("query", "action", "ui"), f"Invalid kind for {key}"
        assert defn.audit_level in ("none", "standard", "high"), f"Invalid audit for {key}"
        assert isinstance(defn.input_schema, dict), f"Input schema not dict for {key}"
        assert isinstance(defn.output_schema, dict), f"Output schema not dict for {key}"
        assert "type" in defn.input_schema, f"Input schema missing type for {key}"
        assert "type" in defn.output_schema, f"Output schema missing type for {key}"


@needs_gateway
def test_all_capabilities_have_domains():
    for key, defn in CAPABILITY_REGISTRY.items():
        assert len(defn.domains) > 0, f"No domains for {key}"
        for domain in defn.domains:
            assert domain in ("finance_ops", "growth_ops", "engineering_ops", "legal_ops"), (
                f"Invalid domain {domain} in {key}"
            )


@needs_gateway
def test_confirmation_required_capabilities_are_high_audit():
    for key, defn in CAPABILITY_REGISTRY.items():
        if defn.requires_confirmation:
            assert defn.audit_level == "high", (
                f"{key} requires confirmation but audit is {defn.audit_level}"
            )


@needs_gateway
def test_mutating_capabilities_are_actions():
    for key, defn in CAPABILITY_REGISTRY.items():
        if defn.mutates:
            assert defn.kind in ("action", "ui"), f"{key} mutates but kind is {defn.kind}"


@needs_gateway
def test_serialize_definition_includes_all_fields():
    for key, defn in CAPABILITY_REGISTRY.items():
        serialized = serialize_definition(defn)
        assert serialized["key"] == key
        assert "kind" in serialized
        assert "title" in serialized
        assert "description" in serialized
        assert "domains" in serialized
        assert "inputSchema" in serialized
        assert "outputSchema" in serialized
        assert "version" in serialized
        assert "deprecated" in serialized
        break


@needs_gateway
def test_versioning_fields_present():
    for key, defn in CAPABILITY_REGISTRY.items():
        assert hasattr(defn, "version")
        assert hasattr(defn, "deprecated")
        assert hasattr(defn, "deprecated_message")
        assert isinstance(defn.version, str)
        assert isinstance(defn.deprecated, bool)
        break


# ── Domain scoping ───────────────────────────────────────────────────────


@needs_gateway
def test_finance_ops_excludes_engineering_only():
    mock_user = {"id": "test-user", "email": "test@example.com"}
    scope = {"opsDomain": "finance_ops", "mode": "chat"}
    definitions = list_capability_definitions(scope=scope, current_user=mock_user)
    keys = {d.key for d in definitions}
    assert "dispatch_developer_worker" not in keys


@needs_gateway
def test_engineering_ops_includes_developer_worker():
    mock_user = {"id": "test-user", "email": "test@example.com", "is_superadmin": True}
    scope = {"opsDomain": "engineering_ops", "mode": "chat"}
    definitions = list_capability_definitions(scope=scope, current_user=mock_user)
    keys = {d.key for d in definitions}
    assert "dispatch_developer_worker" in keys


# ── Tool definitions export ──────────────────────────────────────────────


@needs_gateway
def test_export_tool_definitions_format():
    mock_user = {"id": "test-user", "email": "test@example.com"}
    tools = export_tool_definitions(scope={"opsDomain": "finance_ops"}, current_user=mock_user)
    assert isinstance(tools, list)
    assert len(tools) > 0
    for tool in tools:
        assert "name" in tool
        assert "description" in tool
        assert "input_schema" in tool
        assert isinstance(tool["input_schema"], dict)


# ── Token budget ─────────────────────────────────────────────────────────


def test_estimate_tokens():
    assert estimate_tokens("hello world") >= 1
    assert estimate_tokens("a" * 400) == 100


def test_truncate_to_budget_keeps_priority_order():
    sections = {
        "operation_type": "finance",  # priority 100
        "kb_context": "x" * 10000,   # priority 40, large
        "month_key": "2026-03",       # priority 85
    }
    result = truncate_to_budget(sections, budget_tokens=20)
    assert "operation_type" in result
    assert "month_key" in result


def test_truncate_to_budget_drops_low_priority():
    sections = {
        "operation_type": "x" * 100,
        "kb_context": "y" * 100000,
    }
    result = truncate_to_budget(sections, budget_tokens=30)
    assert "operation_type" in result


def test_response_contract_seed_includes_language_preservation_guardrail():
    backend_dir = Path(__file__).resolve().parents[1]
    seed = yaml.safe_load(
        (backend_dir / "prompts" / "stimulir_response_contract.yaml").read_text(encoding="utf-8")
    )
    content = seed[0]["content"]

    assert "Match the user's language by default." in content
    assert "keep the entire reply in English" in content


def test_quality_gate_seed_rejects_unrequested_translation():
    backend_dir = Path(__file__).resolve().parents[1]
    seed = yaml.safe_load(
        (backend_dir / "prompts" / "stimulir_quality_gate.yaml").read_text(encoding="utf-8")
    )
    content = seed[0]["content"]

    assert "Unrequested translation or foreign-language insertion." in content


# ── Response scorer ──────────────────────────────────────────────────────


def test_heuristic_scorer_empty_response():
    score = score_heuristic(user_message="hello", response="")
    assert score.overall == 0.0
    assert score.method == "heuristic"


def test_heuristic_scorer_good_response():
    score = score_heuristic(
        user_message="What is the total revenue for March?",
        response="The total revenue for March is $45,230. This represents a 12% increase from February. I recommend reviewing the expense breakdown next.",
        tool_calls_made=1,
    )
    assert score.relevance > 0.5
    assert score.factuality > 0.4
    assert score.helpfulness >= 0.5
    assert score.overall > 0.4


def test_heuristic_scorer_vague_response():
    score = score_heuristic(
        user_message="What happened to revenue?",
        response="It depends on many factors. Generally speaking, revenue can vary.",
    )
    assert score.factuality < 0.4


# ── Diagnostic completeness ──────────────────────────────────────────────


def test_assess_task_query_full_data():
    d = assess_task_query(
        tasks_found=5,
        filters_applied={"statuses": ["pending"]},
        business_profile_resolved=True,
        month_key="2026-03",
    )
    assert d.confidence == 1.0
    assert not d.should_ask_user
    assert len(d.missing) == 0


def test_assess_task_query_missing_profile():
    d = assess_task_query(
        tasks_found=0,
        filters_applied=None,
        business_profile_resolved=False,
        month_key=None,
    )
    assert d.confidence < 0.5
    assert d.should_ask_user
    assert "business_profile" in d.missing


def test_assess_mutation_missing_target():
    d = assess_mutation(
        target_found=False,
        authorization_valid=True,
        requires_confirmation=False,
        confirmed=False,
    )
    assert d.confidence == 0.0
    assert not d.has_primary_data


# ── Runtime policy ───────────────────────────────────────────────────────


def test_finance_sandbox_not_allowed():
    assert not is_sandbox_allowed("finance", "workspace")
    assert not is_sandbox_allowed("finance_ops", "task")


def test_engineering_sandbox_allowed():
    assert is_sandbox_allowed("engineering", "workspace")
    assert is_sandbox_allowed("engineering_ops", "task")


def test_engineering_setup_sandbox_not_allowed():
    assert not is_sandbox_allowed("engineering", "setup")


def test_policy_has_max_tool_turns():
    policy = get_runtime_policy("engineering", "workspace")
    assert policy.max_tool_turns == 15
    assert policy.token_budget == 150_000


def test_unknown_domain_returns_default():
    policy = get_runtime_policy("unknown_domain", "workspace")
    assert not policy.sandbox_allowed
    assert policy.max_tool_turns == 5
