"""Diagnostic completeness assessment for capability results.

Evaluates whether a capability execution had enough data and context
to produce a reliable result, and what's missing if not.

Inspired by Precision Analytics' ``explore_causality`` pattern where
``diagnostic_completeness`` drives clarification-gate behaviour: the
system knows *before* responding whether it should ask the user for
more information or whether it can proceed with high confidence.

Each ``assess_*`` function targets a specific capability family (task
queries, mutations, integration lookups, etc.) and returns a lightweight
``Diagnostics`` dataclass that serialises to the ``DiagnosticCompleteness``
Pydantic model on the API boundary.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Diagnostics:
    """Assessment of data completeness for a capability result.

    Fields
    ------
    confidence : float
        Overall confidence in the result quality, 0.0 -- 1.0.
    has_primary_data : bool
        Whether the core data needed by the capability was available.
    has_supporting_context : bool
        Whether supporting context (filters, scope, month key) resolved.
    has_authorization : bool
        Whether the full authorization chain resolved successfully.
    should_ask_user : bool
        True when ambiguity is high enough that user input would improve
        the result quality.
    missing : list[str]
        Machine-readable identifiers for missing data categories.
    suggestions : list[str]
        Human-readable suggestions for improving completeness.
    """

    confidence: float = 1.0
    has_primary_data: bool = True
    has_supporting_context: bool = True
    has_authorization: bool = True
    should_ask_user: bool = False
    missing: list[str] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)

    # ------------------------------------------------------------------
    # Serialisation
    # ------------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        """Return a camelCase dict matching the DiagnosticCompleteness API model."""
        return {
            "confidence": round(self.confidence, 2),
            "hasPrimaryData": self.has_primary_data,
            "hasSupportingContext": self.has_supporting_context,
            "hasAuthorization": self.has_authorization,
            "shouldAskUser": self.should_ask_user,
            "missing": self.missing,
            "suggestions": self.suggestions,
        }


# ======================================================================
# Assessment functions
# ======================================================================


def assess_task_query(
    *,
    tasks_found: int,
    filters_applied: dict[str, Any] | None,
    business_profile_resolved: bool,
    month_key: str | None,
) -> Diagnostics:
    """Assess completeness for task list / get queries.

    Parameters
    ----------
    tasks_found:
        Number of tasks returned by the query.
    filters_applied:
        The filter dict that was active (may be ``None``).
    business_profile_resolved:
        Whether the business profile was resolved from the scope.
    month_key:
        The month key extracted from the scope (e.g. ``"2026-03"``).
    """
    d = Diagnostics()

    if not business_profile_resolved:
        d.has_authorization = False
        d.confidence -= 0.3
        d.missing.append("business_profile")
        d.suggestions.append("Select a business profile to scope results")

    if tasks_found == 0:
        d.confidence -= 0.2
        if filters_applied:
            d.suggestions.append(
                "Try broadening filters — no tasks matched current criteria"
            )
        else:
            d.suggestions.append(
                "No tasks found — check if data has been synced"
            )

    if not month_key:
        d.has_supporting_context = False
        d.confidence -= 0.1
        d.missing.append("month_key")

    d.confidence = max(0.0, d.confidence)
    d.should_ask_user = d.confidence < 0.5 or not d.has_authorization
    return d


def assess_mutation(
    *,
    target_found: bool,
    authorization_valid: bool,
    requires_confirmation: bool,
    confirmed: bool,
) -> Diagnostics:
    """Assess completeness for mutation capabilities (approve, reject, delete, etc.).

    Parameters
    ----------
    target_found:
        Whether the entity targeted by the mutation exists.
    authorization_valid:
        Whether the caller has permission to perform the mutation.
    requires_confirmation:
        Whether this mutation type needs explicit user confirmation.
    confirmed:
        Whether the user has already confirmed the action.
    """
    d = Diagnostics()

    if not target_found:
        d.has_primary_data = False
        d.confidence = 0.0
        d.missing.append("target_entity")
        d.suggestions.append("The referenced item could not be found")

    if not authorization_valid:
        d.has_authorization = False
        d.confidence -= 0.4
        d.missing.append("authorization")

    if requires_confirmation and not confirmed:
        d.confidence -= 0.2
        d.should_ask_user = True
        d.suggestions.append("User confirmation required before proceeding")

    d.confidence = max(0.0, d.confidence)
    return d


def assess_integration_query(
    *,
    connections_found: int,
    provider_filter: str | None,
    business_profile_resolved: bool,
) -> Diagnostics:
    """Assess completeness for integration / OAuth connection queries.

    Parameters
    ----------
    connections_found:
        Number of integration connections returned.
    provider_filter:
        A provider name filter, if one was applied (e.g. ``"xero"``).
    business_profile_resolved:
        Whether the business profile was resolved from the scope.
    """
    d = Diagnostics()

    if not business_profile_resolved:
        d.has_authorization = False
        d.confidence -= 0.3
        d.missing.append("business_profile")

    if connections_found == 0:
        d.confidence -= 0.15
        if provider_filter:
            d.suggestions.append(
                f"No {provider_filter} connections found — user may need to connect first"
            )
        else:
            d.suggestions.append("No integrations connected yet")

    d.confidence = max(0.0, d.confidence)
    d.should_ask_user = d.confidence < 0.5
    return d


def assess_generic(
    *,
    success: bool,
    business_profile_resolved: bool = True,
    missing: list[str] | None = None,
    suggestions: list[str] | None = None,
) -> Diagnostics:
    """Lightweight generic assessment for capabilities without a specialised assessor.

    Parameters
    ----------
    success:
        Whether the underlying handler reported success.
    business_profile_resolved:
        Whether the business profile was resolved from the scope.
    missing:
        Optional list of missing data category identifiers.
    suggestions:
        Optional list of human-readable improvement suggestions.
    """
    d = Diagnostics()

    if not success:
        d.has_primary_data = False
        d.confidence -= 0.3

    if not business_profile_resolved:
        d.has_authorization = False
        d.confidence -= 0.3
        d.missing.append("business_profile")

    if missing:
        d.missing.extend(missing)
        d.confidence -= 0.1 * len(missing)

    if suggestions:
        d.suggestions.extend(suggestions)

    d.confidence = max(0.0, d.confidence)
    d.should_ask_user = d.confidence < 0.5
    return d
