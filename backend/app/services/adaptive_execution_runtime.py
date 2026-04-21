"""Adaptive execution runtime integration helpers.

This module bridges the Postgres-backed adaptive execution control plane into
the existing Stimulir chat/orchestrator flow. It does not introduce a second
runtime. It only resolves approved manifests/policies and stamps strict
fail-closed metadata for HybrIE.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Optional
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.services.adapter_control_plane import (
    ACTIVATION_STATUS_EXECUTED,
    ACTIVATION_STATUS_FAILED,
    ACTIVATION_STATUS_LOADED,
    AdapterSelectionRequest,
    AdapterSelectionResult,
    LOCAL_RUNTIME_MODE,
    PEER_RUNTIME_MODE,
    SCOPE_BUSINESS_PATTERN,
    SCOPE_SKILL_ADAPTATION,
)
from app.services.adapter_runtime_selector import record_runtime_activation, select_adapter
from app.services.adapter_runtime_sync import (
    AdapterRuntimeSyncError,
    ensure_selection_adapter_registered,
)
from app.services.workspace_peer_scheduler import select_workspace_peer_execution_plan

PLATFORM_MODEL_MODE_LLM_DIRECT = "llm_direct"
PLATFORM_MODEL_MODE_D2L_ONLY = "d2l_only"
PLATFORM_MODEL_MODE_D2L_CHAIN = "d2l_chain"
_PLATFORM_MODEL_MODES = {
    PLATFORM_MODEL_MODE_LLM_DIRECT,
    PLATFORM_MODEL_MODE_D2L_ONLY,
    PLATFORM_MODEL_MODE_D2L_CHAIN,
}


class AdaptiveExecutionSelectionError(RuntimeError):
    """Raised when a strict adaptive execution request cannot be resolved."""

    def __init__(self, selection: AdapterSelectionResult) -> None:
        self.selection = selection
        message = selection.failure_detail or selection.failure_code or "adaptive execution selection failed"
        super().__init__(message)

    @property
    def failure_code(self) -> str:
        return self.selection.failure_code or "adaptive_execution_failed"

    @property
    def failure_detail(self) -> str:
        return self.selection.failure_detail or self.failure_code


def adaptive_execution_enabled() -> bool:
    return bool(getattr(settings, "ADAPTIVE_EXECUTION_ENABLED", False))


def default_skill_scope_key(skill_id: str, skill_version: str | None = None) -> str:
    base = str(skill_id or "").strip()
    version = str(skill_version or "").strip()
    if not base:
        raise ValueError("skill_id is required for adaptive skill scope")
    return f"{base}@{version}" if version else base


def adaptive_execution_requested(
    context: dict[str, Any] | None,
    *,
    active_skill_meta: dict[str, Any] | None = None,
) -> bool:
    if not adaptive_execution_enabled():
        return False
    ctx = context or {}
    explicit_mode = _explicit_platform_model_mode(ctx)
    if explicit_mode == PLATFORM_MODEL_MODE_LLM_DIRECT:
        return False
    if explicit_mode in {PLATFORM_MODEL_MODE_D2L_ONLY, PLATFORM_MODEL_MODE_D2L_CHAIN}:
        return True
    if _truthy(
        ctx,
        "adaptive_execution",
        "adaptive_execution_required",
        "context_internalization",
        "context_internalization_required",
        "strict_adaptive_execution",
    ):
        return True
    if active_skill_meta and bool(getattr(settings, "ADAPTIVE_EXECUTION_AUTO_SELECT_SKILL_ADAPTERS", True)):
        return True
    if bool(getattr(settings, "ADAPTIVE_EXECUTION_AUTO_SELECT_BUSINESS_PATTERNS", True)):
        return True
    return False


def resolve_platform_model_mode(
    context: dict[str, Any] | None,
    selection: AdapterSelectionResult | None = None,
) -> str:
    ctx = context or {}
    explicit_mode = _explicit_platform_model_mode(ctx)
    if explicit_mode:
        return explicit_mode
    if selection is not None or adaptive_execution_requested(ctx):
        configured_default = _normalize_platform_model_mode(
            getattr(settings, "ADAPTIVE_EXECUTION_DEFAULT_PLATFORM_MODEL_MODE", None)
        )
        return configured_default or PLATFORM_MODEL_MODE_D2L_CHAIN
    return PLATFORM_MODEL_MODE_LLM_DIRECT


def platform_model_mode_requires_adaptive(mode: str | None) -> bool:
    return _normalize_platform_model_mode(mode) in {
        PLATFORM_MODEL_MODE_D2L_ONLY,
        PLATFORM_MODEL_MODE_D2L_CHAIN,
    }


def adaptive_inference_overrides(
    context: dict[str, Any] | None,
    selection: AdapterSelectionResult | None,
) -> dict[str, Any]:
    """Build inference kwargs for an adaptive request.

    Direct/native adaptive requests must always carry metadata so the
    inference router preserves the explicit local execution mode instead of
    falling back to its cloud default. Only `d2l_only` needs a base-model
    override; `d2l_chain` still needs the metadata.
    """

    if selection is None:
        return {}

    platform_model_mode = resolve_platform_model_mode(context, selection)
    if not platform_model_mode_requires_adaptive(platform_model_mode):
        return {}

    overrides: dict[str, Any] = {
        "metadata": dict((context or {}).get("_adaptive_execution") or selection.as_metadata()),
    }
    if platform_model_mode == PLATFORM_MODEL_MODE_D2L_ONLY:
        overrides["model"] = selection.base_model_id
    return overrides


async def maybe_select_adaptive_execution(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    ops_domain: str,
    context: dict[str, Any] | None,
    active_skill_meta: dict[str, Any] | None = None,
    skill_execution_id: UUID | None = None,
) -> AdapterSelectionResult | None:
    ctx = context or {}
    explicit_mode = _explicit_platform_model_mode(ctx)
    if not adaptive_execution_enabled():
        if explicit_mode and platform_model_mode_requires_adaptive(explicit_mode):
            raise AdaptiveExecutionSelectionError(
                AdapterSelectionResult(
                    selected=False,
                    failure_code="adaptive_execution_disabled",
                    failure_detail="Adaptive execution is disabled and cannot satisfy the requested platform model mode.",
                    business_profile_id=business_profile_id,
                    base_model_id=_text(ctx.get("adaptive_base_model_id")) or settings.ADAPTIVE_EXECUTION_BASE_MODEL_ID,
                    runtime_mode=_text(ctx.get("adaptive_runtime_mode")) or settings.ADAPTIVE_EXECUTION_RUNTIME_MODE or LOCAL_RUNTIME_MODE,
                )
            )
        return None

    if not adaptive_execution_requested(ctx, active_skill_meta=active_skill_meta):
        return None

    explicit_scope_type = _text(
        ctx.get("adaptive_scope_type")
        or ctx.get("internalization_scope_type")
        or ctx.get("scope_type_override")
    )
    explicit_scope_key = _text(
        ctx.get("adaptive_scope_key")
        or ctx.get("internalization_scope_key")
        or ctx.get("scope_key_override")
    )
    skill_id = _text(
        (active_skill_meta or {}).get("skill_id")
        or ctx.get("adaptive_skill_id")
        or ctx.get("base_skill_id")
    )
    skill_version = _text(
        (active_skill_meta or {}).get("skill_version")
        or ctx.get("adaptive_skill_version")
        or ctx.get("base_skill_version")
    )

    if explicit_scope_type:
        scope_type = explicit_scope_type
        strict_required = True
    elif explicit_mode in {PLATFORM_MODEL_MODE_D2L_ONLY, PLATFORM_MODEL_MODE_D2L_CHAIN}:
        if skill_id and bool(getattr(settings, "ADAPTIVE_EXECUTION_AUTO_SELECT_SKILL_ADAPTERS", True)):
            scope_type = SCOPE_SKILL_ADAPTATION
        else:
            scope_type = SCOPE_BUSINESS_PATTERN
        strict_required = True
    elif skill_id and bool(getattr(settings, "ADAPTIVE_EXECUTION_AUTO_SELECT_SKILL_ADAPTERS", True)):
        scope_type = SCOPE_SKILL_ADAPTATION
        strict_required = False
    elif bool(getattr(settings, "ADAPTIVE_EXECUTION_AUTO_SELECT_BUSINESS_PATTERNS", True)):
        scope_type = SCOPE_BUSINESS_PATTERN
        strict_required = False
    else:
        return None

    if scope_type == SCOPE_SKILL_ADAPTATION:
        scope_key = explicit_scope_key or default_skill_scope_key(skill_id or "", skill_version)
    elif scope_type == SCOPE_BUSINESS_PATTERN:
        scope_key = explicit_scope_key or str(business_profile_id)
    else:
        scope_key = explicit_scope_key or str(business_profile_id)

    request = AdapterSelectionRequest(
        business_profile_id=business_profile_id,
        base_model_id=_text(ctx.get("adaptive_base_model_id")) or settings.ADAPTIVE_EXECUTION_BASE_MODEL_ID,
        scope_type=scope_type,
        scope_key=scope_key,
        skill_id=skill_id,
        skill_version=skill_version,
        ops_domain=ops_domain,
        runtime_mode=_text(ctx.get("adaptive_runtime_mode")) or settings.ADAPTIVE_EXECUTION_RUNTIME_MODE or LOCAL_RUNTIME_MODE,
        request_scope=_selection_request_scope(
            context=ctx,
            business_profile_id=business_profile_id,
            ops_domain=ops_domain,
            active_skill_meta=active_skill_meta,
            skill_execution_id=skill_execution_id,
            scope_type=scope_type,
            scope_key=scope_key,
        ),
    )

    selection = await select_adapter(
        db,
        request,
        record_activation=True,
        skill_execution_id=skill_execution_id,
    )
    if selection.is_selected:
        peer_plan = await select_workspace_peer_execution_plan(
            db,
            business_profile_id=business_profile_id,
            platform_model_mode=resolve_platform_model_mode(ctx, selection),
            preferred_peer_id=_text(
                ctx.get("preferred_peer_id")
                or ctx.get("adaptive_preferred_peer_id")
                or ctx.get("peer_id")
            ),
        )
        if peer_plan is not None:
            runtime_context = dict(selection.runtime_context or {})
            runtime_context["peer_execution"] = peer_plan.as_metadata()
            selection = replace(
                selection,
                runtime_mode=PEER_RUNTIME_MODE,
                runtime_context=runtime_context,
            )
        try:
            await ensure_selection_adapter_registered(db, selection=selection)
        except AdapterRuntimeSyncError as exc:
            failure_detail = str(exc)
            failed_selection = replace(
                selection,
                selected=False,
                failure_code="adapter_load_failed",
                failure_detail=failure_detail,
            )
            await record_runtime_activation(
                db,
                selection=failed_selection,
                skill_execution_id=skill_execution_id,
                status=ACTIVATION_STATUS_FAILED,
                failure_code="adapter_load_failed",
                failure_detail=failure_detail,
            )
            raise AdaptiveExecutionSelectionError(failed_selection) from exc
        return selection

    # Missing policy means "not configured yet". Any other failure is a real
    # registry/runtime problem and should fail closed.
    if selection.failure_code == "missing_active_policy" and not strict_required:
        return None

    raise AdaptiveExecutionSelectionError(selection)


def merge_adaptive_execution_context(
    context: dict[str, Any] | None,
    selection: AdapterSelectionResult,
) -> dict[str, Any]:
    ctx = dict(context or {})
    platform_model_mode = resolve_platform_model_mode(ctx, selection)
    execution_mode = _selection_execution_mode(selection)
    preferred_peer_id = _selection_preferred_peer_id(selection)
    metadata = selection.as_metadata()
    metadata.update(
        {
            "adaptive_execution": True,
            "adaptive_execution_mode": platform_model_mode,
            "platform_model_mode": platform_model_mode,
            "execution_mode": execution_mode,
            "runtime_mode": selection.runtime_mode or LOCAL_RUNTIME_MODE,
            "strict_no_fallback": True,
            "fail_closed": True,
            "base_skill_id": selection.skill_id,
            "base_skill_version": selection.skill_version,
            "adapter_manifest_id": str(selection.manifest_id) if selection.manifest_id else None,
            "activation_policy_id": str(selection.policy_id) if selection.policy_id else None,
            "adapter_version": (selection.manifest or {}).get("adapter_version"),
            "selection_mode": (selection.policy or {}).get("selection_mode"),
            "preferred_peer_id": preferred_peer_id,
        }
    )
    ctx["adaptive_execution"] = True
    ctx["adaptive_execution_required"] = True
    ctx["context_internalization"] = True
    ctx["context_internalization_required"] = True
    ctx["no_fallback"] = True
    ctx["strict_no_fallback"] = True
    ctx["fail_closed"] = True
    ctx["adaptive_execution_mode"] = platform_model_mode
    ctx["platform_model_mode"] = platform_model_mode
    ctx["runtime_mode"] = selection.runtime_mode or LOCAL_RUNTIME_MODE
    ctx["execution_mode"] = execution_mode
    ctx["base_model_id"] = selection.base_model_id
    ctx["adapter_id"] = selection.adapter_id
    ctx["adapter_manifest_id"] = str(selection.manifest_id) if selection.manifest_id else None
    ctx["activation_policy_id"] = str(selection.policy_id) if selection.policy_id else None
    ctx["scope_type"] = selection.scope_type
    ctx["scope_key"] = selection.scope_key
    if preferred_peer_id:
        ctx["preferred_peer_id"] = preferred_peer_id
    ctx["_adaptive_execution"] = metadata
    ctx["adaptive_execution_metadata"] = metadata
    ctx["sandbox_enabled"] = False
    ctx["sandbox_mode"] = "off"
    return ctx


def _selection_execution_mode(selection: AdapterSelectionResult) -> str:
    runtime_context = selection.runtime_context or {}
    peer_execution = runtime_context.get("peer_execution")
    if isinstance(peer_execution, dict):
        execution_mode = _text(peer_execution.get("execution_mode"))
        if execution_mode:
            return execution_mode
    if (selection.runtime_mode or "").strip() == PEER_RUNTIME_MODE:
        return "local"
    return "local"


def _selection_preferred_peer_id(selection: AdapterSelectionResult) -> str | None:
    runtime_context = selection.runtime_context or {}
    peer_execution = runtime_context.get("peer_execution")
    if not isinstance(peer_execution, dict):
        return None
    return _text(peer_execution.get("peer_id"))


def selection_from_context(context: dict[str, Any] | None) -> AdapterSelectionResult | None:
    metadata = dict((context or {}).get("_adaptive_execution") or {})
    if not metadata or not metadata.get("selected"):
        return None
    business_profile_id = _uuid(metadata.get("business_profile_id"))
    policy_id = _uuid(metadata.get("policy_id") or metadata.get("activation_policy_id"))
    manifest_id = _uuid(metadata.get("manifest_id") or metadata.get("adapter_manifest_id"))
    if not business_profile_id or not policy_id or not manifest_id:
        return None
    return AdapterSelectionResult(
        selected=True,
        failure_code=None,
        failure_detail=None,
        business_profile_id=business_profile_id,
        scope_type=_text(metadata.get("scope_type")),
        scope_key=_text(metadata.get("scope_key")),
        skill_id=_text(metadata.get("skill_id")),
        skill_version=_text(metadata.get("skill_version")),
        base_model_id=_text(metadata.get("base_model_id")),
        policy_id=policy_id,
        manifest_id=manifest_id,
        adapter_id=_text(metadata.get("adapter_id")),
        artifact_uri=_text(metadata.get("artifact_uri")),
        artifact_hash=_text(metadata.get("artifact_hash")),
        runtime_mode=_text(metadata.get("runtime_mode")) or LOCAL_RUNTIME_MODE,
        runtime_context=dict(metadata.get("runtime_context") or {}),
        policy={},
        manifest={},
    )


async def record_adaptive_execution_loaded(
    db: AsyncSession,
    *,
    selection: AdapterSelectionResult,
    skill_execution_id: UUID | None = None,
) -> None:
    await record_runtime_activation(
        db,
        selection=selection,
        skill_execution_id=skill_execution_id,
        status=ACTIVATION_STATUS_LOADED,
    )


async def record_adaptive_execution_executed(
    db: AsyncSession,
    *,
    selection: AdapterSelectionResult,
    skill_execution_id: UUID | None = None,
) -> None:
    await record_runtime_activation(
        db,
        selection=selection,
        skill_execution_id=skill_execution_id,
        status=ACTIVATION_STATUS_EXECUTED,
    )


async def record_adaptive_execution_failed(
    db: AsyncSession,
    *,
    selection: AdapterSelectionResult,
    failure_code: str,
    failure_detail: str,
    skill_execution_id: UUID | None = None,
) -> None:
    failed = replace(
        selection,
        selected=False,
        failure_code=failure_code,
        failure_detail=failure_detail,
    )
    await record_runtime_activation(
        db,
        selection=failed,
        skill_execution_id=skill_execution_id,
        status=ACTIVATION_STATUS_FAILED,
        failure_code=failure_code,
        failure_detail=failure_detail,
    )


def _selection_request_scope(
    *,
    context: dict[str, Any],
    business_profile_id: UUID,
    ops_domain: str,
    active_skill_meta: dict[str, Any] | None,
    skill_execution_id: UUID | None,
    scope_type: str,
    scope_key: str,
) -> dict[str, Any]:
    scope = {
        "business_profile_id": str(business_profile_id),
        "ops_domain": ops_domain,
        "scope_type": scope_type,
        "scope_key": scope_key,
        "selection_query": _text(
            context.get("selection_query")
            or context.get("adaptive_selection_query")
            or context.get("user_prompt")
            or context.get("last_user_message")
            or context.get("prompt")
        ),
        "surface_mode": _text(context.get("surface_mode")),
        "thread_type": _text(context.get("thread_type") or context.get("threadType")),
        "chat_mode": _text(context.get("chat_mode") or context.get("chatMode")),
        "session_id": _text(context.get("sessionId") or context.get("chat_session_id")),
        "skill_execution_id": str(skill_execution_id) if skill_execution_id else None,
    }
    if active_skill_meta:
        scope["active_skill"] = {
            "skill_id": _text(active_skill_meta.get("skill_id")),
            "skill_version": _text(active_skill_meta.get("skill_version")),
            "output_format": _text(active_skill_meta.get("output_format")),
        }
    return {key: value for key, value in scope.items() if value not in (None, "", {}, [])}


def _text(value: Any) -> Optional[str]:
    text = str(value or "").strip()
    return text or None


def _normalize_platform_model_mode(value: Any) -> Optional[str]:
    text = _text(value)
    if not text:
        return None
    normalized = text.lower().strip()
    if normalized in _PLATFORM_MODEL_MODES:
        return normalized
    return None


def _explicit_platform_model_mode(context: dict[str, Any]) -> Optional[str]:
    nested = context.get("_adaptive_execution")
    nested_mode = None
    if isinstance(nested, dict):
        nested_mode = (
            nested.get("platform_model_mode")
            or nested.get("platformModelMode")
            or nested.get("adaptive_execution_mode")
            or nested.get("model_mode")
        )
    return (
        _normalize_platform_model_mode(
            context.get("platform_model_mode")
            or context.get("platformModelMode")
            or context.get("adaptive_execution_mode")
            or context.get("model_mode")
            or nested_mode
        )
    )


def _truthy(context: dict[str, Any], *keys: str) -> bool:
    for key in keys:
        value = context.get(key)
        if isinstance(value, bool):
            if value:
                return True
            continue
        if str(value or "").strip().lower() in {"1", "true", "yes", "on"}:
            return True
    return False


def _uuid(value: Any) -> UUID | None:
    text = _text(value)
    if not text:
        return None
    try:
        return UUID(text)
    except Exception:
        return None
