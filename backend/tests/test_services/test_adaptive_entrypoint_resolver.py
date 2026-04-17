from __future__ import annotations

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.services import adaptive_entrypoint_resolver as resolver
from app.services.adapter_control_plane import SCOPE_BUSINESS_PATTERN, SCOPE_SKILL_ADAPTATION
from app.services.adapter_registry_service import SemanticRuntimePolicyCandidate
from app.services.skill_loader import SkillDefinition


def _candidate(*, scope_type: str, scope_key: str, score: float) -> SemanticRuntimePolicyCandidate:
    policy = type(
        "Policy",
        (),
        {
            "scope_type": scope_type,
            "scope_key": scope_key,
            "base_skill_id": None,
            "priority": 100,
            "created_at": None,
            "updated_at": None,
        },
    )()
    manifest = type(
        "Manifest",
        (),
        {
            "scope_type": scope_type,
            "scope_key": scope_key,
            "base_skill_id": None,
            "promotion_reason": "semantic match",
            "quality_score": 0.9,
            "activated_at": None,
            "created_at": None,
        },
    )()
    return SemanticRuntimePolicyCandidate(
        policy=policy,
        manifest=manifest,
        pack=None,
        score=score,
        score_detail={"score": score},
    )


@pytest.mark.asyncio
async def test_prepare_adaptive_entrypoint_context_prefers_semantic_business_scope(monkeypatch):
    business_profile_id = uuid4()
    db = AsyncMock()

    monkeypatch.setattr(resolver.settings, "ADAPTIVE_EXECUTION_ENABLED", True, raising=False)
    monkeypatch.setattr(resolver.settings, "ADAPTIVE_EXECUTION_AUTO_SELECT_BUSINESS_PATTERNS", True, raising=False)
    monkeypatch.setattr(resolver.settings, "ADAPTIVE_EXECUTION_BASE_MODEL_ID", "Qwen/Qwen3-4B-Instruct-2507", raising=False)
    monkeypatch.setattr(resolver, "match_skill", AsyncMock(return_value=None))

    async def resolve_candidate(*args, **kwargs):
        if kwargs["scope_type"] == SCOPE_BUSINESS_PATTERN:
            return _candidate(
                scope_type=SCOPE_BUSINESS_PATTERN,
                scope_key=str(business_profile_id),
                score=42.0,
            )
        return None

    monkeypatch.setattr(resolver, "_resolve_candidate", AsyncMock(side_effect=resolve_candidate))

    ctx = await resolver.prepare_adaptive_entrypoint_context(
        db,
        business_profile_id=business_profile_id,
        ops_domain="finance_ops",
        context={},
        active_skill_meta=None,
        selection_query="What should I prioritize this month?",
    )

    assert ctx["adaptive_scope_type"] == SCOPE_BUSINESS_PATTERN
    assert ctx["adaptive_scope_key"] == str(business_profile_id)
    assert ctx["adaptive_scope_resolution"] == "semantic_business_scope"
    assert ctx["adaptive_scope_score"] == 42.0


@pytest.mark.asyncio
async def test_prepare_adaptive_entrypoint_context_prefers_semantic_skill_scope(monkeypatch):
    business_profile_id = uuid4()
    db = AsyncMock()

    monkeypatch.setattr(resolver.settings, "ADAPTIVE_EXECUTION_ENABLED", True, raising=False)
    monkeypatch.setattr(resolver.settings, "ADAPTIVE_EXECUTION_AUTO_SELECT_BUSINESS_PATTERNS", True, raising=False)
    monkeypatch.setattr(resolver.settings, "ADAPTIVE_EXECUTION_BASE_MODEL_ID", "Qwen/Qwen3-4B-Instruct-2507", raising=False)
    monkeypatch.setattr(
        resolver,
        "match_skill",
        AsyncMock(
            return_value=SkillDefinition(
                schema={"id": "finance_task_status", "name": "Finance Task Status", "domain": "finance_ops", "version": "1.4.0"},
                skill_md="# Finance Task Status",
            )
        ),
    )

    async def resolve_candidate(*args, **kwargs):
        if kwargs["scope_type"] == SCOPE_SKILL_ADAPTATION:
            return _candidate(
                scope_type=SCOPE_SKILL_ADAPTATION,
                scope_key="finance_task_status@1.4.0",
                score=61.0,
            )
        if kwargs["scope_type"] == SCOPE_BUSINESS_PATTERN:
            return _candidate(
                scope_type=SCOPE_BUSINESS_PATTERN,
                scope_key=str(business_profile_id),
                score=23.0,
            )
        return None

    monkeypatch.setattr(resolver, "_resolve_candidate", AsyncMock(side_effect=resolve_candidate))

    ctx = await resolver.prepare_adaptive_entrypoint_context(
        db,
        business_profile_id=business_profile_id,
        ops_domain="finance_ops",
        context={},
        active_skill_meta=None,
        selection_query="What's the status of my tasks this month?",
    )

    assert ctx["adaptive_scope_type"] == SCOPE_SKILL_ADAPTATION
    assert ctx["adaptive_scope_key"] == "finance_task_status@1.4.0"
    assert ctx["adaptive_scope_resolution"] == "semantic_skill_scope"
    assert ctx["adaptive_skill_id"] == "finance_task_status"
    assert ctx["adaptive_skill_version"] == "1.4.0"
