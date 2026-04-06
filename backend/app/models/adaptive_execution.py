from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.core.database import Base


class InternalizationPackStatus(str, enum.Enum):
    DRAFT = "draft"
    APPROVED = "approved"
    COMPILING = "compiling"
    COMPILED = "compiled"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"


class InternalizationPackScopeType(str, enum.Enum):
    BUSINESS_PATTERN_PACK = "business_pattern_pack"
    SKILL_ADAPTATION_PACK = "skill_adaptation_pack"


class InternalizationPackSourceKind(str, enum.Enum):
    BUSINESS_PATTERN_AGGREGATE = "business_pattern_aggregate"
    SKILL_REFLECTION_AGGREGATE = "skill_reflection_aggregate"
    MANUAL_CURATION = "manual_curation"


class AdapterGenerationJobStatus(str, enum.Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class AdapterManifestStatus(str, enum.Enum):
    DRAFT = "draft"
    VALIDATED = "validated"
    ACTIVE = "active"
    DEPRECATED = "deprecated"
    REVOKED = "revoked"
    FAILED = "failed"


class AdapterValidationKind(str, enum.Enum):
    SEMANTIC_PROBE = "semantic_probe"
    SKILL_EVAL = "skill_eval"
    BUSINESS_PATTERN_EVAL = "business_pattern_eval"
    SMOKE_RUNTIME_LOAD = "smoke_runtime_load"


class AdapterValidationStatus(str, enum.Enum):
    PENDING = "pending"
    PASSED = "passed"
    FAILED = "failed"


class RuntimeActivationPolicyStatus(str, enum.Enum):
    ACTIVE = "active"
    PAUSED = "paused"
    REVOKED = "revoked"


class RuntimeActivationSelectionMode(str, enum.Enum):
    EXACT_SKILL = "exact_skill"
    EXACT_BUSINESS_SCOPE = "exact_business_scope"
    SEMANTIC_SKILL = "semantic_skill"
    SEMANTIC_BUSINESS_SCOPE = "semantic_business_scope"


class RuntimeActivationStatus(str, enum.Enum):
    SELECTED = "selected"
    LOADED = "loaded"
    EXECUTED = "executed"
    FAILED = "failed"


class RuntimeMode(str, enum.Enum):
    LOCAL_GPU = "local_gpu"


class SkillOverlayStatus(str, enum.Enum):
    DRAFT = "draft"
    APPROVED = "approved"
    ACTIVE = "active"
    SUPERSEDED = "superseded"


class InternalizationPack(Base):
    __tablename__ = "internalization_packs"
    __table_args__ = (
        UniqueConstraint(
            "business_profile_id",
            "scope_type",
            "scope_key",
            "pack_version",
            name="uq_internalization_packs_business_scope_version",
        ),
        Index("ix_internalization_packs_business_scope", "business_profile_id", "scope_type", "scope_key"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id"),
        nullable=False,
        index=True,
    )
    scope_type = Column(String, nullable=False, index=True)
    scope_key = Column(String, nullable=False, index=True)
    base_skill_id = Column(String, nullable=True)
    base_skill_version = Column(String, nullable=True)
    base_model_id = Column(String, nullable=False)
    pack_version = Column(Integer, nullable=False, default=1)
    title = Column(String, nullable=False)
    summary = Column(Text, nullable=False, default="")
    source_kind = Column(String, nullable=False)
    source_refs = Column(JSONB, nullable=False, default=list)
    compiled_input = Column(JSONB, nullable=False, default=dict)
    status = Column(String, nullable=False, default=InternalizationPackStatus.DRAFT.value, index=True)
    promotion_reason = Column(Text, nullable=True)
    quality_score = Column(Float, nullable=True)
    created_by = Column(UUID(as_uuid=True), nullable=True)
    approved_by = Column(UUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    approved_at = Column(DateTime, nullable=True)
    supersedes_pack_id = Column(UUID(as_uuid=True), ForeignKey("internalization_packs.id"), nullable=True)


class AdapterManifest(Base):
    __tablename__ = "adapter_manifests"
    __table_args__ = (
        UniqueConstraint(
            "business_profile_id",
            "scope_type",
            "scope_key",
            "adapter_version",
            name="uq_adapter_manifests_business_scope_version",
        ),
        UniqueConstraint("adapter_id", name="uq_adapter_manifests_adapter_id"),
        Index("ix_adapter_manifests_business_scope", "business_profile_id", "scope_type", "scope_key"),
        Index("ix_adapter_manifests_status", "business_profile_id", "status"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    internalization_pack_id = Column(
        UUID(as_uuid=True),
        ForeignKey("internalization_packs.id"),
        nullable=False,
        index=True,
    )
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id"),
        nullable=False,
        index=True,
    )
    scope_type = Column(String, nullable=False, index=True)
    scope_key = Column(String, nullable=False, index=True)
    base_skill_id = Column(String, nullable=True, index=True)
    base_skill_version = Column(String, nullable=True)
    base_model_id = Column(String, nullable=False, index=True)
    adapter_version = Column(Integer, nullable=False, default=1)
    artifact_uri = Column(String, nullable=False)
    artifact_hash = Column(String, nullable=False)
    adapter_id = Column(String, nullable=False)
    status = Column(String, nullable=False, default=AdapterManifestStatus.DRAFT.value, index=True)
    quality_score = Column(Float, nullable=True)
    validation_summary = Column(JSONB, nullable=True, default=dict)
    promotion_reason = Column(Text, nullable=True)
    supersedes_manifest_id = Column(UUID(as_uuid=True), ForeignKey("adapter_manifests.id"), nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    validated_at = Column(DateTime, nullable=True)
    activated_at = Column(DateTime, nullable=True)
    last_used_at = Column(DateTime, nullable=True)
    expires_at = Column(DateTime, nullable=True)


class AdapterGenerationJob(Base):
    __tablename__ = "adapter_generation_jobs"
    __table_args__ = (
        Index("ix_adapter_generation_jobs_business_status_created", "business_profile_id", "status", "created_at"),
        Index("ix_adapter_generation_jobs_business_scope", "business_profile_id", "scope_type", "scope_key"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    internalization_pack_id = Column(
        UUID(as_uuid=True),
        ForeignKey("internalization_packs.id"),
        nullable=False,
        index=True,
    )
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id"),
        nullable=False,
        index=True,
    )
    scope_type = Column(String, nullable=False, index=True)
    scope_key = Column(String, nullable=False, index=True)
    base_skill_id = Column(String, nullable=True)
    base_skill_version = Column(String, nullable=True)
    base_model_id = Column(String, nullable=False, index=True)
    status = Column(String, nullable=False, default=AdapterGenerationJobStatus.QUEUED.value, index=True)
    trigger_kind = Column(String, nullable=False)
    input_pack_hash = Column(String, nullable=False)
    input_payload = Column(JSONB, nullable=False, default=dict)
    runtime_policy = Column(JSONB, nullable=False, default=dict)
    result_manifest_id = Column(UUID(as_uuid=True), ForeignKey("adapter_manifests.id"), nullable=True)
    error_message = Column(Text, nullable=True)
    error_payload = Column(JSONB, nullable=False, default=dict)
    requested_by = Column(UUID(as_uuid=True), nullable=True)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class AdapterSourceLink(Base):
    __tablename__ = "adapter_source_links"
    __table_args__ = (
        UniqueConstraint(
            "adapter_manifest_id",
            "source_type",
            "source_id",
            "role",
            name="uq_adapter_source_links_manifest_source_role",
        ),
        Index("ix_adapter_source_links_source", "source_type", "source_id"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    adapter_manifest_id = Column(
        UUID(as_uuid=True),
        ForeignKey("adapter_manifests.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_type = Column(String, nullable=False, index=True)
    source_id = Column(String, nullable=False, index=True)
    role = Column(String, nullable=False)
    weight = Column(Float, nullable=True)
    metadata_ = Column("metadata", JSONB, nullable=False, default=dict)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class AdapterValidation(Base):
    __tablename__ = "adapter_validations"
    __table_args__ = (
        Index("ix_adapter_validations_manifest_status", "adapter_manifest_id", "status"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    adapter_manifest_id = Column(
        UUID(as_uuid=True),
        ForeignKey("adapter_manifests.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    validator_kind = Column(String, nullable=False)
    status = Column(String, nullable=False, default=AdapterValidationStatus.PENDING.value, index=True)
    score = Column(Float, nullable=True)
    report = Column(JSONB, nullable=False, default=dict)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)


class RuntimeActivationPolicy(Base):
    __tablename__ = "runtime_activation_policies"
    __table_args__ = (
        UniqueConstraint(
            "business_profile_id",
            "scope_type",
            "scope_key",
            "base_model_id",
            "manifest_id",
            name="uq_runtime_activation_policies_business_scope_manifest",
        ),
        Index("ix_runtime_activation_policies_business_scope", "business_profile_id", "scope_type", "scope_key"),
        Index("ix_runtime_activation_policies_business_status", "business_profile_id", "status"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id"),
        nullable=False,
        index=True,
    )
    scope_type = Column(String, nullable=False, index=True)
    scope_key = Column(String, nullable=False, index=True)
    base_skill_id = Column(String, nullable=True, index=True)
    base_model_id = Column(String, nullable=False)
    manifest_id = Column(UUID(as_uuid=True), ForeignKey("adapter_manifests.id"), nullable=False, index=True)
    status = Column(String, nullable=False, default=RuntimeActivationPolicyStatus.ACTIVE.value, index=True)
    requires_adapter = Column(Boolean, nullable=False, default=True)
    selection_mode = Column(String, nullable=False, default=RuntimeActivationSelectionMode.EXACT_SKILL.value)
    priority = Column(Integer, nullable=False, default=100)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class RuntimeActivation(Base):
    __tablename__ = "runtime_activations"
    __table_args__ = (
        Index("ix_runtime_activations_business_created", "business_profile_id", "created_at"),
        Index("ix_runtime_activations_manifest_created", "adapter_manifest_id", "created_at"),
        Index("ix_runtime_activations_skill_execution", "skill_execution_id"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id"),
        nullable=False,
        index=True,
    )
    skill_execution_id = Column(
        UUID(as_uuid=True),
        ForeignKey("skill_executions.id"),
        nullable=True,
        index=True,
    )
    adapter_manifest_id = Column(UUID(as_uuid=True), ForeignKey("adapter_manifests.id"), nullable=False, index=True)
    activation_policy_id = Column(
        UUID(as_uuid=True),
        ForeignKey("runtime_activation_policies.id"),
        nullable=False,
        index=True,
    )
    request_scope = Column(JSONB, nullable=False, default=dict)
    runtime_mode = Column(String, nullable=False, default=RuntimeMode.LOCAL_GPU.value)
    status = Column(String, nullable=False, default=RuntimeActivationStatus.SELECTED.value, index=True)
    failure_code = Column(String, nullable=True)
    failure_detail = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)


class SkillOverlay(Base):
    __tablename__ = "skill_overlays"
    __table_args__ = (
        UniqueConstraint(
            "business_profile_id",
            "base_skill_id",
            "overlay_version",
            name="uq_skill_overlays_business_skill_version",
        ),
        Index("ix_skill_overlays_business_skill", "business_profile_id", "base_skill_id"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id"),
        nullable=False,
        index=True,
    )
    base_skill_id = Column(String, nullable=False, index=True)
    base_skill_version = Column(String, nullable=True)
    overlay_version = Column(Integer, nullable=False, default=1)
    status = Column(String, nullable=False, default=SkillOverlayStatus.DRAFT.value, index=True)
    overlay_json = Column(JSONB, nullable=False, default=dict)
    source_pack_id = Column(UUID(as_uuid=True), ForeignKey("internalization_packs.id"), nullable=True)
    linked_manifest_id = Column(UUID(as_uuid=True), ForeignKey("adapter_manifests.id"), nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
