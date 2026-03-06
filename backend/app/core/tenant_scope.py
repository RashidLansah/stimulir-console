from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import event
from sqlalchemy.orm import Session, with_loader_criteria

from app.models.growth import (
    DemandSignal,
    GrowthAnalysisConfig,
    GrowthAnalysisTask,
    GrowthArtifact,
    GrowthBottleneck,
    GrowthExperiment,
    GrowthICP,
    GrowthInsight,
    GrowthLead,
    GrowthMetric,
    GrowthNotionConfig,
    GrowthPersona,
    GrowthPlaybook,
    GrowthProject,
    GrowthTopic,
    GrowthWorkerTask,
)

_growth_profile_scope: ContextVar[UUID | None] = ContextVar(
    "growth_profile_scope",
    default=None,
)
_growth_scope_enabled: ContextVar[bool] = ContextVar(
    "growth_scope_enabled",
    default=False,
)


@dataclass(frozen=True)
class GrowthScopeToken:
    profile_token: Token
    enabled_token: Token


def push_growth_scope(profile_id: UUID) -> GrowthScopeToken:
    return GrowthScopeToken(
        profile_token=_growth_profile_scope.set(profile_id),
        enabled_token=_growth_scope_enabled.set(True),
    )


def pop_growth_scope(token: GrowthScopeToken) -> None:
    _growth_profile_scope.reset(token.profile_token)
    _growth_scope_enabled.reset(token.enabled_token)


def get_growth_scope_profile_id() -> UUID | None:
    if not _growth_scope_enabled.get():
        return None
    return _growth_profile_scope.get()


_TENANT_SCOPED_GROWTH_MODELS = (
    GrowthProject,
    GrowthTopic,
    DemandSignal,
    GrowthICP,
    GrowthLead,
    GrowthPlaybook,
    GrowthArtifact,
    GrowthMetric,
    GrowthBottleneck,
    GrowthPersona,
    GrowthExperiment,
    GrowthWorkerTask,
    GrowthAnalysisConfig,
    GrowthInsight,
    GrowthAnalysisTask,
    GrowthNotionConfig,
)


@event.listens_for(Session, "do_orm_execute")
def _apply_growth_profile_scope(execute_state) -> None:  # noqa: ANN001 - SQLAlchemy callback signature
    profile_id = get_growth_scope_profile_id()
    if profile_id is None or not execute_state.is_select:
        return

    statement = execute_state.statement
    for model in _TENANT_SCOPED_GROWTH_MODELS:
        statement = statement.options(
            with_loader_criteria(
                model,
                lambda cls, _profile_id=profile_id: cls.business_profile_id == _profile_id,
                include_aliases=True,
            )
        )
    execute_state.statement = statement


@event.listens_for(Session, "before_flush")
def _enforce_growth_scope_on_writes(
    session: Session,
    flush_context,  # noqa: ANN001 - SQLAlchemy callback signature
    instances,  # noqa: ANN001 - SQLAlchemy callback signature
) -> None:
    profile_id = get_growth_scope_profile_id()
    if profile_id is None:
        return

    candidates = set(session.new).union(session.dirty)
    for obj in candidates:
        if not isinstance(obj, _TENANT_SCOPED_GROWTH_MODELS):
            continue

        row_profile_id = getattr(obj, "business_profile_id", None)
        if row_profile_id is None:
            setattr(obj, "business_profile_id", profile_id)
            continue

        if row_profile_id != profile_id:
            raise ValueError(
                "Cross-tenant growth write blocked: object business_profile_id does not match request scope"
            )
