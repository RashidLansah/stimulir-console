from __future__ import annotations

import os
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")

from app.services import adapter_runtime_selector as selector
from app.services.adapter_control_plane import AdapterSelectionRequest, LOCAL_RUNTIME_MODE, PEER_RUNTIME_MODE
from app.services.adapter_registry_service import SemanticRuntimePolicyCandidate


def _policy(*, business_profile_id, manifest_id, scope_key, base_skill_id=None, selection_mode="semantic_business_scope"):
    now = datetime.utcnow()
    return SimpleNamespace(
        id=uuid4(),
        business_profile_id=business_profile_id,
        scope_type="business_pattern_pack",
        scope_key=scope_key,
        base_skill_id=base_skill_id,
        base_model_id="Qwen/Qwen3-4B-Instruct-2507",
        manifest_id=manifest_id,
        status="active",
        requires_adapter=True,
        selection_mode=selection_mode,
        priority=100,
        created_at=now,
        updated_at=now,
    )


def _manifest(*, business_profile_id, scope_key, base_skill_id=None):
    now = datetime.utcnow()
    return SimpleNamespace(
        id=uuid4(),
        internalization_pack_id=uuid4(),
        business_profile_id=business_profile_id,
        scope_type="business_pattern_pack",
        scope_key=scope_key,
        base_skill_id=base_skill_id,
        base_skill_version=None,
        base_model_id="Qwen/Qwen3-4B-Instruct-2507",
        adapter_version=3,
        artifact_uri="hf://buckets/tosi-n/hybrie-mount/adapters/test/3/adapter_model.safetensors",
        artifact_hash="sha256:deadbeef",
        adapter_id="adapter-test-3",
        status="active",
        quality_score=0.92,
        validation_summary={"semantic_probe": {"status": "passed"}},
        promotion_reason="compiled from recurring invoice approval patterns",
        created_at=now,
        validated_at=now,
        activated_at=now,
        last_used_at=now,
        expires_at=now + timedelta(days=1),
    )


@pytest.mark.asyncio
async def test_select_adapter_uses_semantic_candidate_when_exact_policy_missing(monkeypatch):
    business_profile_id = uuid4()
    manifest = _manifest(business_profile_id=business_profile_id, scope_key="invoice-approval")
    policy = _policy(
        business_profile_id=business_profile_id,
        manifest_id=manifest.id,
        scope_key="invoice-approval",
    )
    candidate = SemanticRuntimePolicyCandidate(
        policy=policy,
        manifest=manifest,
        pack=None,
        score=73.0,
        score_detail={"token_overlap": ["invoice", "approval"]},
    )
    db = SimpleNamespace(add=Mock(), flush=AsyncMock())

    monkeypatch.setattr(selector, "list_runtime_activation_policies", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        selector,
        "resolve_semantic_runtime_policy_candidate",
        AsyncMock(return_value=(candidate, None, None)),
    )
    record_usage = AsyncMock()
    monkeypatch.setattr(selector, "record_manifest_usage", record_usage)
    monkeypatch.setattr(selector, "get_manifest_by_id", AsyncMock())

    request = AdapterSelectionRequest(
        business_profile_id=business_profile_id,
        base_model_id="Qwen/Qwen3-4B-Instruct-2507",
        scope_type="business_pattern_pack",
        scope_key=str(business_profile_id),
        request_scope={"selection_query": "Use the invoice approval process for this business."},
        runtime_mode=LOCAL_RUNTIME_MODE,
    )

    result = await selector.select_adapter(db, request)

    assert result.is_selected is True
    assert result.adapter_id == manifest.adapter_id
    assert result.runtime_context["selection_strategy"] == "semantic"
    assert result.runtime_context["semantic_match"]["score"] == 73.0
    record_usage.assert_awaited_once_with(db, manifest_id=manifest.id)


@pytest.mark.asyncio
async def test_select_adapter_fails_closed_when_semantic_candidate_is_ambiguous(monkeypatch):
    business_profile_id = uuid4()
    db = SimpleNamespace(add=Mock(), flush=AsyncMock())

    monkeypatch.setattr(selector, "list_runtime_activation_policies", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        selector,
        "resolve_semantic_runtime_policy_candidate",
        AsyncMock(
            return_value=(
                None,
                "ambiguous_policy",
                "semantic selection matched multiple active runtime activation policies",
            )
        ),
    )

    request = AdapterSelectionRequest(
        business_profile_id=business_profile_id,
        base_model_id="Qwen/Qwen3-4B-Instruct-2507",
        scope_type="business_pattern_pack",
        scope_key=str(business_profile_id),
        request_scope={"selection_query": "Which payment approvals apply here?"},
        runtime_mode=LOCAL_RUNTIME_MODE,
    )

    result = await selector.select_adapter(db, request, record_activation=False)

    assert result.is_selected is False
    assert result.failure_code == "ambiguous_policy"
    assert "multiple active runtime activation policies" in (result.failure_detail or "")


@pytest.mark.asyncio
async def test_select_adapter_fails_closed_when_semantic_candidate_is_missing(monkeypatch):
    business_profile_id = uuid4()
    db = SimpleNamespace(add=Mock(), flush=AsyncMock())

    monkeypatch.setattr(selector, "list_runtime_activation_policies", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        selector,
        "resolve_semantic_runtime_policy_candidate",
        AsyncMock(
            return_value=(
                None,
                "missing_active_policy",
                "no active semantic runtime activation policy matched this request",
            )
        ),
    )

    request = AdapterSelectionRequest(
        business_profile_id=business_profile_id,
        base_model_id="Qwen/Qwen3-4B-Instruct-2507",
        scope_type="business_pattern_pack",
        scope_key=str(business_profile_id),
        request_scope={"selection_query": "Use the payroll controls context."},
        runtime_mode=LOCAL_RUNTIME_MODE,
    )

    result = await selector.select_adapter(db, request, record_activation=False)

    assert result.is_selected is False
    assert result.failure_code == "missing_active_policy"
    assert "semantic runtime activation policy" in (result.failure_detail or "")


@pytest.mark.asyncio
async def test_select_adapter_preserves_peer_runtime_mode(monkeypatch):
    business_profile_id = uuid4()
    manifest = _manifest(business_profile_id=business_profile_id, scope_key="invoice-approval")
    policy = _policy(
        business_profile_id=business_profile_id,
        manifest_id=manifest.id,
        scope_key="invoice-approval",
    )
    db = SimpleNamespace(add=Mock(), flush=AsyncMock())

    monkeypatch.setattr(selector, "list_runtime_activation_policies", AsyncMock(return_value=[policy]))
    monkeypatch.setattr(selector, "get_manifest_by_id", AsyncMock(return_value=manifest))
    monkeypatch.setattr(selector, "record_manifest_usage", AsyncMock())

    request = AdapterSelectionRequest(
        business_profile_id=business_profile_id,
        base_model_id="Qwen/Qwen3-4B-Instruct-2507",
        scope_type="business_pattern_pack",
        scope_key=str(business_profile_id),
        request_scope={"selection_query": "Use the invoice approval process for this business."},
        runtime_mode=PEER_RUNTIME_MODE,
    )

    result = await selector.select_adapter(db, request)

    assert result.is_selected is True
    assert result.runtime_mode == PEER_RUNTIME_MODE
