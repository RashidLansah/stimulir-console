"""Planner / worker / verifier pattern on top of the Choreo durable engine.

This package adds the Cursor `/orchestrate` plugin pattern (Plan + Handoff +
classified failures + verifier verdicts) as composable primitives. Workers
and verifiers can be invoked from Choreo durable functions via `step.run`,
or directly via `run_plan` for tests and short-path callers.

The Choreo SDK already gives us durable step replay; this layer adds the
*shape* of the work — what a plan looks like, what a worker hands off, how
a failure is classified, what a verdict means.
"""
from app.services.choreo_orchestrate.failure_classifier import (
    FailureClassification,
    FailureMode,
    FailureSignal,
    RetryStrategy,
    classify_failure,
)
from app.services.choreo_orchestrate.handoff import (
    Handoff,
    HandoffStatus,
    VerifierVerdict,
)
from app.services.choreo_orchestrate.plan import (
    Plan,
    PlanValidationError,
    Task,
    TaskRunStatus,
    TaskType,
)
from app.services.choreo_orchestrate.durable import (
    DEFAULT_FUNCTION_ID,
    DEFAULT_TRIGGER_EVENT,
    make_orchestrate_handler,
    publish_plan,
    register_orchestrate_function,
)
from app.services.choreo_orchestrate.capabilities_spawner import (
    CapabilitiesGatewaySpawner,
    CapabilityDispatcher,
)
from app.services.choreo_orchestrate.finance_dispatch import (
    build_financial_modeling_plan,
    dispatch_financial_modeling,
)
from app.services.choreo_orchestrate.growth_dispatch import (
    build_growth_worker_plan,
    dispatch_growth_worker,
)
from app.services.choreo_orchestrate.engineering_dispatch import (
    build_engineering_task_plan,
    dispatch_engineering_task,
)
from app.services.choreo_orchestrate.legal_dispatch import (
    build_compliance_check_plan,
    build_contract_review_plan,
    dispatch_compliance_check,
    dispatch_contract_review,
)
from app.services.choreo_orchestrate.llm_spawner import (
    LLMSpawner,
    parse_handoff_text,
)
from app.services.choreo_orchestrate.handler_retry_glue import (
    consume_retry_hint,
    diagnose_for_evidence,
    format_retry_hint_block,
)
from app.services.choreo_orchestrate.retry_hint import (
    CHOREO_RETRY_EVIDENCE_KEY,
    FAILURE_MODES,
    FAILURE_MODE_EXTAPP_FAILED,
    FAILURE_MODE_INCOMPLETE_TEXT,
    FAILURE_MODE_MALFORMED_JSON,
    FAILURE_MODE_MISSING_ARTIFACT,
    FAILURE_MODE_OTHER,
    FAILURE_MODE_WRONG_CAPABILITY,
    RetryFailureMode,
    RetryHint,
    WORKER_ARG_RETRY_HINT_KEY,
    build_retry_hint,
    detect_extapp_failure,
    detect_incomplete_text,
    detect_malformed_json,
    detect_missing_artifact,
    diagnose_worker_failure,
    parse_retry_hint,
)
from app.services.choreo_orchestrate.runner import (
    HandoffSink,
    PlanResult,
    run_plan,
)
from app.services.choreo_orchestrate.sinks import (
    fan_out,
    make_db_sink,
    make_logging_sink,
)
from app.services.choreo_orchestrate.spawner import (
    FakeSpawner,
    Spawner,
    SpawnerError,
)

__all__ = [
    "CapabilitiesGatewaySpawner",
    "CapabilityDispatcher",
    "DEFAULT_FUNCTION_ID",
    "DEFAULT_TRIGGER_EVENT",
    "FailureClassification",
    "FailureMode",
    "FailureSignal",
    "FakeSpawner",
    "Handoff",
    "HandoffSink",
    "HandoffStatus",
    "LLMSpawner",
    "Plan",
    "PlanResult",
    "PlanValidationError",
    "RetryStrategy",
    "Spawner",
    "SpawnerError",
    "Task",
    "TaskRunStatus",
    "TaskType",
    "VerifierVerdict",
    "build_compliance_check_plan",
    "build_contract_review_plan",
    "build_financial_modeling_plan",
    "build_engineering_task_plan",
    "build_growth_worker_plan",
    "build_retry_hint",
    "CHOREO_RETRY_EVIDENCE_KEY",
    "consume_retry_hint",
    "detect_extapp_failure",
    "diagnose_for_evidence",
    "format_retry_hint_block",
    "detect_incomplete_text",
    "detect_malformed_json",
    "detect_missing_artifact",
    "diagnose_worker_failure",
    "FAILURE_MODES",
    "FAILURE_MODE_EXTAPP_FAILED",
    "FAILURE_MODE_INCOMPLETE_TEXT",
    "FAILURE_MODE_MALFORMED_JSON",
    "FAILURE_MODE_MISSING_ARTIFACT",
    "FAILURE_MODE_OTHER",
    "FAILURE_MODE_WRONG_CAPABILITY",
    "RetryFailureMode",
    "parse_retry_hint",
    "RetryHint",
    "WORKER_ARG_RETRY_HINT_KEY",
    "classify_failure",
    "dispatch_compliance_check",
    "dispatch_contract_review",
    "dispatch_financial_modeling",
    "dispatch_engineering_task",
    "dispatch_growth_worker",
    "fan_out",
    "make_db_sink",
    "make_logging_sink",
    "make_orchestrate_handler",
    "parse_handoff_text",
    "publish_plan",
    "register_orchestrate_function",
    "run_plan",
]
