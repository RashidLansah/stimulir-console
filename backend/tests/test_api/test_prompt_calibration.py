"""Unit tests for prompt calibration helpers."""

from app.services.prompt_calibration import build_prompt_calibration_variables


def test_prompt_calibration_finance_defaults():
    variables = build_prompt_calibration_variables("finance_ops", context={"operation_type": "month_end_close"})
    assert variables["workspace_domain"] == "finance_ops"
    assert variables["primary_objective"].lower().startswith("close books")
    assert variables["response_rhythm"] == "Business stake -> evidence -> recommendation."
    assert variables["operator_role"] == "Finance operator"


def test_prompt_calibration_prefers_profile_and_context_fields():
    variables = build_prompt_calibration_variables(
        "growth",
        context={
            "operation_type": "pipeline_review",
            "operator_role": "Revenue leader",
            "risk_tolerance": "Aggressive with guardrails",
            "decision_style": "Fast and empirical",
            "primary_objective": "Convert high-intent signals into meetings.",
        },
        profile_name="Acme Corporation",
        profile_industry="SaaS",
    )
    assert variables["workspace_domain"] == "growth"
    assert variables["company_name"] == "Acme Corporation"
    assert variables["industry"] == "SaaS"
    assert variables["operator_role"] == "Revenue leader"
    assert variables["risk_tolerance"] == "Aggressive with guardrails"
    assert variables["decision_style"] == "Fast and empirical"
    assert variables["primary_objective"] == "Convert high-intent signals into meetings."
