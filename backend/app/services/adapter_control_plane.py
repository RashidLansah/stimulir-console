"""Adaptive execution control-plane primitives.

These dataclasses are used by the adapter pack, promotion, registry, validation,
and runtime-selector services. They keep the service layer decoupled from any
future ORM model split while still using the existing Postgres control plane.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from hashlib import sha256
from typing import Any, Optional
from uuid import UUID


SCOPE_BUSINESS_PATTERN = "business_pattern_pack"
SCOPE_SKILL_ADAPTATION = "skill_adaptation_pack"

PACK_STATUS_DRAFT = "draft"
PACK_STATUS_APPROVED = "approved"
PACK_STATUS_COMPILING = "compiling"
PACK_STATUS_COMPILED = "compiled"
PACK_STATUS_REJECTED = "rejected"
PACK_STATUS_SUPERSEDED = "superseded"

JOB_STATUS_QUEUED = "queued"
JOB_STATUS_RUNNING = "running"
JOB_STATUS_SUCCEEDED = "succeeded"
JOB_STATUS_FAILED = "failed"
JOB_STATUS_CANCELLED = "cancelled"

MANIFEST_STATUS_DRAFT = "draft"
MANIFEST_STATUS_VALIDATED = "validated"
MANIFEST_STATUS_ACTIVE = "active"
MANIFEST_STATUS_DEPRECATED = "deprecated"
MANIFEST_STATUS_REVOKED = "revoked"
MANIFEST_STATUS_FAILED = "failed"

VALIDATION_STATUS_PENDING = "pending"
VALIDATION_STATUS_PASSED = "passed"
VALIDATION_STATUS_FAILED = "failed"

POLICY_STATUS_ACTIVE = "active"
POLICY_STATUS_PAUSED = "paused"
POLICY_STATUS_REVOKED = "revoked"

ACTIVATION_STATUS_SELECTED = "selected"
ACTIVATION_STATUS_LOADED = "loaded"
ACTIVATION_STATUS_EXECUTED = "executed"
ACTIVATION_STATUS_FAILED = "failed"

LOCAL_RUNTIME_MODE = "local_gpu"
PEER_RUNTIME_MODE = "peer_gpu"

SELECTION_MODE_EXACT_SKILL = "exact_skill"
SELECTION_MODE_EXACT_BUSINESS_SCOPE = "exact_business_scope"
SELECTION_MODE_SEMANTIC_SKILL = "semantic_skill"
SELECTION_MODE_SEMANTIC_BUSINESS_SCOPE = "semantic_business_scope"

NO_FALLBACK_FAILURE_CODES = {
    "missing_business_profile",
    "missing_scope",
    "missing_base_model",
    "missing_active_policy",
    "ambiguous_policy",
    "missing_active_manifest",
    "invalid_manifest",
    "expired_manifest",
    "artifact_unavailable",
    "runtime_unavailable",
    "adapter_load_failed",
    "execution_failed",
}


def now_utc() -> datetime:
    return datetime.utcnow()


def json_text(value: Any) -> str:
    return json.dumps(value, default=str, sort_keys=True, separators=(",", ":"))


def stable_hash(value: Any) -> str:
    return sha256(json_text(value).encode("utf-8")).hexdigest()


def _uuid_text(value: UUID | str | None) -> str | None:
    if value is None:
        return None
    return str(value)


@dataclass(frozen=True)
class InternalizationPackDraft:
    business_profile_id: UUID
    scope_type: str
    scope_key: str
    base_model_id: str
    title: str
    summary: str
    source_kind: str
    source_refs: list[dict[str, Any]]
    compiled_input: dict[str, Any]
    base_skill_id: Optional[str] = None
    base_skill_version: Optional[str] = None
    pack_version: int = 1
    promotion_reason: Optional[str] = None
    quality_score: Optional[float] = None
    created_by: Optional[UUID] = None
    approved_by: Optional[UUID] = None
    status: str = PACK_STATUS_DRAFT
    created_at: datetime = field(default_factory=now_utc)
    approved_at: Optional[datetime] = None
    supersedes_pack_id: Optional[UUID] = None

    def as_payload(self) -> dict[str, Any]:
        data = asdict(self)
        data["business_profile_id"] = _uuid_text(self.business_profile_id)
        data["created_by"] = _uuid_text(self.created_by)
        data["approved_by"] = _uuid_text(self.approved_by)
        data["supersedes_pack_id"] = _uuid_text(self.supersedes_pack_id)
        data["created_at"] = self.created_at.isoformat()
        data["approved_at"] = self.approved_at.isoformat() if self.approved_at else None
        return data


@dataclass(frozen=True)
class AdapterGenerationJobDraft:
    business_profile_id: UUID
    internalization_pack_id: UUID
    scope_type: str
    scope_key: str
    base_model_id: str
    input_pack_hash: str
    input_payload: dict[str, Any]
    runtime_policy: dict[str, Any]
    trigger_kind: str = "manual"
    base_skill_id: Optional[str] = None
    base_skill_version: Optional[str] = None
    requested_by: Optional[UUID] = None
    status: str = JOB_STATUS_QUEUED
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    error_message: Optional[str] = None
    error_payload: dict[str, Any] = field(default_factory=dict)

    def as_payload(self) -> dict[str, Any]:
        data = asdict(self)
        data["business_profile_id"] = _uuid_text(self.business_profile_id)
        data["internalization_pack_id"] = _uuid_text(self.internalization_pack_id)
        data["requested_by"] = _uuid_text(self.requested_by)
        data["started_at"] = self.started_at.isoformat() if self.started_at else None
        data["completed_at"] = self.completed_at.isoformat() if self.completed_at else None
        return data


@dataclass(frozen=True)
class AdapterManifestRecord:
    id: UUID | None
    internalization_pack_id: UUID | None
    business_profile_id: UUID
    scope_type: str
    scope_key: str
    base_skill_id: Optional[str]
    base_skill_version: Optional[str]
    base_model_id: str
    adapter_version: int
    artifact_uri: str
    artifact_hash: str
    adapter_id: str
    status: str
    quality_score: Optional[float] = None
    validation_summary: dict[str, Any] = field(default_factory=dict)
    promotion_reason: Optional[str] = None
    supersedes_manifest_id: UUID | None = None
    created_at: datetime = field(default_factory=now_utc)
    validated_at: Optional[datetime] = None
    activated_at: Optional[datetime] = None
    last_used_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None

    def as_payload(self) -> dict[str, Any]:
        data = asdict(self)
        data["id"] = _uuid_text(self.id)
        data["internalization_pack_id"] = _uuid_text(self.internalization_pack_id)
        data["business_profile_id"] = _uuid_text(self.business_profile_id)
        data["supersedes_manifest_id"] = _uuid_text(self.supersedes_manifest_id)
        data["created_at"] = self.created_at.isoformat()
        data["validated_at"] = self.validated_at.isoformat() if self.validated_at else None
        data["activated_at"] = self.activated_at.isoformat() if self.activated_at else None
        data["last_used_at"] = self.last_used_at.isoformat() if self.last_used_at else None
        data["expires_at"] = self.expires_at.isoformat() if self.expires_at else None
        return data


@dataclass(frozen=True)
class AdapterValidationRecord:
    adapter_manifest_id: UUID
    validator_kind: str
    status: str = VALIDATION_STATUS_PENDING
    score: Optional[float] = None
    report: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=now_utc)
    completed_at: Optional[datetime] = None

    def as_payload(self) -> dict[str, Any]:
        data = asdict(self)
        data["adapter_manifest_id"] = _uuid_text(self.adapter_manifest_id)
        data["created_at"] = self.created_at.isoformat()
        data["completed_at"] = self.completed_at.isoformat() if self.completed_at else None
        return data


@dataclass(frozen=True)
class RuntimeActivationPolicyRecord:
    id: UUID | None
    business_profile_id: UUID
    scope_type: str
    scope_key: str
    base_skill_id: Optional[str]
    base_model_id: str
    manifest_id: UUID
    status: str
    requires_adapter: bool = True
    selection_mode: str = SELECTION_MODE_SEMANTIC_BUSINESS_SCOPE
    priority: int = 100
    created_at: datetime = field(default_factory=now_utc)
    updated_at: datetime = field(default_factory=now_utc)

    def as_payload(self) -> dict[str, Any]:
        data = asdict(self)
        data["id"] = _uuid_text(self.id)
        data["business_profile_id"] = _uuid_text(self.business_profile_id)
        data["manifest_id"] = _uuid_text(self.manifest_id)
        data["created_at"] = self.created_at.isoformat()
        data["updated_at"] = self.updated_at.isoformat()
        return data


@dataclass(frozen=True)
class RuntimeActivationRecord:
    business_profile_id: UUID
    adapter_manifest_id: UUID
    activation_policy_id: UUID | None
    request_scope: dict[str, Any]
    runtime_mode: str = LOCAL_RUNTIME_MODE
    skill_execution_id: UUID | None = None
    status: str = ACTIVATION_STATUS_SELECTED
    failure_code: Optional[str] = None
    failure_detail: Optional[str] = None
    created_at: datetime = field(default_factory=now_utc)
    completed_at: Optional[datetime] = None

    def as_payload(self) -> dict[str, Any]:
        data = asdict(self)
        data["business_profile_id"] = _uuid_text(self.business_profile_id)
        data["adapter_manifest_id"] = _uuid_text(self.adapter_manifest_id)
        data["activation_policy_id"] = _uuid_text(self.activation_policy_id)
        data["skill_execution_id"] = _uuid_text(self.skill_execution_id)
        data["created_at"] = self.created_at.isoformat()
        data["completed_at"] = self.completed_at.isoformat() if self.completed_at else None
        return data


@dataclass(frozen=True)
class AdapterSelectionRequest:
    business_profile_id: UUID
    base_model_id: str
    scope_type: str
    scope_key: str
    skill_id: str | None = None
    skill_version: str | None = None
    ops_domain: str | None = None
    request_scope: dict[str, Any] = field(default_factory=dict)
    runtime_mode: str = LOCAL_RUNTIME_MODE


@dataclass(frozen=True)
class AdapterSelectionResult:
    selected: bool
    failure_code: str | None
    failure_detail: str | None
    business_profile_id: UUID | None = None
    scope_type: str | None = None
    scope_key: str | None = None
    skill_id: str | None = None
    skill_version: str | None = None
    base_model_id: str | None = None
    policy_id: UUID | None = None
    manifest_id: UUID | None = None
    adapter_id: str | None = None
    artifact_uri: str | None = None
    artifact_hash: str | None = None
    runtime_mode: str = LOCAL_RUNTIME_MODE
    runtime_context: dict[str, Any] = field(default_factory=dict)
    policy: dict[str, Any] = field(default_factory=dict)
    manifest: dict[str, Any] = field(default_factory=dict)

    @property
    def is_selected(self) -> bool:
        return self.selected and not self.failure_code

    def as_metadata(self) -> dict[str, Any]:
        return {
            "adaptive_execution": True,
            "no_fallback": True,
            "runtime_mode": self.runtime_mode,
            "selected": self.selected,
            "failure_code": self.failure_code,
            "failure_detail": self.failure_detail,
            "business_profile_id": str(self.business_profile_id) if self.business_profile_id else None,
            "scope_type": self.scope_type,
            "scope_key": self.scope_key,
            "skill_id": self.skill_id,
            "skill_version": self.skill_version,
            "base_model_id": self.base_model_id,
            "policy_id": str(self.policy_id) if self.policy_id else None,
            "manifest_id": str(self.manifest_id) if self.manifest_id else None,
            "adapter_id": self.adapter_id,
            "artifact_uri": self.artifact_uri,
            "artifact_hash": self.artifact_hash,
            "runtime_context": self.runtime_context,
        }

    def as_headers(self) -> dict[str, str]:
        headers: dict[str, str] = {
            "x-stimulir-adaptive-execution": "true",
            "x-stimulir-no-fallback": "true",
            "x-stimulir-runtime-mode": self.runtime_mode,
        }
        if self.business_profile_id:
            headers["x-stimulir-business-profile-id"] = str(self.business_profile_id)
        if self.scope_type:
            headers["x-stimulir-scope-type"] = self.scope_type
        if self.scope_key:
            headers["x-stimulir-scope-key"] = self.scope_key
        if self.skill_id:
            headers["x-stimulir-skill-id"] = self.skill_id
        if self.skill_version:
            headers["x-stimulir-skill-version"] = self.skill_version
        if self.base_model_id:
            headers["x-stimulir-base-model-id"] = self.base_model_id
        if self.adapter_id:
            headers["x-stimulir-adapter-id"] = self.adapter_id
        if self.artifact_uri:
            headers["x-stimulir-adapter-artifact-uri"] = self.artifact_uri
        if self.artifact_hash:
            headers["x-stimulir-adapter-artifact-hash"] = self.artifact_hash
        if self.policy_id:
            headers["x-stimulir-policy-id"] = str(self.policy_id)
        if self.manifest_id:
            headers["x-stimulir-manifest-id"] = str(self.manifest_id)
        return headers
