from app.services.persona_router import select_persona
import pytest


def test_finance_router_selects_close_controller_for_reconciliation():
    result = select_persona(
        "finance_ops",
        user_prompt="Reconcile all pending lines and close the month",
        context={"operation_type": "month_end_close"},
    )
    assert result.mode == "close_controller"


def test_finance_router_selects_forensic_on_anomaly_language():
    result = select_persona(
        "finance_ops",
        user_prompt="Investigate this suspicious variance and root cause",
        context={"operation_type": "reporting"},
    )
    assert result.mode == "forensic_analyst"


def test_engineering_router_selects_incident_commander_on_outage():
    result = select_persona(
        "engineering_ops",
        user_prompt="Production outage: triage and rollback now",
        context={},
    )
    assert result.mode == "incident_commander"


def test_growth_router_selects_experiment_scientist_for_ab_request():
    result = select_persona(
        "growth",
        user_prompt="Design an A/B test hypothesis for this campaign",
        context={},
    )
    assert result.mode == "experiment_scientist"


def test_router_raises_on_unsupported_domain():
    with pytest.raises(ValueError, match="Unsupported persona routing domain"):
        select_persona("unsupported", user_prompt="hello", context={})
