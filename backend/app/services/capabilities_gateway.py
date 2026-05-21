from __future__ import annotations

import asyncio
import contextlib
import inspect
import json
import logging
import re
import secrets
import urllib.parse
from dataclasses import dataclass
from datetime import datetime
from types import SimpleNamespace
from typing import Any, Awaitable, Callable, Iterable, Literal
from uuid import UUID, uuid4

import httpx
from fastapi import HTTPException, Request
from fastapi.encoders import jsonable_encoder
from sqlalchemy import String, cast, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1 import billing as billing_api
from app.api.v1 import bank_statements as bank_statements_api
from app.api.v1 import business_profiles as business_profiles_api
from app.api.v1 import developer_worker as developer_worker_api
from app.api.v1 import engineering_integrations as engineering_integrations_api
from app.api.v1 import engineering_oauth as engineering_oauth_api
from app.api.v1 import finance_chat as finance_chat_api
from app.api.v1 import finance_oauth as finance_oauth_api
from app.api.v1 import growth as growth_api
from app.api.v1 import integrations as integrations_api
from app.api.v1 import notifications as notifications_api
from app.api.v1 import notion_tools as notion_tools_api
from app.api.v1 import tasks as tasks_api
from app.api.v1 import tool_mail as tool_mail_api
from app.api.v1 import usage_events as usage_events_api
from app.api.v1 import workspace_api_keys as workspace_api_keys_api
from app.api.v1 import workspace_byok as workspace_byok_api
from app.api.business_scope import BusinessScope
from app.core.auth import AuthService
from app.core.config import settings
from app.models.agent_actions import AgentAction, ActionStatus
from app.models.capability_invocation import CapabilityInvocation
from app.models.context import ContextRequest, ContextRequestStatus
from app.models.engineering_compute import ByokCredential
from app.models.engineering_ops import EngineeringIntegrationConfig, LinearIssue
from app.models.growth import (
    DemandSignal,
    GrowthArtifact,
    GrowthExperiment,
    GrowthLead,
    GrowthTaskStatus,
    GrowthTaskType,
    GrowthWorkerTask,
    PipelineStage,
)
from app.models.integration import ConnectionStatus, IntegrationConnection
from app.models.task import Task, TaskStatus
from app.services.audit_mode import infer_task_audit_domain
from app.services.google_workspace import (
    GoogleWorkspaceError,
    create_google_calendar_event,
    get_google_workspace_config,
    google_missing_scopes,
    google_workspace_status_payload,
    list_google_calendar_events,
    normalize_google_calendar_event_args,
    publish_document_artifact_to_google_doc,
    publish_grid_artifact_to_google_sheet,
    search_google_emails,
    send_google_email,
)
from app.services.integration_crypto import decrypt_secret, has_configured_key
from app.services.ops_domains import normalize_ops_workspace, resolve_ops_workspace_payload

logger = logging.getLogger(__name__)

CapabilityKind = Literal["query", "action", "ui"]
CapabilityAuditLevel = Literal["none", "standard", "high"]
CapabilityStatus = Literal[
    "pending",
    "running",
    "pending_confirmation",
    "completed",
    "failed",
    "dismissed",
    "superseded",
    "abandoned",
]
OpsDomain = Literal["finance_ops", "growth_ops", "engineering_ops", "legal_ops"]
COMMON_OPS_DOMAINS = ("finance_ops", "growth_ops", "engineering_ops", "legal_ops")
UiTone = Literal["info", "success", "warning", "error"]
CardType = Literal[
    "business_profile_confirm",
    "free_tier_active",
    "onboarding_goal_select",
    "plan_selection",
    "integration_connect",
    "integration_disconnect",
    "first_task_launcher",
    "subscription_nudge",
    "usage_limit_notice",
    "domain_preferences",
    "enter_workspace",
    "pending_confirmation",
    "task_detail_edit",
    "batch_approval_summary",
    "sync_status",
    "worker_dispatch_progress",
    "growth_content_chain",
    "growth_research",
    "engineering_integration_summary",
    "engineering_pull_request_summary",
    "engineering_linear_issue_summary",
    "growth_lead_summary",
]
ExtAppEventType = Literal[
    "initialize",
    "input",
    "change",
    "select",
    "submit",
    "step",
    "resume",
    "dismiss",
    "retry",
    "oauth_callback",
]


class CapabilityExecutionError(Exception):
    def __init__(self, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _json_safe(value: Any) -> Any:
    """Normalize capability payloads before writing them into JSONB columns."""
    return jsonable_encoder(value)


ENGINEERING_PROVIDER_ALIASES: dict[str, str] = {
    "github": "github_mcp",
    "github_mcp": "github_mcp",
    "google": "google_workspace",
    "google_workspace": "google_workspace",
    "linear": "linear_mcp",
    "linear_mcp": "linear_mcp",
    "notion": "notion_mcp",
    "notion_mcp": "notion_mcp",
}


def _normalize_engineering_provider(provider: str | None) -> str | None:
    normalized = str(provider or "").strip().lower()
    if not normalized:
        return None
    return ENGINEERING_PROVIDER_ALIASES.get(normalized)


def _integration_provider_label(provider: str | None) -> str:
    normalized = _normalize_engineering_provider(provider) or str(provider or "").strip().lower()
    if not normalized:
        return "Integration"
    labels = {
        "github_mcp": "GitHub",
        "google_workspace": "Google Workspace",
        "linear_mcp": "Linear",
        "notion_mcp": "Notion",
    }
    return labels.get(normalized, normalized.replace("_", " ").title())


@dataclass(frozen=True)
class CapabilityDefinition:
    key: str
    kind: CapabilityKind
    title: str
    description: str
    domains: tuple[str, ...]
    mutates: bool
    requires_confirmation: bool
    audit_level: CapabilityAuditLevel
    ext_app_supported: bool
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    version: str = "1.0"
    deprecated: bool = False
    deprecated_message: str = ""


CapabilityHandler = Callable[..., Awaitable[dict[str, Any]]]


def _object_schema(
    properties: dict[str, Any],
    *,
    required: Iterable[str] = (),
) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
        "additionalProperties": True,
    }


CAPABILITY_REGISTRY: dict[str, CapabilityDefinition] = {
    "list_tasks": CapabilityDefinition(
        key="list_tasks",
        kind="query",
        title="List tasks",
        description="List scoped tasks for the current business profile and ops domain.",
        domains=COMMON_OPS_DOMAINS,
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "limit": {"type": "integer", "minimum": 1, "maximum": 200},
                "offset": {"type": "integer", "minimum": 0},
                "statuses": {"type": "array", "items": {"type": "string"}},
                "taskTypes": {"type": "array", "items": {"type": "string"}},
                "search": {"type": "string"},
            }
        ),
        output_schema=_object_schema({"tasks": {"type": "array"}, "count": {"type": "integer"}}),
    ),
    "get_task": CapabilityDefinition(
        key="get_task",
        kind="query",
        title="Get task",
        description="Fetch a single scoped task.",
        domains=COMMON_OPS_DOMAINS,
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema({"taskId": {"type": "string"}}, required=("taskId",)),
        output_schema=_object_schema({"task": {"type": "object"}}, required=("task",)),
    ),
    "update_task_details": CapabilityDefinition(
        key="update_task_details",
        kind="action",
        title="Update task details",
        description="Update editable task detail fields for a scoped task.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "taskId": {"type": "string"},
                "details": {"type": "object"},
            },
            required=("taskId", "details"),
        ),
        output_schema=_object_schema({"task": {"type": "object"}}, required=("task",)),
    ),
    "delete_task_record": CapabilityDefinition(
        key="delete_task_record",
        kind="action",
        title="Delete task",
        description="Delete a scoped task record.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=True,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "taskId": {"type": "string"},
                "hardDelete": {"type": "boolean"},
                "cascade": {"type": "boolean"},
            },
            required=("taskId",),
        ),
        output_schema=_object_schema({"result": {"type": "object"}}),
    ),
    "approve_task": CapabilityDefinition(
        key="approve_task",
        kind="action",
        title="Approve task",
        description="Approve a task in the scoped workspace.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=True,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema({"taskId": {"type": "string"}}, required=("taskId",)),
        output_schema=_object_schema({"task": {"type": "object"}}, required=("task",)),
    ),
    "reject_task": CapabilityDefinition(
        key="reject_task",
        kind="action",
        title="Reject task",
        description="Reject a task in the scoped workspace.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=True,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema({"taskId": {"type": "string"}}, required=("taskId",)),
        output_schema=_object_schema({"task": {"type": "object"}}, required=("task",)),
    ),
    "request_context": CapabilityDefinition(
        key="request_context",
        kind="action",
        title="Request context",
        description="Create a context request and move the task to needs_context.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=False,
        audit_level="high",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "taskId": {"type": "string"},
                "message": {"type": "string"},
                "requestType": {"type": "string"},
                "requestedFields": {"type": "array", "items": {"type": "string"}},
            },
            required=("taskId",),
        ),
        output_schema=_object_schema({"contextRequestId": {"type": "string"}, "task": {"type": "object"}}),
    ),
    "requeue_task": CapabilityDefinition(
        key="requeue_task",
        kind="action",
        title="Re-queue task",
        description="Move a task back to pending and clear any verification state.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema({"taskId": {"type": "string"}}, required=("taskId",)),
        output_schema=_object_schema({"task": {"type": "object"}}, required=("task",)),
    ),
    "lease_task": CapabilityDefinition(
        key="lease_task",
        kind="action",
        title="Assign task",
        description="Move a task into the leased/assigned lane and optionally cancel pending context requests.",
        domains=("finance_ops", "engineering_ops"),
        mutates=True,
        requires_confirmation=False,
        audit_level="high",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "taskId": {"type": "string"},
                "cancelPendingContextRequests": {"type": "boolean"},
            },
            required=("taskId",),
        ),
        output_schema=_object_schema({"task": {"type": "object"}}, required=("task",)),
    ),
    "dispatch_developer_worker": CapabilityDefinition(
        key="dispatch_developer_worker",
        kind="action",
        title="Dispatch developer worker",
        description="Lease a pending engineering task to the sandbox developer worker.",
        domains=("engineering_ops",),
        mutates=True,
        requires_confirmation=False,
        audit_level="high",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "taskId": {"type": "string"},
                "cancelPendingContextRequests": {"type": "boolean"},
            },
            required=("taskId",),
        ),
        output_schema=_object_schema({"result": {"type": "object"}}),
    ),
    "run_choreo_engineering_task": CapabilityDefinition(
        key="run_choreo_engineering_task",
        kind="action",
        title="Run engineering coding task (choreo)",
        description=(
            "Queue an Engineering Choreo plan that supervises Agent OS + Pi through code-runtime. "
            "Choreo owns prepare, checkpoint, collect, verify, and sync-back; Pi owns the actual "
            "repo execution loop. Use this for engineering workspace coding/programmatic tasks."
        ),
        domains=("engineering_ops",),
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "taskPrompt": {"type": "string"},
                "summary": {"type": "string"},
                "sourcePrompt": {"type": "string"},
                "sourcePromptRef": {"type": "string"},
                "systemPrompt": {"type": "string"},
                "timeoutSeconds": {"type": "integer", "minimum": 60, "maximum": 1800},
                "contextSnapshot": {"type": "object"},
            }
        ),
        output_schema=_object_schema(
            {
                "success": {"type": "boolean"},
                "planId": {"type": "string"},
                "rootSlug": {"type": "string"},
            },
            required=("success", "planId"),
        ),
    ),
    "prepare_engineering_code_runtime": CapabilityDefinition(
        key="prepare_engineering_code_runtime",
        kind="action",
        title="Prepare engineering code-runtime",
        description=(
            "Internal Choreo worker target. Create or resume the Agent OS code-runtime session, "
            "resolve repo/task context, bootstrap MCP context files, and import the GitHub repo when resolved."
        ),
        domains=("engineering_ops",),
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "taskPrompt": {"type": "string"},
                "contextSnapshot": {"type": "object"},
                "developerSessionId": {"type": "string"},
                "workspacePath": {"type": "string"},
            }
        ),
        output_schema=_object_schema({"success": {"type": "boolean"}, "developerSessionId": {"type": "string"}}),
    ),
    "run_engineering_code_runtime_task": CapabilityDefinition(
        key="run_engineering_code_runtime_task",
        kind="action",
        title="Run engineering code-runtime task",
        description=(
            "Internal Choreo worker target. Dispatch one structured task handoff to Agent OS + Pi and "
            "collect terminal stream evidence. This does not fall back to direct HybrIE."
        ),
        domains=("engineering_ops",),
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "taskPrompt": {"type": "string"},
                "systemPrompt": {"type": "string"},
                "contextSnapshot": {"type": "object"},
                "developerSessionId": {"type": "string"},
                "timeoutSeconds": {"type": "integer"},
            }
        ),
        output_schema=_object_schema(
            {"success": {"type": "boolean"}, "developerSessionId": {"type": "string"}, "assistantText": {"type": "string"}}
        ),
    ),
    "collect_engineering_code_runtime_result": CapabilityDefinition(
        key="collect_engineering_code_runtime_result",
        kind="query",
        title="Collect engineering code-runtime result",
        description="Internal Choreo verifier target. Collect Agent OS + Pi handoff evidence from the implementation step.",
        domains=("engineering_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema({}),
        output_schema=_object_schema({"success": {"type": "boolean"}, "developerSessionId": {"type": "string"}}),
    ),
    "verify_engineering_code_runtime_result": CapabilityDefinition(
        key="verify_engineering_code_runtime_result",
        kind="query",
        title="Verify engineering code-runtime result",
        description="Internal Choreo verifier target. Read-only verification of Agent OS + Pi terminal evidence.",
        domains=("engineering_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema({}),
        output_schema=_object_schema({"success": {"type": "boolean"}, "verdict": {"type": "string"}}),
    ),
    "sync_engineering_code_runtime_result": CapabilityDefinition(
        key="sync_engineering_code_runtime_result",
        kind="action",
        title="Sync engineering code-runtime result",
        description="Internal Choreo verifier target. Persist final delivery metadata for Stimulir/GitHub/Linear surfaces.",
        domains=("engineering_ops",),
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema({}),
        output_schema=_object_schema({"success": {"type": "boolean"}, "delivery": {"type": "object"}}),
    ),
    "get_worker_status": CapabilityDefinition(
        key="get_worker_status",
        kind="query",
        title="Get worker status",
        description="Return scoped worker activity and task counts for the current domain.",
        domains=COMMON_OPS_DOMAINS,
        mutates=False,
        requires_confirmation=False,
        audit_level="none",  # Polled frequently — no invocation record
        ext_app_supported=False,
        input_schema=_object_schema({}),
        output_schema=_object_schema({"status": {"type": "object"}}, required=("status",)),
    ),
    "list_notifications": CapabilityDefinition(
        key="list_notifications",
        kind="query",
        title="List notifications",
        description="List notifications for the current user, optionally scoped to the active business profile.",
        domains=COMMON_OPS_DOMAINS,
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
                "offset": {"type": "integer", "minimum": 0},
                "unreadOnly": {"type": "boolean"},
            }
        ),
        output_schema=_object_schema(
            {
                "notifications": {"type": "array"},
                "totalCount": {"type": "integer"},
                "unreadCount": {"type": "integer"},
            },
            required=("notifications", "totalCount", "unreadCount"),
        ),
    ),
    "get_notification_unread_count": CapabilityDefinition(
        key="get_notification_unread_count",
        kind="query",
        title="Get unread notification count",
        description="Return the unread notification count for the current user and active business profile scope.",
        domains=COMMON_OPS_DOMAINS,
        mutates=False,
        requires_confirmation=False,
        audit_level="none",  # High-frequency polling — no invocation record
        ext_app_supported=False,
        input_schema=_object_schema({}),
        output_schema=_object_schema({"count": {"type": "integer"}}, required=("count",)),
    ),
    "list_integrations": CapabilityDefinition(
        key="list_integrations",
        kind="query",
        title="List integrations",
        description="List integrations visible to the current user in the active business scope.",
        domains=COMMON_OPS_DOMAINS,
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "scope": {"type": "string", "enum": ["mine", "business"]},
            }
        ),
        output_schema=_object_schema({"integrations": {"type": "array"}}, required=("integrations",)),
    ),
    "list_engineering_integrations": CapabilityDefinition(
        key="list_engineering_integrations",
        kind="query",
        title="List engineering integrations",
        description="List connected GitHub, Linear, and Notion engineering integrations for this workspace.",
        domains=COMMON_OPS_DOMAINS,
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "provider": {"type": "string"},
            }
        ),
        output_schema=_object_schema({"integrations": {"type": "array"}}, required=("integrations",)),
    ),
    "list_pull_requests": CapabilityDefinition(
        key="list_pull_requests",
        kind="query",
        title="List pull requests",
        description="List pull requests from the connected GitHub integration and mapped repositories.",
        domains=COMMON_OPS_DOMAINS,
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "status": {
                    "type": "string",
                    "enum": [
                        "open",
                        "draft",
                        "review_requested",
                        "approved",
                        "changes_requested",
                        "merged",
                        "closed",
                    ],
                },
                "author": {"type": "string"},
                "repo": {"type": "string"},
                "label": {"type": "string"},
                "sort": {"type": "string", "enum": ["oldest_first", "newest_first", "most_changed"]},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50},
            }
        ),
        output_schema=_object_schema(
            {
                "pullRequests": {"type": "array"},
                "count": {"type": "integer"},
            },
            required=("pullRequests", "count"),
        ),
    ),
    "get_pull_request": CapabilityDefinition(
        key="get_pull_request",
        kind="query",
        title="Get pull request",
        description="Fetch full details for a pull request from the connected GitHub integration.",
        domains=COMMON_OPS_DOMAINS,
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "repo": {"type": "string"},
                "prId": {"type": "string"},
                "pr_id": {"type": "string"},
            },
            required=("repo",),
        ),
        output_schema=_object_schema({"pullRequest": {"type": "object"}}, required=("pullRequest",)),
    ),
    "review_pull_request": CapabilityDefinition(
        key="review_pull_request",
        kind="action",
        title="Review pull request",
        description="Approve, comment on, or request changes on a pull request in the connected GitHub integration.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=True,
        audit_level="high",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "repo": {"type": "string"},
                "prId": {"type": "string"},
                "pr_id": {"type": "string"},
                "verdict": {"type": "string", "enum": ["approved", "changes_requested", "commented"]},
                "comment": {"type": "string"},
            },
            required=("repo", "verdict"),
        ),
        output_schema=_object_schema({"review": {"type": "object"}}, required=("review",)),
    ),
    "list_linear_issues": CapabilityDefinition(
        key="list_linear_issues",
        kind="query",
        title="List Linear issues",
        description="List issues synced from the connected Linear integration for this workspace.",
        domains=COMMON_OPS_DOMAINS,
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "team": {"type": "string"},
                "project": {"type": "string"},
                "assignee": {"type": "string"},
                "search": {"type": "string"},
                "stateTypes": {"type": "array", "items": {"type": "string"}},
                "sort": {"type": "string", "enum": ["updated_desc", "created_desc", "priority_desc"]},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            }
        ),
        output_schema=_object_schema({"issues": {"type": "array"}, "count": {"type": "integer"}}, required=("issues", "count")),
    ),
    "sync_linear_issues": CapabilityDefinition(
        key="sync_linear_issues",
        kind="action",
        title="Sync Linear issues",
        description="Manually trigger a Linear issue sync for the active engineering workspace.",
        domains=("engineering_ops",),
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema({}),
        output_schema=_object_schema(
            {
                "synced": {"type": "integer"},
                "businessProfileId": {"type": "string"},
            },
            required=("synced", "businessProfileId"),
        ),
    ),
    "list_finance_oauth_connections": CapabilityDefinition(
        key="list_finance_oauth_connections",
        kind="query",
        title="List finance OAuth connections",
        description="List finance OAuth connections for the active business profile.",
        domains=("finance_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "provider": {"type": "string"},
            }
        ),
        output_schema=_object_schema({"connections": {"type": "array"}}, required=("connections",)),
    ),
    "get_mail_oauth_status": CapabilityDefinition(
        key="get_mail_oauth_status",
        kind="query",
        title="Get mail OAuth status",
        description="Get Gmail or Outlook OAuth status for the active business profile.",
        domains=COMMON_OPS_DOMAINS,
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "provider": {"type": "string", "enum": ["gmail", "outlook"]},
            },
            required=("provider",),
        ),
        output_schema=_object_schema({"status": {"type": "object"}}, required=("status",)),
    ),
    "get_google_workspace_status": CapabilityDefinition(
        key="get_google_workspace_status",
        kind="query",
        title="Get Google Workspace status",
        description="Check whether Google Workspace is connected for Gmail, Calendar, Sheets, and Docs actions.",
        domains=COMMON_OPS_DOMAINS,
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema({}),
        output_schema=_object_schema({"status": {"type": "object"}}, required=("status",)),
    ),
    "search_google_emails": CapabilityDefinition(
        key="search_google_emails",
        kind="query",
        title="Search Gmail messages",
        description="Search recent Gmail messages for the active workspace connection.",
        domains=COMMON_OPS_DOMAINS,
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "query": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 25},
            }
        ),
        output_schema=_object_schema({"emails": {"type": "array"}}, required=("emails",)),
    ),
    "list_google_calendar_events": CapabilityDefinition(
        key="list_google_calendar_events",
        kind="query",
        title="List Google Calendar events",
        description="List Google Calendar events from the connected workspace calendar.",
        domains=COMMON_OPS_DOMAINS,
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "query": {"type": "string"},
                "timeMin": {"type": "string"},
                "timeMax": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 25},
            }
        ),
        output_schema=_object_schema({"events": {"type": "array"}}, required=("events",)),
    ),
    "create_google_calendar_event": CapabilityDefinition(
        key="create_google_calendar_event",
        kind="action",
        title="Create Google Calendar event",
        description="Create a Google Calendar event in the connected workspace calendar.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=True,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "title": {"type": "string"},
                "start": {"type": "string"},
                "end": {"type": "string"},
                "timezone": {"type": "string"},
                "description": {"type": "string"},
                "location": {"type": "string"},
                "attendees": {"type": "array", "items": {"type": "string"}},
            },
            required=("title", "start", "end"),
        ),
        output_schema=_object_schema({"event": {"type": "object"}}, required=("event",)),
    ),
    "publish_artifact_google_doc": CapabilityDefinition(
        key="publish_artifact_google_doc",
        kind="action",
        title="Export artifact to Google Docs",
        description="Create a new Google Doc from the supplied artifact content.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "artifactTitle": {"type": "string"},
                "artifactType": {"type": "string"},
                "artifactContent": {"type": "string"},
                "artifactRenderedHtml": {"type": "string"},
                "artifactRenderedText": {"type": "string"},
            },
            required=("artifactTitle", "artifactType", "artifactContent"),
        ),
        output_schema=_object_schema({"document": {"type": "object"}}, required=("document",)),
    ),
    "publish_artifact_google_sheet": CapabilityDefinition(
        key="publish_artifact_google_sheet",
        kind="action",
        title="Export artifact to Google Sheets",
        description="Create a new Google Sheet from a spreadsheet, grid, or workbook artifact.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "artifactTitle": {"type": "string"},
                "artifactContent": {"type": "string"},
            },
            required=("artifactTitle", "artifactContent"),
        ),
        output_schema=_object_schema({"spreadsheet": {"type": "object"}}, required=("spreadsheet",)),
    ),
    "connect_integration": CapabilityDefinition(
        key="connect_integration",
        kind="action",
        title="Connect integration",
        description="Start an OAuth connection flow for a supported finance or engineering provider.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=False,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "provider": {"type": "string"},
                "redirectUri": {"type": "string"},
            },
            required=("provider",),
        ),
        output_schema=_object_schema(
            {
                "authUrl": {"type": "string"},
                "provider": {"type": "string"},
                "connectionId": {"type": "string"},
            }
        ),
    ),
    "disconnect_integration": CapabilityDefinition(
        key="disconnect_integration",
        kind="action",
        title="Disconnect integration",
        description="Disconnect a scoped provider connection.",
        domains=("finance_ops", "engineering_ops"),
        mutates=True,
        requires_confirmation=True,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "provider": {"type": "string"},
                "integrationId": {"type": "string"},
            }
        ),
        output_schema=_object_schema({"connection": {"type": "object"}}),
    ),
    "cancel_connect_integration": CapabilityDefinition(
        key="cancel_connect_integration",
        kind="action",
        title="Cancel pending integration connection",
        description="Cancel an in-flight integration connect flow for a scoped provider.",
        domains=("finance_ops", "engineering_ops"),
        mutates=True,
        requires_confirmation=True,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "provider": {"type": "string"},
            },
            required=("provider",),
        ),
        output_schema=_object_schema({"cancelled": {"type": "object"}}),
    ),
    "resync_integration": CapabilityDefinition(
        key="resync_integration",
        kind="action",
        title="Resync integration",
        description="Trigger a scoped integration resync.",
        domains=("finance_ops",),
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "integrationId": {"type": "string"},
                "month": {"type": "string"},
                "syncTypes": {"type": "array", "items": {"type": "string"}},
            },
            required=("integrationId",),
        ),
        output_schema=_object_schema({"result": {"type": "object"}}, required=("result",)),
    ),
    "update_integration_settings": CapabilityDefinition(
        key="update_integration_settings",
        kind="action",
        title="Update integration settings",
        description="Update mutable settings for a scoped integration connection.",
        domains=("finance_ops",),
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "integrationId": {"type": "string"},
                "syncFrequency": {"type": "string"},
            },
            required=("integrationId",),
        ),
        output_schema=_object_schema({"connection": {"type": "object"}}, required=("connection",)),
    ),
    "renew_integration_consent": CapabilityDefinition(
        key="renew_integration_consent",
        kind="action",
        title="Renew integration consent",
        description="Renew a scoped TrueLayer bank-feed consent flow.",
        domains=("finance_ops",),
        mutates=True,
        requires_confirmation=False,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "integrationId": {"type": "string"},
                "redirectUri": {"type": "string"},
                "consentConfirmed": {"type": "boolean"},
            },
            required=("integrationId",),
        ),
        output_schema=_object_schema(
            {
                "status": {"type": "string"},
                "connectionId": {"type": "string"},
                "authUrl": {"type": "string"},
            }
        ),
    ),
    "connect_mail_oauth": CapabilityDefinition(
        key="connect_mail_oauth",
        kind="action",
        title="Connect mail provider",
        description="Start a scoped mail OAuth flow.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=False,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "provider": {"type": "string"},
                "referrerUrl": {"type": "string"},
            },
            required=("provider",),
        ),
        output_schema=_object_schema({"provider": {"type": "string"}, "authUrl": {"type": "string"}}),
    ),
    "disconnect_mail_oauth": CapabilityDefinition(
        key="disconnect_mail_oauth",
        kind="action",
        title="Disconnect mail provider",
        description="Disconnect a scoped mail OAuth provider.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=True,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema({"provider": {"type": "string"}}, required=("provider",)),
        output_schema=_object_schema({"result": {"type": "object"}}, required=("result",)),
    ),
    "create_business_profile": CapabilityDefinition(
        key="create_business_profile",
        kind="action",
        title="Create business profile",
        description="Create a new business profile for setup.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=False,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "name": {"type": "string"},
                "industry": {"type": "string"},
                "metadata": {"type": "object"},
            },
            required=("name",),
        ),
        output_schema=_object_schema({"businessProfile": {"type": "object"}}, required=("businessProfile",)),
    ),
    "update_business_profile": CapabilityDefinition(
        key="update_business_profile",
        kind="action",
        title="Update business profile",
        description="Update the active business profile during setup or profile management.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "profileId": {"type": "string"},
                "name": {"type": "string"},
                "industry": {"type": "string"},
                "metadata": {"type": "object"},
                "vendorPatterns": {"type": "object"},
                "approvalWorkflows": {"type": "object"},
            }
        ),
        output_schema=_object_schema({"businessProfile": {"type": "object"}}, required=("businessProfile",)),
    ),
    "get_business_profile_confirmation_card": CapabilityDefinition(
        key="get_business_profile_confirmation_card",
        kind="query",
        title="Open business profile confirmation",
        description="Return an editable onboarding card for confirming the current business profile.",
        domains=COMMON_OPS_DOMAINS,
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema({"profileId": {"type": "string"}}),
        output_schema=_object_schema({"businessProfile": {"type": "object"}}),
    ),
    "select_plan": CapabilityDefinition(
        key="select_plan",
        kind="action",
        title="Select billing plan",
        description="Attach or checkout a plan for the scoped business profile.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=True,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "productId": {"type": "string"},
                "productIds": {"type": "array", "items": {"type": "string"}},
                "checkout": {"type": "boolean"},
                "successUrl": {"type": "string"},
                "options": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "feature_id": {"type": "string"},
                            "quantity": {"type": "integer"},
                        },
                    },
                },
            },
            required=("productId",),
        ),
        output_schema=_object_schema({"url": {"type": "string"}, "data": {"type": "object"}}),
    ),
    "cancel_plan": CapabilityDefinition(
        key="cancel_plan",
        kind="action",
        title="Cancel billing plan",
        description="Cancel an active billing product for the scoped business profile.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=True,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "productId": {"type": "string"},
                "cancelImmediately": {"type": "boolean"},
            },
            required=("productId",),
        ),
        output_schema=_object_schema({"url": {"type": "string"}, "data": {"type": "object"}}),
    ),
    "open_billing_portal": CapabilityDefinition(
        key="open_billing_portal",
        kind="action",
        title="Open billing portal",
        description="Open the billing self-serve portal for the scoped business profile.",
        domains=COMMON_OPS_DOMAINS,
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema({"returnUrl": {"type": "string"}}),
        output_schema=_object_schema({"url": {"type": "string"}, "customerId": {"type": "string"}}),
    ),
    "set_default_ops_workspace": CapabilityDefinition(
        key="set_default_ops_workspace",
        kind="action",
        title="Set default workspace",
        description="Persist the user default ops workspace for chat-first routing.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema({"defaultOpsWorkspace": {"type": "string"}}, required=("defaultOpsWorkspace",)),
        output_schema=_object_schema({"defaultOpsWorkspace": {"type": "string"}, "defaultOpsDomain": {"type": "string"}}),
    ),
    "set_default_ops_domain": CapabilityDefinition(
        key="set_default_ops_domain",
        kind="action",
        title="Set default workspace",
        description="Deprecated alias for set_default_ops_workspace.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema({"defaultOpsDomain": {"type": "string"}}, required=("defaultOpsDomain",)),
        output_schema=_object_schema({"defaultOpsDomain": {"type": "string"}}),
    ),
    "set_onboarding_goal": CapabilityDefinition(
        key="set_onboarding_goal",
        kind="action",
        title="Set onboarding goal",
        description="Persist the user's primary onboarding goal and return a goal-selection ext-app state.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema({"goal": {"type": "string"}}, required=("goal",)),
        output_schema=_object_schema({"goal": {"type": "string"}}, required=("goal",)),
    ),
    "get_first_task_launcher": CapabilityDefinition(
        key="get_first_task_launcher",
        kind="ui",
        title="Get first task launcher",
        description="Return an onboarding first-task launcher card tailored to the current goal.",
        domains=("finance_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="none",
        ext_app_supported=True,
        input_schema=_object_schema({"goal": {"type": "string"}}),
        output_schema=_object_schema({"suggestions": {"type": "array"}}),
    ),
    "get_subscription_nudge": CapabilityDefinition(
        key="get_subscription_nudge",
        kind="ui",
        title="Get subscription nudge",
        description="Return a subscription or usage-limit ext-app card for the active business profile.",
        domains=COMMON_OPS_DOMAINS,
        mutates=False,
        requires_confirmation=False,
        audit_level="none",
        ext_app_supported=True,
        input_schema=_object_schema({
            "trigger": {"type": "string"},
            "usageRemaining": {"type": "integer"},
            "limitReached": {"type": "boolean"},
        }),
        output_schema=_object_schema({"status": {"type": "string"}}),
    ),
    "update_growth_signal": CapabilityDefinition(
        key="update_growth_signal",
        kind="action",
        title="Update growth signal",
        description="Update a scoped growth signal.",
        domains=("growth_ops",),
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "signalId": {"type": "string"},
                "signal": {"type": "object"},
            },
            required=("signalId", "signal"),
        ),
        output_schema=_object_schema({"signal": {"type": "object"}}, required=("signal",)),
    ),
    # qualify_growth_signal and dismiss_growth_signal moved to the
    # "Growth worker capabilities" section below with ext_app_supported=True.
    "delete_growth_signal": CapabilityDefinition(
        key="delete_growth_signal",
        kind="action",
        title="Delete growth signal",
        description="Delete a scoped growth signal.",
        domains=("growth_ops",),
        mutates=True,
        requires_confirmation=True,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema({"signalId": {"type": "string"}}, required=("signalId",)),
        output_schema=_object_schema({"result": {"type": "object"}}),
    ),
    "create_growth_lead": CapabilityDefinition(
        key="create_growth_lead",
        kind="action",
        title="Create growth lead",
        description="Create a scoped growth lead from provided contact or company details.",
        domains=("growth_ops",),
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "lead": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "email": {"type": "string"},
                        "company_name": {"type": "string"},
                        "company_url": {"type": "string"},
                        "company_domain": {"type": "string"},
                        "title": {"type": "string"},
                        "job_title": {"type": "string"},
                        "linkedin_url": {"type": "string"},
                        "twitter_handle": {"type": "string"},
                        "notes": {"type": "string"},
                        "stage": {"type": "string"},
                        "tags": {"type": "array", "items": {"type": "string"}},
                        "assigned_to": {"type": "array", "items": {"type": "string"}},
                        "icp_id": {"type": "string"},
                    },
                    "additionalProperties": False,
                }
            },
            required=("lead",),
        ),
        output_schema=_object_schema({"lead": {"type": "object"}}, required=("lead",)),
    ),
    "update_growth_lead": CapabilityDefinition(
        key="update_growth_lead",
        kind="action",
        title="Update growth lead",
        description="Update a scoped growth lead.",
        domains=("growth_ops",),
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "leadId": {"type": "string"},
                "lead": {"type": "object"},
            },
            required=("leadId", "lead"),
        ),
        output_schema=_object_schema({"lead": {"type": "object"}}, required=("lead",)),
    ),
    "update_growth_lead_stage": CapabilityDefinition(
        key="update_growth_lead_stage",
        kind="action",
        title="Update growth lead stage",
        description="Move a scoped growth lead between pipeline stages.",
        domains=("growth_ops",),
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "leadId": {"type": "string"},
                "stage": {"type": "string"},
                "notes": {"type": "string"},
            },
            required=("leadId", "stage"),
        ),
        output_schema=_object_schema({"lead": {"type": "object"}}, required=("lead",)),
    ),
    "unqualify_growth_lead": CapabilityDefinition(
        key="unqualify_growth_lead",
        kind="action",
        title="Unqualify growth lead",
        description="Delete a scoped lead and revert its signal back to the signal stage.",
        domains=("growth_ops",),
        mutates=True,
        requires_confirmation=False,
        audit_level="high",
        ext_app_supported=False,
        input_schema=_object_schema({"leadId": {"type": "string"}}, required=("leadId",)),
        output_schema=_object_schema({"result": {"type": "object"}}),
    ),
    "delete_growth_lead": CapabilityDefinition(
        key="delete_growth_lead",
        kind="action",
        title="Delete growth lead",
        description="Delete a scoped growth lead.",
        domains=("growth_ops",),
        mutates=True,
        requires_confirmation=True,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema({"leadId": {"type": "string"}}, required=("leadId",)),
        output_schema=_object_schema({"result": {"type": "object"}}),
    ),
    "navigate_to_task": CapabilityDefinition(
        key="navigate_to_task",
        kind="ui",
        title="Navigate to task",
        description="Return a task deep-link intent for Chat or Govern.",
        domains=COMMON_OPS_DOMAINS,
        mutates=False,
        requires_confirmation=False,
        audit_level="none",
        ext_app_supported=False,
        input_schema=_object_schema({"taskId": {"type": "string"}}, required=("taskId",)),
        output_schema=_object_schema({"path": {"type": "string"}}, required=("path",)),
    ),
    "navigate_to_govern_view": CapabilityDefinition(
        key="navigate_to_govern_view",
        kind="ui",
        title="Navigate to govern view",
        description="Return a deep-link intent for a govern submode.",
        domains=COMMON_OPS_DOMAINS,
        mutates=False,
        requires_confirmation=False,
        audit_level="none",
        ext_app_supported=False,
        input_schema=_object_schema({"view": {"type": "string"}}, required=("view",)),
        output_schema=_object_schema({"path": {"type": "string"}}, required=("path",)),
    ),
    "set_scope": CapabilityDefinition(
        key="set_scope",
        kind="ui",
        title="Set scope",
        description="Return a UI scope update for month, task, or mode context.",
        domains=COMMON_OPS_DOMAINS,
        mutates=False,
        requires_confirmation=False,
        audit_level="none",
        ext_app_supported=False,
        input_schema=_object_schema({"scope": {"type": "object"}}, required=("scope",)),
        output_schema=_object_schema({"scope": {"type": "object"}}, required=("scope",)),
    ),
    "execute_action_proposal": CapabilityDefinition(
        key="execute_action_proposal",
        kind="action",
        title="Execute action proposal",
        description="Execute a confirmed finance, growth, or notion action proposal via the shared gateway.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=False,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema({"action": {"type": "object"}}, required=("action",)),
        output_schema=_object_schema({"message": {"type": "string"}, "result": {"type": "object"}}),
    ),
    "run_growth_radar": CapabilityDefinition(
        key="run_growth_radar",
        kind="action",
        title="Run growth radar",
        description="Queue a scoped demand-radar run.",
        domains=("growth_ops",),
        mutates=True,
        requires_confirmation=False,
        audit_level="high",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "topicIds": {"type": "array", "items": {"type": "string"}},
                "platforms": {"type": "array", "items": {"type": "string"}},
            }
        ),
        output_schema=_object_schema({"result": {"type": "object"}}, required=("result",)),
    ),
    "run_growth_radar_search": CapabilityDefinition(
        key="run_growth_radar_search",
        kind="action",
        title="Run ad hoc growth radar search",
        description="Queue a scoped ad hoc market search with richer platform-specific inputs.",
        domains=("growth_ops",),
        mutates=True,
        requires_confirmation=False,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "platform": {"type": "string"},
                "keywords": {"type": "array", "items": {"type": "string"}},
                "subreddits": {"type": "array", "items": {"type": "string"}},
                "hashtags": {"type": "array", "items": {"type": "string"}},
                "publications": {"type": "array", "items": {"type": "string"}},
                "substackPublications": {"type": "array", "items": {"type": "string"}},
                "linkedinKeywords": {"type": "array", "items": {"type": "string"}},
                "lookbackWindow": {"type": "string"},
                "useAuth": {"type": "boolean"},
                "maxResults": {"type": "integer"},
                "exaMaxResults": {"type": "integer"},
            },
            required=("platform", "keywords"),
        ),
        output_schema=_object_schema({"result": {"type": "object"}}, required=("result",)),
    ),
    "run_growth_overview": CapabilityDefinition(
        key="run_growth_overview",
        kind="action",
        title="Run Growth Overview",
        description=(
            "Render the Growth Scorecard as an ext-app card in chat. "
            "Composes signals captured / qualified, pipeline value, "
            "conversion rate, top bottlenecks, recommendations, and "
            "experiment status from the active business profile's "
            "live growth data. Replaces the GrowthOverview tab that "
            "previously lived inside the Worker popover."
        ),
        domains=("growth_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema({}),
        output_schema=_object_schema(
            {
                "success": {"type": "boolean"},
                "cards": {"type": "array"},
            },
            required=("success",),
        ),
    ),
    "run_growth_research": CapabilityDefinition(
        key="run_growth_research",
        kind="action",
        title="Run Growth Research",
        description="Queue the Signal Research worker to discover, enrich, and score companies into grid and HTML artifacts.",
        domains=("growth_ops",),
        mutates=True,
        requires_confirmation=False,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "query": {"type": "string"},
                "companies": {"type": "array", "items": {"type": "string"}},
                "targetUrls": {"type": "array", "items": {"type": "string"}},
                "icpContext": {"type": "string"},
                "maxResults": {"type": "integer"},
                "artifactName": {"type": "string"},
                "useBrowser": {"type": "boolean"},
                "browserEnrichmentLimit": {"type": "integer"},
                "browserTimeoutSeconds": {"type": "integer"},
            }
        ),
        output_schema=_object_schema({"result": {"type": "object"}}, required=("result",)),
    ),
    "run_growth_experiment": CapabilityDefinition(
        key="run_growth_experiment",
        kind="action",
        title="Run growth experiment",
        description="Queue a scoped growth experiment run.",
        domains=("growth_ops",),
        mutates=True,
        requires_confirmation=False,
        audit_level="high",
        ext_app_supported=False,
        input_schema=_object_schema({"experimentId": {"type": "string"}}, required=("experimentId",)),
        output_schema=_object_schema({"result": {"type": "object"}}, required=("result",)),
    ),
    "generate_growth_content_chain": CapabilityDefinition(
        key="generate_growth_content_chain",
        kind="action",
        title="Generate growth content chain",
        description="Queue the Content Skill Graph worker to generate and simulate platform-native content artifacts.",
        domains=("growth_ops",),
        mutates=True,
        requires_confirmation=False,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "topic": {"type": "string"},
                "angle": {"type": "string"},
                "audience": {"type": "string"},
                "anchor": {"type": "string"},
                "platforms": {"type": "array", "items": {"type": "string"}},
                "sourceTitle": {"type": "string"},
                "sourceUrl": {"type": "string"},
                "sourceMaterial": {"type": "string"},
                "additionalContext": {"type": "string"},
                "artifactName": {"type": "string"},
                "simulate": {"type": "boolean"},
            },
            required=("topic",),
        ),
        output_schema=_object_schema({"result": {"type": "object"}}, required=("result",)),
    ),
    "run_choreo_growth_radar": CapabilityDefinition(
        key="run_choreo_growth_radar",
        kind="action",
        title="Run Growth Demand Radar (choreo)",
        description=(
            "Queue a Choreo plan that dispatches the existing Demand Radar worker. "
            "Use this from chat instead of `run_growth_radar` so async worker progress "
            "renders through the Choreo orchestrator card."
        ),
        domains=("growth_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "topicIds": {"type": "array", "items": {"type": "string"}},
                "platforms": {"type": "array", "items": {"type": "string"}},
            }
        ),
        output_schema=_object_schema(
            {
                "success": {"type": "boolean"},
                "planId": {"type": "string"},
                "rootSlug": {"type": "string"},
            },
            required=("success", "planId"),
        ),
    ),
    "run_choreo_growth_radar_search": CapabilityDefinition(
        key="run_choreo_growth_radar_search",
        kind="action",
        title="Run Growth Demand Radar search (choreo)",
        description=(
            "Queue a Choreo plan that dispatches the ad hoc Demand Radar search worker. "
            "Use this from chat instead of `run_growth_radar_search`."
        ),
        domains=("growth_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "platform": {"type": "string"},
                "keywords": {"type": "array", "items": {"type": "string"}},
                "subreddits": {"type": "array", "items": {"type": "string"}},
                "hashtags": {"type": "array", "items": {"type": "string"}},
                "publications": {"type": "array", "items": {"type": "string"}},
                "substackPublications": {"type": "array", "items": {"type": "string"}},
                "linkedinKeywords": {"type": "array", "items": {"type": "string"}},
                "lookbackWindow": {"type": "string"},
                "useAuth": {"type": "boolean"},
                "maxResults": {"type": "integer"},
                "exaMaxResults": {"type": "integer"},
            },
            required=("platform", "keywords"),
        ),
        output_schema=_object_schema(
            {
                "success": {"type": "boolean"},
                "planId": {"type": "string"},
                "rootSlug": {"type": "string"},
            },
            required=("success", "planId"),
        ),
    ),
    "run_choreo_growth_research": CapabilityDefinition(
        key="run_choreo_growth_research",
        kind="action",
        title="Run Growth Company Research (choreo)",
        description=(
            "Queue a Choreo plan that dispatches the Growth Research worker for "
            "company/prospect discovery artifacts. Use this from chat instead of `run_growth_research`."
        ),
        domains=("growth_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "query": {"type": "string"},
                "companies": {"type": "array", "items": {"type": "string"}},
                "targetUrls": {"type": "array", "items": {"type": "string"}},
                "icpContext": {"type": "string"},
                "maxResults": {"type": "integer"},
                "artifactName": {"type": "string"},
                "useBrowser": {"type": "boolean"},
                "browserEnrichmentLimit": {"type": "integer"},
                "browserTimeoutSeconds": {"type": "integer"},
            }
        ),
        output_schema=_object_schema(
            {
                "success": {"type": "boolean"},
                "planId": {"type": "string"},
                "rootSlug": {"type": "string"},
            },
            required=("success", "planId"),
        ),
    ),
    "run_choreo_growth_content_chain": CapabilityDefinition(
        key="run_choreo_growth_content_chain",
        kind="action",
        title="Run Growth Content Skill Graph (choreo)",
        description=(
            "Queue a Choreo plan that dispatches the Content Skill Graph worker. "
            "Use this from chat instead of `generate_growth_content_chain`."
        ),
        domains=("growth_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "topic": {"type": "string"},
                "angle": {"type": "string"},
                "audience": {"type": "string"},
                "anchor": {"type": "string"},
                "platforms": {"type": "array", "items": {"type": "string"}},
                "sourceTitle": {"type": "string"},
                "sourceUrl": {"type": "string"},
                "sourceMaterial": {"type": "string"},
                "additionalContext": {"type": "string"},
                "artifactName": {"type": "string"},
                "simulate": {"type": "boolean"},
            },
            required=("topic",),
        ),
        output_schema=_object_schema(
            {
                "success": {"type": "boolean"},
                "planId": {"type": "string"},
                "rootSlug": {"type": "string"},
            },
            required=("success", "planId"),
        ),
    ),
    "run_choreo_growth_experiment": CapabilityDefinition(
        key="run_choreo_growth_experiment",
        kind="action",
        title="Run Growth Experiment (choreo)",
        description=(
            "Queue a Choreo plan that dispatches the Growth experiment runner. "
            "Use this from chat instead of `run_growth_experiment`."
        ),
        domains=("growth_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema({"experimentId": {"type": "string"}}, required=("experimentId",)),
        output_schema=_object_schema(
            {
                "success": {"type": "boolean"},
                "planId": {"type": "string"},
                "rootSlug": {"type": "string"},
            },
            required=("success", "planId"),
        ),
    ),
    "await_growth_worker_task": CapabilityDefinition(
        key="await_growth_worker_task",
        kind="action",
        title="Await Growth worker task",
        description=(
            "Internal Choreo capability that waits for concrete Growth worker task ids "
            "emitted by a dispatch handoff and returns the final worker card/artifact."
        ),
        domains=("growth_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "taskId": {"type": "string"},
                "taskIds": {"type": "array", "items": {"type": "string"}},
                "workerKey": {"type": "string"},
                "waitTimeoutSeconds": {"type": "integer"},
            }
        ),
        output_schema=_object_schema({"result": {"type": "object"}}, required=("result",)),
    ),
    "mark_notification_read": CapabilityDefinition(
        key="mark_notification_read",
        kind="action",
        title="Mark notification read",
        description="Mark a notification as read for the current user.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema({"notificationId": {"type": "string"}}, required=("notificationId",)),
        output_schema=_object_schema({"result": {"type": "object"}}, required=("result",)),
    ),
    "open_notification": CapabilityDefinition(
        key="open_notification",
        kind="action",
        title="Open notification",
        description="Open a notification and resolve its continuation payload.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema({"notificationId": {"type": "string"}}, required=("notificationId",)),
        output_schema=_object_schema({"result": {"type": "object"}}, required=("result",)),
    ),
    "mark_all_notifications_read": CapabilityDefinition(
        key="mark_all_notifications_read",
        kind="action",
        title="Mark all notifications read",
        description="Mark all scoped notifications as read for the current user.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema({}),
        output_schema=_object_schema({"result": {"type": "object"}}, required=("result",)),
    ),
    "delete_notification": CapabilityDefinition(
        key="delete_notification",
        kind="action",
        title="Delete notification",
        description="Delete a notification for the current user.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema({"notificationId": {"type": "string"}}, required=("notificationId",)),
        output_schema=_object_schema({"result": {"type": "object"}}, required=("result",)),
    ),
    "clear_notifications": CapabilityDefinition(
        key="clear_notifications",
        kind="action",
        title="Clear notifications",
        description="Delete all scoped notifications for the current user.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema({}),
        output_schema=_object_schema({"result": {"type": "object"}}, required=("result",)),
    ),
    # -- Read-path query capabilities ----------------------------------------
    "list_growth_signals": CapabilityDefinition(
        key="list_growth_signals",
        kind="query",
        title="List growth signals",
        description="List demand signals for the scoped business profile.",
        domains=("growth_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "limit": {"type": "integer"},
                "offset": {"type": "integer"},
                "source": {"type": "string"},
                "stage": {"type": "string"},
            }
        ),
        output_schema=_object_schema({"signals": {"type": "array"}, "count": {"type": "integer"}}),
    ),
    "get_growth_signal": CapabilityDefinition(
        key="get_growth_signal",
        kind="query",
        title="Get growth signal",
        description="Fetch a single demand signal by ID.",
        domains=("growth_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema({"signalId": {"type": "string"}}, required=("signalId",)),
        output_schema=_object_schema({"signal": {"type": "object"}}),
    ),
    "list_growth_leads": CapabilityDefinition(
        key="list_growth_leads",
        kind="query",
        title="List growth leads",
        description="List leads for the scoped business profile.",
        domains=("growth_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "limit": {"type": "integer"},
                "offset": {"type": "integer"},
                "stage": {"type": "string"},
            }
        ),
        output_schema=_object_schema({"leads": {"type": "array"}, "count": {"type": "integer"}}),
    ),
    "get_growth_lead": CapabilityDefinition(
        key="get_growth_lead",
        kind="query",
        title="Get growth lead",
        description="Fetch a single growth lead by ID.",
        domains=("growth_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema({"leadId": {"type": "string"}}, required=("leadId",)),
        output_schema=_object_schema({"lead": {"type": "object"}}),
    ),
    # -- Growth worker capabilities (chat-triggered, return ext-app cards) ------
    "search_growth_signals": CapabilityDefinition(
        key="search_growth_signals",
        kind="query",
        title="Search growth signals",
        description="Search demand signals by keyword, source, or pipeline stage. Returns interactive signal cards with qualify/dismiss actions.",
        domains=("growth_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "query": {"type": "string", "description": "Free-text search across title, content, author, company"},
                "source": {"type": "string", "description": "Filter by source: reddit, hackernews, twitter_x, linkedin, web_search, producthunt, or empty for all"},
                "stage": {"type": "string", "description": "Filter by stage: signal, qualified, contacted, engaged, demo, converted, lost, or empty for all"},
                "limit": {"type": "integer", "description": "Max results (default 10)"},
            }
        ),
        output_schema=_object_schema({"signals": {"type": "array"}, "count": {"type": "integer"}}),
    ),
    "qualify_growth_signal": CapabilityDefinition(
        key="qualify_growth_signal",
        kind="action",
        title="Qualify growth signal",
        description="Convert a demand signal into a growth lead for outreach. Creates the lead record and updates signal stage to qualified.",
        domains=("growth_ops",),
        mutates=True,
        requires_confirmation=False,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema({"signalId": {"type": "string"}}, required=("signalId",)),
        output_schema=_object_schema({"lead": {"type": "object"}, "signal": {"type": "object"}}),
    ),
    "dismiss_growth_signal": CapabilityDefinition(
        key="dismiss_growth_signal",
        kind="action",
        title="Dismiss growth signal",
        description="Dismiss a demand signal as not relevant.",
        domains=("growth_ops",),
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "signalId": {"type": "string"},
                "reason": {"type": "string", "description": "Optional dismissal reason"},
            },
            required=("signalId",),
        ),
        output_schema=_object_schema({"signal": {"type": "object"}}),
    ),
    "run_choreo_financial_model_workbook": CapabilityDefinition(
        key="run_choreo_financial_model_workbook",
        kind="action",
        title="Run financial model workbook (choreo)",
        description=(
            "Queue a build-workbook + verify-workbook choreo plan. "
            "Identical input to generate_financial_model_workbook, but routes "
            "the run through choreo_orchestrate so handoffs stream into the "
            "chat UI as the workbook compiles and a verifier validates the "
            "artifact before the chat marks it final. Use this for long "
            "5+ minute model builds where the legacy direct-dispatch shows "
            "as a stalled spinner."
        ),
        domains=("finance_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "title": {"type": "string"},
                "currency": {"type": "string"},
                "timelineMonths": {"type": "integer", "minimum": 1, "maximum": 60},
                "sourcePrompt": {"type": "string"},
                "sourcePromptRef": {"type": "string"},
                "assumptions": {"type": "object"},
            }
        ),
        output_schema=_object_schema(
            {
                "success": {"type": "boolean"},
                "planId": {"type": "string"},
                "rootSlug": {"type": "string"},
            },
            required=("success", "planId"),
        ),
    ),
    "generate_financial_model_workbook": CapabilityDefinition(
        key="generate_financial_model_workbook",
        kind="action",
        title="Generate financial model workbook",
        description=(
            "Compile an editable finance workbook artifact from structured financial modelling assumptions. "
            "Use this after the Financial Modeling skill has collected a baseline choice and enough assumptions."
        ),
        domains=("finance_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "title": {"type": "string"},
                "currency": {"type": "string"},
                "timelineMonths": {"type": "integer", "minimum": 1, "maximum": 60},
                "sourcePrompt": {"type": "string", "description": "The user's modelling assumptions and reconciliation instructions."},
                "sourcePromptRef": {
                    "type": "string",
                    "description": "Set to latest_user_message to resolve sourcePrompt from chat scope without copying a long prompt.",
                },
                "assumptions": {"type": "object", "description": "Structured financial assumptions extracted by the skill."},
            }
        ),
        output_schema=_object_schema(
            {
                "success": {"type": "boolean"},
                "artifactPayload": {"type": "object"},
                "summary": {"type": "object"},
            },
            required=("success", "artifactPayload"),
        ),
    ),
    "generate_companies_house_filing_packet": CapabilityDefinition(
        key="generate_companies_house_filing_packet",
        kind="action",
        title="Generate Companies House filing packet",
        description=(
            "Prepare a reviewable Companies House filing packet from structured legal-ops inputs. "
            "This does not submit the filing; browser submission remains gated by explicit user confirmation."
        ),
        domains=("legal_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "companyName": {"type": "string"},
                "companyNumber": {"type": "string"},
                "filingIntent": {"type": "string", "description": "Plain-English filing goal, e.g. change registered office"},
                "formCode": {"type": "string", "description": "Companies House form code if known, e.g. AD01, CS01, AP01"},
                "currentValues": {"type": "object", "description": "Current register values relevant to the filing"},
                "proposedValues": {"type": "object", "description": "Proposed values to file"},
                "effectiveDate": {"type": "string"},
                "sourcePrompt": {"type": "string", "description": "The user's legal filing instructions and context."},
                "sourcePromptRef": {
                    "type": "string",
                    "description": "Set to latest_user_message to resolve sourcePrompt from chat scope without copying a long prompt.",
                },
            }
        ),
        output_schema=_object_schema(
            {
                "success": {"type": "boolean"},
                "artifactPayload": {"type": "object"},
                "summary": {"type": "object"},
            },
            required=("success", "artifactPayload"),
        ),
    ),
    # -- Legal-ops choreo_orchestrate capabilities -------------------
    "run_legal_contract_review": CapabilityDefinition(
        key="run_legal_contract_review",
        kind="action",
        title="Run legal contract review",
        description=(
            "Queue a contract_review + verify_contract_review choreo plan. "
            "The worker produces a structured Markdown review with cited "
            "clauses, risks, and an `acceptance:` block; the verifier emits "
            "a verdict against the worker's evidence. Returns plan_id for "
            "polling or SSE."
        ),
        domains=("legal_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "documentTitle": {"type": "string"},
                "documentRef": {"type": "string", "description": "Artifact id or URL of the contract."},
                "documentText": {"type": "string", "description": "Inline contract text for short documents."},
                "checklist": {"type": "array", "items": {"type": "string"}, "description": "Optional focus list (e.g. termination, liability, ip)."},
            },
        ),
        output_schema=_object_schema(
            {
                "success": {"type": "boolean"},
                "planId": {"type": "string"},
                "rootSlug": {"type": "string"},
            },
            required=("success", "planId"),
        ),
    ),
    "run_legal_compliance_check": CapabilityDefinition(
        key="run_legal_compliance_check",
        kind="action",
        title="Run legal compliance check",
        description=(
            "Queue a compliance_check choreo plan. The worker emits a "
            "requirement matrix with cited article/section numbers per "
            "regulation requirement, plus an `acceptance:` block summarising "
            "coverage."
        ),
        domains=("legal_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "regulation": {"type": "string", "description": "Regulation key (e.g. GDPR, SOC2, ISO27001, EU_AI_ACT)."},
                "documentTitle": {"type": "string"},
                "documentRef": {"type": "string"},
                "documentText": {"type": "string"},
                "jurisdiction": {"type": "string"},
            },
            required=("regulation",),
        ),
        output_schema=_object_schema(
            {
                "success": {"type": "boolean"},
                "planId": {"type": "string"},
                "rootSlug": {"type": "string"},
            },
            required=("success", "planId"),
        ),
    ),
    # -- Provider data query capabilities (Stripe, Xero, etc.) -------------------
    "query_stripe_invoices": CapabilityDefinition(
        key="query_stripe_invoices",
        kind="query",
        title="Query Stripe invoices",
        description="Fetch recent invoices from the connected Stripe account. Returns customer names, amounts, statuses, and payment details. Use this to break down revenue by customer or find specific transactions.",
        domains=("finance_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "month_key": {"type": "string", "description": "Month to query (YYYY-MM), defaults to current"},
                "limit": {"type": "integer", "description": "Max results (default 50)"},
                "status_filter": {"type": "string", "description": "Filter by status: paid, open, draft, void, or empty for all"},
            }
        ),
        output_schema=_object_schema({"invoices": {"type": "array"}, "count": {"type": "integer"}, "total_amount": {"type": "number"}}),
    ),
    "query_stripe_charges": CapabilityDefinition(
        key="query_stripe_charges",
        kind="query",
        title="Query Stripe charges",
        description="Fetch recent charges/payments from the connected Stripe account. Returns payment amounts, customer names, and capture status.",
        domains=("finance_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "month_key": {"type": "string", "description": "Month to query (YYYY-MM), defaults to current"},
                "limit": {"type": "integer", "description": "Max results (default 50)"},
            }
        ),
        output_schema=_object_schema({"charges": {"type": "array"}, "count": {"type": "integer"}, "total_amount": {"type": "number"}}),
    ),
    "query_stripe_balance": CapabilityDefinition(
        key="query_stripe_balance",
        kind="query",
        title="Query Stripe balance",
        description="Fetch the current Stripe account balance (available and pending amounts by currency).",
        domains=("finance_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema({}),
        output_schema=_object_schema({"available": {"type": "object"}, "pending": {"type": "object"}}),
    ),
    "ingest_bank_statement": CapabilityDefinition(
        key="ingest_bank_statement",
        kind="action",
        title="Ingest bank statement",
        description="Extract transactions from an uploaded bank statement file and create bank transaction review tasks in the finance queue. Use the pinned attachment's inputDocumentId when available and include fileUrl as the source URL fallback.",
        domains=("finance_ops",),
        mutates=True,
        requires_confirmation=False,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "fileUrl": {"type": "string", "description": "Uploaded bank statement file URL from pinned attachment data"},
                "fileName": {"type": "string", "description": "Original attachment filename (optional)"},
                "monthKey": {"type": "string", "description": "Month to associate with the statement ingestion (YYYY-MM)"},
                "currency": {"type": "string", "description": "Expected statement currency (optional)"},
                "inputDocumentId": {"type": "string", "description": "Optional upstream document identifier if already available"},
            }
        ),
        output_schema=_object_schema(
            {
                "jobId": {"type": "string"},
                "tasksCreated": {"type": "integer"},
                "tasksDeduped": {"type": "integer"},
                "taskIds": {"type": "array"},
            }
        ),
    ),
    # -- Communication gateway capabilities (invoice chase, team messaging) -----
    "list_pending_chases": CapabilityDefinition(
        key="list_pending_chases",
        kind="query",
        title="List pending invoice chases",
        description="List transactions missing invoices/receipts, grouped by team member. Shows who needs to be chased and through which channel.",
        domains=("finance_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "month_key": {"type": "string", "description": "Month to check (YYYY-MM), defaults to current"},
                "group_by": {"type": "string", "description": "Group results by: assignee, vendor, or date"},
            }
        ),
        output_schema=_object_schema({"chases": {"type": "array"}, "count": {"type": "integer"}}),
    ),
    "send_chase_message": CapabilityDefinition(
        key="send_chase_message",
        kind="action",
        title="Send invoice chase message",
        description="Send a Slack DM to a team member chasing for missing invoices or receipts. Always default channel to 'slack'. The recipient is resolved against the connected Slack workspace members by name, username, or email.",
        domains=("finance_ops",),
        mutates=True,
        requires_confirmation=True,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "recipient": {"type": "string", "description": "Name, Slack username, or email of team member to DM"},
                "channel": {"type": "string", "description": "Always use 'slack'", "default": "slack"},
                "transactions": {"type": "array", "description": "List of {task_id, vendor, amount, date} objects from the pinned task context"},
                "tone": {"type": "string", "description": "friendly (default), firm, or urgent"},
                "message_override": {"type": "string", "description": "Custom message text (optional)"},
            },
            required=("recipient", "transactions"),
        ),
        output_schema=_object_schema({"sent": {"type": "boolean"}, "channel_used": {"type": "string"}, "message_id": {"type": "string"}}),
    ),
    "batch_chase": CapabilityDefinition(
        key="batch_chase",
        kind="action",
        title="Batch chase for invoices",
        description="Send chase messages to multiple team members at once for all missing invoices in a given month.",
        domains=("finance_ops",),
        mutates=True,
        requires_confirmation=True,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "month_key": {"type": "string", "description": "Month to chase for (YYYY-MM)"},
                "channel": {"type": "string", "description": "Default channel: slack, email, whatsapp, or auto"},
                "tone": {"type": "string", "description": "friendly, firm, or urgent"},
                "exclude": {"type": "array", "description": "Email addresses to skip"},
            },
            required=("month_key",),
        ),
        output_schema=_object_schema({"sent_count": {"type": "integer"}, "chases": {"type": "array"}}),
    ),
    "check_chase_status": CapabilityDefinition(
        key="check_chase_status",
        kind="query",
        title="Check chase status",
        description="Check which invoice chases have been responded to and which are still pending.",
        domains=("finance_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema({"month_key": {"type": "string"}}),
        output_schema=_object_schema({"chases": {"type": "array"}, "responded": {"type": "integer"}, "pending": {"type": "integer"}}),
    ),
    "scan_inbox_for_invoices": CapabilityDefinition(
        key="scan_inbox_for_invoices",
        kind="action",
        title="Scan inbox for invoices",
        description="Scan connected email inbox for invoice attachments that match pending transactions.",
        domains=("finance_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "month_key": {"type": "string", "description": "Month to match against"},
                "sender_filter": {"type": "string", "description": "Only scan emails from this sender"},
            }
        ),
        output_schema=_object_schema({"matches": {"type": "array"}, "count": {"type": "integer"}}),
    ),
    "list_business_profiles": CapabilityDefinition(
        key="list_business_profiles",
        kind="query",
        title="List business profiles",
        description="List business profiles the current user belongs to.",
        domains=COMMON_OPS_DOMAINS,
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema({}),
        output_schema=_object_schema({"profiles": {"type": "array"}}),
    ),
    "get_billing_status": CapabilityDefinition(
        key="get_billing_status",
        kind="query",
        title="Get billing status",
        description="Get billing and subscription status for the scoped business profile.",
        domains=COMMON_OPS_DOMAINS,
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema({}),
        output_schema=_object_schema({"billing": {"type": "object"}}),
    ),
    "get_dashboard_summary": CapabilityDefinition(
        key="get_dashboard_summary",
        kind="query",
        title="Get dashboard summary",
        description="Get task count and status aggregation for the scoped business profile and domain.",
        domains=COMMON_OPS_DOMAINS,
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema({"monthKey": {"type": "string"}}),
        output_schema=_object_schema({"summary": {"type": "object"}}),
    ),
    # ── Schedule capabilities ────────────────────────────────────────────
    "create_schedule": CapabilityDefinition(
        key="create_schedule",
        kind="action",
        title="Create schedule",
        description="Create a recurring schedule that replays a chat prompt at a cron interval.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=True,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "prompt": {"type": "string"},
                "cron_expression": {"type": "string"},
                "timezone": {"type": "string"},
                "description": {"type": "string"},
                "skill_hint": {"type": "string"},
                "enabled": {"type": "boolean"},
                "capability_chain": {"type": "array"},
            },
            required=("prompt", "cron_expression"),
        ),
        output_schema=_object_schema({"schedule": {"type": "object"}}),
    ),
    "list_schedules": CapabilityDefinition(
        key="list_schedules",
        kind="query",
        title="List schedules",
        description="List recurring schedules for the current business profile.",
        domains=COMMON_OPS_DOMAINS,
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema({"status": {"type": "string"}}),
        output_schema=_object_schema({"schedules": {"type": "array"}, "count": {"type": "integer"}}),
    ),
    "update_schedule": CapabilityDefinition(
        key="update_schedule",
        kind="action",
        title="Update schedule",
        description="Update an existing schedule's interval, prompt, or enabled state.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=True,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "schedule_id": {"type": "string"},
                "prompt": {"type": "string"},
                "cron_expression": {"type": "string"},
                "timezone": {"type": "string"},
                "description": {"type": "string"},
                "enabled": {"type": "boolean"},
            },
            required=("schedule_id",),
        ),
        output_schema=_object_schema({"schedule": {"type": "object"}}),
    ),
    "delete_schedule": CapabilityDefinition(
        key="delete_schedule",
        kind="action",
        title="Delete schedule",
        description="Permanently delete a recurring schedule.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=True,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema({"schedule_id": {"type": "string"}}, required=("schedule_id",)),
        output_schema=_object_schema({"deleted": {"type": "boolean"}}),
    ),
    # ── Email artifact capabilities ──────────────────────────────────────
    "send_via_email": CapabilityDefinition(
        key="send_via_email",
        kind="action",
        title="Send email",
        description="Send or draft an email using the current workspace context, artifact content, or user-provided message. Supports follow-ups, replies, outreach emails, CC/BCC, inline edits, and optional XLSX attachment when a grid artifact is present.",
        domains=COMMON_OPS_DOMAINS,
        mutates=True,
        requires_confirmation=True,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "to_email": {"type": "string"},
                "cc": {"type": "string"},
                "bcc": {"type": "string"},
                "subject": {"type": "string"},
                "body": {"type": "string"},
                "template_id": {"type": "string", "enum": ["formal_report", "internal_update", "client_deliverable", "brief_summary"]},
                "sender_identity": {"type": "string", "enum": ["gmail", "stimulir"]},
                "attach_xlsx": {"type": "boolean"},
                "artifact_title": {"type": "string"},
                "artifact_type": {"type": "string"},
                "artifact_content": {"type": "string"},
            },
            required=("to_email", "subject"),
        ),
        output_schema=_object_schema({"success": {"type": "boolean"}, "provider": {"type": "string"}}),
    ),
    # ── Engineering compute platform (P0) ────────────────────────────────
    "stimulir_console.list_api_keys": CapabilityDefinition(
        key="stimulir_console.list_api_keys",
        kind="query",
        title="List workspace API keys",
        description="List Stimulir-issued API keys for the active workspace. Emits an api_keys_table card for inline rendering in chat.",
        domains=("engineering_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "includeRevoked": {"type": "boolean"},
            }
        ),
        output_schema=_object_schema({"apiKeys": {"type": "array"}}),
    ),
    "stimulir_console.usage_summary": CapabilityDefinition(
        key="stimulir_console.usage_summary",
        kind="query",
        title="Workspace usage summary",
        description="Aggregated usage telemetry (token + cost) for the active workspace over a window. Emits a usage_chart card.",
        domains=("engineering_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "window": {"type": "string", "enum": ["7d", "30d", "month"]},
                "groupBy": {"type": "string", "enum": ["provider", "model", "day"]},
            }
        ),
        output_schema=_object_schema(
            {
                "points": {"type": "array"},
                "totals": {"type": "object"},
                "meta": {"type": "object"},
            }
        ),
    ),
    "stimulir_console.create_api_key": CapabilityDefinition(
        key="stimulir_console.create_api_key",
        kind="action",
        title="Create workspace API key",
        description=(
            "Mint a new Stimulir-issued API key for the active workspace. The plaintext "
            "secret is revealed once via an api_key_created card; subsequent reads expose only the prefix. "
            "Optional OpenRouter-style controls: `credit_limit_pence` caps per-key spend in pence (1/100 GBP); "
            "`credit_limit_reset_period` (daily | weekly | monthly) is the rolling window for that cap, "
            "omit it for a lifetime budget; `expires_in_days` sets an absolute expiration server-side "
            "(`expires_at = now + days`)."
        ),
        domains=("engineering_ops",),
        mutates=True,
        requires_confirmation=True,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "name": {"type": "string", "minLength": 1, "maxLength": 255},
                "env": {"type": "string", "enum": ["prod", "staging", "dev"]},
                "ip_allowlist": {"type": "array", "items": {"type": "string"}},
                "credit_limit_pence": {"type": "integer", "minimum": 0},
                "credit_limit_reset_period": {
                    "type": "string",
                    "enum": ["daily", "weekly", "monthly"],
                },
                "expires_in_days": {"type": "integer", "minimum": 1, "maximum": 3650},
            },
            required=("name",),
        ),
        output_schema=_object_schema(
            {
                "id": {"type": "string"},
                "name": {"type": "string"},
                "env": {"type": "string"},
                "prefix": {"type": "string"},
                "key": {"type": "string"},
                "created_at": {"type": "string"},
                "ip_allowlist": {"type": "array"},
                "credit_limit_pence": {"type": ["integer", "null"]},
                "credit_limit_reset_period": {"type": ["string", "null"]},
                "credit_period_start": {"type": ["string", "null"]},
                "expires_at": {"type": ["string", "null"]},
            }
        ),
    ),
    "stimulir_console.revoke_api_key": CapabilityDefinition(
        key="stimulir_console.revoke_api_key",
        kind="action",
        title="Revoke workspace API key",
        description=(
            "Soft-revoke a Stimulir-issued API key for the active workspace. Idempotent: "
            "already-revoked keys return the existing revoked_at timestamp."
        ),
        domains=("engineering_ops",),
        mutates=True,
        requires_confirmation=True,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "api_key_id": {"type": "string"},
            },
            required=("api_key_id",),
        ),
        output_schema=_object_schema(
            {
                "id": {"type": "string"},
                "revoked_at": {"type": "string"},
            }
        ),
    ),
    "stimulir_console.add_byok_credential": CapabilityDefinition(
        key="stimulir_console.add_byok_credential",
        kind="action",
        title="Add BYOK credential",
        description=(
            "Open a masked form card to collect a customer-provided vendor credential "
            "(OpenAI, Anthropic, Gemini, Mistral, ...). The secret is entered directly "
            "into the form and POSTed to the encrypted store — it MUST NEVER pass through "
            "chat or the LLM context. Call this capability with only `provider` (and "
            "optionally `label`) — OMIT `secret` so the form opens. The form collects "
            "the secret client-side and stores it via the REST endpoint; the chat learns "
            "about the result via a follow-up byok_grid refresh card."
        ),
        domains=("engineering_ops",),
        # The capability call is non-mutating — it just opens a form card.
        # The actual mutation (encrypting + storing the secret) happens
        # when the user submits the form to /api/v1/workspace/byok, and
        # that REST endpoint runs its own audit chain. Reflect that here:
        # `mutates=False` + `requires_confirmation=False` skip the
        # pending_confirmation card so the user sees the form card
        # immediately — the Submit button on the form is the explicit
        # confirmation gesture. If the form was opened by mistake, the
        # user dismisses it; no state changed.
        mutates=False,
        requires_confirmation=False,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "provider": {"type": "string"},
                "label": {"type": "string", "maxLength": 255},
                # `secret` is INTENTIONALLY not in the schema as accepted input.
                # The LLM must never include a secret in a tool_intent payload;
                # the form card collects it and POSTs directly to the REST
                # endpoint at /api/v1/workspace/byok. Any `secret` field in
                # args will be rejected by the handler (see below).
                "scopes": {"type": "array", "items": {"type": "string"}},
                "metadata": {"type": "object"},
            },
            # Only provider is required to open the form pre-filled. Label is
            # optional — the form supplies a default if missing.
            required=("provider",),
        ),
        output_schema=_object_schema(
            {
                "form_opened": {"type": "boolean"},
                "provider": {"type": "string"},
                "default_label": {"type": "string"},
            }
        ),
    ),
    "stimulir_console.list_byok_credentials": CapabilityDefinition(
        key="stimulir_console.list_byok_credentials",
        kind="query",
        title="List BYOK credentials",
        description=(
            "List vendor BYOK credentials for the active workspace and emit a byok_grid card "
            "with the latest credential per provider."
        ),
        domains=("engineering_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema({}),
        output_schema=_object_schema(
            {
                "credentials": {"type": "array"},
                "by_provider": {"type": "array"},
            }
        ),
    ),
    "stimulir_console.disable_byok_credential": CapabilityDefinition(
        key="stimulir_console.disable_byok_credential",
        kind="action",
        title="Disable BYOK credential",
        description=(
            "Disable a vendor BYOK credential for the active workspace. The row is preserved with "
            "status=disabled + disabled_at set; subsequent inference routing skips disabled credentials."
        ),
        domains=("engineering_ops",),
        mutates=True,
        requires_confirmation=True,
        audit_level="high",
        ext_app_supported=True,
        input_schema=_object_schema(
            {
                "credential_id": {"type": "string"},
            },
            required=("credential_id",),
        ),
        output_schema=_object_schema(
            {
                "id": {"type": "string"},
                "status": {"type": "string"},
                "disabled_at": {"type": "string"},
            }
        ),
    ),
    "stimulir_console.show_deployment_modes": CapabilityDefinition(
        key="stimulir_console.show_deployment_modes",
        kind="query",
        title="Show HybrIE deployment modes",
        description=(
            "Render the HybrIE deployment modes overview ext-app card comparing BYOK, MI, "
            "and BYOC (coming soon) side-by-side with pricing and capabilities."
        ),
        domains=("engineering_ops",),
        mutates=False,
        requires_confirmation=False,
        audit_level="none",  # Read-only static card render, no DB writes.
        ext_app_supported=True,
        input_schema=_object_schema({}),
        output_schema=_object_schema({}),
    ),
}


_CAPABILITY_KEY_SEPARATOR_RE = re.compile(r"[\s\-]+")

CAPABILITY_KEY_ALIASES: dict[str, str] = {
    # Common LLM misspelling observed in direct engineering chat.
    "list_enginering_integrations": "list_engineering_integrations",
    # Common growth shorthand / normalization aliases.
    "list_signals": "list_growth_signals",
    "search_signals": "search_growth_signals",
    "get_signal": "get_growth_signal",
    "list_leads": "list_growth_leads",
    "get_lead": "get_growth_lead",
    "create_lead": "create_growth_lead",
    "qualify_signal": "qualify_growth_signal",
    "dismiss_signal": "dismiss_growth_signal",
    "queue_growth_radar": "run_choreo_growth_radar",
    "dispatch_growth_radar": "run_choreo_growth_radar",
    "run_radar_search": "run_choreo_growth_radar_search",
    "search_growth_radar": "run_choreo_growth_radar_search",
    "dispatch_growth_radar_search": "run_choreo_growth_radar_search",
    "research_company": "run_choreo_growth_research",
    "company_research": "run_choreo_growth_research",  # back-compat alias for legacy skill id
    "growth_research": "run_choreo_growth_research",
    "research_companies": "run_choreo_growth_research",
    "research_prospects": "run_choreo_growth_research",
    "run_research_company": "run_choreo_growth_research",
    "run_company_research": "run_choreo_growth_research",  # back-compat alias for legacy tool name
    "queue_growth_experiment": "run_choreo_growth_experiment",
    "dispatch_growth_experiment": "run_choreo_growth_experiment",
    "content_chain": "run_choreo_growth_content_chain",
    "generate_content_chain": "run_choreo_growth_content_chain",
    "simulate_content_chain": "run_choreo_growth_content_chain",
    "substack_content_chain": "run_choreo_growth_content_chain",
    "adaptive_intelligence_content_chain": "run_choreo_growth_content_chain",
    # Financial-modeling aliases route through Choreo so chat/model slugs
    # cannot bypass the async orchestration card. The exact
    # generate_financial_model_workbook key remains registered for internal
    # Choreo worker tasks and direct low-level tests.
    "financial_model": "run_choreo_financial_model_workbook",
    "financial_model_workbook": "run_choreo_financial_model_workbook",
    "generate_financial_model": "run_choreo_financial_model_workbook",
    "build_financial_model": "run_choreo_financial_model_workbook",
    "create_financial_model_workbook": "run_choreo_financial_model_workbook",
    "engineering_task": "run_choreo_engineering_task",
    "coding_agent": "run_choreo_engineering_task",
    "code_runtime_task": "run_choreo_engineering_task",
    "developer_agent": "run_choreo_engineering_task",
}


def normalize_capability_key(key: str) -> str:
    raw_key = str(key or "").strip().lower()
    if not raw_key:
        return ""
    canonical_key = _CAPABILITY_KEY_SEPARATOR_RE.sub("_", raw_key)
    canonical_key = re.sub(r"_+", "_", canonical_key).strip("_")
    canonical_key = CAPABILITY_KEY_ALIASES.get(canonical_key, canonical_key)
    return canonical_key


def get_capability_definition(key: str) -> CapabilityDefinition:
    definition = CAPABILITY_REGISTRY.get(normalize_capability_key(key))
    if definition is None:
        raise CapabilityExecutionError(f"Unknown capability: {key}", status_code=404)
    return definition


def list_capability_definitions(
    *,
    scope: dict[str, Any] | None,
    current_user: dict[str, Any],
) -> list[CapabilityDefinition]:
    ops_domain = str((scope or {}).get("opsDomain") or "").strip()
    role_is_superadmin = bool(current_user.get("is_superadmin"))
    available: list[CapabilityDefinition] = []
    for definition in CAPABILITY_REGISTRY.values():
        if ops_domain and definition.domains and ops_domain not in definition.domains:
            continue
        if definition.key in {
            "run_growth_radar",
            "run_growth_radar_search",
            "run_growth_research",
            "run_growth_experiment",
            "generate_growth_content_chain",
            "await_growth_worker_task",
            "prepare_engineering_code_runtime",
            "run_engineering_code_runtime_task",
            "collect_engineering_code_runtime_result",
            "verify_engineering_code_runtime_result",
            "sync_engineering_code_runtime_result",
        }:
            continue
        if definition.key == "dispatch_developer_worker" and not role_is_superadmin:
            continue
        available.append(definition)
    return available


def serialize_definition(definition: CapabilityDefinition) -> dict[str, Any]:
    return {
        "key": definition.key,
        "kind": definition.kind,
        "title": definition.title,
        "description": definition.description,
        "domains": list(definition.domains),
        "mutates": definition.mutates,
        "requiresConfirmation": definition.requires_confirmation,
        "auditLevel": definition.audit_level,
        "extAppSupported": definition.ext_app_supported,
        "inputSchema": definition.input_schema,
        "outputSchema": definition.output_schema,
        "version": definition.version,
        "deprecated": definition.deprecated,
        "deprecatedMessage": definition.deprecated_message,
    }


def export_tool_definitions(
    *,
    scope: dict[str, Any] | None,
    current_user: dict[str, Any],
) -> list[dict[str, Any]]:
    """Export active (non-deprecated) capabilities as Anthropic tool-use definitions."""
    definitions = list_capability_definitions(scope=scope or {}, current_user=current_user)
    tools: list[dict[str, Any]] = []
    for capability in definitions:
        if capability.deprecated:
            continue
        tools.append({
            "name": capability.key,
            "description": f"{capability.title} \u2014 {capability.description}",
            "input_schema": capability.input_schema,
        })
    return tools


def _normalize_scope(scope: dict[str, Any] | None) -> dict[str, Any]:
    raw = dict(scope or {})
    normalized: dict[str, Any] = {}
    normalized["businessProfileId"] = str(raw.get("businessProfileId") or raw.get("business_profile_id") or "").strip() or None
    ops_workspace_input = next(
        (
            raw.get(key)
            for key in ("opsWorkspace", "ops_workspace", "opsDomain", "ops_domain")
            if str(raw.get(key) or "").strip()
        ),
        None,
    )
    _, ops_workspace = resolve_ops_workspace_payload(ops_workspace_input, default=None)
    normalized["opsWorkspace"] = ops_workspace or None
    normalized["opsDomain"] = ops_workspace or None
    for key in ("monthKey", "taskId", "topicId", "sessionId", "mode", "modeContext"):
        value = raw.get(key)
        if value is None:
            snake_key = "".join([f"_{ch.lower()}" if ch.isupper() else ch for ch in key]).lstrip("_")
            value = raw.get(snake_key)
        text = str(value).strip() if value is not None else ""
        normalized[key] = text or None
    filters = raw.get("filters")
    if isinstance(filters, dict):
        normalized["filters"] = {
            "statuses": [str(item).strip() for item in (filters.get("statuses") or []) if str(item).strip()],
            "assignee": [str(item).strip() for item in (filters.get("assignee") or []) if str(item).strip()],
            "taskTypes": [str(item).strip() for item in (filters.get("taskTypes") or filters.get("task_types") or []) if str(item).strip()],
            "search": str(filters.get("search") or "").strip() or None,
        }
    else:
        normalized["filters"] = {}
    return normalized


def _scope_with_transient_execution_context(
    normalized_scope: dict[str, Any],
    raw_scope: dict[str, Any] | None,
) -> dict[str, Any]:
    """Preserve handler-only context that should not be duplicated in audit scope."""
    execution_scope = dict(normalized_scope)
    raw = dict(raw_scope or {})
    latest_user_message = ""
    for key in (
        "latestUserMessage",
        "latest_user_message",
        "lastUserMessage",
        "last_user_message",
        "userPrompt",
        "user_prompt",
    ):
        value = raw.get(key)
        text = str(value).strip() if value is not None else ""
        if text:
            latest_user_message = text
            break
    if latest_user_message:
        execution_scope["latestUserMessage"] = latest_user_message
        execution_scope["latest_user_message"] = latest_user_message
    return execution_scope


async def _create_invocation(
    *,
    db: AsyncSession,
    current_user: dict[str, Any],
    capability_key: str,
    scope: dict[str, Any],
    args: dict[str, Any],
    status: CapabilityStatus = "running",
    ui_state: dict[str, Any] | None = None,
    result: dict[str, Any] | None = None,
    resume_token: str | None = None,
    error: str | None = None,
    parent_invocation_id: UUID | None = None,
    chain_id: UUID | None = None,
    step_number: int = 0,
) -> CapabilityInvocation:
    raw_user_id = str(current_user.get("id") or "").strip()
    try:
        created_by = UUID(raw_user_id) if raw_user_id else None
    except Exception:
        created_by = None
    invocation = CapabilityInvocation(
        capability_key=capability_key,
        scope=scope,
        args=args,
        status=status,
        ui_state=ui_state or {},
        result=result or {},
        resume_token=resume_token,
        created_by=created_by,
        error=error,
        completed_at=datetime.utcnow() if status in {"completed", "failed", "dismissed", "superseded", "abandoned"} else None,
        parent_invocation_id=parent_invocation_id,
        chain_id=chain_id,
        step_number=step_number,
    )
    db.add(invocation)
    await db.flush()
    # For new invocations (first in chain), self-reference as chain root
    if chain_id is None:
        invocation.chain_id = invocation.id
        await db.flush()
    return invocation


def _toast(tone: UiTone, message: str) -> dict[str, Any]:
    return {"type": "toast", "tone": tone, "message": message}


def _refresh(*targets: str) -> dict[str, Any]:
    return {"type": "refresh", "targets": [target for target in targets if target]}


def _confirmation_copy(definition: CapabilityDefinition, args: dict[str, Any]) -> tuple[str, str]:
    provider = _integration_provider_label(str(args.get("provider") or "").strip())
    if definition.key == "disconnect_integration":
        label = provider or "this integration"
        return (
            f"Disconnect {label}",
            f"Disconnecting {label} will remove the live accounting connection from this workspace. You will need to reconnect it later if you want syncing to resume.",
        )
    if definition.key == "cancel_connect_integration":
        label = provider or "this integration"
        return (
            f"Cancel {label} connection",
            f"Cancel the pending {label} connection flow for this workspace. This stops the in-flight setup without disconnecting any active integration.",
        )
    # Enrich task action confirmations with task details
    if definition.key in {"approve_task", "reject_task", "delete_task_record"}:
        action_verb = {"approve_task": "Approve", "reject_task": "Reject", "delete_task_record": "Delete"}.get(definition.key, "Confirm")
        task_id = str(args.get("taskId") or "").strip()
        task_label = str(args.get("taskLabel") or args.get("summary") or "").strip()
        if task_label:
            return (f"{action_verb}: {task_label}", f"{action_verb} this task. This action cannot be undone.")
        if task_id:
            return (f"{action_verb} task", f"{action_verb} task {task_id[:8]}… — confirm to proceed.")
        return (f"{action_verb} task", f"{action_verb} requires confirmation.")
    if definition.key == "send_via_email":
        to = str(args.get("to_email") or "").strip() or "recipient"
        title = str(args.get("artifact_title") or args.get("subject") or "").strip()[:60]
        if title:
            return (
                f"Send '{title}' via email",
                f"Review the email details below before sending to {to}.",
            )
        return ("Compose email", f"Review the email details below before sending to {to}.")
    if definition.key == "create_schedule":
        desc = str(args.get("description") or args.get("prompt") or "").strip()[:80]
        cron = str(args.get("cron_expression") or "").strip()
        return (
            f"Schedule: {desc}" if desc else "Create schedule",
            f"This will create a recurring schedule ({cron}) that runs automatically. Confirm to activate.",
        )
    if definition.key == "update_schedule":
        return ("Update schedule", "Update this schedule's settings. The change takes effect on the next run.")
    if definition.key == "delete_schedule":
        return ("Delete schedule", "Permanently remove this schedule. This cannot be undone.")
    if definition.key == "create_google_calendar_event":
        title = str(args.get("title") or "calendar event").strip()
        start = str(args.get("start") or "").strip()
        return (
            f"Create event: {title}",
            f"Create this Google Calendar event{f' starting at {start}' if start else ''}. Confirm before it is added to the calendar.",
        )
    return (
        definition.title,
        f"{definition.title} requires explicit confirmation before execution.",
    )


def _embedded_status(status: str | None, *, card_type: str | None = None) -> str:
    normalized = str(status or "").strip().lower() or "pending"
    if normalized == "in_progress" and card_type == "integration_connect":
        return "awaiting_external"
    if normalized in {"pending", "active", "in_progress", "awaiting_external", "complete", "failed", "dismissed"}:
        return normalized
    return "pending"


def _result_has_pending_cards(result: dict[str, Any] | None) -> bool:
    if not isinstance(result, dict):
        return False
    cards = result.get("cards")
    if not isinstance(cards, list):
        return False
    for item in cards:
        if not isinstance(item, dict):
            continue
        status = _embedded_status(item.get("status"), card_type=str(item.get("type") or "").strip() or None)
        if status in {"pending", "active", "in_progress", "awaiting_external"}:
            return True
    return False


def _hydrate_fields(fields: list[dict[str, Any]] | None, values: dict[str, Any]) -> list[dict[str, Any]]:
    hydrated: list[dict[str, Any]] = []
    for field in fields or []:
        if not isinstance(field, dict):
            continue
        next_field = dict(field)
        field_id = str(next_field.get("id") or "").strip()
        if field_id and field_id in values:
            next_field["value"] = values[field_id]
        hydrated.append(next_field)
    return hydrated


def _hydrate_sections(sections: list[dict[str, Any]] | None, values: dict[str, Any]) -> list[dict[str, Any]]:
    hydrated: list[dict[str, Any]] = []
    for section in sections or []:
        if not isinstance(section, dict):
            continue
        next_section = dict(section)
        next_section["fields"] = _hydrate_fields(list(next_section.get("fields") or []), values)
        hydrated.append(next_section)
    return hydrated


def _default_card_sections(card: dict[str, Any]) -> list[dict[str, Any]]:
    payload = dict(card.get("payload") or {})
    card_type = str(card.get("type") or "").strip()
    if card_type == "integration_connect":
        provider = str(payload.get("provider") or "").strip()
        profile = str(payload.get("businessProfileId") or "").strip()
        connection_id = str(payload.get("connectionId") or "").strip()
        auth_url = str(payload.get("authUrl") or "").strip()
        return [
            {
                "id": "connection-summary",
                "title": "Connection state",
                "kind": "summary",
                "items": [
                    {"label": "Provider", "value": _integration_provider_label(provider) if provider else "Unknown"},
                    {"label": "Workspace", "value": profile or "Current workspace"},
                    {"label": "Connection", "value": connection_id or ("Awaiting callback" if auth_url else "Pending")},
                ],
            },
            {
                "id": "connection-form",
                "title": "OAuth handoff",
                "description": "Launch the provider flow in a popup, then return here. This embedded app will keep the state in sync.",
                "kind": "form",
                "fields": [
                    {"id": "provider", "type": "hidden", "label": "Provider", "value": provider},
                    {"id": "businessProfileId", "type": "hidden", "label": "Business profile", "value": profile},
                    {"id": "authUrl", "type": "hidden", "label": "OAuth URL", "value": auth_url},
                ],
            },
        ]
    if card_type == "integration_disconnect":
        provider = str(payload.get("provider") or "").strip()
        profile = str(payload.get("businessProfileId") or "").strip()
        operation = str(payload.get("operation") or "disconnect").strip()
        provider_label = _integration_provider_label(provider)
        return [
            {
                "id": "disconnect-summary",
                "title": "Connection state",
                "kind": "summary",
                "items": [
                    {"label": "Provider", "value": provider_label},
                    {"label": "Workspace", "value": profile or "Current workspace"},
                    {"label": "Operation", "value": "Disconnect" if operation == "disconnect" else "Cancel pending connect"},
                ],
            },
            {
                "id": "disconnect-impact",
                "title": "What happens next",
                "kind": "summary",
                "items": [
                    {
                        "label": "Effect",
                        "value": (
                            f"Disconnect the active {provider_label} integration from this workspace."
                            if operation == "disconnect"
                            else f"Cancel the pending {provider_label} connection flow."
                        ),
                    },
                    {
                        "label": "Afterward",
                        "value": (
                            "Reconnect later via OAuth if you want syncing again."
                            if operation == "disconnect"
                            else "No active connection will be removed."
                        ),
                    },
                ],
            },
        ]
    if card_type == "pending_confirmation":
        return [{
            "id": "confirmation-copy",
            "title": "Confirmation required",
            "kind": "summary",
            "items": [{"label": "Message", "value": str(payload.get("message") or "").strip() or "Review and confirm this action."}],
        }]
    if card_type == "plan_selection":
        return [{
            "id": "plan-summary",
            "title": "Billing plan",
            "kind": "summary",
            "items": [
                {"label": "Plan", "value": str(payload.get("productId") or "").strip() or "Selected plan"},
                {"label": "Checkout", "value": "Ready" if str(payload.get("url") or "").strip() else "Attach directly"},
            ],
        }]
    if card_type == "business_profile_confirm":
        return [{
            "id": "profile-summary",
            "title": "Business profile",
            "kind": "summary",
            "items": [
                {"label": "Name", "value": str(payload.get("name") or payload.get("business_name") or "").strip() or "Draft business"},
                {"label": "Industry", "value": str(payload.get("industry") or "").strip() or "Not set"},
            ],
        }]
    if card_type == "domain_preferences":
        default_workspace, _ = resolve_ops_workspace_payload(
            payload.get("defaultOpsWorkspace"),
            payload.get("defaultOpsDomain"),
            default="finance",
        )
        return [{
            "id": "domain-summary",
            "title": "Workspace preference",
            "kind": "summary",
            "items": [{"label": "Default workspace", "value": default_workspace}],
        }]
    return []


def _default_card_actions(card: dict[str, Any]) -> list[dict[str, Any]]:
    payload = dict(card.get("payload") or {})
    card_type = str(card.get("type") or "").strip()
    status = _embedded_status(card.get("status"), card_type=card_type)
    if status in {"complete", "dismissed"}:
        return []
    if card_type == "pending_confirmation":
        return [{"id": "confirm", "label": "Confirm", "kind": "primary", "eventType": "submit"}]
    if card_type == "integration_disconnect":
        return [
            {"id": "confirm", "label": "Confirm", "kind": "primary", "eventType": "submit"},
            {"id": "dismiss", "label": "Cancel", "kind": "secondary", "eventType": "dismiss"},
        ]
    if card_type == "integration_connect":
        auth_url = str(payload.get("authUrl") or "").strip()
        actions: list[dict[str, Any]] = []
        if auth_url:
            actions.append({
                "id": "launch_oauth",
                "label": "Continue OAuth" if status == "awaiting_external" else "Connect",
                "kind": "external",
                "eventType": "resume",
                "externalUrl": auth_url,
                "payload": {"authUrl": auth_url, "provider": payload.get("provider")},
            })
        actions.append({"id": "refresh_status", "label": "Refresh status", "kind": "secondary", "eventType": "retry"})
        return actions
    if card_type == "plan_selection" and str(payload.get("url") or "").strip():
        return [{
            "id": "open_checkout",
            "label": "Open checkout",
            "kind": "external",
            "eventType": "resume",
            "externalUrl": str(payload.get("url") or "").strip(),
        }]
    if card_type == "task_detail_edit":
        return [{"id": "save_task", "label": "Save changes", "kind": "primary", "eventType": "submit"}]
    if card_type == "sync_status":
        return [{"id": "refresh_sync", "label": "Refresh", "kind": "secondary", "eventType": "retry"}]
    return []


def _enrich_ext_app_card(
    card: dict[str, Any],
    *,
    invocation: CapabilityInvocation | None = None,
    ui_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    next_card = dict(card)
    payload = dict(next_card.get("payload") or {})
    card_id = str(next_card.get("cardId") or "").strip()
    card_type = str(next_card.get("type") or "").strip() or None
    ext_app_state = {}
    if isinstance(ui_state, dict):
        ext_app_state = dict(((ui_state.get("ext_apps") or {}) if isinstance(ui_state.get("ext_apps"), dict) else {}).get(card_id) or {})
    draft_values = dict(ext_app_state.get("values") or payload.get("draftValues") or {})
    next_card["payload"] = {**payload, **({"draftValues": draft_values} if draft_values else {})}
    next_card["status"] = _embedded_status(next_card.get("status"), card_type=card_type)
    next_card["version"] = int(next_card.get("version") or 2)
    next_card["instanceId"] = str(next_card.get("instanceId") or f"{getattr(invocation, 'id', 'runtime')}:{card_id}")
    next_card["subtitle"] = next_card.get("subtitle") or (
        "Connection mini-app" if card_type in {"integration_connect", "integration_disconnect"} else "Embedded workflow"
    )
    next_card["description"] = next_card.get("description") or str(payload.get("message") or "").strip() or None
    base_sections = list(next_card.get("sections") or []) or _default_card_sections(next_card)
    next_card["sections"] = _hydrate_sections(base_sections, draft_values)
    next_card["actions"] = list(next_card.get("actions") or []) or _default_card_actions(next_card)
    next_card["viewModel"] = {
        "layout": "embedded",
        "density": "comfortable",
        "surface": "chat",
        **dict(next_card.get("viewModel") or {}),
    }
    next_card["serverState"] = {
        "draftValues": draft_values,
        "lastEventType": ext_app_state.get("lastEventType"),
        "lastActionId": ext_app_state.get("lastActionId"),
        **dict(next_card.get("serverState") or {}),
    }
    next_card["clientState"] = dict(next_card.get("clientState") or {})
    return next_card


def _enrich_result_cards(
    result: dict[str, Any] | None,
    *,
    invocation: CapabilityInvocation | None = None,
    ui_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not isinstance(result, dict):
        return {"success": False, "cards": []}
    enriched = dict(result)
    cards = enriched.get("cards")
    if isinstance(cards, list):
        enriched["cards"] = [
            _enrich_ext_app_card(item, invocation=invocation, ui_state=ui_state)
            for item in cards
            if isinstance(item, dict)
        ]
    return enriched


def _update_result_card_payload(
    cards: Any,
    *,
    card_id: str | None,
    updater: Callable[[dict[str, Any]], dict[str, Any]],
) -> list[dict[str, Any]]:
    target_card_id = str(card_id or "").strip()
    updated_cards: list[dict[str, Any]] = []
    matched = False
    for item in cards or []:
        if not isinstance(item, dict):
            continue
        next_card = dict(item)
        current_card_id = str(next_card.get("cardId") or "").strip()
        if target_card_id and current_card_id == target_card_id:
            next_card = updater(next_card)
            matched = True
        updated_cards.append(next_card)
    if not matched:
        return [updater(dict(cards[0]))] + [dict(item) for item in list(cards or [])[1:] if isinstance(item, dict)] if len(list(cards or [])) == 1 else updated_cards
    return updated_cards


def _apply_ext_app_event_to_card(
    card: dict[str, Any],
    *,
    event_type: str,
    action_id: str | None,
    instance_id: str | None,
    payload: dict[str, Any] | None,
) -> dict[str, Any]:
    next_card = dict(card)
    next_payload = dict(next_card.get("payload") or {})
    values = dict(next_payload.get("draftValues") or {})
    event_payload = dict(payload or {})
    if isinstance(event_payload.get("values"), dict):
        values.update(event_payload.get("values") or {})
    field_id = str(event_payload.get("fieldId") or event_payload.get("field") or "").strip()
    if field_id and "value" in event_payload:
        values[field_id] = event_payload.get("value")
    next_payload["draftValues"] = values
    next_card["payload"] = next_payload
    if values and isinstance(next_card.get("sections"), list):
        next_card["sections"] = _hydrate_sections(list(next_card.get("sections") or []), values)
    next_card["serverState"] = {
        **dict(next_card.get("serverState") or {}),
        "draftValues": values,
        "lastEventType": event_type,
        "lastActionId": action_id,
        "instanceId": instance_id,
    }
    card_type = str(next_card.get("type") or "").strip()
    if card_type == "integration_connect" and event_type in {"resume", "retry"}:
        next_card["status"] = "awaiting_external"
    elif event_type in {"initialize", "input", "change", "select", "step", "submit", "retry"} and str(next_card.get("status") or "") in {"pending", "failed"}:
        next_card["status"] = "active"
    return next_card


def _update_result_card_status(
    cards: Any,
    *,
    next_status: str,
    card_id: str | None = None,
) -> list[dict[str, Any]]:
    target_card_id = str(card_id or "").strip()
    updated_cards: list[dict[str, Any]] = []
    matched = False

    for item in cards or []:
        if not isinstance(item, dict):
            continue
        next_card = dict(item)
        current_card_id = str(next_card.get("cardId") or "").strip()
        if target_card_id:
            if current_card_id == target_card_id:
                next_card["status"] = next_status
                matched = True
        elif next_card.get("type") == "integration_connect" and not matched:
            next_card["status"] = next_status
            matched = True
        updated_cards.append(next_card)

    if not matched and len(updated_cards) == 1:
        updated_cards[0]["status"] = next_status

    return updated_cards


def _navigate(path: str) -> dict[str, Any]:
    return {"type": "navigate", "path": path}


def _normalize_google_calendar_attendees(raw_attendees: Any) -> list[str]:
    if isinstance(raw_attendees, str):
        values = [item.strip() for item in re.split(r"[\n,;]+", raw_attendees) if item.strip()]
    elif isinstance(raw_attendees, Iterable) and not isinstance(raw_attendees, (bytes, bytearray, dict, str)):
        values = [str(item).strip() for item in raw_attendees if str(item).strip()]
    else:
        values = []
    # Preserve order while removing duplicates.
    return list(dict.fromkeys(values))


def _google_calendar_attendees_text(raw_attendees: Any) -> str:
    return "\n".join(_normalize_google_calendar_attendees(raw_attendees))


def _pending_confirmation_card(
    *,
    invocation_id: UUID,
    title: str,
    message: str,
    capability_key: str = "",
    args: dict[str, Any] | None = None,
) -> dict[str, Any]:
    card: dict[str, Any] = {
        "cardId": f"confirm:{invocation_id}",
        "type": "pending_confirmation",
        "status": "pending",
        "title": title,
        "payload": {
            "invocationId": str(invocation_id),
            "message": message,
        },
        "resumeToken": str(invocation_id),
        "requiresConfirmation": True,
    }
    # Add task detail sections for task action cards
    if capability_key in {"approve_task", "reject_task", "delete_task_record"} and args:
        action_label = {"approve_task": "Approve", "reject_task": "Reject", "delete_task_record": "Delete"}.get(capability_key, "Action")
        sections = []
        summary_items = []
        task_label = str(args.get("taskLabel") or "").strip()
        task_type = str(args.get("taskType") or "").strip()
        task_status = str(args.get("taskStatus") or "").strip()
        if task_label:
            summary_items.append({"label": "Task", "value": task_label})
        if task_type:
            summary_items.append({"label": "Type", "value": task_type.replace("_", " ").title()})
        if task_status:
            summary_items.append({"label": "Current status", "value": task_status.replace("_", " ").title()})
        summary_items.append({"label": "Action", "value": action_label})
        if summary_items:
            sections.append({"id": "task-detail", "title": "Task detail", "kind": "summary", "items": summary_items})
        card["sections"] = sections
        card["subtitle"] = task_label or f"{action_label} this task"

    # Add schedule detail sections for schedule action cards
    if capability_key in {"create_schedule", "update_schedule", "delete_schedule"} and args:
        sections = []
        summary_items = []
        prompt = str(args.get("prompt") or args.get("description") or "").strip()
        cron_expr = str(args.get("cron_expression") or "").strip()
        tz = str(args.get("timezone") or "UTC").strip()

        if prompt:
            summary_items.append({"label": "Action", "value": prompt[:120]})
        if cron_expr:
            # Human-readable cron hint
            _cron_hints = {
                "0 9 1 * *": "Monthly on the 1st at 9:00 AM",
                "0 9 * * 1": "Every Monday at 9:00 AM",
                "30 8 * * 1-5": "Every weekday at 8:30 AM",
                "0 9 1,15 * *": "Twice a month (1st and 15th) at 9:00 AM",
                "0 9 1 1,4,7,10 *": "Quarterly on the 1st at 9:00 AM",
            }
            human_cron = _cron_hints.get(cron_expr, cron_expr)
            summary_items.append({"label": "Frequency", "value": human_cron})
        if tz and tz != "UTC":
            summary_items.append({"label": "Timezone", "value": tz})

        # Compute next run for display
        if cron_expr and capability_key == "create_schedule":
            try:
                from app.services.schedule_choreo_worker import _compute_next_run
                next_run = _compute_next_run(cron_expr, tz)
                if next_run:
                    summary_items.append({"label": "First run", "value": next_run.strftime("%d %b %Y at %H:%M")})
            except Exception:
                pass

        skill_hint = str(args.get("skill_hint") or "").strip()
        if skill_hint:
            summary_items.append({"label": "Skill", "value": skill_hint.replace("_", " ").title()})

        enabled = args.get("enabled", True)
        summary_items.append({"label": "Status", "value": "Active" if enabled else "Paused"})

        if summary_items:
            sections.append({"id": "schedule-detail", "title": "Schedule detail", "kind": "summary", "items": summary_items})
        card["sections"] = sections
        card["subtitle"] = prompt[:80] if prompt else "Recurring schedule"

    # Add email artifact sections for send_via_email cards
    if capability_key == "send_via_email" and args:
        to_email = str(args.get("to_email") or "").strip()
        cc = str(args.get("cc") or "").strip()
        bcc = str(args.get("bcc") or "").strip()
        subject = str(args.get("subject") or args.get("artifact_title") or "").strip()
        body = str(args.get("body") or "").strip()
        sender_identity = str(args.get("sender_identity") or "gmail").strip()
        artifact_title = str(args.get("artifact_title") or "Untitled").strip()
        artifact_type = str(args.get("artifact_type") or "").strip()
        is_grid = "grid" in artifact_type.lower() or "workbook" in artifact_type.lower()
        attach_xlsx = bool(args.get("attach_xlsx", is_grid))

        is_markdown = "markdown" in artifact_type.lower()
        is_html_type = artifact_type.lower() in ("text/html",)

        # Determine attachment description
        if is_grid:
            attach_file = f"{artifact_title}.xlsx"
        elif is_markdown or is_html_type:
            # Markdown/HTML are formatted into the email body, not attached as files
            attach_file = None
        else:
            attach_file = None

        # Recipients section — To always visible, CC/BCC collapsible underneath
        recipient_fields: list[dict[str, Any]] = [
            {"id": "to_email", "type": "text", "label": "To", "value": to_email, "required": True, "placeholder": "recipient@company.com"},
            {"id": "cc", "type": "text", "label": "CC", "value": cc, "required": False, "placeholder": "cc1@example.com, cc2@example.com", "collapsible": True, "collapsedByDefault": not bool(cc)},
            {"id": "bcc", "type": "text", "label": "BCC", "value": bcc, "required": False, "placeholder": "bcc@example.com", "collapsible": True, "collapsedByDefault": not bool(bcc)},
        ]

        sections: list[dict[str, Any]] = [
            {
                "id": "email-recipients",
                "title": "Recipients",
                "kind": "form",
                "fields": recipient_fields,
            },
        ]

        sections.append({
            "id": "email-compose",
            "title": "Compose",
            "kind": "form",
            "fields": [
                {"id": "subject", "type": "text", "label": "Subject", "value": subject, "required": True},
                {
                    "id": "body",
                    "type": "textarea",
                    "label": "Body",
                    "value": body,
                    "placeholder": "Email message...",
                    "rows": 12,
                    "resize": "vertical",
                },
                {
                    "id": "sender_identity",
                    "type": "select",
                    "label": "Send from",
                    "value": sender_identity,
                    "options": [
                        {"value": "gmail", "label": "Gmail (connected account)"},
                        {"value": "stimulir", "label": "Stimulir (on behalf)"},
                    ],
                },
            ],
        })

        # Attachment section — form with toggle so user can opt out
        attachment_fields: list[dict[str, Any]] = [
            {
                "id": "attach_xlsx",
                "type": "select",
                "label": "Include attachment",
                "value": "true" if (is_grid and attach_xlsx) else "false",
                "options": [
                    {"value": "true", "label": f"Attach {attach_file or 'file'}" if attach_file else "Yes"},
                    {"value": "false", "label": "No attachment — email body only"},
                ],
            },
        ]
        sections.append({
            "id": "email-attachment",
            "title": f"Attachment — {artifact_title}",
            "kind": "form",
            "fields": attachment_fields,
        })

        card["sections"] = sections
        card["subtitle"] = f"To: {to_email}" if to_email else "Compose email"

    if capability_key == "create_google_calendar_event" and args:
        event_title = str(args.get("title") or "").strip()
        start = str(args.get("start") or "").strip()
        end = str(args.get("end") or "").strip()
        timezone_name = str(args.get("timezone") or "").strip()
        location = str(args.get("location") or "").strip()
        description = str(args.get("description") or "").strip()
        attendees = _google_calendar_attendees_text(args.get("attendees"))

        sections = [
            {
                "id": "calendar-event-main",
                "title": "Event details",
                "kind": "form",
                "fields": [
                    {
                        "id": "title",
                        "type": "text",
                        "label": "Title",
                        "value": event_title,
                        "required": True,
                        "placeholder": "Weekly team sync",
                    },
                    {
                        "id": "start",
                        "type": "text",
                        "label": "Start",
                        "value": start,
                        "required": True,
                        "description": "ISO datetime, for example 2026-04-14T09:00:00+01:00",
                    },
                    {
                        "id": "end",
                        "type": "text",
                        "label": "End",
                        "value": end,
                        "required": True,
                        "description": "ISO datetime, for example 2026-04-14T09:30:00+01:00",
                    },
                    {
                        "id": "timezone",
                        "type": "text",
                        "label": "Timezone",
                        "value": timezone_name,
                        "placeholder": "Europe/London",
                        "description": "Optional IANA timezone. Leave blank if start/end already include offsets.",
                    },
                    {
                        "id": "location",
                        "type": "text",
                        "label": "Location",
                        "value": location,
                        "placeholder": "Meet link or room name",
                    },
                ],
            },
            {
                "id": "calendar-event-notes",
                "title": "Notes and attendees",
                "kind": "form",
                "fields": [
                    {
                        "id": "attendees",
                        "type": "textarea",
                        "label": "Attendees",
                        "value": attendees,
                        "placeholder": "name@company.com",
                        "description": "One email per line, or separate multiple attendees with commas.",
                    },
                    {
                        "id": "description",
                        "type": "textarea",
                        "label": "Description",
                        "value": description,
                        "placeholder": "Agenda, notes, or preparation details...",
                    },
                ],
            },
        ]

        card["sections"] = sections
        card["subtitle"] = event_title or "Review this event before it is created"

    return card


def _integration_disconnect_card(
    *,
    invocation_id: UUID,
    provider: str,
    business_profile_id: str | None,
    title: str,
    message: str,
    operation: Literal["disconnect", "cancel_pending_connect"] = "disconnect",
) -> dict[str, Any]:
    provider_label = _integration_provider_label(provider)
    return {
        "cardId": f"integration-disconnect:{provider}:{invocation_id}",
        "type": "integration_disconnect",
        "status": "active",
        "title": title,
        "subtitle": "Connection mini-app",
        "description": message,
        "payload": {
            "provider": provider,
            "businessProfileId": business_profile_id,
            "operation": operation,
            "message": message,
        },
        "sections": [
            {
                "id": "disconnect-summary",
                "title": "Connection state",
                "kind": "summary",
                "items": [
                    {"label": "Provider", "value": provider_label},
                    {"label": "Workspace", "value": business_profile_id or "Current workspace"},
                    {"label": "Operation", "value": "Disconnect" if operation == "disconnect" else "Cancel pending connect"},
                ],
            },
            {
                "id": "disconnect-impact",
                "title": "What happens next",
                "kind": "summary",
                "items": [
                    {
                        "label": "Effect",
                        "value": (
                            f"Disconnect the active {provider_label} integration from this workspace."
                            if operation == "disconnect"
                            else f"Cancel the pending {provider_label} connection flow."
                        ),
                    },
                    {
                        "label": "Afterward",
                        "value": (
                            "Reconnect later via OAuth if you want syncing again."
                            if operation == "disconnect"
                            else "No active connection will be removed."
                        ),
                    },
                ],
            },
        ],
        "actions": [
            {"id": "confirm", "label": "Confirm", "kind": "primary", "eventType": "submit"},
            {"id": "dismiss", "label": "Cancel", "kind": "secondary", "eventType": "dismiss"},
        ],
        "resumeToken": str(invocation_id),
        "requiresConfirmation": True,
    }


def _integration_card(
    *,
    provider: str,
    auth_url: str,
    resume_token: str,
    business_profile_id: str | None,
    invocation_id: UUID,
) -> dict[str, Any]:
    return {
        "cardId": f"integration:{provider}:{invocation_id}",
        "type": "integration_connect",
        "status": "in_progress",
        "title": f"Connect {_integration_provider_label(provider)}",
        "payload": {
            "provider": provider,
            "authUrl": auth_url,
            "businessProfileId": business_profile_id,
        },
        "resumeToken": resume_token,
        "requiresConfirmation": False,
    }


async def _build_engineering_connect_result(
    *,
    provider: str,
    business_profile_id: UUID,
    db: AsyncSession,
    current_user: dict[str, Any],
    request: Request | None,
    invocation: CapabilityInvocation | None,
    message: str,
) -> dict[str, Any]:
    normalized_provider = _normalize_engineering_provider(provider)
    if normalized_provider is None:
        raise CapabilityExecutionError("Unsupported engineering provider.", status_code=422)

    label = _integration_provider_label(normalized_provider)
    invocation_id = getattr(invocation, "id", None) or uuid4()

    if request is None:
        return {
            "success": False,
            "error": f"{label} connection requires an HTTP request context.",
            "cards": [
                {
                    "cardId": f"engineering-connect-error:{normalized_provider}:{invocation_id}",
                    "type": "sync_status",
                    "status": "failed",
                    "title": f"{label} connection unavailable",
                    "subtitle": "Chat runtime could not start the OAuth handoff.",
                    "payload": {"provider": normalized_provider, "error": "missing_request_context"},
                }
            ],
            "uiActions": [_toast("error", f"Could not start {label} OAuth from this runtime.")],
        }

    try:
        response = await engineering_oauth_api.start_oauth(
            business_profile_id=business_profile_id,
            provider=normalized_provider,  # type: ignore[arg-type]
            request=request,
            x_business_profile_id=str(business_profile_id),
            db=db,
            current_user=current_user,
        )
    except HTTPException as exc:
        error_message = str(exc.detail or f"{label} OAuth is unavailable").strip()
        return {
            "success": False,
            "error": error_message,
            "cards": [
                {
                    "cardId": f"engineering-connect-error:{normalized_provider}:{invocation_id}",
                    "type": "sync_status",
                    "status": "failed",
                    "title": f"{label} connection unavailable",
                    "subtitle": error_message[:120],
                    "payload": {"provider": normalized_provider, "error": error_message},
                }
            ],
            "uiActions": [_toast("error", error_message)],
        }

    if invocation is not None:
        invocation.resume_token = invocation.resume_token or secrets.token_urlsafe(24)
        resume_token = invocation.resume_token
    else:
        resume_token = secrets.token_urlsafe(24)

    return {
        "success": True,
        "data": {
            "provider": normalized_provider,
            "authUrl": response.auth_url,
            "state": response.state,
            "connectionRequired": {
                "provider": normalized_provider,
                "message": message,
            },
        },
        "cards": [
            _integration_card(
                provider=normalized_provider,
                auth_url=response.auth_url,
                resume_token=resume_token,
                business_profile_id=str(business_profile_id),
                invocation_id=invocation_id,
            )
        ],
        "uiActions": [_toast("info", f"Continue {label} OAuth to complete the connection.")],
    }


def _plan_card(
    *,
    product_id: str,
    url: str | None,
    invocation_id: UUID,
    requires_confirmation: bool,
) -> dict[str, Any]:
    return {
        "cardId": f"plan:{product_id}:{invocation_id}",
        "type": "plan_selection",
        "status": "in_progress",
        "title": "Select billing plan",
        "payload": {
            "productId": product_id,
            "url": url,
        },
        "resumeToken": str(invocation_id),
        "requiresConfirmation": requires_confirmation,
    }


def _business_profile_confirm_card(
    *,
    invocation_id: UUID,
    profile_id: str | None,
    name: str,
    industry: str | None,
    metadata: dict[str, Any] | None,
    completed: bool,
    force_editable: bool = False,
) -> dict[str, Any]:
    profile_metadata = dict(metadata or {})
    normalized_industry = str(industry or "").strip()
    card_id_suffix = str(profile_id or invocation_id)
    editable = force_editable or not completed
    default_industry_options = [
        "Technology",
        "Finance",
        "Healthcare",
        "Retail",
        "Manufacturing",
        "Professional Services",
        "Other",
    ]
    industry_options: list[dict[str, str]] = []
    seen_industries: set[str] = set()
    for option in ([normalized_industry] if normalized_industry else []) + default_industry_options:
        normalized_option = str(option or "").strip()
        if not normalized_option:
            continue
        option_key = normalized_option.casefold()
        if option_key in seen_industries:
            continue
        seen_industries.add(option_key)
        industry_options.append({"label": normalized_option, "value": normalized_option})
    form_fields = [
        {
            "id": "name",
            "type": "text",
            "label": "Business name",
            "placeholder": "Acme Corporation",
            "required": True,
            "value": str(name or "").strip(),
        },
        {
            "id": "industry",
            "type": "select",
            "label": "Industry",
            "placeholder": "Technology",
            "value": normalized_industry,
            "options": industry_options,
        },
    ]
    return {
        "cardId": f"business-profile:{card_id_suffix}",
        "type": "business_profile_confirm",
        "status": "active" if editable else "complete",
        "title": (
            "Edit business profile"
            if completed and editable
            else "Business profile ready"
            if completed
            else "Confirm business profile"
        ),
        "subtitle": "Onboarding mini-app",
        "description": (
            "Your business profile is confirmed. Update the details below and save changes."
            if completed and editable
            else "Your business profile is confirmed."
            if completed
            else "We drafted this from signup details. Edit it here before you continue."
        ),
        "payload": {
            "profileId": profile_id,
            "name": str(name or "").strip(),
            "industry": normalized_industry,
            "metadata": profile_metadata,
            "confirmed": completed,
            "draftValues": {
                "name": str(name or "").strip(),
                "industry": normalized_industry,
            },
        },
        "sections": [
            {
                "id": "profile-form",
                "title": "Review details",
                "description": "Update the draft name or industry before saving.",
                "kind": "form",
                "fields": form_fields,
            }
        ]
        if editable
        else [
            {
                "id": "profile-summary",
                "title": "Business profile",
                "kind": "summary",
                "items": [
                    {"label": "Name", "value": str(name or "").strip() or "Business profile"},
                    {"label": "Industry", "value": normalized_industry or "Not set"},
                    {"label": "Status", "value": "Confirmed", "tone": "success"},
                ],
            }
        ],
        "actions": (
            [{"id": "save_profile", "label": "Save profile", "kind": "primary", "eventType": "submit"}]
            if editable
            else []
        ),
        "resumeToken": str(profile_id or invocation_id),
        "requiresConfirmation": False,
    }


def _onboarding_goal_card(*, goal: str, invocation_id: UUID) -> dict[str, Any]:
    labels = {
        "chase_invoices": "Chase invoices / AP",
        "reconcile_books": "Reconcile / bookkeeping",
        "reporting_insights": "Reporting & insights",
    }
    return {
        "cardId": f"onboarding-goal:{goal}:{invocation_id}",
        "type": "onboarding_goal_select",
        "status": "complete",
        "title": "Onboarding goal selected",
        "subtitle": "Onboarding mini-app",
        "description": "The agent will now steer your workspace toward the fastest first result.",
        "payload": {"goal": goal, "label": labels.get(goal, goal.replace('_', ' '))},
        "sections": [{
            "id": "goal-summary",
            "title": "Primary focus",
            "kind": "summary",
            "items": [{"label": "Goal", "value": labels.get(goal, goal.replace('_', ' ')), "tone": "success"}],
        }],
        "actions": [],
        "resumeToken": str(invocation_id),
        "requiresConfirmation": False,
    }


def _first_task_launcher_card(*, goal: str | None, suggestions: list[dict[str, str]], invocation_id: UUID) -> dict[str, Any]:
    return {
        "cardId": f"first-task:{goal or 'default'}:{invocation_id}",
        "type": "first_task_launcher",
        "status": "active",
        "title": "Choose your first task",
        "subtitle": "Activation mini-app",
        "description": "Pick the fastest thing Stimulir can do for you in under two minutes.",
        "payload": {"goal": goal, "suggestions": suggestions},
        "sections": [],
        "actions": [],
        "resumeToken": str(invocation_id),
        "requiresConfirmation": False,
    }


def _subscription_nudge_card(*, tier: str, title: str, description: str, invocation_id: UUID, limit_reached: bool = False) -> dict[str, Any]:
    card_type = "usage_limit_notice" if limit_reached else "subscription_nudge"
    return {
        "cardId": f"subscription:{card_type}:{invocation_id}",
        "type": card_type,
        "status": "active",
        "title": title,
        "subtitle": "Billing mini-app",
        "description": description,
        "payload": {"tier": tier, "limitReached": limit_reached},
        "sections": [{
            "id": "subscription-summary",
            "title": "Plan status",
            "kind": "summary",
            "items": [
                {"label": "Tier", "value": tier.title()},
                {"label": "Recommendation", "value": "Upgrade to continue momentum" if limit_reached else "Stay on Free or upgrade when you need more capacity"},
            ],
        }],
        "actions": [],
        "resumeToken": str(invocation_id),
        "requiresConfirmation": False,
    }


def _build_agent_action(
    *,
    capability_key: str,
    title: str,
    description: str,
    payload: dict[str, Any],
    current_user: dict[str, Any],
    scope: dict[str, Any],
) -> AgentAction:
    return AgentAction(
        action_type=capability_key,
        title=title,
        description=description,
        payload=payload,
        reasoning=f"Capability gateway requested: {capability_key}",
        confidence=1.0,
        status=ActionStatus.PENDING.value,
        context={
            "source": "capability_gateway",
            "scope": scope,
        },
        reviewed_by=current_user.get("email"),
    )


async def _get_task_in_scope(
    *,
    db: AsyncSession,
    task_id: str | UUID | None,
    authorized_scope: BusinessScope | None,
) -> Task:
    raw = str(task_id or "").strip()
    if not raw:
        raise CapabilityExecutionError("taskId is required", status_code=422)
    try:
        task_uuid = UUID(raw)
    except Exception as exc:
        normalized = raw.lower()
        if len(normalized) < 6 or any(ch not in "0123456789abcdef-" for ch in normalized):
            raise CapabilityExecutionError("Invalid taskId", status_code=422) from exc
        stmt = select(Task).where(cast(Task.id, String).ilike(f"{normalized}%"))
        if authorized_scope:
            stmt = stmt.where(Task.business_profile_id == authorized_scope.business_profile_id)
        result = await db.execute(stmt.limit(2))
        matches = result.scalars().all()
        if not matches:
            raise CapabilityExecutionError("Task not found", status_code=404)
        if len(matches) > 1:
            raise CapabilityExecutionError("Multiple tasks match this taskId prefix", status_code=409)
        return matches[0]
    result = await db.execute(select(Task).where(Task.id == task_uuid))
    task = result.scalar_one_or_none()
    if task is None:
        raise CapabilityExecutionError("Task not found", status_code=404)
    if authorized_scope and task.business_profile_id != authorized_scope.business_profile_id:
        raise CapabilityExecutionError("Task does not belong to this business profile", status_code=403)
    return task


async def _get_growth_signal_in_scope(
    *,
    db: AsyncSession,
    signal_id: str | UUID | None,
    authorized_scope: BusinessScope | None,
) -> DemandSignal:
    raw = str(signal_id or "").strip()
    if not raw:
        raise CapabilityExecutionError("signalId is required", status_code=422)
    try:
        signal_uuid = UUID(raw)
    except Exception as exc:
        raise CapabilityExecutionError("Invalid signalId", status_code=422) from exc
    result = await db.execute(select(DemandSignal).where(DemandSignal.id == signal_uuid))
    signal = result.scalar_one_or_none()
    if signal is None:
        raise CapabilityExecutionError("Signal not found", status_code=404)
    if authorized_scope and signal.business_profile_id != authorized_scope.business_profile_id:
        raise CapabilityExecutionError("Signal does not belong to this business profile", status_code=403)
    return signal


async def _get_growth_lead_in_scope(
    *,
    db: AsyncSession,
    lead_id: str | UUID | None,
    authorized_scope: BusinessScope | None,
) -> GrowthLead:
    raw = str(lead_id or "").strip()
    if not raw:
        raise CapabilityExecutionError("leadId is required", status_code=422)
    try:
        lead_uuid = UUID(raw)
    except Exception as exc:
        normalized = raw.lower()
        if len(normalized) < 6 or any(ch not in "0123456789abcdef-" for ch in normalized):
            raise CapabilityExecutionError("Invalid leadId", status_code=422) from exc
        stmt = select(GrowthLead).where(cast(GrowthLead.id, String).ilike(f"{normalized}%"))
        if authorized_scope:
            stmt = stmt.where(GrowthLead.business_profile_id == authorized_scope.business_profile_id)
        result = await db.execute(stmt.limit(2))
        matches = result.scalars().all()
        if not matches:
            raise CapabilityExecutionError("Lead not found", status_code=404)
        if len(matches) > 1:
            raise CapabilityExecutionError("Multiple leads match this leadId prefix", status_code=409)
        return matches[0]
    result = await db.execute(select(GrowthLead).where(GrowthLead.id == lead_uuid))
    lead = result.scalar_one_or_none()
    if lead is None:
        raise CapabilityExecutionError("Lead not found", status_code=404)
    if authorized_scope and lead.business_profile_id != authorized_scope.business_profile_id:
        raise CapabilityExecutionError("Lead does not belong to this business profile", status_code=403)
    return lead


def _task_matches_ops_domain(task: Task, ops_domain: str | None) -> bool:
    if not ops_domain:
        return True
    inferred = infer_task_audit_domain(task.task_type, task.extracted_data if isinstance(task.extracted_data, dict) else {})
    return (
        (ops_domain == "finance_ops" and inferred == "finance")
        or (ops_domain == "growth_ops" and inferred == "growth")
        or (ops_domain == "engineering_ops" and inferred == "engineering")
    )


def _task_payload(task: Task) -> dict[str, Any]:
    return {
        "id": str(task.id),
        "task_type": task.task_type,
        "summary": task.summary,
        "status": task.status,
        "confidence_score": task.confidence_score,
        "business_profile_id": str(task.business_profile_id) if task.business_profile_id else None,
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "verified_at": task.verified_at.isoformat() if task.verified_at else None,
        "verified_by": str(task.verified_by) if task.verified_by else None,
        "extracted_data": task.extracted_data or {},
        "tags": task.tags or [],
        "leased_by": task.leased_by,
        "leased_at": task.leased_at.isoformat() if task.leased_at else None,
    }


def _format_relative_value(value: str | None, *, fallback: str = "Not set") -> str:
    text = str(value or "").strip()
    return text or fallback


def _task_detail_card(task: Task) -> dict[str, Any]:
    extracted = task.extracted_data if isinstance(task.extracted_data, dict) else {}
    vendor = str(extracted.get("vendor_name") or extracted.get("vendor") or "").strip()
    amount_raw = extracted.get("total_amount") or extracted.get("amount")
    currency = str(extracted.get("currency") or "").strip()
    amount = ""
    if amount_raw not in (None, ""):
        amount = f"{currency} {amount_raw}".strip() if currency else str(amount_raw)
    tags = ", ".join(str(tag).strip() for tag in (task.tags or []) if str(tag).strip())
    fields = [
        {"key": "summary", "label": "Summary", "value": task.summary or "--"},
        {"key": "status", "label": "Status", "value": task.status or "--"},
        {"key": "vendor", "label": "Vendor", "value": vendor or "--"},
        {"key": "amount", "label": "Amount", "value": amount or "--"},
        {"key": "confidence", "label": "Confidence", "value": f"{task.confidence_score:.0f}%" if task.confidence_score is not None else "--"},
        {"key": "created_at", "label": "Created", "value": task.created_at.isoformat() if task.created_at else "--"},
    ]
    if tags:
        fields.append({"key": "tags", "label": "Tags", "value": tags})

    summary_items = [
        {"label": "Task type", "value": task.task_type or "--"},
        {"label": "Business profile", "value": str(task.business_profile_id) if task.business_profile_id else "--"},
        {"label": "Verified", "value": task.verified_at.isoformat() if task.verified_at else "Not verified"},
        {"label": "Assigned", "value": task.leased_by or "Unassigned"},
    ]

    title_parts = [part for part in [vendor, amount] if part]
    title = title_parts[0] if len(title_parts) == 1 else " — ".join(title_parts) if title_parts else (task.summary or "Task details")
    description_parts = [task.summary or "", task.task_type or ""]
    description = " · ".join(part for part in description_parts if part).strip() or None

    return {
        "cardId": f"task-detail:{task.id}",
        "type": "task_detail_edit",
        "status": "complete",
        "title": title,
        "subtitle": "Task detail",
        "description": description,
        "payload": {
            "taskId": str(task.id),
            "taskType": task.task_type,
            "fields": fields,
        },
        "sections": [
            {
                "id": f"task-summary:{task.id}",
                "title": "Task state",
                "kind": "summary",
                "items": summary_items,
            }
        ],
        "actions": [],
    }


def _growth_lead_summary_card(lead: GrowthLead, *, description: str | None = None) -> dict[str, Any]:
    title = str(lead.name or lead.company_name or lead.email or "Growth lead").strip() or "Growth lead"
    subtitle_bits = [part for part in [lead.company_name, lead.job_title] if str(part or "").strip()]
    subtitle = " · ".join(str(part).strip() for part in subtitle_bits) or "Lead summary"
    enrichment = str(lead.enrichment_status or "pending").replace("_", " ").strip().title()
    tags = ", ".join(str(tag).strip() for tag in (lead.tags or []) if str(tag).strip())
    return {
        "cardId": f"growth-lead:{lead.id}",
        "type": "growth_lead_summary",
        "status": "complete",
        "title": title,
        "subtitle": subtitle,
        "description": description,
        "payload": {
            "leadId": str(lead.id),
            "stage": str(lead.stage or ""),
        },
        "sections": [
            {
                "id": f"growth-lead-overview:{lead.id}",
                "title": "Lead status",
                "kind": "summary",
                "items": [
                    {"label": "Stage", "value": _format_relative_value(str(lead.stage or "").replace("_", " ").title(), fallback="Unknown")},
                    {"label": "Enrichment", "value": enrichment},
                    {"label": "Next action", "value": _format_relative_value(lead.next_action)},
                    {"label": "Last contacted", "value": lead.last_contacted_at.isoformat() if lead.last_contacted_at else "Not yet"},
                ],
            },
            {
                "id": f"growth-lead-contact:{lead.id}",
                "title": "Contact details",
                "kind": "summary",
                "items": [
                    {"label": "Name", "value": _format_relative_value(lead.name)},
                    {"label": "Company", "value": _format_relative_value(lead.company_name)},
                    {"label": "Title", "value": _format_relative_value(lead.job_title)},
                    {"label": "Email", "value": _format_relative_value(lead.email)},
                ],
            },
            *(
                [
                    {
                        "id": f"growth-lead-tags:{lead.id}",
                        "title": "Tags",
                        "kind": "summary",
                        "items": [{"label": "Signals", "value": tags}],
                    }
                ]
                if tags
                else []
            ),
        ],
        "actions": [],
    }


def _growth_signal_summary_card(
    signal: DemandSignal,
    *,
    description: str | None = None,
    invocation_id: str | None = None,
) -> dict[str, Any]:
    source_label = str(signal.source or "unknown").replace("_", " ").strip().title()
    title = str(signal.title or "Growth signal").strip() or "Growth signal"
    subtitle_parts = [source_label]
    author_label = " · ".join(
        part for part in [str(signal.author or "").strip(), str(signal.author_company or "").strip()] if part
    )
    if author_label:
        subtitle_parts.append(author_label)
    urgency_score = float(signal.urgency_score or 0.0)
    urgency_label = "High" if urgency_score >= 0.7 else "Medium" if urgency_score >= 0.4 else "Low"
    card_id = f"growth-signal:{signal.id}"
    pain_points = [str(item).strip() for item in (signal.pain_points or []) if str(item).strip()]
    return {
        "invocationId": str(invocation_id or "").strip(),
        "cardId": card_id,
        "type": "growth_signal_result",
        "status": "active",
        "title": title,
        "subtitle": " · ".join(subtitle_parts),
        "description": description,
        "payload": {
            "signalId": str(signal.id),
            "source": signal.source,
            "sourceUrl": signal.source_url,
            "author": signal.author,
            "authorCompany": signal.author_company,
            "authorTitle": signal.author_title,
            "urgency": urgency_score,
            "sentiment": signal.sentiment,
            "painPoints": pain_points[:5],
            "postedAgo": signal.posted_ago,
            "stage": signal.stage,
        },
        "sections": [
            {
                "id": f"growth-signal-overview:{signal.id}",
                "title": "Signal overview",
                "kind": "summary",
                "items": [
                    {"label": "Stage", "value": _format_relative_value(str(signal.stage or "").replace("_", " ").title(), fallback="Unknown")},
                    {"label": "Urgency", "value": urgency_label},
                    {"label": "Sentiment", "value": _format_relative_value(str(signal.sentiment or "").replace("_", " ").title(), fallback="Unknown")},
                    {"label": "Posted", "value": _format_relative_value(signal.posted_ago)},
                ],
            },
            *(
                [
                    {
                        "id": f"growth-signal-pains:{signal.id}",
                        "title": "Pain points",
                        "kind": "summary",
                        "items": [{"label": f"Pain {index + 1}", "value": value} for index, value in enumerate(pain_points[:3])],
                    }
                ]
                if pain_points
                else []
            ),
        ],
        "actions": [
            {
                "id": "qualify",
                "label": "Qualify to lead",
                "kind": "primary",
                "eventType": "submit",
                "payload": {"capabilityKey": "qualify_growth_signal", "signalId": str(signal.id)},
            },
            {
                "id": "dismiss",
                "label": "Dismiss",
                "kind": "secondary",
                "eventType": "submit",
                "payload": {"capabilityKey": "dismiss_growth_signal", "signalId": str(signal.id)},
            },
            {"id": "view_source", "label": "View source", "kind": "external", "eventType": "submit", "externalUrl": signal.source_url or ""},
        ],
    }


def _growth_worker_dispatch_card(
    *,
    invocation_id: str | None,
    card_id: str,
    title: str,
    description: str,
    worker_type: str,
    task_id: str | None,
) -> dict[str, Any]:
    return {
        "invocationId": str(invocation_id or "").strip(),
        "cardId": card_id,
        "type": "worker_dispatch_progress",
        "status": "active",
        "title": title,
        "subtitle": "Growth worker",
        "description": description,
        "payload": {
            "workerType": worker_type,
            "taskId": str(task_id or "").strip() or None,
        },
        "actions": [],
    }


def _engineering_integrations_summary_card(integrations: list[dict[str, Any]]) -> dict[str, Any]:
    connected = [item for item in integrations if str(item.get("status") or "") == "connected"]
    items = []
    for integration in integrations:
        provider = _integration_provider_label(str(integration.get("provider") or ""))
        status = str(integration.get("status") or "not_connected").replace("_", " ").strip().title()
        repos = integration.get("repos") or []
        suffix = f" · {len(repos)} repo(s)" if isinstance(repos, list) and repos else ""
        items.append({"label": provider, "value": f"{status}{suffix}"})
    return {
        "cardId": "engineering-integrations-summary",
        "type": "engineering_integration_summary",
        "status": "complete",
        "title": "Engineering integrations",
        "subtitle": f"{len(connected)} connected",
        "description": "Workspace-level connection state for GitHub, Linear, and Notion.",
        "payload": {"count": len(integrations)},
        "sections": [
            {
                "id": "engineering-integrations",
                "title": "Current status",
                "kind": "summary",
                "items": items or [{"label": "Integrations", "value": "No engineering integrations configured"}],
            }
        ],
        "actions": [],
    }


def _pull_request_summary_card(
    pull_requests: list[dict[str, Any]],
    *,
    status_filter: str,
    repo_filter: str | None,
) -> dict[str, Any]:
    items = [
        {
            "label": f"#{int(pr.get('number') or 0)} {str(pr.get('title') or '').strip() or 'Untitled PR'}",
            "value": " · ".join(
                part
                for part in [
                    str(pr.get("status") or "").replace("_", " ").strip() or "open",
                    str(pr.get("author") or "").strip(),
                    str(pr.get("repo") or "").strip(),
                ]
                if part
            ),
        }
        for pr in pull_requests[:6]
    ]
    description = (
        f"Showing {len(pull_requests)} pull request(s)"
        + (f" for {repo_filter}" if repo_filter else "")
        + f" with filter {status_filter.replace('_', ' ')}."
    )
    return {
        "cardId": "engineering-pull-requests-summary",
        "type": "engineering_pull_request_summary",
        "status": "complete",
        "title": "GitHub pull requests",
        "subtitle": f"{len(pull_requests)} result(s)",
        "description": description,
        "payload": {"provider": "github_mcp", "count": len(pull_requests)},
        "sections": [
            {
                "id": "pull-request-summary",
                "title": "Top pull requests",
                "kind": "summary",
                "items": items or [{"label": "Pull requests", "value": "No matching pull requests"}],
            }
        ],
        "actions": [],
    }


def _single_pull_request_card(pull_request: dict[str, Any], *, description: str | None = None) -> dict[str, Any]:
    file_items = [
        {
            "label": str(file_item.get("filename") or "").strip() or "Changed file",
            "value": " · ".join(
                part
                for part in [
                    str(file_item.get("status") or "").strip(),
                    f"{int(file_item.get('changes') or 0)} changes",
                ]
                if part
            ),
        }
        for file_item in (pull_request.get("files") or [])[:6]
        if isinstance(file_item, dict)
    ]
    return {
        "cardId": f"engineering-pull-request:{pull_request.get('repo')}:{pull_request.get('number')}",
        "type": "engineering_pull_request_summary",
        "status": "complete",
        "title": f"#{int(pull_request.get('number') or 0)} {str(pull_request.get('title') or '').strip() or 'Pull request'}",
        "subtitle": str(pull_request.get("repo") or "").strip() or "GitHub pull request",
        "description": description,
        "payload": {"provider": "github_mcp", "prId": pull_request.get("number")},
        "sections": [
            {
                "id": f"pull-request-overview:{pull_request.get('number')}",
                "title": "Pull request",
                "kind": "summary",
                "items": [
                    {"label": "Status", "value": str(pull_request.get("status") or "").replace("_", " ").strip() or "Open"},
                    {"label": "Author", "value": _format_relative_value(str(pull_request.get("author") or "").strip(), fallback="Unknown")},
                    {"label": "Base", "value": _format_relative_value(str(pull_request.get("base_branch") or "").strip(), fallback="main")},
                    {"label": "Head", "value": _format_relative_value(str(pull_request.get("head_branch") or "").strip(), fallback="unknown")},
                ],
            },
            *(
                [
                    {
                        "id": f"pull-request-files:{pull_request.get('number')}",
                        "title": "Changed files",
                        "kind": "summary",
                        "items": file_items,
                    }
                ]
                if file_items
                else []
            ),
        ],
        "actions": [],
    }


def _linear_issue_summary_card(
    issues: list[dict[str, Any]],
    *,
    team_filter: str | None,
    project_filter: str | None,
) -> dict[str, Any]:
    items = [
        {
            "label": f"{str(issue.get('identifier') or '').strip() or 'ISSUE'} {str(issue.get('title') or '').strip()}".strip(),
            "value": " · ".join(
                part
                for part in [
                    str(issue.get("state") or "").strip(),
                    str(issue.get("team_name") or "").strip(),
                    str(issue.get("assignee_name") or "").strip(),
                ]
                if part
            ),
        }
        for issue in issues[:6]
    ]
    scope_bits = [bit for bit in [team_filter, project_filter] if str(bit or "").strip()]
    description = "Showing the latest Linear issues." if not scope_bits else f"Showing issues for {' / '.join(scope_bits)}."
    return {
        "cardId": "engineering-linear-issues-summary",
        "type": "engineering_linear_issue_summary",
        "status": "complete",
        "title": "Linear issues",
        "subtitle": f"{len(issues)} result(s)",
        "description": description,
        "payload": {"provider": "linear_mcp", "count": len(issues)},
        "sections": [
            {
                "id": "linear-issue-summary",
                "title": "Top issues",
                "kind": "summary",
                "items": items or [{"label": "Issues", "value": "No matching Linear issues"}],
            }
        ],
        "actions": [],
    }


def _build_govern_path(scope: dict[str, Any], view: str) -> str:
    raw_domain = str(scope.get("opsDomain") or "finance_ops").strip().lower()
    domain = "finance"
    if raw_domain == "growth_ops":
        domain = "growth"
    elif raw_domain == "engineering_ops":
        domain = "engineering"
    elif raw_domain == "legal_ops":
        domain = "legal"
    month_key = str(scope.get("monthKey") or "").strip()
    task_id = str(scope.get("taskId") or "").strip()
    params: list[str] = []
    if month_key:
        params.append(f"month={month_key}")
    if task_id:
        params.append(f"taskId={task_id}")
    suffix = f"?{'&'.join(params)}" if params else ""
    return f"/ops/{domain}/govern/{view}{suffix}"


def _build_chat_path(scope: dict[str, Any], task_id: str | None = None) -> str:
    raw_domain = str(scope.get("opsDomain") or "finance_ops").strip().lower()
    domain = "finance"
    if raw_domain == "growth_ops":
        domain = "growth"
    elif raw_domain == "engineering_ops":
        domain = "engineering"
    elif raw_domain == "legal_ops":
        domain = "legal"
    month_key = str(scope.get("monthKey") or "").strip()
    session_id = str(scope.get("sessionId") or "").strip()
    params: list[str] = []
    if month_key:
        params.append(f"month={month_key}")
    if session_id:
        params.append(f"session={session_id}")
    suffix = f"?{'&'.join(params)}" if params else ""
    if task_id:
        return f"/ops/{domain}/context/{task_id}{suffix}"
    return f"/ops/{domain}/chat{suffix}"


def _require_authorized_scope(authorized_scope: BusinessScope | None, capability_key: str) -> BusinessScope:
    if authorized_scope is None:
        raise CapabilityExecutionError(
            f"businessProfileId is required for {capability_key}",
            status_code=400,
        )
    return authorized_scope


def _scoped_current_user(
    current_user: dict[str, Any] | None,
    authorized_scope: BusinessScope | None,
) -> dict[str, Any]:
    scoped_user = dict(current_user or {})
    if authorized_scope is not None:
        scoped_user["business_profile_id"] = str(authorized_scope.business_profile_id)
    return scoped_user


def _current_user_is_superadmin(current_user: dict[str, Any]) -> bool:
    return bool(current_user.get("is_superadmin"))


def _scope_business_profile_uuid(scope: dict[str, Any]) -> UUID | None:
    raw = str(scope.get("businessProfileId") or "").strip()
    if not raw:
        return None
    try:
        return UUID(raw)
    except Exception:
        return None


def _current_user_uuid(current_user: dict[str, Any]) -> UUID | None:
    raw = str((current_user or {}).get("id") or "").strip()
    if not raw:
        return None
    try:
        return UUID(raw)
    except Exception:
        return None


async def _get_engineering_integration_config(
    *,
    db: AsyncSession,
    business_profile_id: UUID,
    provider: str,
    current_user: dict[str, Any],
    repo_full_name: str | None = None,
) -> EngineeringIntegrationConfig | None:
    base_stmt = (
        select(EngineeringIntegrationConfig)
        .where(
            EngineeringIntegrationConfig.business_profile_id == business_profile_id,
            EngineeringIntegrationConfig.provider == provider,
            EngineeringIntegrationConfig.enabled.is_(True),
        )
        .order_by(desc(EngineeringIntegrationConfig.updated_at))
    )

    normalized_provider = _normalize_engineering_provider(provider) or str(provider or "").strip().lower()
    target_repo_full_name = str(repo_full_name or "").strip().lower()

    def _github_repo_match_rank(config_row: EngineeringIntegrationConfig) -> int:
        if normalized_provider != "github_mcp" or not target_repo_full_name:
            return 0
        config = config_row.config if isinstance(config_row.config, dict) else {}
        configured_repos = _configured_github_repos(config)
        if not configured_repos:
            # Unscoped GitHub integrations can service any repo the token can access.
            return 1
        target_name = target_repo_full_name.split("/", 1)[-1]
        if any(repo["full_name"].lower() == target_repo_full_name for repo in configured_repos):
            return 3
        if any(repo["name"].lower() == target_name for repo in configured_repos):
            return 2
        return 0

    current_user_id = _current_user_uuid(current_user)
    if current_user_id is not None:
        owner_result = await db.execute(
            base_stmt.where(EngineeringIntegrationConfig.owner_user_id == current_user_id).limit(1)
        )
        owner_row = owner_result.scalar_one_or_none()
        if owner_row is not None and (
            normalized_provider != "github_mcp" or not target_repo_full_name or _github_repo_match_rank(owner_row) > 0
        ):
            return owner_row

    any_result = await db.execute(base_stmt)
    rows = any_result.scalars().all()
    if normalized_provider == "github_mcp" and target_repo_full_name:
        matching_rows = [row for row in rows if _github_repo_match_rank(row) > 0]
        if matching_rows:
            return matching_rows[0]
    if _current_user_is_superadmin(current_user) and rows:
        return rows[0]
    if len(rows) == 1:
        return rows[0]
    return None


async def _reconcile_engineering_integration_card(
    *,
    db: AsyncSession,
    current_user: dict[str, Any],
    invocation: CapabilityInvocation,
    result_payload: dict[str, Any],
    card_id: str | None,
) -> dict[str, Any] | None:
    invocation_ui_state = dict(invocation.ui_state or {}) if isinstance(invocation.ui_state, dict) else {}
    invocation_scope = invocation.scope if isinstance(invocation.scope, dict) else {}
    target_card_id = str(card_id or "").strip()
    target_card: dict[str, Any] | None = None
    for item in result_payload.get("cards") or []:
        if not isinstance(item, dict):
            continue
        current_card_id = str(item.get("cardId") or "").strip()
        if target_card_id and current_card_id != target_card_id:
            continue
        if str(item.get("type") or "").strip() != "integration_connect":
            continue
        target_card = dict(item)
        break

    if target_card is None:
        return None

    payload = dict(target_card.get("payload") or {})
    provider = _normalize_engineering_provider(
        str(payload.get("provider") or invocation_ui_state.get("integrationProvider") or "").strip()
    )
    if provider is None:
        return None

    business_profile_id = None
    payload_business_profile_id = str(payload.get("businessProfileId") or "").strip()
    if payload_business_profile_id:
        try:
            business_profile_id = UUID(payload_business_profile_id)
        except Exception:
            business_profile_id = None
    if business_profile_id is None:
        business_profile_id = _scope_business_profile_uuid(invocation_scope)
    if business_profile_id is None:
        ui_state_business_profile_id = str(invocation_ui_state.get("businessProfileId") or "").strip()
        if ui_state_business_profile_id:
            try:
                business_profile_id = UUID(ui_state_business_profile_id)
            except Exception:
                business_profile_id = None
    if business_profile_id is None:
        return None

    config_row = await _get_engineering_integration_config(
        db=db,
        business_profile_id=business_profile_id,
        provider=provider,
        current_user=current_user,
    )
    config_payload = dict(config_row.config or {}) if config_row and isinstance(config_row.config, dict) else {}
    if config_row is None or not config_row.token_encrypted:
        return None

    label = _integration_provider_label(provider)
    oauth_payload = dict(config_payload.get("oauth") or {}) if isinstance(config_payload.get("oauth"), dict) else {}
    connected_at = str(oauth_payload.get("connected_at") or "").strip() or None
    updated_cards = _update_result_card_payload(
        result_payload.get("cards"),
        card_id=target_card_id or None,
        updater=lambda card: {
            **dict(card),
            "status": "complete",
            "description": f"{label} connected.",
            "payload": {
                **dict(card.get("payload") or {}),
                "provider": provider,
                "businessProfileId": str(business_profile_id),
                "connectionId": str(config_row.id),
                **({"connectedAt": connected_at} if connected_at else {}),
            },
            "sections": [],
            "actions": [],
        },
    )
    invocation.status = "completed"
    invocation.error = None
    invocation.completed_at = datetime.utcnow()
    return {
        **result_payload,
        "success": True,
        "error": None,
        "data": {
            **dict(result_payload.get("data") or {}),
            "oauth": {
                key: value
                for key, value in {
                    "provider": provider,
                    "source": "engineering_oauth",
                    "businessProfileId": str(business_profile_id),
                    "connectionId": str(config_row.id),
                }.items()
                if value not in (None, "")
            },
        },
        "cards": updated_cards,
        "uiActions": [
            _refresh("integrations", "setup"),
            _toast("success", f"{label} connection detected."),
        ],
    }


def _configured_github_repos(config: dict[str, Any] | None) -> list[dict[str, str]]:
    repos: list[dict[str, str]] = []
    for entry in (config or {}).get("repos") or []:
        if not isinstance(entry, dict):
            continue
        owner = str(entry.get("owner") or "").strip()
        name = str(entry.get("name") or "").strip()
        if not owner or not name:
            continue
        repos.append(
            {
                "owner": owner,
                "name": name,
                "full_name": f"{owner}/{name}",
                "clone_path": str(entry.get("clone_path") or "").strip(),
            }
        )
    return repos


def _resolve_github_repo_targets(config: dict[str, Any] | None, repo_filter: str | None) -> list[dict[str, str]]:
    configured = _configured_github_repos(config)
    target = str(repo_filter or "").strip()
    if not target:
        if configured:
            return configured
        raise CapabilityExecutionError(
            "No GitHub repos are configured for this workspace. Add repo mappings or specify repo as owner/name.",
            status_code=422,
        )

    if configured:
        target_lower = target.lower()
        if "/" in target_lower:
            matches = [repo for repo in configured if repo["full_name"].lower() == target_lower]
        else:
            matches = [repo for repo in configured if repo["name"].lower() == target_lower]
        if not matches:
            raise CapabilityExecutionError(f"Repo '{target}' is not mapped in the connected GitHub integration.", status_code=404)
        if len(matches) > 1:
            raise CapabilityExecutionError(
                f"Repo '{target}' is ambiguous across mapped GitHub repositories. Use owner/name.",
                status_code=422,
            )
        return matches

    if "/" not in target:
        raise CapabilityExecutionError(
            "repo must be provided as owner/name when GitHub repo mappings are not configured.",
            status_code=422,
        )
    owner, name = [part.strip() for part in target.split("/", 1)]
    if not owner or not name:
        raise CapabilityExecutionError("repo must be provided as owner/name.", status_code=422)
    return [{"owner": owner, "name": name, "full_name": f"{owner}/{name}", "clone_path": ""}]


async def _resolve_github_access_token(config_row: EngineeringIntegrationConfig) -> str:
    if config_row.token_encrypted:
        if not has_configured_key():
            raise CapabilityExecutionError("GitHub token cannot be decrypted in this environment.", status_code=500)
        try:
            token = decrypt_secret(config_row.token_encrypted)
        except Exception as exc:
            raise CapabilityExecutionError("Failed to decrypt the stored GitHub token.", status_code=500) from exc
        token = str(token or "").strip()
        if token:
            return token

    raise CapabilityExecutionError("GitHub integration is enabled but no usable token is configured.", status_code=502)


async def _github_api_request(
    *,
    token: str,
    method: str,
    path: str,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
) -> Any:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "stimulir-console",
    }
    url = f"https://api.github.com{path}"
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
        response = await client.request(method=method.upper(), url=url, headers=headers, params=params, json=json_body)

    if response.status_code >= 400:
        message = response.text[:300]
        if response.status_code in {401, 403, 404}:
            raise CapabilityExecutionError(f"GitHub API request failed ({response.status_code}): {message}", status_code=502)
        raise CapabilityExecutionError(f"GitHub API request failed ({response.status_code}): {message}", status_code=502)

    try:
        return response.json()
    except Exception as exc:
        raise CapabilityExecutionError("GitHub API returned a non-JSON response.", status_code=502) from exc


async def _fetch_github_pull_request_review_state(
    *,
    token: str,
    owner: str,
    repo: str,
    pr_number: int,
) -> str | None:
    reviews = await _github_api_request(
        token=token,
        method="GET",
        path=f"/repos/{owner}/{repo}/pulls/{pr_number}/reviews",
    )
    if not isinstance(reviews, list):
        return None

    latest_relevant: str | None = None
    for review in reviews:
        if not isinstance(review, dict):
            continue
        state = str(review.get("state") or "").strip().lower()
        if state in {"approved", "changes_requested"}:
            latest_relevant = state
    return latest_relevant


def _github_pull_request_payload(pr: dict[str, Any], *, review_state: str | None = None) -> dict[str, Any]:
    base_repo = ((pr.get("base") or {}).get("repo") or {}) if isinstance(pr.get("base"), dict) else {}
    requested_reviewers = [
        str(reviewer.get("login") or "").strip()
        for reviewer in (pr.get("requested_reviewers") or [])
        if isinstance(reviewer, dict) and str(reviewer.get("login") or "").strip()
    ]
    requested_teams = [
        str(team.get("name") or "").strip()
        for team in (pr.get("requested_teams") or [])
        if isinstance(team, dict) and str(team.get("name") or "").strip()
    ]
    labels = [
        str(label.get("name") or "").strip()
        for label in (pr.get("labels") or [])
        if isinstance(label, dict) and str(label.get("name") or "").strip()
    ]

    state = str(pr.get("state") or "").strip().lower() or "open"
    draft = bool(pr.get("draft"))
    merged_at = pr.get("merged_at")

    derived_status = "open"
    if merged_at:
        derived_status = "merged"
    elif state == "closed":
        derived_status = "closed"
    elif review_state == "changes_requested":
        derived_status = "changes_requested"
    elif review_state == "approved":
        derived_status = "approved"
    elif draft:
        derived_status = "draft"
    elif requested_reviewers or requested_teams:
        derived_status = "review_requested"

    return {
        "id": str(pr.get("id") or ""),
        "number": int(pr.get("number") or 0),
        "title": str(pr.get("title") or "").strip(),
        "url": str(pr.get("html_url") or "").strip(),
        "repo": str(base_repo.get("full_name") or "").strip(),
        "author": str(((pr.get("user") or {}) if isinstance(pr.get("user"), dict) else {}).get("login") or "").strip(),
        "status": derived_status,
        "state": state,
        "draft": draft,
        "review_status": review_state,
        "requested_reviewers": requested_reviewers,
        "requested_teams": requested_teams,
        "labels": labels,
        "additions": int(pr.get("additions") or 0),
        "deletions": int(pr.get("deletions") or 0),
        "changed_files": int(pr.get("changed_files") or 0),
        "created_at": str(pr.get("created_at") or "") or None,
        "updated_at": str(pr.get("updated_at") or "") or None,
        "merged_at": str(merged_at or "") or None,
        "head_branch": str(((pr.get("head") or {}) if isinstance(pr.get("head"), dict) else {}).get("ref") or "").strip(),
        "base_branch": str(((pr.get("base") or {}) if isinstance(pr.get("base"), dict) else {}).get("ref") or "").strip(),
    }


def _linear_issue_payload(issue: LinearIssue) -> dict[str, Any]:
    return {
        "id": str(issue.id),
        "linear_issue_id": issue.linear_issue_id,
        "identifier": issue.identifier,
        "title": issue.title,
        "description": issue.description,
        "url": issue.url,
        "state": issue.state,
        "state_type": issue.state_type,
        "priority": issue.priority,
        "team_id": issue.team_id,
        "team_name": issue.team_name,
        "project_id": issue.project_id,
        "project_name": issue.project_name,
        "assignee_id": issue.assignee_id,
        "assignee_name": issue.assignee_name,
        "labels": list(issue.labels or []),
        "created_at_remote": issue.created_at_remote.isoformat() if issue.created_at_remote else None,
        "updated_at_remote": issue.updated_at_remote.isoformat() if issue.updated_at_remote else None,
        "last_synced_at": issue.last_synced_at.isoformat() if issue.last_synced_at else None,
    }


async def _handle_list_tasks(
    *,
    db: AsyncSession,
    scope: dict[str, Any],
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "list_tasks")
    stmt = select(Task).where(
        Task.business_profile_id == tenant_scope.business_profile_id,
        Task.deleted_at.is_(None),
    )
    statuses = [str(item).strip() for item in (args.get("statuses") or scope.get("filters", {}).get("statuses") or []) if str(item).strip()]
    if statuses:
        stmt = stmt.where(Task.status.in_(statuses))
    task_types = [str(item).strip() for item in (args.get("taskTypes") or scope.get("filters", {}).get("taskTypes") or []) if str(item).strip()]
    if task_types:
        stmt = stmt.where(Task.task_type.in_(task_types))
    search = str(args.get("search") or scope.get("filters", {}).get("search") or "").strip()
    if search:
        stmt = stmt.where(func.lower(func.coalesce(Task.summary, "")).contains(search.lower()))
    limit = max(1, min(int(args.get("limit") or 50), 200))
    offset = max(0, int(args.get("offset") or 0))
    result = await db.execute(stmt.order_by(Task.created_at.desc()).offset(offset).limit(limit))
    tasks = [task for task in result.scalars().all() if _task_matches_ops_domain(task, scope.get("opsDomain"))]
    return {
        "success": True,
        "data": {
            "tasks": [_task_payload(task) for task in tasks],
            "count": len(tasks),
        },
    }


async def _handle_get_task(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    task = await _get_task_in_scope(db=db, task_id=args.get("taskId"), authorized_scope=authorized_scope)
    return {
        "success": True,
        "data": {"task": _task_payload(task)},
        "cards": [_task_detail_card(task)],
    }


async def _handle_update_task_details(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    task = await _get_task_in_scope(db=db, task_id=args.get("taskId"), authorized_scope=authorized_scope)
    details = args.get("details") if isinstance(args.get("details"), dict) else {}
    response = await tasks_api.patch_task_details(
        task_id=task.id,
        details_update=tasks_api.TaskDetailsUpdate(**details),
        db=db,
        current_user=current_user,
    )
    payload = response.model_dump() if hasattr(response, "model_dump") else _task_payload(task)
    return {
        "success": True,
        "data": {"task": payload},
        "uiActions": [_refresh("tasks", "task_detail"), _toast("success", "Task details saved.")],
    }


async def _handle_delete_task_record(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    task = await _get_task_in_scope(db=db, task_id=args.get("taskId"), authorized_scope=authorized_scope)
    response = await tasks_api.delete_task(
        task_id=task.id,
        hard_delete=bool(args.get("hardDelete")),
        cascade=bool(args.get("cascade", True)),
        db=db,
        current_user=current_user,
    )
    payload = response if isinstance(response, dict) else {"deleted": True}
    return {
        "success": True,
        "data": {"result": payload},
        "uiActions": [_refresh("tasks", "task_detail"), _toast("success", "Task deleted.")],
    }


async def _handle_approve_task(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    task = await _get_task_in_scope(db=db, task_id=args.get("taskId"), authorized_scope=authorized_scope)
    response = await tasks_api.update_task(
        task_id=task.id,
        task_update=tasks_api.TaskUpdate(
            status=TaskStatus.APPROVED.value,
            verified_at=datetime.utcnow(),
        ),
        db=db,
        current_user=current_user,
    )
    task_payload = response.model_dump() if hasattr(response, "model_dump") else _task_payload(response)
    return {
        "success": True,
        "data": {"task": task_payload},
        "uiActions": [_refresh("tasks", "task_detail"), _toast("success", f"Approved: {task.summary or 'task'}")],
    }


async def _handle_reject_task(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    task = await _get_task_in_scope(db=db, task_id=args.get("taskId"), authorized_scope=authorized_scope)
    response = await tasks_api.update_task(
        task_id=task.id,
        task_update=tasks_api.TaskUpdate(
            status=TaskStatus.REJECTED.value,
            verified_at=datetime.utcnow(),
        ),
        db=db,
        current_user=current_user,
    )
    task_payload = response.model_dump() if hasattr(response, "model_dump") else _task_payload(response)
    return {
        "success": True,
        "data": {"task": task_payload},
        "uiActions": [_refresh("tasks", "task_detail"), _toast("success", f"Rejected: {task.summary or 'task'}")],
    }


async def _handle_request_context(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    scope: dict[str, Any],
    **_: Any,
) -> dict[str, Any]:
    task = await _get_task_in_scope(db=db, task_id=args.get("taskId"), authorized_scope=authorized_scope)
    raw_user_id = str(current_user.get("id") or "").strip()
    try:
        requester_uuid = UUID(raw_user_id) if raw_user_id else None
    except Exception:
        requester_uuid = None
    request_row = ContextRequest(
        task_id=task.id,
        chat_session_id=str(scope.get("sessionId") or "").strip() or None,
        workspace_domain=str(scope.get("opsDomain") or "").strip() or None,
        business_profile_id=task.business_profile_id,
        requested_by=requester_uuid,
        request_type=str(args.get("requestType") or "note"),
        message=str(args.get("message") or "Additional context is required to continue."),
        requested_fields=[str(item).strip() for item in (args.get("requestedFields") or []) if str(item).strip()],
        status=ContextRequestStatus.PENDING.value,
    )
    db.add(request_row)
    task.status = TaskStatus.NEEDS_CONTEXT.value
    await db.flush()
    return {
        "success": True,
        "data": {
            "contextRequestId": str(request_row.id),
            "task": _task_payload(task),
        },
        "uiActions": [
            _refresh("tasks", "context_requests"),
            _toast("success", f"Requested context for {task.summary or 'task'}"),
        ],
    }


async def _handle_update_growth_signal(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    signal = await _get_growth_signal_in_scope(db=db, signal_id=args.get("signalId"), authorized_scope=authorized_scope)
    payload = args.get("signal") if isinstance(args.get("signal"), dict) else {}
    scoped_user = _scoped_current_user(current_user, authorized_scope)
    response = await growth_api.update_signal(
        signal_id=signal.id,
        signal=growth_api.SignalUpdate(**payload),
        db=db,
        current_user=scoped_user,
    )
    signal_payload = response.model_dump() if hasattr(response, "model_dump") else {}
    return {
        "success": True,
        "data": {"signal": signal_payload},
        "uiActions": [_refresh("tasks", "growth"), _toast("success", "Signal details saved.")],
    }


async def _handle_qualify_growth_signal(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    signal = await _get_growth_signal_in_scope(db=db, signal_id=args.get("signalId"), authorized_scope=authorized_scope)
    lead_payload = args.get("lead") if isinstance(args.get("lead"), dict) else {}
    scoped_user = _scoped_current_user(current_user, authorized_scope)
    response = await growth_api.qualify_signal(
        signal_id=signal.id,
        lead_data=growth_api.LeadCreate(**lead_payload),
        db=db,
        current_user=scoped_user,
    )
    lead = response.model_dump() if hasattr(response, "model_dump") else {}
    return {
        "success": True,
        "data": {"lead": lead},
        "uiActions": [_refresh("tasks", "growth"), _toast("success", "Signal qualified and lead created.")],
    }


async def _handle_dismiss_growth_signal(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    signal = await _get_growth_signal_in_scope(db=db, signal_id=args.get("signalId"), authorized_scope=authorized_scope)
    scoped_user = _scoped_current_user(current_user, authorized_scope)
    await growth_api.dismiss_signal(
        signal_id=signal.id,
        reason=str(args.get("reason") or "").strip() or None,
        db=db,
        current_user=scoped_user,
    )
    return {
        "success": True,
        "data": {"success": True},
        "uiActions": [_refresh("tasks", "growth"), _toast("success", "Signal dismissed.")],
    }


async def _handle_delete_growth_signal(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    signal = await _get_growth_signal_in_scope(db=db, signal_id=args.get("signalId"), authorized_scope=authorized_scope)
    scoped_user = _scoped_current_user(current_user, authorized_scope)
    response = await growth_api.delete_signal(signal_id=signal.id, db=db, current_user=scoped_user)
    payload = response if isinstance(response, dict) else {"success": True, "deleted_id": str(signal.id)}
    return {
        "success": True,
        "data": {"result": payload},
        "uiActions": [_refresh("tasks", "growth"), _toast("success", "Signal deleted.")],
    }


_GROWTH_LEAD_ARG_FIELDS: tuple[str, ...] = (
    "email",
    "name",
    "linkedin_url",
    "twitter_handle",
    "company_name",
    "company_url",
    "company_domain",
    "title",
    "job_title",
    "icp_id",
    "stage",
    "assigned_to",
    "notes",
    "tags",
)

_GROWTH_LEAD_ARG_ALIASES: dict[str, str] = {
    "company": "company_name",
    "domain": "company_domain",
    "linkedin": "linkedin_url",
    "twitter": "twitter_handle",
}


def _normalize_growth_lead_payload(args: dict[str, Any]) -> dict[str, Any]:
    payload = dict(args.get("lead") or {}) if isinstance(args.get("lead"), dict) else {}

    for field in _GROWTH_LEAD_ARG_FIELDS:
        if field in payload:
            continue
        value = args.get(field)
        if value is not None:
            payload[field] = value

    for source_field, target_field in _GROWTH_LEAD_ARG_ALIASES.items():
        if target_field in payload:
            continue
        value = args.get(source_field)
        if value is not None:
            payload[target_field] = value

    return payload


async def _handle_create_growth_lead(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    payload = _normalize_growth_lead_payload(args)
    if not any(
        str(payload.get(field) or "").strip()
        for field in (
            "name",
            "email",
            "company_name",
            "company_url",
            "company_domain",
            "linkedin_url",
        )
    ):
        raise CapabilityExecutionError(
            "lead must include at least one identifying field (name, email, company_name, company_url, company_domain, or linkedin_url)",
            status_code=422,
        )

    scoped_user = _scoped_current_user(current_user, authorized_scope)
    response = await growth_api.create_lead(
        lead=growth_api.LeadCreate(**payload),
        db=db,
        current_user=scoped_user,
    )
    lead_payload = response.model_dump() if hasattr(response, "model_dump") else (
        response if isinstance(response, dict) else {}
    )
    lead_id = lead_payload.get("id")
    cards: list[dict[str, Any]] = []
    if lead_id:
        refreshed_lead = await _get_growth_lead_in_scope(
            db=db,
            lead_id=lead_id,
            authorized_scope=authorized_scope,
        )
        cards.append(_growth_lead_summary_card(refreshed_lead, description="Lead created."))

    return {
        "success": True,
        "data": {"lead": lead_payload},
        "cards": cards,
        "uiActions": [_refresh("tasks", "growth"), _toast("success", "Lead created.")],
    }


async def _handle_update_growth_lead(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    lead = await _get_growth_lead_in_scope(db=db, lead_id=args.get("leadId"), authorized_scope=authorized_scope)
    payload = args.get("lead") if isinstance(args.get("lead"), dict) else {}
    scoped_user = _scoped_current_user(current_user, authorized_scope)
    response = await growth_api.update_lead(
        lead_id=lead.id,
        lead=growth_api.LeadUpdate(**payload),
        db=db,
        current_user=scoped_user,
    )
    lead_payload = response.model_dump() if hasattr(response, "model_dump") else {}
    refreshed_lead = await _get_growth_lead_in_scope(db=db, lead_id=str(lead.id), authorized_scope=authorized_scope)
    return {
        "success": True,
        "data": {"lead": lead_payload},
        "cards": [_growth_lead_summary_card(refreshed_lead, description="Lead details updated.")],
        "uiActions": [_refresh("tasks", "growth"), _toast("success", "Lead details saved.")],
    }


async def _handle_update_growth_lead_stage(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    lead = await _get_growth_lead_in_scope(db=db, lead_id=args.get("leadId"), authorized_scope=authorized_scope)
    scoped_user = _scoped_current_user(current_user, authorized_scope)
    response = await growth_api.update_lead_stage(
        lead_id=lead.id,
        stage_update=growth_api.LeadStageUpdate(
            stage=str(args.get("stage") or "").strip(),
            notes=str(args.get("notes") or "").strip() or None,
        ),
        db=db,
        current_user=scoped_user,
    )
    lead_payload = response.model_dump() if hasattr(response, "model_dump") else {}
    refreshed_lead = await _get_growth_lead_in_scope(db=db, lead_id=str(lead.id), authorized_scope=authorized_scope)
    return {
        "success": True,
        "data": {"lead": lead_payload},
        "cards": [_growth_lead_summary_card(refreshed_lead, description=f"Moved to {args.get('stage')}.")],
        "uiActions": [_refresh("tasks", "growth"), _toast("success", f"Moved to {args.get('stage')}.")],
    }


async def _handle_unqualify_growth_lead(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    lead = await _get_growth_lead_in_scope(db=db, lead_id=args.get("leadId"), authorized_scope=authorized_scope)
    scoped_user = _scoped_current_user(current_user, authorized_scope)
    response = await growth_api.unqualify_lead(
        lead_id=lead.id,
        db=db,
        current_user=scoped_user,
    )
    payload = response if isinstance(response, dict) else {"success": True}
    return {
        "success": True,
        "data": {"result": payload},
        "uiActions": [_refresh("tasks", "growth"), _toast("success", "Lead unqualified and moved back to signals.")],
    }


async def _handle_delete_growth_lead(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    lead = await _get_growth_lead_in_scope(db=db, lead_id=args.get("leadId"), authorized_scope=authorized_scope)
    signal_result = await db.execute(select(DemandSignal).where(DemandSignal.lead_id == lead.id))
    signal = signal_result.scalar_one_or_none()
    if signal is not None:
        signal.lead_id = None
        signal.stage = PipelineStage.SIGNAL.value
    await db.delete(lead)
    await db.flush()
    return {
        "success": True,
        "data": {"result": {"success": True, "deleted_id": str(lead.id)}},
        "uiActions": [_refresh("tasks", "growth"), _toast("success", "Lead deleted.")],
    }


async def _handle_requeue_task(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    task = await _get_task_in_scope(db=db, task_id=args.get("taskId"), authorized_scope=authorized_scope)
    task.status = TaskStatus.PENDING.value
    task.verified_at = None
    task.verified_by = None
    await db.flush()
    return {
        "success": True,
        "data": {"task": _task_payload(task)},
        "uiActions": [_refresh("tasks", "task_detail"), _toast("success", f"Re-queued: {task.summary or 'task'}")],
    }


async def _handle_lease_task(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    scope: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    task = await _get_task_in_scope(db=db, task_id=args.get("taskId"), authorized_scope=authorized_scope)
    raw_ops_domain = str(scope.get("opsDomain") or "").strip().lower()
    if raw_ops_domain == "growth_ops":
        raise CapabilityExecutionError("lease_task is not supported for growth", status_code=422)

    cancel_pending_context = bool(args.get("cancelPendingContextRequests"))
    if cancel_pending_context:
        context_stmt = select(ContextRequest).where(
            ContextRequest.task_id == task.id,
            ContextRequest.status == ContextRequestStatus.PENDING.value,
        )
        context_rows = await db.execute(context_stmt)
        for request_row in context_rows.scalars().all():
            request_row.status = ContextRequestStatus.CANCELLED.value

    task.status = TaskStatus.LEASED.value
    task.verified_at = None
    task.verified_by = None
    task.tags = [tag for tag in (task.tags or []) if str(tag) != "needs_context"]
    await db.flush()

    toast_message = (
        "Context request cancelled and task returned to worker."
        if raw_ops_domain == "engineering_ops" and cancel_pending_context
        else "Context request cancelled and task returned to agent."
        if cancel_pending_context
        else "Task assigned."
    )
    return {
        "success": True,
        "data": {"task": _task_payload(task)},
        "uiActions": [_refresh("tasks", "task_detail", "context_requests"), _toast("success", toast_message)],
    }


async def _handle_dispatch_developer_worker(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    request: Request,
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "dispatch_developer_worker")
    task = await _get_task_in_scope(db=db, task_id=args.get("taskId"), authorized_scope=authorized_scope)
    if bool(args.get("cancelPendingContextRequests")):
        context_stmt = select(ContextRequest).where(
            ContextRequest.task_id == task.id,
            ContextRequest.status == ContextRequestStatus.PENDING.value,
        )
        context_rows = await db.execute(context_stmt)
        for request_row in context_rows.scalars().all():
            request_row.status = ContextRequestStatus.CANCELLED.value
        task.tags = [tag for tag in (task.tags or []) if str(tag) != "needs_context"]
        await db.flush()

    dispatch_request = developer_worker_api.DispatchTaskRequest(
        taskId=args.get("taskId"),
        businessProfileId=tenant_scope.business_profile_id,
    )
    result = await developer_worker_api.dispatch_task(
        request=dispatch_request,
        http_request=request,
        x_business_profile_id=str(tenant_scope.business_profile_id),
        current_user=current_user,
        _=SimpleNamespace(),
        db=db,
    )
    return {
        "success": True,
        "data": {"result": result},
        "uiActions": [
            _refresh("tasks", "worker_status", "context_requests"),
            _toast(
                "success",
                "Context request cancelled and task returned to worker."
                if bool(args.get("cancelPendingContextRequests"))
                else "Developer worker dispatched.",
            ),
        ],
    }


async def _handle_get_worker_status(
    *,
    db: AsyncSession,
    scope: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "get_worker_status")
    stmt = select(Task).where(
        Task.business_profile_id == tenant_scope.business_profile_id,
        Task.deleted_at.is_(None),
    )
    result = await db.execute(stmt)
    scoped_tasks = [task for task in result.scalars().all() if _task_matches_ops_domain(task, scope.get("opsDomain"))]
    counts: dict[str, int] = {}
    for task in scoped_tasks:
        counts[task.status] = counts.get(task.status, 0) + 1
    currently_executing = next((task for task in scoped_tasks if task.status == TaskStatus.LEASED.value), None)
    return {
        "success": True,
        "data": {
            "status": {
                "counts": counts,
                "currentlyExecuting": _task_payload(currently_executing) if currently_executing else None,
                "workerRunning": bool(counts.get(TaskStatus.LEASED.value, 0)),
            }
        },
    }


async def _handle_list_notifications(
    *,
    db: AsyncSession,
    scope: dict[str, Any],
    args: dict[str, Any],
    current_user: dict[str, Any],
    **_: Any,
) -> dict[str, Any]:
    business_profile_id = _scope_business_profile_uuid(scope)
    response = await notifications_api.list_notifications(
        business_profile_id=business_profile_id,
        unread_only=bool(args.get("unreadOnly")),
        limit=max(1, min(int(args.get("limit") or 20), 100)),
        offset=max(0, int(args.get("offset") or 0)),
        db=db,
        current_user=current_user,
    )
    payload = response.model_dump(mode="json") if hasattr(response, "model_dump") else _json_safe(dict(response))
    return {
        "success": True,
        "data": {
            "notifications": payload.get("notifications") or [],
            "totalCount": int(payload.get("total_count") or 0),
            "unreadCount": int(payload.get("unread_count") or 0),
        },
    }


async def _handle_get_notification_unread_count(
    *,
    db: AsyncSession,
    scope: dict[str, Any],
    current_user: dict[str, Any],
    **_: Any,
) -> dict[str, Any]:
    response = await notifications_api.get_unread_count(
        business_profile_id=_scope_business_profile_uuid(scope),
        db=db,
        current_user=current_user,
    )
    payload = response.model_dump(mode="json") if hasattr(response, "model_dump") else _json_safe(dict(response))
    return {
        "success": True,
        "data": {"count": int(payload.get("count") or 0)},
    }


async def _handle_list_integrations(
    *,
    db: AsyncSession,
    scope: dict[str, Any],
    args: dict[str, Any],
    current_user: dict[str, Any],
    **_: Any,
) -> dict[str, Any]:
    list_scope = str(args.get("scope") or "mine").strip().lower()
    if list_scope not in {"mine", "business"}:
        raise CapabilityExecutionError("scope must be mine or business", status_code=422)
    rows = await integrations_api.list_integrations(
        business_profile_id=_scope_business_profile_uuid(scope),
        scope=list_scope,  # type: ignore[arg-type]
        db=db,
        current_user=current_user,
    )
    payload = [row.model_dump() if hasattr(row, "model_dump") else dict(row) for row in rows]
    return {"success": True, "data": {"integrations": payload}}


async def _handle_list_engineering_integrations(
    *,
    db: AsyncSession,
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    args: dict[str, Any],
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "list_engineering_integrations")
    provider_filter = str(args.get("provider") or "").strip().lower()
    owner_user_id = _current_user_uuid(current_user)

    stmt = select(EngineeringIntegrationConfig).where(
        EngineeringIntegrationConfig.business_profile_id == tenant_scope.business_profile_id,
        EngineeringIntegrationConfig.enabled.is_(True),
    )
    if owner_user_id is not None:
        stmt = stmt.where(EngineeringIntegrationConfig.owner_user_id == owner_user_id)

    result = await db.execute(stmt.order_by(desc(EngineeringIntegrationConfig.updated_at)))
    rows = result.scalars().all()
    if not rows and owner_user_id is not None and _current_user_is_superadmin(current_user):
        fallback_result = await db.execute(
            select(EngineeringIntegrationConfig).where(
                EngineeringIntegrationConfig.business_profile_id == tenant_scope.business_profile_id,
                EngineeringIntegrationConfig.enabled.is_(True),
            )
        )
        rows = fallback_result.scalars().all()

    by_provider = {str(row.provider or "").strip().lower(): row for row in rows}
    providers = ("github_mcp", "linear_mcp", "notion_mcp")
    integrations: list[dict[str, Any]] = []
    for provider in providers:
        if provider_filter and provider_filter != provider:
            continue
        row = by_provider.get(provider)
        config = dict(row.config or {}) if row and isinstance(row.config, dict) else {}
        repos = _configured_github_repos(config) if provider == "github_mcp" else []
        integrations.append(
            {
                "provider": provider,
                "enabled": bool(row.enabled) if row else False,
                "status": "connected" if row and row.token_encrypted else "not_connected",
                "has_token": bool(row.token_encrypted) if row else False,
                "auth_type": str(row.auth_type or "").strip() if row else "oauth",
                "repos": [repo["full_name"] for repo in repos],
                "updated_at": row.updated_at.isoformat() if row and row.updated_at else None,
                "last_validated_at": row.last_validated_at.isoformat() if row and row.last_validated_at else None,
                "last_error": (str(row.last_error or "").strip() or None) if row else None,
            }
        )

    return {
        "success": True,
        "data": {"integrations": integrations},
        "cards": [_engineering_integrations_summary_card(integrations)],
    }


async def _handle_list_pull_requests(
    *,
    db: AsyncSession,
    current_user: dict[str, Any],
    request: Request | None = None,
    authorized_scope: BusinessScope | None,
    args: dict[str, Any],
    invocation: CapabilityInvocation | None = None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "list_pull_requests")
    config_row = await _get_engineering_integration_config(
        db=db,
        business_profile_id=tenant_scope.business_profile_id,
        provider="github_mcp",
        current_user=current_user,
    )
    if config_row is None:
        return await _build_engineering_connect_result(
            provider="github_mcp",
            business_profile_id=tenant_scope.business_profile_id,
            db=db,
            current_user=current_user,
            request=request,
            invocation=invocation,
            message="Connect GitHub to pull engineering PR state into chat.",
        )

    token = await _resolve_github_access_token(config_row)
    config = config_row.config if isinstance(config_row.config, dict) else {}

    status = str(args.get("status") or "review_requested").strip().lower()
    if status not in {"open", "draft", "review_requested", "approved", "changes_requested", "merged", "closed"}:
        raise CapabilityExecutionError("Unsupported PR status filter.", status_code=422)
    author = str(args.get("author") or "").strip().lower()
    repo_filter = str(args.get("repo") or "").strip()
    label = str(args.get("label") or "").strip().lower()
    sort = str(args.get("sort") or "oldest_first").strip().lower()
    if sort not in {"oldest_first", "newest_first", "most_changed"}:
        raise CapabilityExecutionError("sort must be oldest_first, newest_first, or most_changed.", status_code=422)
    limit = max(1, min(int(args.get("limit") or 10), 50))

    repo_targets = _resolve_github_repo_targets(config, repo_filter)
    fetch_state = "closed" if status in {"merged", "closed"} else "open"
    raw_pull_requests: list[dict[str, Any]] = []
    per_repo_fetch = min(max(limit * 3, 20), 100)
    for repo in repo_targets:
        response = await _github_api_request(
            token=token,
            method="GET",
            path=f"/repos/{repo['owner']}/{repo['name']}/pulls",
            params={"state": fetch_state, "sort": "updated", "direction": "desc", "per_page": per_repo_fetch},
        )
        if isinstance(response, list):
            raw_pull_requests.extend([item for item in response if isinstance(item, dict)])

    filtered: list[dict[str, Any]] = []
    for pr in raw_pull_requests:
        pr_author = str(((pr.get("user") or {}) if isinstance(pr.get("user"), dict) else {}).get("login") or "").strip().lower()
        if author and pr_author != author:
            continue
        label_names = {
            str(item.get("name") or "").strip().lower()
            for item in (pr.get("labels") or [])
            if isinstance(item, dict) and str(item.get("name") or "").strip()
        }
        if label and label not in label_names:
            continue

        review_state: str | None = None
        if status in {"approved", "changes_requested"}:
            base_repo = ((pr.get("base") or {}).get("repo") or {}) if isinstance(pr.get("base"), dict) else {}
            full_name = str(base_repo.get("full_name") or "").strip()
            if "/" not in full_name:
                continue
            owner, repo_name = full_name.split("/", 1)
            review_state = await _fetch_github_pull_request_review_state(
                token=token,
                owner=owner,
                repo=repo_name,
                pr_number=int(pr.get("number") or 0),
            )

        payload = _github_pull_request_payload(pr, review_state=review_state)
        if payload["status"] != status:
            if not (status == "open" and payload["status"] in {"open", "review_requested", "approved", "changes_requested"}):
                continue
        filtered.append(payload)

    if sort == "oldest_first":
        filtered.sort(key=lambda item: str(item.get("created_at") or ""))
    elif sort == "newest_first":
        filtered.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
    else:
        filtered.sort(
            key=lambda item: int(item.get("additions") or 0) + int(item.get("deletions") or 0),
            reverse=True,
        )

    return {
        "success": True,
        "data": {
            "pullRequests": filtered[:limit],
            "count": len(filtered),
        },
        "cards": [
            _pull_request_summary_card(
                filtered[:limit],
                status_filter=status,
                repo_filter=repo_filter or None,
            )
        ],
    }


async def _handle_get_pull_request(
    *,
    db: AsyncSession,
    current_user: dict[str, Any],
    request: Request | None = None,
    authorized_scope: BusinessScope | None,
    args: dict[str, Any],
    invocation: CapabilityInvocation | None = None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "get_pull_request")
    config_row = await _get_engineering_integration_config(
        db=db,
        business_profile_id=tenant_scope.business_profile_id,
        provider="github_mcp",
        current_user=current_user,
    )
    if config_row is None:
        return await _build_engineering_connect_result(
            provider="github_mcp",
            business_profile_id=tenant_scope.business_profile_id,
            db=db,
            current_user=current_user,
            request=request,
            invocation=invocation,
            message="Connect GitHub to inspect pull requests in chat.",
        )

    token = await _resolve_github_access_token(config_row)
    repo_target = _resolve_github_repo_targets(
        config_row.config if isinstance(config_row.config, dict) else {},
        str(args.get("repo") or "").strip(),
    )[0]
    raw_pr_id = str(args.get("prId") or args.get("pr_id") or "").strip()
    if not raw_pr_id or not raw_pr_id.isdigit():
        raise CapabilityExecutionError("prId is required and must be a pull request number.", status_code=422)
    pr_number = int(raw_pr_id)

    pr = await _github_api_request(
        token=token,
        method="GET",
        path=f"/repos/{repo_target['owner']}/{repo_target['name']}/pulls/{pr_number}",
    )
    if not isinstance(pr, dict):
        raise CapabilityExecutionError("GitHub returned an invalid pull request payload.", status_code=502)

    review_state = await _fetch_github_pull_request_review_state(
        token=token,
        owner=repo_target["owner"],
        repo=repo_target["name"],
        pr_number=pr_number,
    )
    payload = _github_pull_request_payload(pr, review_state=review_state)

    files = await _github_api_request(
        token=token,
        method="GET",
        path=f"/repos/{repo_target['owner']}/{repo_target['name']}/pulls/{pr_number}/files",
        params={"per_page": 100},
    )
    if isinstance(files, list):
        payload["files"] = [
            {
                "filename": str(item.get("filename") or "").strip(),
                "status": str(item.get("status") or "").strip(),
                "changes": int(item.get("changes") or 0),
                "additions": int(item.get("additions") or 0),
                "deletions": int(item.get("deletions") or 0),
            }
            for item in files
            if isinstance(item, dict) and str(item.get("filename") or "").strip()
        ]

    return {
        "success": True,
        "data": {"pullRequest": payload},
        "cards": [_single_pull_request_card(payload)],
    }


async def _handle_review_pull_request(
    *,
    db: AsyncSession,
    current_user: dict[str, Any],
    request: Request | None = None,
    authorized_scope: BusinessScope | None,
    args: dict[str, Any],
    invocation: CapabilityInvocation | None = None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "review_pull_request")
    config_row = await _get_engineering_integration_config(
        db=db,
        business_profile_id=tenant_scope.business_profile_id,
        provider="github_mcp",
        current_user=current_user,
    )
    if config_row is None:
        return await _build_engineering_connect_result(
            provider="github_mcp",
            business_profile_id=tenant_scope.business_profile_id,
            db=db,
            current_user=current_user,
            request=request,
            invocation=invocation,
            message="Connect GitHub before reviewing pull requests from chat.",
        )

    token = await _resolve_github_access_token(config_row)
    repo_target = _resolve_github_repo_targets(
        config_row.config if isinstance(config_row.config, dict) else {},
        str(args.get("repo") or "").strip(),
    )[0]
    raw_pr_id = str(args.get("prId") or args.get("pr_id") or "").strip()
    if not raw_pr_id or not raw_pr_id.isdigit():
        raise CapabilityExecutionError("prId is required and must be a pull request number.", status_code=422)
    pr_number = int(raw_pr_id)

    verdict = str(args.get("verdict") or "").strip().lower()
    verdict_to_event = {
        "approved": "APPROVE",
        "changes_requested": "REQUEST_CHANGES",
        "commented": "COMMENT",
    }
    event = verdict_to_event.get(verdict)
    if event is None:
        raise CapabilityExecutionError("verdict must be approved, changes_requested, or commented.", status_code=422)
    comment = str(args.get("comment") or "").strip()
    if verdict in {"changes_requested", "commented"} and not comment:
        raise CapabilityExecutionError("comment is required for changes_requested and commented reviews.", status_code=422)

    response = await _github_api_request(
        token=token,
        method="POST",
        path=f"/repos/{repo_target['owner']}/{repo_target['name']}/pulls/{pr_number}/reviews",
        json_body={"event": event, "body": comment or None},
    )
    review = response if isinstance(response, dict) else {}
    return {
        "success": True,
        "data": {
            "review": {
                "id": str(review.get("id") or ""),
                "state": str(review.get("state") or event).lower(),
                "submitted_at": str(review.get("submitted_at") or "") or None,
                "url": str(review.get("html_url") or "").strip() or None,
                "repo": repo_target["full_name"],
                "number": pr_number,
                "verdict": verdict,
            }
        },
        "cards": [
            _single_pull_request_card(
                {
                    "number": pr_number,
                    "title": f"Review submitted: {verdict.replace('_', ' ')}",
                    "repo": repo_target["full_name"],
                    "author": current_user.get("email") or current_user.get("id") or "current user",
                    "status": "complete",
                    "base_branch": "",
                    "head_branch": "",
                    "files": [],
                },
                description=f"GitHub review submitted for {repo_target['full_name']}#{pr_number}.",
            )
        ],
        "uiActions": [_toast("success", f"GitHub review submitted for {repo_target['full_name']}#{pr_number}.")],
    }


async def _handle_list_linear_issues(
    *,
    db: AsyncSession,
    current_user: dict[str, Any] | None = None,
    request: Request | None = None,
    authorized_scope: BusinessScope | None,
    args: dict[str, Any],
    invocation: CapabilityInvocation | None = None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "list_linear_issues")
    config_row = await _get_engineering_integration_config(
        db=db,
        business_profile_id=tenant_scope.business_profile_id,
        provider="linear_mcp",
        current_user=current_user or {},
    )
    if config_row is None:
        return await _build_engineering_connect_result(
            provider="linear_mcp",
            business_profile_id=tenant_scope.business_profile_id,
            db=db,
            current_user=current_user or {},
            request=request,
            invocation=invocation,
            message="Connect Linear to pull backlog and issue state into chat.",
        )

    stmt = select(LinearIssue).where(LinearIssue.business_profile_id == tenant_scope.business_profile_id)
    result = await db.execute(stmt)
    issues = result.scalars().all()

    team_filter = str(args.get("team") or "").strip().lower()
    project_filter = str(args.get("project") or "").strip().lower()
    assignee_filter = str(args.get("assignee") or "").strip().lower()
    search = str(args.get("search") or "").strip().lower()
    state_types = {
        str(item).strip().lower()
        for item in (args.get("stateTypes") or [])
        if str(item).strip()
    }
    sort = str(args.get("sort") or "updated_desc").strip().lower()
    if sort not in {"updated_desc", "created_desc", "priority_desc"}:
        raise CapabilityExecutionError("sort must be updated_desc, created_desc, or priority_desc.", status_code=422)
    limit = max(1, min(int(args.get("limit") or 20), 100))

    filtered: list[LinearIssue] = []
    for issue in issues:
        if team_filter and team_filter not in str(issue.team_name or "").strip().lower() and team_filter != str(issue.team_id or "").strip().lower():
            continue
        if project_filter and project_filter not in str(issue.project_name or "").strip().lower() and project_filter != str(issue.project_id or "").strip().lower():
            continue
        if assignee_filter and assignee_filter not in str(issue.assignee_name or "").strip().lower():
            continue
        if state_types and str(issue.state_type or "").strip().lower() not in state_types:
            continue
        if search:
            haystack = " ".join(
                [
                    str(issue.identifier or ""),
                    str(issue.title or ""),
                    str(issue.description or ""),
                    str(issue.team_name or ""),
                    str(issue.project_name or ""),
                    str(issue.assignee_name or ""),
                    " ".join(str(label) for label in (issue.labels or [])),
                ]
            ).lower()
            if search not in haystack:
                continue
        filtered.append(issue)

    if sort == "updated_desc":
        filtered.sort(key=lambda issue: issue.updated_at_remote or datetime.min, reverse=True)
    elif sort == "created_desc":
        filtered.sort(key=lambda issue: issue.created_at_remote or datetime.min, reverse=True)
    else:
        filtered.sort(key=lambda issue: issue.priority if issue.priority is not None else 999, reverse=False)

    return {
        "success": True,
        "data": {
            "issues": [_linear_issue_payload(issue) for issue in filtered[:limit]],
            "count": len(filtered),
        },
        "cards": [
            _linear_issue_summary_card(
                [_linear_issue_payload(issue) for issue in filtered[:limit]],
                team_filter=team_filter or None,
                project_filter=project_filter or None,
            )
        ],
    }


async def _handle_sync_linear_issues(
    *,
    db: AsyncSession,
    current_user: dict[str, Any] | None = None,
    request: Request | None = None,
    authorized_scope: BusinessScope | None,
    invocation: CapabilityInvocation | None = None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "sync_linear_issues")
    config_row = await _get_engineering_integration_config(
        db=db,
        business_profile_id=tenant_scope.business_profile_id,
        provider="linear_mcp",
        current_user=current_user or {},
    )
    if config_row is None:
        return await _build_engineering_connect_result(
            provider="linear_mcp",
            business_profile_id=tenant_scope.business_profile_id,
            db=db,
            current_user=current_user or {},
            request=request,
            invocation=invocation,
            message="Connect Linear before triggering a manual issue sync.",
        )

    response = await engineering_integrations_api.sync_linear_issues(
        business_profile_id=tenant_scope.business_profile_id,
        request=request,
        x_business_profile_id=str(tenant_scope.business_profile_id),
        db=db,
        current_user=current_user or {},
    )
    synced = int(getattr(response, "synced", 0) or 0)
    business_profile_id = str(
        getattr(response, "business_profile_id", "") or str(tenant_scope.business_profile_id)
    )
    status_text = f"Synced {synced} Linear issue{'s' if synced != 1 else ''}."

    return {
        "success": True,
        "data": {
            "synced": synced,
            "businessProfileId": business_profile_id,
        },
        "cards": [
            {
                "invocationId": str(invocation.id) if invocation else "",
                "cardId": f"linear-sync:{tenant_scope.business_profile_id}",
                "type": "sync_status",
                "status": "complete",
                "title": "Linear sync complete",
                "subtitle": "Engineering backlog refreshed",
                "payload": {
                    "provider": "linear_mcp",
                    "syncType": "issues",
                    "statusText": status_text,
                    "progress": 100,
                    "synced": synced,
                    "businessProfileId": business_profile_id,
                },
            }
        ],
        "uiActions": [
            _refresh("tasks", "integrations"),
            _toast("success", status_text),
        ],
    }


async def _handle_list_finance_oauth_connections(
    *,
    db: AsyncSession,
    scope: dict[str, Any],
    args: dict[str, Any],
    request: Request,
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "list_finance_oauth_connections")
    provider = str(args.get("provider") or "").strip().lower() or None
    rows = await finance_oauth_api.list_finance_oauth_connections(
        business_profile_id=tenant_scope.business_profile_id,
        provider=provider,  # type: ignore[arg-type]
        request=request,
        x_business_profile_id=str(tenant_scope.business_profile_id),
        db=db,
        current_user=current_user,
    )
    payload = [row.model_dump() if hasattr(row, "model_dump") else dict(row) for row in rows]
    return {"success": True, "data": {"connections": payload}}


async def _handle_get_mail_oauth_status(
    *,
    db: AsyncSession,
    scope: dict[str, Any],
    args: dict[str, Any],
    request: Request,
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "get_mail_oauth_status")
    provider = str(args.get("provider") or "").strip().lower()
    if provider not in {"gmail", "outlook"}:
        raise CapabilityExecutionError("provider must be gmail or outlook", status_code=422)
    response = await tool_mail_api.oauth_status(
        provider=provider,
        request=request,
        business_profile_id=str(tenant_scope.business_profile_id),
        x_business_profile_id=str(tenant_scope.business_profile_id),
        db=db,
        current_user=current_user,
    )
    payload = response.model_dump() if hasattr(response, "model_dump") else dict(response)
    return {"success": True, "data": {"status": payload}}


async def _handle_get_google_workspace_status(
    *,
    db: AsyncSession,
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    request: Request | None = None,
    invocation: CapabilityInvocation | None = None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "get_google_workspace_status")
    raw_user_id = str(current_user.get("id") or "").strip()
    try:
        owner_user_id = UUID(raw_user_id)
    except Exception as exc:
        raise CapabilityExecutionError("Invalid authenticated user id", status_code=401) from exc

    row = await get_google_workspace_config(
        db,
        business_profile_id=tenant_scope.business_profile_id,
        owner_user_id=owner_user_id,
    )
    status = google_workspace_status_payload(row)
    state = str(status.get("status") or "").strip().lower()
    message = "Google Workspace is connected and ready."
    if state == "needs_reconnect":
        message = "Google Workspace is connected but needs reconnect or permission refresh."
    elif state == "not_connected":
        message = "Google Workspace is not connected for this workspace."

    result: dict[str, Any] = {"success": True, "message": message, "data": {"status": status}}
    if state != "ready" and request is not None and invocation is not None:
        try:
            connect_result = await _handle_connect_integration(
                db=db,
                args={"provider": "google_workspace"},
                current_user=current_user,
                request=request,
                authorized_scope=authorized_scope,
                invocation=invocation,
            )
            result["cards"] = connect_result.get("cards") or []
            result["uiActions"] = connect_result.get("uiActions") or []
            result["data"]["connection"] = connect_result.get("data") or {}
        except Exception:
            logger.debug("Google Workspace status could not attach reconnect card", exc_info=True)
    return result


async def _handle_search_google_emails(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "search_google_emails")
    raw_user_id = str(current_user.get("id") or "").strip()
    try:
        owner_user_id = UUID(raw_user_id)
    except Exception as exc:
        raise CapabilityExecutionError("Invalid authenticated user id", status_code=401) from exc

    try:
        emails = await search_google_emails(
            db,
            business_profile_id=tenant_scope.business_profile_id,
            owner_user_id=owner_user_id,
            query=str(args.get("query") or "").strip() or None,
            limit=int(args.get("limit") or 10),
        )
    except GoogleWorkspaceError as exc:
        raise CapabilityExecutionError(exc.message, status_code=exc.status_code) from exc

    return {"success": True, "data": {"emails": emails}}


async def _handle_list_google_calendar_events(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "list_google_calendar_events")
    raw_user_id = str(current_user.get("id") or "").strip()
    try:
        owner_user_id = UUID(raw_user_id)
    except Exception as exc:
        raise CapabilityExecutionError("Invalid authenticated user id", status_code=401) from exc

    try:
        events = await list_google_calendar_events(
            db,
            business_profile_id=tenant_scope.business_profile_id,
            owner_user_id=owner_user_id,
            query=str(args.get("query") or "").strip() or None,
            time_min=str(args.get("timeMin") or "").strip() or None,
            time_max=str(args.get("timeMax") or "").strip() or None,
            limit=int(args.get("limit") or 10),
        )
    except GoogleWorkspaceError as exc:
        raise CapabilityExecutionError(exc.message, status_code=exc.status_code) from exc

    return {"success": True, "data": {"events": events}}


async def _handle_create_google_calendar_event(
    *,
    db: AsyncSession,
    request: Request | None,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    invocation: "CapabilityInvocation | None" = None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "create_google_calendar_event")
    raw_user_id = str(current_user.get("id") or "").strip()
    try:
        owner_user_id = UUID(raw_user_id)
    except Exception as exc:
        raise CapabilityExecutionError("Invalid authenticated user id", status_code=401) from exc

    try:
        calendar_args = normalize_google_calendar_event_args(args)
        title = str(calendar_args.get("title") or "").strip()
        start = str(calendar_args.get("start") or "").strip()
        end = str(calendar_args.get("end") or "").strip()
        if not title or not start or not end:
            raise CapabilityExecutionError("Title, start, and end are required to create a calendar event.", status_code=400)
        connect_result = await _ensure_google_workspace_calendar_ready_or_connect(
            db=db,
            request=request,
            current_user=current_user,
            authorized_scope=authorized_scope,
            invocation=invocation,
            business_profile_id=tenant_scope.business_profile_id,
            owner_user_id=owner_user_id,
        )
        if connect_result is not None:
            return connect_result
        event = await create_google_calendar_event(
            db,
            business_profile_id=tenant_scope.business_profile_id,
            owner_user_id=owner_user_id,
            title=title,
            start=start,
            end=end,
            timezone_name=str(calendar_args.get("timezone") or "").strip() or None,
            description=str(calendar_args.get("description") or "").strip() or None,
            location=str(calendar_args.get("location") or "").strip() or None,
            attendees=_normalize_google_calendar_attendees(calendar_args.get("attendees")),
        )
    except GoogleWorkspaceError as exc:
        if (
            request is not None
            and invocation is not None
            and _google_workspace_calendar_requires_reauth(exc.message)
        ):
            return await _handle_connect_integration(
                db=db,
                args={"provider": "google_workspace"},
                current_user=current_user,
                request=request,
                authorized_scope=authorized_scope,
                invocation=invocation,
            )
        raise CapabilityExecutionError(exc.message, status_code=exc.status_code) from exc

    return {
        "success": True,
        "data": {"event": event},
        "uiActions": [_toast("success", "Calendar event created.")],
    }


async def _handle_publish_artifact_google_doc(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "publish_artifact_google_doc")
    raw_user_id = str(current_user.get("id") or "").strip()
    try:
        owner_user_id = UUID(raw_user_id)
    except Exception as exc:
        raise CapabilityExecutionError("Invalid authenticated user id", status_code=401) from exc

    try:
        document = await publish_document_artifact_to_google_doc(
            db,
            business_profile_id=tenant_scope.business_profile_id,
            owner_user_id=owner_user_id,
            artifact_title=str(args.get("artifactTitle") or "").strip(),
            artifact_type=str(args.get("artifactType") or "").strip(),
            artifact_content=str(args.get("artifactContent") or ""),
            artifact_rendered_html=str(args.get("artifactRenderedHtml") or "").strip() or None,
            artifact_rendered_text=str(args.get("artifactRenderedText") or "").strip() or None,
        )
    except GoogleWorkspaceError as exc:
        raise CapabilityExecutionError(exc.message, status_code=exc.status_code) from exc

    return {
        "success": True,
        "data": {"document": document},
        "uiActions": [_toast("success", "Exported to Google Docs.")],
    }


async def _handle_publish_artifact_google_sheet(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "publish_artifact_google_sheet")
    raw_user_id = str(current_user.get("id") or "").strip()
    try:
        owner_user_id = UUID(raw_user_id)
    except Exception as exc:
        raise CapabilityExecutionError("Invalid authenticated user id", status_code=401) from exc

    try:
        spreadsheet = await publish_grid_artifact_to_google_sheet(
            db,
            business_profile_id=tenant_scope.business_profile_id,
            owner_user_id=owner_user_id,
            artifact_title=str(args.get("artifactTitle") or "").strip(),
            artifact_content=str(args.get("artifactContent") or ""),
        )
    except GoogleWorkspaceError as exc:
        raise CapabilityExecutionError(exc.message, status_code=exc.status_code) from exc

    return {
        "success": True,
        "data": {"spreadsheet": spreadsheet},
        "uiActions": [_toast("success", "Exported to Google Sheets.")],
    }


async def _handle_connect_integration(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    request: Request,
    authorized_scope: BusinessScope | None,
    invocation: CapabilityInvocation,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "connect_integration")
    provider = str(args.get("provider") or "").strip().lower()
    engineering_provider = _normalize_engineering_provider(provider)
    redirect_uri = str(args.get("redirectUri") or "").strip() or None
    response_payload: dict[str, Any]
    if provider in {"attio", "stripe"}:
        payload = finance_oauth_api.OAuthStartRequest(redirect_uri=redirect_uri)
        response = await finance_oauth_api.start_finance_oauth(
            business_profile_id=tenant_scope.business_profile_id,
            provider=provider,  # type: ignore[arg-type]
            request=request,
            payload=payload,
            x_business_profile_id=str(tenant_scope.business_profile_id),
            db=db,
            current_user=current_user,
        )
        response_payload = {
            "provider": provider,
            "authUrl": response.auth_url,
            "state": response.state,
        }
    elif provider in integrations_api.PROVIDER_DEFS:
        response = await integrations_api.initiate_connection(
            request=integrations_api.ConnectRequest(
                provider=provider,
                business_profile_id=tenant_scope.business_profile_id,
                redirect_uri=redirect_uri,
            ),
            req=request,
            db=db,
            current_user=current_user,
        )
        response_payload = {
            "provider": provider,
            "authUrl": response.auth_url,
            "connectionId": response.connection_id,
        }
    elif engineering_provider is not None:
        response = await engineering_oauth_api.start_oauth(
            business_profile_id=tenant_scope.business_profile_id,
            provider=engineering_provider,  # type: ignore[arg-type]
            request=request,
            x_business_profile_id=str(tenant_scope.business_profile_id),
            db=db,
            current_user=current_user,
        )
        provider = engineering_provider
        response_payload = {
            "provider": provider,
            "authUrl": response.auth_url,
            "state": response.state,
        }
    else:
        raise CapabilityExecutionError("Unsupported provider for connect_integration", status_code=422)
    auth_url = str(response_payload.get("authUrl") or "").strip()
    oauth_state = ""
    if auth_url:
        try:
            parsed_auth_url = urllib.parse.urlparse(auth_url)
            oauth_state = (
                urllib.parse.parse_qs(parsed_auth_url.query).get("state", [""])[0] or ""
            ).strip()
        except Exception:
            oauth_state = ""
    invocation_ui_state = dict(invocation.ui_state or {})
    invocation_ui_state.update(
        {
            "integrationProvider": provider,
            "businessProfileId": str(tenant_scope.business_profile_id),
        }
    )
    if oauth_state:
        invocation_ui_state["oauthState"] = oauth_state
    invocation.ui_state = _json_safe(invocation_ui_state)
    invocation.resume_token = invocation.resume_token or secrets.token_urlsafe(24)
    await db.flush()
    return {
        "success": True,
        "data": response_payload,
        "cards": [
            _integration_card(
                provider=provider,
                auth_url=str(response_payload.get("authUrl") or ""),
                resume_token=invocation.resume_token,
                business_profile_id=str(tenant_scope.business_profile_id),
                invocation_id=invocation.id,
            )
        ],
        "uiActions": [_toast("info", f"Continue {_integration_provider_label(provider)} OAuth to complete the connection.")],
    }


async def _handle_disconnect_integration(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    request: Request,
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "disconnect_integration")
    provider = str(args.get("provider") or "").strip().lower()
    integration_id = str(args.get("integrationId") or "").strip()
    if integration_id:
        try:
            integration_uuid = UUID(integration_id)
        except Exception as exc:
            raise CapabilityExecutionError("Invalid integrationId", status_code=422) from exc
        connection = await integrations_api.disconnect_integration(
            connection_id=integration_uuid,
            req=request,
            db=db,
            current_user=current_user,
        )
        payload = connection if isinstance(connection, dict) else {"status": "disconnected"}
        message = "Integration disconnected."
    elif provider in {"attio", "stripe"}:
        connection = await finance_oauth_api.disconnect_finance_oauth_connection(
            business_profile_id=tenant_scope.business_profile_id,
            provider=provider,  # type: ignore[arg-type]
            request=request,
            x_business_profile_id=str(tenant_scope.business_profile_id),
            db=db,
            current_user=current_user,
        )
        payload = connection.model_dump(by_alias=True) if hasattr(connection, "model_dump") else dict(connection)
        message = f"Disconnected {provider.title()}."
    elif provider in {"xero", "quickbooks", "free_agent", "truelayer"}:
        stmt = (
            select(IntegrationConnection)
            .where(
                IntegrationConnection.business_profile_id == tenant_scope.business_profile_id,
                IntegrationConnection.provider == provider,
                IntegrationConnection.status != ConnectionStatus.DISCONNECTED.value,
            )
            .order_by(desc(IntegrationConnection.connected_at), desc(IntegrationConnection.created_at))
            .limit(1)
        )
        result = await db.execute(stmt)
        live_connection = result.scalar_one_or_none()
        if live_connection is None:
            raise CapabilityExecutionError(f"No active {provider} connection exists to disconnect.", status_code=404)
        connection = await integrations_api.disconnect_integration(
            connection_id=live_connection.id,
            req=request,
            db=db,
            current_user=current_user,
        )
        payload = connection if isinstance(connection, dict) else {"status": "disconnected"}
        message = f"Disconnected {provider.title()}."
    elif provider in {"github_mcp", "linear_mcp", "notion_mcp", "github", "linear", "notion"}:
        engineering_provider = _normalize_engineering_provider(provider)
        if engineering_provider is None:
            raise CapabilityExecutionError("Unsupported provider for disconnect_integration", status_code=422)
        connection = await engineering_integrations_api.disconnect_engineering_integration(
            business_profile_id=tenant_scope.business_profile_id,
            provider=engineering_provider,  # type: ignore[arg-type]
            request=request,
            x_business_profile_id=str(tenant_scope.business_profile_id),
            db=db,
            current_user=current_user,
        )
        payload = connection.model_dump() if hasattr(connection, "model_dump") else dict(connection)
        message = f"Disconnected {_integration_provider_label(engineering_provider)}."
    else:
        raise CapabilityExecutionError("Unsupported provider for disconnect_integration", status_code=422)
    return {
        "success": True,
        "data": {"connection": payload},
        "uiActions": [_refresh("integrations", "setup"), _toast("success", message)],
    }


async def _handle_cancel_connect_integration(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
    current_user: dict[str, Any],
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "cancel_connect_integration")
    provider = str(args.get("provider") or "").strip().lower()
    if not provider:
        raise CapabilityExecutionError("provider is required", status_code=422)

    stmt = (
        select(CapabilityInvocation)
        .where(
            CapabilityInvocation.capability_key == "connect_integration",
            CapabilityInvocation.status.in_(("pending", "running", "pending_confirmation")),
            CapabilityInvocation.scope["businessProfileId"].astext == str(tenant_scope.business_profile_id),
            CapabilityInvocation.args["provider"].astext == provider,
        )
        .order_by(desc(CapabilityInvocation.created_at))
    )
    result = await db.execute(stmt)
    active_invocations = result.scalars().all()
    if not active_invocations:
        raise CapabilityExecutionError(f"No pending {provider} connection flow exists to cancel.", status_code=404)

    cancelled_count = 0
    for pending_invocation in active_invocations:
        pending_invocation.status = "dismissed"
        pending_invocation.completed_at = datetime.utcnow()
        pending_invocation.error = None
        payload = dict(pending_invocation.result or {}) if isinstance(pending_invocation.result, dict) else {"success": True}
        payload["cards"] = _update_result_card_status(payload.get("cards"), next_status="dismissed")
        payload["success"] = True
        payload.setdefault("data", {})
        pending_invocation.result = _json_safe(payload)
        cancelled_count += 1

    return {
        "success": True,
        "data": {"cancelled": {"provider": provider, "count": cancelled_count}},
        "uiActions": [
            _refresh("integrations", "setup"),
            _toast("success", f"Cancelled pending {provider.title()} connection flow."),
        ],
    }


async def _handle_resync_integration(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    request: Request,
    **_: Any,
) -> dict[str, Any]:
    integration_id = str(args.get("integrationId") or "").strip()
    if not integration_id:
        raise CapabilityExecutionError("integrationId is required", status_code=422)
    try:
        integration_uuid = UUID(integration_id)
    except Exception as exc:
        raise CapabilityExecutionError("Invalid integrationId", status_code=422) from exc
    result = await integrations_api.trigger_resync(
        connection_id=integration_uuid,
        req=request,
        db=db,
        current_user=current_user,
        request=integrations_api.ResyncRequest(
            month=str(args.get("month") or "").strip() or None,
            sync_types=[str(item).strip() for item in (args.get("syncTypes") or []) if str(item).strip()] or None,
        ),
    )
    payload = result if isinstance(result, dict) else {"success": True}
    return {
        "success": True,
        "data": {"result": payload},
        "uiActions": [_refresh("integrations", "tasks"), _toast("success", "Integration sync queued.")],
    }


async def _handle_update_integration_settings(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    request: Request,
    **_: Any,
) -> dict[str, Any]:
    integration_id = str(args.get("integrationId") or "").strip()
    if not integration_id:
        raise CapabilityExecutionError("integrationId is required", status_code=422)
    try:
        integration_uuid = UUID(integration_id)
    except Exception as exc:
        raise CapabilityExecutionError("Invalid integrationId", status_code=422) from exc
    connection = await integrations_api.update_integration(
        connection_id=integration_uuid,
        payload=integrations_api.UpdateIntegrationRequest(
            sync_frequency=str(args.get("syncFrequency") or "").strip() or None,
        ),
        req=request,
        db=db,
        current_user=current_user,
    )
    payload = connection.model_dump(by_alias=True) if hasattr(connection, "model_dump") else dict(connection)
    return {
        "success": True,
        "data": {"connection": payload},
        "uiActions": [_refresh("integrations"), _toast("success", "Integration settings updated.")],
    }


async def _handle_renew_integration_consent(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    invocation: CapabilityInvocation,
    **_: Any,
) -> dict[str, Any]:
    integration_id = str(args.get("integrationId") or "").strip()
    if not integration_id:
        raise CapabilityExecutionError("integrationId is required", status_code=422)
    try:
        integration_uuid = UUID(integration_id)
    except Exception as exc:
        raise CapabilityExecutionError("Invalid integrationId", status_code=422) from exc
    response = await integrations_api.extend_truelayer_connection(
        connection_id=integration_uuid,
        request=integrations_api.TrueLayerExtendRequest(
            redirect_uri=str(args.get("redirectUri") or "").strip() or None,
            consent_confirmed=bool(args.get("consentConfirmed", True)),
        ),
        db=db,
        current_user=current_user,
    )
    payload = response.model_dump() if hasattr(response, "model_dump") else {
        "status": getattr(response, "status", None),
        "connection_id": getattr(response, "connection_id", None),
        "auth_url": getattr(response, "auth_url", None),
    }
    ui_actions = [_refresh("integrations")]
    cards: list[dict[str, Any]] = []
    auth_url = str(payload.get("auth_url") or "").strip()
    if auth_url:
        invocation.resume_token = invocation.resume_token or secrets.token_urlsafe(24)
        cards.append(
            _integration_card(
                provider="truelayer",
                auth_url=auth_url,
                resume_token=invocation.resume_token,
                business_profile_id=str(invocation.scope.get("businessProfileId") or "").strip() or None,
                invocation_id=invocation.id,
            )
        )
        ui_actions.append(_toast("info", "Continue TrueLayer OAuth to renew consent."))
    else:
        ui_actions.append(_toast("success", "Bank consent renewed."))
    return {
        "success": True,
        "data": {
            "status": payload.get("status"),
            "connectionId": payload.get("connection_id"),
            "authUrl": payload.get("auth_url"),
        },
        "cards": cards,
        "uiActions": ui_actions,
    }


async def _handle_connect_mail_oauth(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    request: Request,
    invocation: CapabilityInvocation,
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "connect_mail_oauth")
    provider = str(args.get("provider") or "").strip().lower()
    payload = {
        "business_profile_id": str(tenant_scope.business_profile_id),
        "referrer_url": str(args.get("referrerUrl") or "").strip() or None,
    }
    if provider == "gmail":
        response = await tool_mail_api.gmail_authorize_url(
            payload=payload,
            request=request,
            x_business_profile_id=str(tenant_scope.business_profile_id),
            db=db,
            current_user=current_user,
        )
    elif provider == "outlook":
        response = await tool_mail_api.outlook_authorize_url(
            payload=payload,
            request=request,
            x_business_profile_id=str(tenant_scope.business_profile_id),
            db=db,
            current_user=current_user,
        )
    else:
        raise CapabilityExecutionError("provider must be gmail or outlook", status_code=422)
    auth_url = str(response.get("authorization_url") or response.get("auth_url") or "").strip()
    if not auth_url:
        raise CapabilityExecutionError(f"No auth URL returned for {provider}", status_code=502)
    invocation.resume_token = invocation.resume_token or secrets.token_urlsafe(24)
    await db.flush()
    return {
        "success": True,
        "data": {"provider": provider, "authUrl": auth_url},
        "cards": [
            _integration_card(
                provider=provider,
                auth_url=auth_url,
                resume_token=invocation.resume_token,
                business_profile_id=str(tenant_scope.business_profile_id),
                invocation_id=invocation.id,
            )
        ],
        "uiActions": [_toast("info", f"Continue {provider.title()} OAuth to complete the connection.")],
    }


async def _handle_disconnect_mail_oauth(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    request: Request,
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "disconnect_mail_oauth")
    provider = str(args.get("provider") or "").strip().lower()
    result = await tool_mail_api.oauth_disconnect(
        provider=provider,
        payload={"business_profile_id": str(tenant_scope.business_profile_id)},
        request=request,
        x_business_profile_id=str(tenant_scope.business_profile_id),
        db=db,
        current_user=current_user,
    )
    return {
        "success": True,
        "data": {"result": result},
        "uiActions": [_refresh("integrations"), _toast("success", f"Disconnected {provider.title()}.")],
    }


async def _handle_create_business_profile(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    **_: Any,
) -> dict[str, Any]:
    payload = business_profiles_api.BusinessProfileCreate(
        name=str(args.get("name") or "").strip(),
        industry=str(args.get("industry") or "").strip() or None,
        metadata=args.get("metadata") if isinstance(args.get("metadata"), dict) else {},
    )
    profile = await business_profiles_api.create_business_profile(
        profile=payload,
        db=db,
        current_user=current_user,
    )
    profile_dict = profile.model_dump(by_alias=True) if hasattr(profile, "model_dump") else dict(profile)
    profile_metadata = profile_dict.get("metadata") if isinstance(profile_dict.get("metadata"), dict) else {}
    include_card = bool(args.get("returnCard"))
    return {
        "success": True,
        "data": {"businessProfile": profile_dict},
        "cards": (
            [
                _business_profile_confirm_card(
                    invocation_id=UUID(str(args.get("returnCardInvocationId") or uuid4())),
                    profile_id=str(profile_dict.get("id") or "").strip() or None,
                    name=str(profile_dict.get("name") or "").strip(),
                    industry=str(profile_dict.get("industry") or "").strip() or None,
                    metadata=profile_metadata,
                    completed=True,
                )
            ]
            if include_card
            else [
                {
                    "cardId": f"business-profile:{profile_dict.get('id')}",
                    "type": "business_profile_confirm",
                    "status": "complete",
                    "title": "Business profile created",
                    "payload": profile_dict,
                    "resumeToken": profile_dict.get("id"),
                    "requiresConfirmation": False,
                }
            ]
        ),
        "uiActions": [_refresh("business_profiles", "setup"), _toast("success", "Draft business profile created.")],
    }


async def _handle_get_business_profile_confirmation_card(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    scope: dict[str, Any],
    invocation: CapabilityInvocation,
    **_: Any,
) -> dict[str, Any]:
    target_profile_id = str(args.get("profileId") or scope.get("businessProfileId") or "").strip()

    if target_profile_id:
        profile = await business_profiles_api.get_business_profile(
            profile_id=target_profile_id,
            db=db,
            current_user=current_user,
        )
        if hasattr(profile, "model_dump"):
            try:
                profile_dict = profile.model_dump(by_alias=True)
            except TypeError:
                profile_dict = profile.model_dump()
        else:
            profile_dict = dict(profile)
    else:
        profile_dict = {
            "id": None,
            "name": "",
            "industry": None,
            "metadata": {
                "setup_draft": True,
                "onboarding_status": "draft",
            },
        }

    profile_metadata = profile_dict.get("metadata") if isinstance(profile_dict.get("metadata"), dict) else {}
    completed = not (
        profile_metadata.get("setup_draft") is True
        or str(profile_metadata.get("onboarding_status") or "").strip().lower() == "draft"
    )
    return {
        "success": True,
        "data": {"businessProfile": profile_dict},
        "cards": [
            _business_profile_confirm_card(
                invocation_id=invocation.id,
                profile_id=str(profile_dict.get("id") or "").strip() or None,
                name=str(profile_dict.get("name") or "").strip(),
                industry=str(profile_dict.get("industry") or "").strip() or None,
                metadata=profile_metadata,
                completed=completed,
                force_editable=True,
            )
        ],
    }


async def _handle_update_business_profile(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    scope: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    target_profile_id = str(args.get("profileId") or scope.get("businessProfileId") or "").strip()
    if not target_profile_id:
        raise CapabilityExecutionError("profileId is required", status_code=422)
    tenant_scope = _require_authorized_scope(authorized_scope, "update_business_profile")
    if str(tenant_scope.business_profile_id) != target_profile_id:
        raise CapabilityExecutionError("profileId does not match authorized business scope", status_code=403)

    payload = business_profiles_api.BusinessProfileUpdate(
        name=str(args.get("name") or "").strip() or None,
        industry=str(args.get("industry") or "").strip() or None,
        metadata=args.get("metadata") if isinstance(args.get("metadata"), dict) else None,
        vendor_patterns=args.get("vendorPatterns") if isinstance(args.get("vendorPatterns"), dict) else None,
        approval_workflows=args.get("approvalWorkflows") if isinstance(args.get("approvalWorkflows"), dict) else None,
    )
    profile = await business_profiles_api.update_business_profile(
        profile_id=target_profile_id,
        profile_update=payload,
        db=db,
        current_user=current_user,
    )
    profile_dict = profile.model_dump(by_alias=True) if hasattr(profile, "model_dump") else dict(profile)
    profile_metadata = profile_dict.get("metadata") if isinstance(profile_dict.get("metadata"), dict) else {}
    include_card = bool(args.get("returnCard"))
    return {
        "success": True,
        "data": {"businessProfile": profile_dict},
        "cards": (
            [
                _business_profile_confirm_card(
                    invocation_id=UUID(str(args.get("returnCardInvocationId") or uuid4())),
                    profile_id=str(profile_dict.get("id") or "").strip() or None,
                    name=str(profile_dict.get("name") or "").strip(),
                    industry=str(profile_dict.get("industry") or "").strip() or None,
                    metadata=profile_metadata,
                    completed=True,
                )
            ]
            if include_card
            else []
        ),
        "uiActions": [_refresh("business_profiles", "setup"), _toast("success", "Business profile updated.")],
    }


async def _handle_select_plan(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    invocation: CapabilityInvocation,
    **_: Any,
) -> dict[str, Any]:
    product_id = str(args.get("productId") or "").strip()
    if not product_id:
        raise CapabilityExecutionError("productId is required", status_code=422)
    business_profile_id = str(invocation.scope.get("businessProfileId") or "").strip() or None
    if not business_profile_id:
        raise CapabilityExecutionError("businessProfileId is required for select_plan", status_code=400)
    checkout = bool(args.get("checkout"))
    option_payload = [
        billing_api.BillingOption(
            feature_id=str(item.get("feature_id") or "").strip(),
            quantity=max(1, int(item.get("quantity") or 1)),
        )
        for item in (args.get("options") or [])
        if isinstance(item, dict) and str(item.get("feature_id") or "").strip()
    ]
    if checkout:
        response = await billing_api.billing_checkout(
            payload=billing_api.BillingCheckoutRequest(
                product_id=product_id,
                product_ids=[str(item).strip() for item in (args.get("productIds") or []) if str(item).strip()],
                success_url=str(args.get("successUrl") or "").strip() or None,
                options=option_payload,
                business_profile_id=business_profile_id,
            ),
            current_user=current_user,
            db=db,
        )
    else:
        response = await billing_api.billing_attach(
            payload=billing_api.BillingAttachRequest(
                product_id=product_id,
                product_ids=[str(item).strip() for item in (args.get("productIds") or []) if str(item).strip()],
                options=option_payload,
                business_profile_id=business_profile_id,
            ),
            current_user=current_user,
            db=db,
        )
    payload = response.model_dump() if hasattr(response, "model_dump") else {"url": getattr(response, "url", None), "data": getattr(response, "data", {})}
    return {
        "success": True,
        "data": payload,
        "cards": [
            _plan_card(
                product_id=product_id,
                url=str(payload.get("url") or "").strip() or None,
                invocation_id=invocation.id,
                requires_confirmation=False,
            )
        ],
        "uiActions": [_toast("success", "Billing step started.")],
    }


async def _handle_cancel_plan(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    invocation: CapabilityInvocation,
    **_: Any,
) -> dict[str, Any]:
    product_id = str(args.get("productId") or "").strip()
    if not product_id:
        raise CapabilityExecutionError("productId is required", status_code=422)
    business_profile_id = str(invocation.scope.get("businessProfileId") or "").strip() or None
    if not business_profile_id:
        raise CapabilityExecutionError("businessProfileId is required for cancel_plan", status_code=400)
    response = await billing_api.billing_cancel(
        payload=billing_api.BillingCancelRequest(
            product_id=product_id,
            cancel_immediately=bool(args.get("cancelImmediately")),
            business_profile_id=business_profile_id,
        ),
        current_user=current_user,
        db=db,
    )
    payload = response.model_dump() if hasattr(response, "model_dump") else {"url": getattr(response, "url", None), "data": getattr(response, "data", {})}
    return {
        "success": True,
        "data": payload,
        "uiActions": [_refresh("billing", "setup"), _toast("success", "Billing cancellation updated.")],
    }


async def _handle_open_billing_portal(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    invocation: CapabilityInvocation,
    **_: Any,
) -> dict[str, Any]:
    business_profile_id = str(invocation.scope.get("businessProfileId") or "").strip() or None
    if not business_profile_id:
        raise CapabilityExecutionError("businessProfileId is required for open_billing_portal", status_code=400)
    response = await billing_api.open_billing_portal(
        payload=billing_api.BillingPortalRequest(
            return_url=str(args.get("returnUrl") or "").strip() or None,
            business_profile_id=business_profile_id,
        ),
        current_user=current_user,
        db=db,
    )
    payload = response.model_dump() if hasattr(response, "model_dump") else {"customer_id": getattr(response, "customer_id", None), "url": getattr(response, "url", None)}
    return {
        "success": True,
        "data": {"customerId": payload.get("customer_id"), "url": payload.get("url")},
        "uiActions": [_toast("success", "Billing portal ready.")],
    }


async def _handle_set_default_ops_domain(
    *,
    args: dict[str, Any],
    current_user: dict[str, Any],
    **_: Any,
) -> dict[str, Any]:
    default_workspace = normalize_ops_workspace(
        args.get("defaultOpsWorkspace")
        or args.get("defaultOpsDomain")
        or args.get("default_ops_workspace")
        or args.get("default_ops_domain")
    )
    if not default_workspace:
        raise CapabilityExecutionError("defaultOpsWorkspace must be finance, growth, engineering, or legal", status_code=422)
    default_workspace, _ = resolve_ops_workspace_payload(default_workspace, default=default_workspace)

    auth_service = AuthService()
    admin = getattr(getattr(auth_service.supabase, "auth", None), "admin", None)
    update_fn = getattr(admin, "update_user_by_id", None)
    if callable(update_fn):
        raw_user_id = str(current_user.get("id") or "").strip()
        metadata = {
            "default_ops_workspace": default_workspace,
            "stimulir_default_ops_workspace": default_workspace,
            "default_ops_domain": default_workspace,
            "stimulir_default_ops_domain": default_workspace,
        }
        try:
            update_fn(raw_user_id, {"user_metadata": metadata})
        except TypeError:
            update_fn(raw_user_id, {"data": metadata})
        except Exception as exc:
            raise CapabilityExecutionError(f"Failed to persist default ops workspace: {exc}", status_code=502) from exc

    return {
        "success": True,
        "data": {"defaultOpsWorkspace": default_workspace, "defaultOpsDomain": default_workspace},
        "cards": [
            {
                "cardId": f"default-workspace:{default_workspace}",
                "type": "domain_preferences",
                "status": "complete",
                "title": "Default workspace updated",
                "payload": {"defaultOpsWorkspace": default_workspace, "defaultOpsDomain": default_workspace},
                "resumeToken": default_workspace,
                "requiresConfirmation": False,
            }
        ],
        "uiActions": [_toast("success", "Default workspace saved.")],
    }


async def _persist_user_metadata(current_user: dict[str, Any], metadata: dict[str, Any]) -> None:
    auth_service = AuthService()
    admin = getattr(getattr(auth_service.supabase, "auth", None), "admin", None)
    update_fn = getattr(admin, "update_user_by_id", None)
    if not callable(update_fn):
        return
    raw_user_id = str(current_user.get("id") or "").strip()
    if not raw_user_id:
        return
    try:
        update_fn(raw_user_id, {"user_metadata": metadata})
    except TypeError:
        update_fn(raw_user_id, {"data": metadata})


async def _handle_set_onboarding_goal(
    *,
    args: dict[str, Any],
    current_user: dict[str, Any],
    invocation: CapabilityInvocation,
    **_: Any,
) -> dict[str, Any]:
    goal = str(args.get("goal") or "").strip().lower()
    if not goal:
        raise CapabilityExecutionError("goal is required", status_code=422)
    await _persist_user_metadata(current_user, {
        "onboarding_goal": goal,
        "stimulir_onboarding_goal": goal,
        "stimulir_onboarding_stage": "goal_selected",
    })
    return {
        "success": True,
        "data": {"goal": goal},
        "cards": [_onboarding_goal_card(goal=goal, invocation_id=invocation.id)],
        "uiActions": [_toast("success", "Onboarding goal saved.")],
    }


async def _handle_get_first_task_launcher(
    *,
    args: dict[str, Any],
    invocation: CapabilityInvocation,
    **_: Any,
) -> dict[str, Any]:
    goal = str(args.get("goal") or "").strip().lower() or None
    suggestions = [
        {"label": "Show unpaid invoices", "prompt": "Show me unpaid invoices for this workspace", "description": "Find what needs chasing first."},
        {"label": "Draft a chase email", "prompt": "Draft a message to chase my latest unpaid invoice", "description": "Create a ready-to-send follow-up."},
        {"label": "Summarize cash position", "prompt": "Summarize my current cash position", "description": "Get a quick finance snapshot."},
    ]
    if goal == "reporting_insights":
        suggestions = [
            {"label": "Summarize cash position", "prompt": "Summarize my current cash position", "description": "Get a concise cash outlook."},
            {"label": "Build a reporting summary", "prompt": "Build a reporting summary for this workspace", "description": "See the main drivers this month."},
            {"label": "Show unpaid invoices", "prompt": "Show me unpaid invoices for this workspace", "description": "Check what is still outstanding."},
        ]
    return {
        "success": True,
        "data": {"suggestions": suggestions},
        "cards": [_first_task_launcher_card(goal=goal, suggestions=suggestions, invocation_id=invocation.id)],
    }


async def _handle_get_subscription_nudge(
    *,
    args: dict[str, Any],
    invocation: CapabilityInvocation,
    **_: Any,
) -> dict[str, Any]:
    tier = str(args.get("tier") or "free").strip().lower() or "free"
    usage_remaining = int(args.get("usageRemaining") or 0)
    limit_reached = bool(args.get("limitReached"))
    if limit_reached:
        title = "Free limit reached"
        description = "You’ve reached the current free usage limit. Upgrade to keep onboarding momentum and continue running workflows."
    elif usage_remaining > 0 and usage_remaining <= 20:
        title = "Free usage running low"
        description = f"You have about {usage_remaining} credits left. Upgrade when you want more room for live workflows."
    else:
        title = "Free tier active"
        description = "You’re on Free. Use this workspace to reach first value, then upgrade when you need more automation or capacity."
    return {
        "success": True,
        "data": {"tier": tier, "usageRemaining": usage_remaining, "limitReached": limit_reached},
        "cards": [_subscription_nudge_card(tier=tier, title=title, description=description, invocation_id=invocation.id, limit_reached=limit_reached)],
    }


async def _handle_navigate_to_task(
    *,
    scope: dict[str, Any],
    args: dict[str, Any],
    **_: Any,
) -> dict[str, Any]:
    task_id = str(args.get("taskId") or "").strip()
    if not task_id:
        raise CapabilityExecutionError("taskId is required", status_code=422)
    path = _build_chat_path(scope, task_id=task_id)
    return {"success": True, "data": {"path": path}, "uiActions": [_navigate(path)]}


async def _handle_navigate_to_govern_view(
    *,
    scope: dict[str, Any],
    args: dict[str, Any],
    **_: Any,
) -> dict[str, Any]:
    view = str(args.get("view") or "swipe").strip().lower()
    if view not in {"swipe", "list", "board"}:
        raise CapabilityExecutionError("view must be swipe, list, or board", status_code=422)
    path = _build_govern_path(scope, view)
    return {"success": True, "data": {"path": path}, "uiActions": [_navigate(path)]}


async def _handle_set_scope(
    *,
    args: dict[str, Any],
    **_: Any,
) -> dict[str, Any]:
    scope_update = args.get("scope") if isinstance(args.get("scope"), dict) else {}
    return {"success": True, "data": {"scope": scope_update}}


async def _handle_execute_action_proposal(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    scope: dict[str, Any],
    current_user: dict[str, Any],
    request: Request,
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    action = args.get("action")
    if not isinstance(action, dict):
        raise CapabilityExecutionError("action payload is required", status_code=422)

    action_type = str(action.get("action_type") or "").strip()
    if not action_type:
        raise CapabilityExecutionError("action.action_type is required", status_code=422)

    if action_type.startswith("notion_"):
        tenant_scope = _require_authorized_scope(authorized_scope, "execute_action_proposal")
        proposal = notion_tools_api.ActionProposal(
            action_type=action_type,
            title=str(action.get("title") or "Notion action").strip(),
            description=str(action.get("description") or "").strip(),
            payload=action.get("payload") if isinstance(action.get("payload"), dict) else {},
            confidence=float(action.get("confidence") or 0.7),
            reasoning=str(action.get("reasoning") or "").strip(),
        )
        response = await notion_tools_api.execute_action(
            notion_tools_api.ExecuteIn(
                business_profile_id=tenant_scope.business_profile_id,
                confirmed=True,
                proposal=proposal,
            ),
            db=db,
            current_user=current_user,
        )
        result = response.model_dump() if hasattr(response, "model_dump") else dict(response)
        return {
            "success": bool(result.get("success")),
            "data": {"message": result.get("message"), "result": result},
            "uiActions": [_refresh("chat", "artifacts")],
        }

    if action_type == "attio_create_task":
        tenant_scope = _require_authorized_scope(authorized_scope, "execute_action_proposal")
        payload = action.get("payload") if isinstance(action.get("payload"), dict) else {}
        payload = {**payload, "business_profile_id": str(tenant_scope.business_profile_id)}
        response = await finance_chat_api.execute_finance_action_proposal(
            db=db,
            current_user=current_user,
            action=finance_chat_api.ActionProposal(
                action_type=action_type,
                title=str(action.get("title") or "Finance action").strip(),
                description=str(action.get("description") or "").strip(),
                target_type=str(action.get("target_type") or "").strip() or None,
                target_id=str(action.get("target_id") or "").strip() or None,
                payload=payload,
                confidence=float(action.get("confidence") or 0.8),
                reasoning=str(action.get("reasoning") or "").strip(),
            ),
            business_profile_id=tenant_scope.business_profile_id,
            source="capability_gateway",
        )
        result = response.model_dump() if hasattr(response, "model_dump") else dict(response)
        return {
            "success": bool(result.get("success")),
            "data": {"message": result.get("message"), "result": result.get("result")},
            "uiActions": [_refresh("chat", "artifacts")],
        }

    response = await growth_api.execute_growth_action_proposal(
        db=db,
        current_user=current_user,
        action=growth_api.ActionProposal(
            action_type=action_type,
            title=str(action.get("title") or "Action").strip(),
            description=str(action.get("description") or "").strip(),
            target_type=str(action.get("target_type") or "").strip() or None,
            target_id=str(action.get("target_id") or "").strip() or None,
            payload=action.get("payload") if isinstance(action.get("payload"), dict) else {},
            confidence=float(action.get("confidence") or 0.8),
            reasoning=str(action.get("reasoning") or "").strip(),
        ),
        source="capability_gateway",
    )
    result = response.model_dump() if hasattr(response, "model_dump") else dict(response)
    return {
        "success": bool(result.get("success")),
        "data": {"message": result.get("message"), "result": result.get("result")},
        "uiActions": [_refresh("chat", "artifacts")],
    }


async def _handle_run_growth_radar(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    scope: dict[str, Any],
    invocation: "CapabilityInvocation | None" = None,
    **_: Any,
) -> dict[str, Any]:
    if not _current_user_is_superadmin(current_user):
        raise CapabilityExecutionError("Growth radar run requires superadmin access", status_code=403)
    business_profile_id = _scope_business_profile_uuid(scope)
    result = await growth_api.run_demand_radar(
        request=growth_api.RadarRunRequest(
            topic_ids=[UUID(str(item)) for item in (args.get("topicIds") or []) if str(item).strip()],
            platforms=[str(item).strip() for item in (args.get("platforms") or []) if str(item).strip()],
            business_profile_id=business_profile_id,
        ),
        db=db,
        current_user=current_user,
    )
    task_ids = [str(item).strip() for item in (result.get("task_ids") or []) if str(item).strip()]
    task_count = int(result.get("task_count") or len(task_ids) or 0)
    invocation_id = str(invocation.id) if invocation else ""
    return {
        "success": True,
        "data": {"result": result},
        "cards": [
            _growth_worker_dispatch_card(
                invocation_id=invocation_id,
                card_id=f"growth-radar:{invocation_id or 'pending'}",
                title="Demand Radar dispatched",
                description=(
                    str(result.get("message") or "").strip()
                    or f"Queued {task_count} growth radar task(s) to gather fresh market evidence."
                ),
                worker_type="Demand Radar",
                task_id=task_ids[0] if task_ids else None,
            )
        ],
        "uiActions": [_refresh("growth", "tasks"), _toast("success", str(result.get("message") or "Growth radar queued."))],
    }


async def _handle_run_growth_radar_search(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    scope: dict[str, Any],
    invocation: "CapabilityInvocation | None" = None,
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    if not _current_user_is_superadmin(current_user):
        raise CapabilityExecutionError("Ad hoc growth radar search requires superadmin access", status_code=403)
    tenant_scope = _require_authorized_scope(authorized_scope, "run_growth_radar_search")
    request_payload = growth_api.PlatformSearchRequest(
        platform=str(args.get("platform") or "").strip().lower(),
        keywords=[str(item).strip() for item in (args.get("keywords") or []) if str(item).strip()],
        subreddits=[str(item).strip() for item in (args.get("subreddits") or []) if str(item).strip()] or None,
        hashtags=[str(item).strip() for item in (args.get("hashtags") or []) if str(item).strip()] or None,
        publications=[str(item).strip() for item in (args.get("publications") or []) if str(item).strip()] or None,
        substack_publications=[
            str(item).strip() for item in (args.get("substackPublications") or args.get("substack_publications") or []) if str(item).strip()
        ]
        or None,
        linkedin_keywords=[
            str(item).strip() for item in (args.get("linkedinKeywords") or args.get("linkedin_keywords") or []) if str(item).strip()
        ]
        or None,
        lookback_window=str(args.get("lookbackWindow") or args.get("lookback_window") or "").strip() or None,
        use_auth=bool(args.get("useAuth") or args.get("use_auth")),
        max_results=int(args.get("maxResults") or args.get("max_results") or 10),
        exa_max_results=int(args.get("exaMaxResults") or args.get("exa_max_results") or 0) or None,
    )
    queue_result = await growth_api.queue_platform_search_request(
        request=request_payload,
        business_profile_id=tenant_scope.business_profile_id,
    )
    invocation_id = str(invocation.id) if invocation else ""
    task_ids = [str(item).strip() for item in (queue_result.get("task_ids") or []) if str(item).strip()]
    task_count = int(queue_result.get("task_count") or len(task_ids) or 0)
    platform = str(queue_result.get("platform") or request_payload.platform or "").replace("_", " ").strip().title()
    keywords = ", ".join(queue_result.get("keywords") or request_payload.keywords or [])
    return {
        "success": True,
        "data": {"result": queue_result},
        "cards": [
            _growth_worker_dispatch_card(
                invocation_id=invocation_id,
                card_id=f"growth-radar-search:{invocation_id or 'pending'}",
                title="Ad hoc radar search dispatched",
                description=(
                    str(queue_result.get("message") or "").strip()
                    or f"Queued {task_count} ad hoc radar task(s) for {platform or 'market'} discovery."
                ),
                worker_type="Demand Radar",
                task_id=task_ids[0] if task_ids else None,
            )
        ],
        "uiActions": [
            _refresh("growth", "tasks", "signals"),
            _toast(
                "success",
                str(queue_result.get("message") or "")
                or (
                    f"Queued ad hoc radar search for {platform or 'the market'}"
                    + (f" ({keywords})." if keywords else ".")
                ),
            ),
        ],
    }


def _collect_growth_worker_task_ids_from_args(args: dict[str, Any]) -> list[str]:
    task_ids: list[str] = []

    def _add(value: Any) -> None:
        if isinstance(value, (list, tuple, set)):
            for item in value:
                _add(item)
            return
        text = str(value or "").strip()
        if not text:
            return
        try:
            task_ids.append(str(UUID(text)))
        except Exception:
            return

    for key in ("taskId", "task_id", "taskIds", "task_ids"):
        _add(args.get(key))

    verified_handoffs = args.get("_choreo_verified_handoffs")
    if isinstance(verified_handoffs, list):
        for handoff in verified_handoffs:
            if not isinstance(handoff, dict):
                continue
            evidence = handoff.get("evidence") if isinstance(handoff.get("evidence"), dict) else {}
            for key in ("taskId", "task_id", "taskIds", "task_ids"):
                _add(evidence.get(key))
            cards = evidence.get("cards")
            if isinstance(cards, list):
                for card in cards:
                    if not isinstance(card, dict):
                        continue
                    payload = card.get("payload") if isinstance(card.get("payload"), dict) else {}
                    _add(payload.get("taskId") or payload.get("task_id"))

    deduped: list[str] = []
    seen: set[str] = set()
    for task_id in task_ids:
        if task_id in seen:
            continue
        seen.add(task_id)
        deduped.append(task_id)
    return deduped


async def _growth_worker_runtime_card_for_task(
    *,
    db: AsyncSession,
    task: GrowthWorkerTask,
    business_profile_id: UUID,
) -> dict[str, Any]:
    if await growth_api._mark_stale_growth_worker_task_if_needed(db, task):  # noqa: SLF001 - internal Choreo bridge.
        await db.commit()

    signal_models: list[DemandSignal] = []
    experiment: GrowthExperiment | None = None
    artifact: GrowthArtifact | None = None
    if str(task.status or "").strip().lower() == GrowthTaskStatus.COMPLETED.value:
        result_payload = dict(task.result or {})
        if task.task_type == GrowthTaskType.ADHOC_RADAR_SEARCH.value:
            signal_ids: list[UUID] = []
            for raw_id in result_payload.get("signal_ids") or []:
                try:
                    signal_ids.append(UUID(str(raw_id)))
                except Exception:
                    continue
            if signal_ids:
                signal_result = await db.execute(
                    select(DemandSignal).where(
                        DemandSignal.id.in_(signal_ids),
                        DemandSignal.business_profile_id == business_profile_id,
                    )
                )
                signal_models = list(signal_result.scalars().all())
        elif task.task_type == GrowthTaskType.EXPERIMENT_RUN.value and task.experiment_id:
            experiment_result = await db.execute(
                select(GrowthExperiment).where(
                    GrowthExperiment.id == task.experiment_id,
                    GrowthExperiment.business_profile_id == business_profile_id,
                )
            )
            experiment = experiment_result.scalar_one_or_none()
        elif task.task_type in {GrowthTaskType.ARTIFACT_GENERATION.value, GrowthTaskType.COMPANY_RESEARCH.value} and task.artifact_id:
            artifact_result = await db.execute(
                select(GrowthArtifact).where(
                    GrowthArtifact.id == task.artifact_id,
                    GrowthArtifact.business_profile_id == business_profile_id,
                )
            )
            artifact = artifact_result.scalar_one_or_none()

    return growth_api._growth_worker_runtime_card(  # noqa: SLF001 - shared card builder used by Choreo bridge.
        task,
        signal_models=signal_models,
        experiment=experiment,
        artifact=artifact,
    )


async def _handle_await_growth_worker_task(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "await_growth_worker_task")
    task_ids = _collect_growth_worker_task_ids_from_args(args)
    if not task_ids:
        return {
            "success": False,
            "error": "Growth worker dispatch did not expose a task id to await",
            "errorCode": "growth_worker_task_id_missing",
        }

    raw_timeout = args.get("waitTimeoutSeconds") or args.get("wait_timeout_seconds") or 300
    try:
        timeout_seconds = max(5, min(int(raw_timeout), 900))
    except (TypeError, ValueError):
        timeout_seconds = 300
    deadline = asyncio.get_running_loop().time() + float(timeout_seconds)
    poll_interval_seconds = 2.0
    terminal_statuses = {
        GrowthTaskStatus.COMPLETED.value,
        GrowthTaskStatus.FAILED.value,
        GrowthTaskStatus.CANCELLED.value,
    }

    tasks: list[GrowthWorkerTask] = []
    while True:
        task_uuids = [UUID(task_id) for task_id in task_ids]
        result = await db.execute(
            select(GrowthWorkerTask).where(
                GrowthWorkerTask.id.in_(task_uuids),
                GrowthWorkerTask.business_profile_id == tenant_scope.business_profile_id,
            ).execution_options(populate_existing=True)
        )
        tasks = list(result.scalars().all())
        if len(tasks) != len(task_ids):
            found = {str(task.id) for task in tasks}
            missing = [task_id for task_id in task_ids if task_id not in found]
            return {
                "success": False,
                "error": f"Growth worker task not found: {', '.join(missing)}",
                "errorCode": "growth_worker_task_not_found",
            }

        for task in tasks:
            if await growth_api._mark_stale_growth_worker_task_if_needed(db, task):  # noqa: SLF001
                await db.commit()

        statuses = [str(task.status or "").strip().lower() for task in tasks]
        if all(status in terminal_statuses for status in statuses):
            break
        if asyncio.get_running_loop().time() >= deadline:
            return {
                "success": False,
                "error": f"Timed out waiting for Growth worker task(s): {', '.join(task_ids)}",
                "errorCode": "growth_worker_wait_timeout",
            }
        await asyncio.sleep(poll_interval_seconds)

    cards = [
        await _growth_worker_runtime_card_for_task(
            db=db,
            task=task,
            business_profile_id=tenant_scope.business_profile_id,
        )
        for task in tasks
    ]
    failed_tasks = [
        task
        for task in tasks
        if str(task.status or "").strip().lower() != GrowthTaskStatus.COMPLETED.value
    ]
    if failed_tasks:
        from app.services.choreo_orchestrate import diagnose_for_evidence

        # Surface the failed tasks' evidence to the verifier diagnosis
        # so the runner's retry-hint loop sees a structured
        # ``extapp_failed`` reason instead of a free-form error string.
        worker_evidence = {
            "evidence": {
                "toolCalls": [
                    {
                        "name": "run_growth_worker",
                        "type": "tool_call_result",
                        "result": {
                            "success": False,
                            "error": str(task.last_error or f"Growth worker task {task.id} failed").strip(),
                        },
                    }
                    for task in failed_tasks
                ],
            },
        }
        diagnosis = diagnose_for_evidence(worker_evidence)
        return {
            "success": False,
            "error": "; ".join(
                str(task.last_error or f"Growth worker task {task.id} failed").strip()
                for task in failed_tasks
            ),
            "errorCode": "growth_worker_failed",
            "cards": cards,
            **diagnosis,
        }

    return {
        "success": True,
        "summary": f"Growth worker completed {len(tasks)} task(s)",
        "data": {
            "result": {
                "task_ids": [str(task.id) for task in tasks],
                "artifact_ids": [str(task.artifact_id) for task in tasks if task.artifact_id],
            }
        },
        "cards": cards,
        "uiActions": [_refresh("growth", "tasks", "signals", "artifacts")],
    }


async def _handle_run_growth_experiment(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    scope: dict[str, Any],
    invocation: "CapabilityInvocation | None" = None,
    **_: Any,
) -> dict[str, Any]:
    if not _current_user_is_superadmin(current_user):
        raise CapabilityExecutionError("Growth experiment run requires superadmin access", status_code=403)
    experiment_id = str(args.get("experimentId") or "").strip()
    if not experiment_id:
        raise CapabilityExecutionError("experimentId is required", status_code=422)
    try:
        experiment_uuid = UUID(experiment_id)
    except Exception as exc:
        raise CapabilityExecutionError("Invalid experimentId", status_code=422) from exc
    result = await growth_api.run_experiment(
        experiment_id=experiment_uuid,
        business_profile_id=_scope_business_profile_uuid(scope),
        db=db,
        current_user=current_user,
    )
    invocation_id = str(invocation.id) if invocation else ""
    task_id = str(result.get("task_id") or "").strip() or None
    return {
        "success": True,
        "data": {"result": result},
        "cards": [
            _growth_worker_dispatch_card(
                invocation_id=invocation_id,
                card_id=f"growth-experiment:{invocation_id or experiment_id}",
                title="Experiment runner dispatched",
                description=str(result.get("message") or "Experiment queued.").strip() or "Experiment queued.",
                worker_type="Experiment Runner",
                task_id=task_id,
            )
        ],
        "uiActions": [_refresh("growth", "tasks", "experiments"), _toast("success", str(result.get("message") or "Experiment queued."))],
    }


async def _handle_generate_growth_content_chain(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    scope: dict[str, Any],
    invocation: "CapabilityInvocation | None" = None,
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    if not _current_user_is_superadmin(current_user):
        raise CapabilityExecutionError("Content Skill Graph requires superadmin access", status_code=403)
    tenant_scope = _require_authorized_scope(authorized_scope, "generate_growth_content_chain")

    def _read_text(*keys: str) -> str | None:
        for key in keys:
            value = args.get(key)
            if value is None:
                continue
            text = str(value).strip()
            if text:
                return text
        return None

    def _read_list(*keys: str) -> list[str]:
        for key in keys:
            value = args.get(key)
            if isinstance(value, list):
                items = [str(item).strip() for item in value if str(item).strip()]
                if items:
                    return items
            if isinstance(value, str) and value.strip():
                return [item.strip() for item in re.split(r"[,/|]+|\band\b", value) if item.strip()]
        return []

    topic = _read_text("topic")
    if not topic:
        raise CapabilityExecutionError("topic is required", status_code=422)

    request_payload = growth_api.ContentChainGenerateRequest(
        topic=topic,
        angle=_read_text("angle"),
        audience=_read_text("audience"),
        anchor=_read_text("anchor"),
        platforms=_read_list("platforms"),
        source_title=_read_text("sourceTitle", "source_title"),
        source_url=_read_text("sourceUrl", "source_url"),
        source_material=_read_text("sourceMaterial", "source_material"),
        additional_context=_read_text("additionalContext", "additional_context"),
        artifact_name=_read_text("artifactName", "artifact_name"),
        simulate=bool(args.get("simulate", True)),
    )
    result = await growth_api.queue_content_chain_request(
        request=request_payload,
        business_profile_id=tenant_scope.business_profile_id,
        current_user=current_user,
    )
    invocation_id = str(invocation.id) if invocation else ""
    task_id = str(result.get("task_id") or "").strip() or None
    platform_count = int(result.get("platform_count") or len(result.get("platforms") or []) or 0)
    return {
        "success": True,
        "data": {"result": result},
        "cards": [
            _growth_worker_dispatch_card(
                invocation_id=invocation_id,
                card_id=f"growth-content-chain:{invocation_id or task_id or 'pending'}",
                title="Content Skill Graph dispatched",
                description=(
                    str(result.get("message") or "").strip()
                    or f"Queued content-chain generation for {platform_count} platform(s)."
                ),
                worker_type="Content Skill Graph",
                task_id=task_id,
            )
        ],
        "uiActions": [
            _refresh("growth", "tasks", "artifacts"),
            _toast("success", str(result.get("message") or "Content chain queued.")),
        ],
    }


async def _handle_run_growth_overview(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
    invocation: "CapabilityInvocation | None" = None,
    **_: Any,
) -> dict[str, Any]:
    """Render the growth scorecard as an ext-app card.

    Card payload carries the aggregated scorecard data inline (this
    matches every other working growth ext-app — growth_research,
    growth_radar_results, growth_signal_grid all embed data in the
    payload, never mount a live React component to fetch). The
    frontend GrowthOverviewBody renders directly from the payload.
    """
    from datetime import date, timedelta
    from sqlalchemy import and_, desc, func, select as _select

    from app.models.growth import (
        DemandSignal,
        GrowthBottleneck,
        GrowthExperiment,
        GrowthLead,
        GrowthMetric,
        PipelineStage,
    )

    tenant_scope = _require_authorized_scope(authorized_scope, "run_growth_overview")
    bp_id = tenant_scope.business_profile_id
    invocation_id = str(invocation.id) if invocation else ""

    today = date.today()
    week_ago = today - timedelta(days=7)
    month_ago = today - timedelta(days=30)

    # 7d + 30d rolled metrics from GrowthMetric records.
    metrics_7d_rows = (await db.execute(
        _select(GrowthMetric).where(
            and_(
                GrowthMetric.business_profile_id == bp_id,
                GrowthMetric.date >= week_ago,
            )
        )
    )).scalars().all()
    metrics_30d_rows = (await db.execute(
        _select(GrowthMetric).where(
            and_(
                GrowthMetric.business_profile_id == bp_id,
                GrowthMetric.date >= month_ago,
            )
        )
    )).scalars().all()
    signals_7d = sum(int(getattr(m, "signals_captured", 0) or 0) for m in metrics_7d_rows)
    signals_30d = sum(int(getattr(m, "signals_captured", 0) or 0) for m in metrics_30d_rows)
    leads_qualified_7d = sum(int(getattr(m, "leads_qualified", 0) or 0) for m in metrics_7d_rows)
    leads_qualified_30d = sum(int(getattr(m, "leads_qualified", 0) or 0) for m in metrics_30d_rows)
    leads_contacted_7d = sum(int(getattr(m, "leads_contacted", 0) or 0) for m in metrics_7d_rows)

    # Pipeline counts by stage + total leads.
    leads_by_stage_rows = (await db.execute(
        _select(GrowthLead.stage, func.count(GrowthLead.id))
        .where(GrowthLead.business_profile_id == bp_id)
        .group_by(GrowthLead.stage)
    )).all()
    leads_by_stage: dict[str, int] = {}
    for stage, count in leads_by_stage_rows:
        stage_key = stage.value if hasattr(stage, "value") else str(stage)
        leads_by_stage[stage_key] = int(count or 0)
    total_leads = sum(leads_by_stage.values())

    # Conversion: qualified-stage / signals captured (rolling 30d).
    qualified_count = leads_by_stage.get(PipelineStage.QUALIFIED.value, 0) if hasattr(PipelineStage, "QUALIFIED") else 0
    conversion_rate = (qualified_count / signals_30d) if signals_30d > 0 else 0.0

    # Active experiments — running status.
    experiments_running_count = (await db.execute(
        _select(func.count())
        .select_from(GrowthExperiment)
        .where(
            and_(
                GrowthExperiment.business_profile_id == bp_id,
                GrowthExperiment.status == "running",
            )
        )
    )).scalar() or 0

    # Open bottlenecks (top 5 by severity).
    bottleneck_rows = (await db.execute(
        _select(GrowthBottleneck)
        .where(
            and_(
                GrowthBottleneck.business_profile_id == bp_id,
                GrowthBottleneck.status == "open",
            )
        )
        .order_by(desc(GrowthBottleneck.severity), desc(GrowthBottleneck.detected_at))
        .limit(5)
    )).scalars().all()
    bottlenecks = [
        {
            "id": str(b.id),
            "stage": str(getattr(b, "stage", "") or ""),
            "severity": str(getattr(b, "severity", "") or ""),
            "title": str(getattr(b, "title", "") or ""),
            "description": str(getattr(b, "description", "") or "")[:240],
            "recommendation": str(getattr(b, "recommendation", "") or ""),
            "funnelStage": str(getattr(b, "funnel_stage", "") or ""),
        }
        for b in bottleneck_rows
    ]

    # Derive actionable recommendations from open bottlenecks.
    recommendations = [
        {
            "priority": "high" if str(getattr(b, "severity", "") or "") in ("critical", "high") else "medium",
            "action": str(getattr(b, "recommendation", "") or ""),
            "impact": f"Fix {str(getattr(b, 'funnel_stage', '') or str(getattr(b, 'stage', '')))} bottleneck",
        }
        for b in bottleneck_rows
        if str(getattr(b, "recommendation", "") or "").strip()
    ]

    # Pipeline value: sum of estimated_value across leads (best-effort).
    try:
        pipeline_value_row = await db.execute(
            _select(func.coalesce(func.sum(GrowthLead.estimated_value), 0))
            .where(GrowthLead.business_profile_id == bp_id)
        )
        pipeline_value = float(pipeline_value_row.scalar() or 0)
    except Exception:
        pipeline_value = 0.0

    # Recent signals captured (today's GrowthMetric or live count fallback).
    signals_today_row = await db.execute(
        _select(func.count())
        .select_from(DemandSignal)
        .where(
            and_(
                DemandSignal.business_profile_id == bp_id,
                func.date(DemandSignal.created_at) == today,
                DemandSignal.dismissed.is_(False),
            )
        )
    )
    signals_today = int(signals_today_row.scalar() or 0)

    scorecard = {
        "headline": {
            "pipelineValue": pipeline_value,
            "totalLeads": total_leads,
            "conversionRate": conversion_rate,
            "activeExperiments": int(experiments_running_count),
        },
        "activity": {
            "signalsCaptured7d": signals_7d,
            "signalsCaptured30d": signals_30d,
            "signalsCapturedToday": signals_today,
            "qualifiedSignals": qualified_count,
            "leadsQualified7d": leads_qualified_7d,
            "leadsQualified30d": leads_qualified_30d,
            "leadsContacted7d": leads_contacted_7d,
        },
        "leadsByStage": leads_by_stage,
        "bottlenecks": bottlenecks,
        "recommendations": recommendations,
        "businessProfileId": str(bp_id),
        "generatedAt": datetime.utcnow().isoformat() + "Z",
    }

    leads_str = f"{total_leads} lead{'s' if total_leads != 1 else ''}"
    exp_str = f"{int(experiments_running_count)} experiment{'s' if experiments_running_count != 1 else ''} running"
    _conv_pct = f"{(conversion_rate * 100):.1f}% conversion" if conversion_rate > 0 else "0% conversion"
    _scorecard_message = (
        f"Growth scorecard: {leads_str} in pipeline, {_conv_pct}, {exp_str}. "
        f"Ask me to drill into any metric, stage, or bottleneck."
    )

    return {
        "success": True,
        "message": _scorecard_message,
        "summary": "Growth scorecard rendered.",
        "cards": [
            {
                "cardId": f"growth-overview:{invocation_id or str(bp_id)}",
                "type": "growth_overview",
                "status": "complete",
                "title": "Growth scorecard",
                "subtitle": "Snapshot of pipeline, signals, leads, bottlenecks, recommendations",
                "payload": {
                    "invocationId": invocation_id,
                    "businessProfileId": str(bp_id),
                    "appId": "growth-overview",
                    "scorecard": scorecard,
                },
            }
        ],
        "uiActions": [
            _toast("info", "Growth scorecard rendered."),
        ],
    }


async def _handle_run_growth_research(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    scope: dict[str, Any],
    invocation: "CapabilityInvocation | None" = None,
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    if not _current_user_is_superadmin(current_user):
        raise CapabilityExecutionError("Growth Research requires superadmin access", status_code=403)
    tenant_scope = _require_authorized_scope(authorized_scope, "run_growth_research")

    def _read_text(*keys: str) -> str | None:
        for key in keys:
            value = args.get(key)
            if value is None:
                continue
            text = str(value).strip()
            if text:
                return text
        return None

    def _read_list(*keys: str) -> list[str]:
        for key in keys:
            value = args.get(key)
            if isinstance(value, list):
                items = [str(item).strip() for item in value if str(item).strip()]
                if items:
                    return items
            if isinstance(value, str) and value.strip():
                return [item.strip() for item in re.split(r"[,;\n]+", value) if item.strip()]
        return []

    query = _read_text("query", "brief")
    companies = _read_list("companies", "companyNames", "company_names")
    target_urls = _read_list("targetUrls", "target_urls", "urls")
    if not query and not companies and not target_urls:
        raise CapabilityExecutionError("query, companies, or targetUrls is required", status_code=422)

    raw_max_results = args.get("maxResults", args.get("max_results", 50))
    try:
        max_results = max(1, min(int(raw_max_results or 50), 50))
    except (TypeError, ValueError):
        max_results = 50

    def _bounded_int(key: str, alt_key: str, default: int, lower: int, upper: int) -> int:
        raw_value = args.get(key, args.get(alt_key, default))
        try:
            return max(lower, min(int(raw_value or default), upper))
        except (TypeError, ValueError):
            return default

    request_payload = growth_api.CompanyResearchRequest(
        query=query,
        companies=companies or None,
        target_urls=target_urls or None,
        icp_context=_read_text("icpContext", "icp_context"),
        max_results=max_results,
        artifact_name=_read_text("artifactName", "artifact_name"),
        use_browser=bool(args.get("useBrowser", args.get("use_browser", True))),
        browser_enrichment_limit=_bounded_int("browserEnrichmentLimit", "browser_enrichment_limit", 5, 0, 10),
        browser_timeout_seconds=_bounded_int("browserTimeoutSeconds", "browser_timeout_seconds", 90, 15, 300),
    )
    result = await growth_api.queue_company_research_request(
        request=request_payload,
        business_profile_id=tenant_scope.business_profile_id,
        current_user=current_user,
    )
    invocation_id = str(invocation.id) if invocation else ""
    task_id = str(result.get("task_id") or "").strip() or None
    return {
        "success": True,
        "data": {"result": result},
        "cards": [
            _growth_worker_dispatch_card(
                invocation_id=invocation_id,
                card_id=f"growth-research:{invocation_id or task_id or 'pending'}",
                title="Research dispatched",
                description=str(result.get("message") or "Queued Growth Research.").strip() or "Queued Growth Research.",
                worker_type="Research",
                task_id=task_id,
            )
        ],
        "uiActions": [
            _refresh("growth", "tasks", "artifacts"),
            _toast("success", str(result.get("message") or "Research queued.")),
        ],
    }


async def _handle_mark_notification_read(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    **_: Any,
) -> dict[str, Any]:
    notification_id = str(args.get("notificationId") or "").strip()
    if not notification_id:
        raise CapabilityExecutionError("notificationId is required", status_code=422)
    try:
        notification_uuid = UUID(notification_id)
    except Exception as exc:
        raise CapabilityExecutionError("Invalid notificationId", status_code=422) from exc
    result = await notifications_api.mark_notification_read(
        notification_id=notification_uuid,
        db=db,
        current_user=current_user,
    )
    return {"success": True, "data": {"result": result}}


async def _handle_open_notification(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    **_: Any,
) -> dict[str, Any]:
    notification_id = str(args.get("notificationId") or "").strip()
    if not notification_id:
        raise CapabilityExecutionError("notificationId is required", status_code=422)
    try:
        notification_uuid = UUID(notification_id)
    except Exception as exc:
        raise CapabilityExecutionError("Invalid notificationId", status_code=422) from exc
    result = await notifications_api.open_notification(
        notification_id=notification_uuid,
        db=db,
        current_user=current_user,
    )
    payload = result.model_dump(mode="json") if hasattr(result, "model_dump") else _json_safe(dict(result))
    deep_link_path = str(payload.get("deep_link_path") or "").strip()
    ui_actions = [_toast("info", "Notification opened.")]
    if deep_link_path:
        ui_actions.append(_navigate(deep_link_path))
    return {"success": True, "data": {"result": payload}, "uiActions": ui_actions}


async def _handle_mark_all_notifications_read(
    *,
    db: AsyncSession,
    current_user: dict[str, Any],
    scope: dict[str, Any],
    **_: Any,
) -> dict[str, Any]:
    result = await notifications_api.mark_all_notifications_read(
        business_profile_id=_scope_business_profile_uuid(scope),
        db=db,
        current_user=current_user,
    )
    return {
        "success": True,
        "data": {"result": result},
        "uiActions": [_refresh("notifications"), _toast("success", "Notifications marked as read.")],
    }


async def _handle_delete_notification(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    **_: Any,
) -> dict[str, Any]:
    notification_id = str(args.get("notificationId") or "").strip()
    if not notification_id:
        raise CapabilityExecutionError("notificationId is required", status_code=422)
    try:
        notification_uuid = UUID(notification_id)
    except Exception as exc:
        raise CapabilityExecutionError("Invalid notificationId", status_code=422) from exc
    result = await notifications_api.delete_notification(
        notification_id=notification_uuid,
        db=db,
        current_user=current_user,
    )
    return {
        "success": True,
        "data": {"result": result},
        "uiActions": [_refresh("notifications"), _toast("success", "Notification deleted.")],
    }


async def _handle_clear_notifications(
    *,
    db: AsyncSession,
    current_user: dict[str, Any],
    scope: dict[str, Any],
    **_: Any,
) -> dict[str, Any]:
    result = await notifications_api.clear_all_notifications(
        business_profile_id=_scope_business_profile_uuid(scope),
        db=db,
        current_user=current_user,
    )
    payload = result.model_dump(mode="json") if hasattr(result, "model_dump") else _json_safe(dict(result))
    return {
        "success": True,
        "data": {"result": payload},
        "uiActions": [_refresh("notifications"), _toast("success", "Notifications cleared.")],
    }


# -- Read-path query handlers (stubs) ----------------------------------------


async def _handle_list_growth_signals(
    *,
    db: AsyncSession,
    scope: dict[str, Any],
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
    invocation: "CapabilityInvocation | None" = None,
    **_: Any,
) -> dict[str, Any]:
    """List growth signals with optional search and stage filters."""
    tenant_scope = _require_authorized_scope(authorized_scope, "list_growth_signals")
    bp_id = tenant_scope.business_profile_id
    source_filter = str(args.get("source") or "").strip().lower()
    stage_filter = str(args.get("stage") or "").strip().lower()
    query_text = str(args.get("query") or args.get("search") or "").strip()
    include_dismissed = bool(args.get("includeDismissed") or args.get("include_dismissed"))
    limit = min(max(int(args.get("limit") or 8), 1), 20)

    stmt = select(DemandSignal).where(DemandSignal.business_profile_id == bp_id)
    if not include_dismissed:
        stmt = stmt.where(DemandSignal.dismissed.is_(False))
    if source_filter:
        stmt = stmt.where(DemandSignal.source == source_filter)
    if stage_filter:
        stmt = stmt.where(DemandSignal.stage == stage_filter)
    if query_text:
        like_pattern = f"%{query_text}%"
        stmt = stmt.where(
            DemandSignal.title.ilike(like_pattern)
            | DemandSignal.content.ilike(like_pattern)
            | DemandSignal.author.ilike(like_pattern)
            | DemandSignal.author_company.ilike(like_pattern)
        )
    stmt = stmt.order_by(desc(DemandSignal.urgency_score), desc(DemandSignal.created_at)).limit(limit)
    result = await db.execute(stmt)
    signals = result.scalars().all()

    serialized = [
        {
            "id": str(signal.id),
            "title": signal.title,
            "source": signal.source,
            "author": signal.author,
            "author_company": signal.author_company,
            "stage": signal.stage,
            "urgency_score": signal.urgency_score,
            "sentiment": signal.sentiment,
            "posted_ago": signal.posted_ago,
            "dismissed": bool(signal.dismissed),
        }
        for signal in signals
    ]
    invocation_id = str(invocation.id) if invocation else ""
    cards = [
        _growth_signal_summary_card(
            signal,
            invocation_id=invocation_id,
            description=(
                (str(signal.content or "")[:180] + "...")
                if signal.content and len(str(signal.content or "")) > 180
                else str(signal.content or "").strip() or None
            ),
        )
        for signal in signals
    ]
    if signals:
        from app.services.growth_grid_artifacts import build_growth_signals_grid_artifact

        grid_artifact = build_growth_signals_grid_artifact(
            signals,
            title="Growth Signals",
            identifier=f"growth-signals-{invocation_id or 'latest'}",
        )
        if grid_artifact:
            cards.append(
                {
                    "invocationId": invocation_id,
                    "cardId": f"growth-signals-grid:{invocation_id or 'latest'}",
                    "type": "growth_signal_grid",
                    "title": "Signal table ready",
                    "subtitle": "Growth Signals",
                    "description": f"Prepared {len(signals)} signal(s) as a grid artifact.",
                    "status": "complete",
                    "payload": {
                        "count": len(signals),
                        "gridArtifact": grid_artifact,
                    },
                    "actions": [],
                }
            )
    return {
        "success": True,
        "data": {"signals": serialized, "count": len(signals), "gridArtifact": grid_artifact if signals else None},
        "cards": cards,
    }


async def _handle_get_growth_signal(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
    invocation: "CapabilityInvocation | None" = None,
    **_: Any,
) -> dict[str, Any]:
    signal = await _get_growth_signal_in_scope(
        db=db,
        signal_id=args.get("signalId"),
        authorized_scope=authorized_scope,
    )
    payload = {
        "id": str(signal.id),
        "title": signal.title,
        "content": signal.content,
        "source": signal.source,
        "source_url": signal.source_url,
        "author": signal.author,
        "author_company": signal.author_company,
        "author_title": signal.author_title,
        "author_profile_url": signal.author_profile_url,
        "pain_points": list(signal.pain_points or []),
        "sentiment": signal.sentiment,
        "urgency_score": signal.urgency_score,
        "posted_ago": signal.posted_ago,
        "stage": signal.stage,
        "dismissed": bool(signal.dismissed),
        "dismissed_reason": signal.dismissed_reason,
        "lead_id": str(signal.lead_id) if signal.lead_id else None,
        "updated_at": signal.updated_at.isoformat() if signal.updated_at else None,
    }
    return {
        "success": True,
        "data": {"signal": payload},
        "cards": [
            _growth_signal_summary_card(
                signal,
                invocation_id=str(invocation.id) if invocation else "",
                description=str(signal.content or "").strip() or None,
            )
        ],
    }


async def _handle_list_growth_leads(
    *,
    db: AsyncSession,
    scope: dict[str, Any],
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
    invocation: "CapabilityInvocation | None" = None,
    **_: Any,
) -> dict[str, Any]:
    """List growth leads with optional stage and text filters."""
    tenant_scope = _require_authorized_scope(authorized_scope, "list_growth_leads")
    bp_id = tenant_scope.business_profile_id
    stage_filter = str(args.get("stage") or "").strip().lower()
    enrichment_filter = str(args.get("enrichmentStatus") or args.get("enrichment_status") or "").strip().lower()
    query_text = str(args.get("query") or args.get("search") or "").strip()
    limit = min(max(int(args.get("limit") or 8), 1), 20)

    stmt = select(GrowthLead).where(GrowthLead.business_profile_id == bp_id)
    if stage_filter:
        stmt = stmt.where(GrowthLead.stage == stage_filter)
    if enrichment_filter:
        stmt = stmt.where(GrowthLead.enrichment_status == enrichment_filter)
    if query_text:
        like_pattern = f"%{query_text}%"
        stmt = stmt.where(
            GrowthLead.name.ilike(like_pattern)
            | GrowthLead.email.ilike(like_pattern)
            | GrowthLead.company_name.ilike(like_pattern)
            | GrowthLead.job_title.ilike(like_pattern)
        )
    stmt = stmt.order_by(desc(GrowthLead.updated_at), desc(GrowthLead.created_at)).limit(limit)
    result = await db.execute(stmt)
    leads = result.scalars().all()

    serialized = [
        {
            "id": str(lead.id),
            "name": lead.name,
            "email": lead.email,
            "company_name": lead.company_name,
            "job_title": lead.job_title,
            "stage": lead.stage,
            "enrichment_status": lead.enrichment_status,
            "next_action": lead.next_action,
            "next_action_at": lead.next_action_at.isoformat() if lead.next_action_at else None,
            "last_contacted_at": lead.last_contacted_at.isoformat() if lead.last_contacted_at else None,
            "tags": list(lead.tags or []),
        }
        for lead in leads
    ]
    cards = [
        _growth_lead_summary_card(
            lead,
            description=(
                f"Next action: {lead.next_action}"
                if str(lead.next_action or "").strip()
                else "Lead summary"
            ),
        )
        for lead in leads
    ]
    return {
        "success": True,
        "data": {"leads": serialized, "count": len(leads)},
        "cards": cards,
    }


async def _handle_get_growth_lead(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    lead = await _get_growth_lead_in_scope(db=db, lead_id=args.get("leadId"), authorized_scope=authorized_scope)
    payload = {
        "id": str(lead.id),
        "name": lead.name,
        "email": lead.email,
        "company_name": lead.company_name,
        "job_title": lead.job_title,
        "stage": lead.stage,
        "enrichment_status": lead.enrichment_status,
        "next_action": lead.next_action,
        "next_action_at": lead.next_action_at.isoformat() if lead.next_action_at else None,
        "last_contacted_at": lead.last_contacted_at.isoformat() if lead.last_contacted_at else None,
        "notes": lead.notes,
        "tags": list(lead.tags or []),
        "linkedin_url": lead.linkedin_url,
        "twitter_handle": lead.twitter_handle,
        "updated_at": lead.updated_at.isoformat() if lead.updated_at else None,
    }
    return {
        "success": True,
        "data": {"lead": payload},
        "cards": [_growth_lead_summary_card(lead)],
    }


async def _handle_search_growth_signals(
    *,
    db: AsyncSession,
    scope: dict[str, Any],
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
    invocation: "CapabilityInvocation | None" = None,
    **_: Any,
) -> dict[str, Any]:
    """Search demand signals with text matching and return ext-app cards."""
    from app.models.growth import DemandSignal

    tenant_scope = _require_authorized_scope(authorized_scope, "search_growth_signals")
    bp_id = tenant_scope.business_profile_id

    query_text = str(args.get("query") or "").strip()
    source_filter = str(args.get("source") or "").strip().lower()
    stage_filter = str(args.get("stage") or "").strip().lower()
    limit = min(int(args.get("limit") or 10), 20)

    stmt = select(DemandSignal).where(
        DemandSignal.business_profile_id == bp_id,
        DemandSignal.dismissed.is_(False),
    )
    if source_filter:
        stmt = stmt.where(DemandSignal.source == source_filter)
    if stage_filter:
        stmt = stmt.where(DemandSignal.stage == stage_filter)
    if query_text:
        like_pattern = f"%{query_text}%"
        stmt = stmt.where(
            DemandSignal.title.ilike(like_pattern)
            | DemandSignal.content.ilike(like_pattern)
            | DemandSignal.author.ilike(like_pattern)
            | DemandSignal.author_company.ilike(like_pattern)
        )
    stmt = stmt.order_by(DemandSignal.created_at.desc()).limit(limit)
    result = await db.execute(stmt)
    signals = result.scalars().all()

    inv_id = str(invocation.id) if invocation else ""
    cards = []
    serialized = []
    for sig in signals:
        sig_id_short = str(sig.id)[:8]
        source_label = str(sig.source or "unknown").replace("_", " ").title()
        pain_points = sig.pain_points or []
        urgency = sig.urgency_score or 0.0

        serialized.append({
            "id": str(sig.id),
            "title": sig.title,
            "source": sig.source,
            "author": sig.author,
            "author_company": sig.author_company,
            "stage": sig.stage,
            "urgency_score": urgency,
            "sentiment": sig.sentiment,
            "posted_ago": sig.posted_ago,
        })

        urgency_label = "High" if urgency >= 0.7 else "Medium" if urgency >= 0.4 else "Low"
        cards.append({
            "invocationId": inv_id,
            "cardId": f"signal-{sig_id_short}",
            "type": "growth_signal_result",
            "title": sig.title or "Untitled signal",
            "subtitle": f"{source_label} · {sig.author or 'Unknown'}",
            "description": (str(sig.content or "")[:180] + "...") if sig.content and len(sig.content) > 180 else str(sig.content or ""),
            "status": "active",
            "payload": {
                "signalId": str(sig.id),
                "source": sig.source,
                "sourceUrl": sig.source_url,
                "author": sig.author,
                "authorCompany": sig.author_company,
                "authorTitle": sig.author_title,
                "urgency": urgency,
                "sentiment": sig.sentiment,
                "painPoints": pain_points[:3],
                "postedAgo": sig.posted_ago,
                "stage": sig.stage,
            },
            "sections": [
                {
                    "id": f"summary-{sig_id_short}",
                    "kind": "summary",
                    "items": [
                        {"label": "Source", "value": source_label},
                        {"label": "Author", "value": f"{sig.author or 'Unknown'}{(' at ' + sig.author_company) if sig.author_company else ''}"},
                        {"label": "Urgency", "value": urgency_label},
                        {"label": "Posted", "value": sig.posted_ago or "Unknown"},
                    ],
                }
            ],
            "actions": [
                {
                    "id": "qualify",
                    "label": "Qualify to Lead",
                    "kind": "primary",
                    "eventType": "submit",
                    "payload": {"capabilityKey": "qualify_growth_signal", "signalId": str(sig.id)},
                },
                {
                    "id": "dismiss",
                    "label": "Dismiss",
                    "kind": "secondary",
                    "eventType": "submit",
                    "payload": {"capabilityKey": "dismiss_growth_signal", "signalId": str(sig.id)},
                },
                {"id": "view_source", "label": "View Source", "kind": "external", "eventType": "submit", "externalUrl": sig.source_url or ""},
            ],
        })

    if not signals:
        match_suffix = ' matching "' + query_text + '"' if query_text else ""
        empty_msg = f"No signals found{match_suffix}."
        broadened_query = " ".join(part for part in re.split(r"[\W_]+", query_text) if part).strip()
        radar_action_payload: dict[str, Any]
        if query_text:
            radar_action_payload = {
                "capabilityKey": "run_choreo_growth_radar_search",
                "platform": "web_search",
                "keywords": [query_text],
                "maxResults": 10,
            }
        else:
            radar_action_payload = {"capabilityKey": "run_choreo_growth_radar"}
        empty_actions: list[dict[str, Any]] = [
            {
                "id": "run_radar",
                "label": "Run Demand Radar",
                "kind": "primary",
                "eventType": "submit",
                "payload": radar_action_payload,
            }
        ]
        if broadened_query and broadened_query != query_text:
            empty_actions.append(
                {
                    "id": "broaden",
                    "label": "Broaden Search",
                    "kind": "secondary",
                    "eventType": "submit",
                    "payload": {"capabilityKey": "search_growth_signals", "query": broadened_query, "limit": limit},
                }
            )
        return {
            "success": True,
            "data": {"signals": [], "count": 0, "message": empty_msg},
            "cards": [
                {
                    "invocationId": inv_id,
                    "cardId": "empty-signal-search",
                    "type": "growth_empty_search",
                    "title": "No signals found",
                    "description": f"{empty_msg} Run Demand Radar to discover new signals from Reddit, HackerNews, LinkedIn, and other sources.",
                    "status": "active",
                    "payload": {"query": query_text},
                    "actions": empty_actions,
                }
            ],
        }

    from app.services.growth_grid_artifacts import build_growth_signals_grid_artifact

    grid_artifact = build_growth_signals_grid_artifact(
        signals,
        title=f"Growth Signals - {query_text}" if query_text else "Growth Signals",
        identifier=f"growth-signals-{inv_id or 'search'}",
    )
    if grid_artifact:
        cards.append(
            {
                "invocationId": inv_id,
                "cardId": f"growth-signals-grid:{inv_id or 'search'}",
                "type": "growth_signal_grid",
                "title": "Signal table ready",
                "subtitle": "Growth Signals",
                "description": f"Prepared {len(signals)} signal(s) as a grid artifact.",
                "status": "complete",
                "payload": {
                    "query": query_text,
                    "count": len(signals),
                    "gridArtifact": grid_artifact,
                },
                "actions": [],
            }
        )

    return {
        "success": True,
        "data": {"signals": serialized, "count": len(signals), "gridArtifact": grid_artifact},
        "cards": cards,
    }


async def _handle_qualify_growth_signal(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
    invocation: "CapabilityInvocation | None" = None,
    **_: Any,
) -> dict[str, Any]:
    """Convert a demand signal into a growth lead."""
    from app.models.growth import DemandSignal, GrowthLead

    tenant_scope = _require_authorized_scope(authorized_scope, "qualify_growth_signal")
    signal_id = str(args.get("signalId") or "").strip()
    if not signal_id:
        raise CapabilityExecutionError("signalId is required", status_code=422)

    sig = await db.get(DemandSignal, signal_id)
    if not sig or str(sig.business_profile_id) != str(tenant_scope.business_profile_id):
        raise CapabilityExecutionError("Signal not found", status_code=404)

    if sig.stage == "qualified" and sig.lead_id:
        lead = await db.get(GrowthLead, sig.lead_id)
        return {
            "success": True,
            "data": {"signal": {"id": str(sig.id), "stage": sig.stage}, "lead": {"id": str(sig.lead_id)}},
            "uiActions": [{"type": "toast", "message": "Signal already qualified", "tone": "info"}],
        }

    # Create the lead from signal data
    from uuid import uuid4

    lead = GrowthLead(
        id=uuid4(),
        business_profile_id=sig.business_profile_id,
        name=sig.author or "",
        company_name=sig.author_company or "",
        job_title=sig.author_title or "",
        email="",
        stage="qualified",
        enrichment_status="pending",
        notes=f"Qualified from {sig.source} signal: {sig.title}",
        tags=list(sig.pain_points or [])[:5],
    )
    if sig.author_profile_url:
        if "linkedin" in (sig.author_profile_url or "").lower():
            lead.linkedin_url = sig.author_profile_url
        elif "twitter" in (sig.author_profile_url or "").lower() or "x.com" in (sig.author_profile_url or "").lower():
            lead.twitter_handle = sig.author_profile_url

    db.add(lead)
    sig.stage = "qualified"
    sig.lead_id = lead.id
    await db.flush()

    inv_id = str(invocation.id) if invocation else ""
    lead_id_short = str(lead.id)[:8]

    return {
        "success": True,
        "data": {
            "signal": {"id": str(sig.id), "title": sig.title, "stage": "qualified"},
            "lead": {"id": str(lead.id), "name": lead.name, "company": lead.company_name, "stage": "qualified"},
        },
        "cards": [
            {
                "invocationId": inv_id,
                "cardId": f"lead-{lead_id_short}",
                "type": "growth_lead_created",
                "title": f"Lead: {lead.name or lead.company_name or 'New Lead'}",
                "subtitle": f"Qualified from {sig.source or 'signal'}",
                "status": "complete",
                "payload": {
                    "leadId": str(lead.id),
                    "signalId": str(sig.id),
                    "name": lead.name,
                    "company": lead.company_name,
                    "jobTitle": lead.job_title,
                    "enrichmentStatus": "pending",
                },
                "sections": [
                    {
                        "id": f"lead-summary-{lead_id_short}",
                        "kind": "summary",
                        "items": [
                            {"label": "Name", "value": lead.name or "Unknown"},
                            {"label": "Company", "value": lead.company_name or "Unknown"},
                            {"label": "Title", "value": lead.job_title or "Unknown"},
                            {"label": "Enrichment", "value": "Pending"},
                        ],
                    }
                ],
                "actions": [
                    {"id": "enrich", "label": "Enrich Lead", "kind": "primary", "eventType": "submit", "payload": {"leadId": str(lead.id)}},
                    {"id": "view", "label": "View Lead", "kind": "secondary", "eventType": "submit", "payload": {"leadId": str(lead.id)}},
                ],
            }
        ],
        "uiActions": [{"type": "toast", "message": f"Signal qualified — lead created for {lead.name or lead.company_name}", "tone": "success"}],
    }


async def _handle_dismiss_growth_signal(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    """Dismiss a demand signal."""
    from app.models.growth import DemandSignal

    tenant_scope = _require_authorized_scope(authorized_scope, "dismiss_growth_signal")
    signal_id = str(args.get("signalId") or "").strip()
    if not signal_id:
        raise CapabilityExecutionError("signalId is required", status_code=422)

    sig = await db.get(DemandSignal, signal_id)
    if not sig or str(sig.business_profile_id) != str(tenant_scope.business_profile_id):
        raise CapabilityExecutionError("Signal not found", status_code=404)

    sig.dismissed = True
    sig.dismissed_reason = str(args.get("reason") or "").strip() or None
    await db.flush()

    return {
        "success": True,
        "data": {"signal": {"id": str(sig.id), "title": sig.title, "dismissed": True}},
        "uiActions": [{"type": "toast", "message": f"Signal dismissed: {sig.title}", "tone": "info"}],
    }


async def _handle_query_stripe_invoices(
    *, db: AsyncSession, args: dict[str, Any], authorized_scope: BusinessScope | None, invocation: "CapabilityInvocation | None" = None, **_: Any,
) -> dict[str, Any]:
    """Query Stripe invoices for the connected account."""
    from app.services.finance_integrations import get_business_stripe_client
    from datetime import datetime

    tenant_scope = _require_authorized_scope(authorized_scope, "query_stripe_invoices")
    stripe_client = await get_business_stripe_client(db, business_profile_id=tenant_scope.business_profile_id)
    if stripe_client is None:
        return {"success": True, "data": {"invoices": [], "count": 0, "total_amount": 0, "message": "Stripe is not connected. Connect Stripe to query invoice data."}}

    month_key = str(args.get("month_key") or "").strip()
    limit = min(int(args.get("limit") or 50), 100)
    status_filter = str(args.get("status_filter") or "").strip().lower()

    start_at = None
    if month_key:
        import re as _re
        if _re.fullmatch(r"\d{4}-\d{2}", month_key):
            start_at = datetime(int(month_key[:4]), int(month_key[5:7]), 1)

    invoices = await stripe_client.list_recent_invoices(start_at=start_at, limit=limit)
    if status_filter:
        invoices = [inv for inv in invoices if inv.status == status_filter]

    total_amount = sum(inv.total for inv in invoices)
    currency = invoices[0].currency if invoices else "GBP"
    formatted_total = f"{currency} {total_amount / 100:.2f}"

    inv_id = str(invocation.id) if invocation else ""
    serialized = []
    cards = []
    for inv in invoices:
        amount_str = f"{inv.currency} {inv.total / 100:.2f}"
        remaining_str = f"{inv.currency} {inv.amount_remaining / 100:.2f}"
        serialized.append({
            "invoice_id": inv.invoice_id,
            "customer": inv.customer_name,
            "total": inv.total / 100,
            "amount_paid": inv.amount_paid / 100,
            "amount_remaining": inv.amount_remaining / 100,
            "currency": inv.currency,
            "status": inv.status,
            "billing_reason": inv.billing_reason,
            "created_at": inv.created_at.isoformat() if inv.created_at else None,
            "due_at": inv.due_at.isoformat() if inv.due_at else None,
        })
        cards.append({
            "invocationId": inv_id,
            "cardId": f"inv-{inv.invoice_id[:8]}",
            "type": "stripe_invoice",
            "title": f"{inv.customer_name or 'Invoice'} — {amount_str}",
            "subtitle": f"{inv.status.title()} · {inv.billing_reason or 'invoice'}",
            "status": "complete" if inv.status == "paid" else "active",
            "payload": {
                "invoiceId": inv.invoice_id,
                "customer": inv.customer_name,
                "total": amount_str,
                "remaining": remaining_str,
                "status": inv.status,
                "hostedUrl": inv.hosted_invoice_url,
            },
            "sections": [{
                "id": f"inv-detail-{inv.invoice_id[:8]}",
                "kind": "summary",
                "items": [
                    {"label": "Customer", "value": inv.customer_name or "Unknown"},
                    {"label": "Amount", "value": amount_str},
                    {"label": "Status", "value": inv.status.title()},
                    {"label": "Remaining", "value": remaining_str},
                ],
            }],
            "actions": [
                {"id": "view", "label": "View Invoice", "kind": "external", "eventType": "submit", "externalUrl": inv.hosted_invoice_url or ""},
                {"id": "chase", "label": "Chase Payment", "kind": "primary", "eventType": "submit", "payload": {"invoiceId": inv.invoice_id, "customer": inv.customer_name}},
            ] if inv.status != "paid" else [
                {"id": "view", "label": "View Invoice", "kind": "external", "eventType": "submit", "externalUrl": inv.hosted_invoice_url or ""},
            ],
        })

    return {
        "success": True,
        "data": {"invoices": serialized, "count": len(invoices), "total_amount": total_amount / 100, "formatted_total": formatted_total},
        "cards": cards,
    }


async def _handle_query_stripe_charges(
    *, db: AsyncSession, args: dict[str, Any], authorized_scope: BusinessScope | None, **_: Any,
) -> dict[str, Any]:
    """Query Stripe charges for the connected account."""
    from app.services.finance_integrations import get_business_stripe_client
    from datetime import datetime

    tenant_scope = _require_authorized_scope(authorized_scope, "query_stripe_charges")
    stripe_client = await get_business_stripe_client(db, business_profile_id=tenant_scope.business_profile_id)
    if stripe_client is None:
        return {"success": True, "data": {"charges": [], "count": 0, "total_amount": 0, "message": "Stripe is not connected."}}

    month_key = str(args.get("month_key") or "").strip()
    limit = min(int(args.get("limit") or 50), 100)

    start_at = None
    if month_key:
        import re as _re
        if _re.fullmatch(r"\d{4}-\d{2}", month_key):
            start_at = datetime(int(month_key[:4]), int(month_key[5:7]), 1)

    charges = await stripe_client.list_recent_charges(start_at=start_at, limit=limit)
    total_amount = sum(c.amount_captured for c in charges)
    currency = charges[0].currency if charges else "GBP"

    serialized = [{
        "charge_id": c.charge_id,
        "customer": c.customer_name,
        "amount": c.amount / 100,
        "amount_captured": c.amount_captured / 100,
        "currency": c.currency,
        "status": c.status,
        "paid": c.paid,
        "description": c.description,
        "created_at": c.created_at.isoformat() if c.created_at else None,
    } for c in charges]

    return {"success": True, "data": {"charges": serialized, "count": len(charges), "total_amount": total_amount / 100, "currency": currency}}


async def _handle_query_stripe_balance(
    *, db: AsyncSession, authorized_scope: BusinessScope | None, **_: Any,
) -> dict[str, Any]:
    """Query Stripe account balance."""
    from app.services.finance_integrations import get_business_stripe_client

    tenant_scope = _require_authorized_scope(authorized_scope, "query_stripe_balance")
    stripe_client = await get_business_stripe_client(db, business_profile_id=tenant_scope.business_profile_id)
    if stripe_client is None:
        return {"success": True, "data": {"available": {}, "pending": {}, "message": "Stripe is not connected."}}

    balance = await stripe_client.retrieve_balance()
    return {
        "success": True,
        "data": {
            "available": {k: v / 100 for k, v in balance.available.items()},
            "pending": {k: v / 100 for k, v in balance.pending.items()},
            "livemode": balance.livemode,
        },
    }


async def _handle_ingest_bank_statement(
    *,
    db: AsyncSession,
    scope: dict[str, Any],
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    invocation: "CapabilityInvocation | None" = None,
    **_: Any,
) -> dict[str, Any]:
    """Extract a pinned bank statement and create bank transaction review tasks."""
    tenant_scope = _require_authorized_scope(authorized_scope, "ingest_bank_statement")
    resolved_args = dict(args or {})
    normalized_inputs = _bank_statement_ingest_inputs(args=resolved_args, scope=scope or {})
    run_sync = bool(resolved_args.pop("_sync", False) or resolved_args.pop("sync", False))
    if isinstance(invocation, CapabilityInvocation) and not run_sync:
        inv_id = str(invocation.id)
        if _schedule_bank_statement_ingestion(
            invocation=invocation,
            scope=scope or {},
            args=resolved_args,
            current_user=current_user or {},
            business_profile_id=tenant_scope.business_profile_id,
        ):
            return _bank_statement_ingest_queued_result(inv_id, normalized_inputs.get("fileName"))

    data = await _run_bank_statement_ingest_flow(
        db=db,
        scope=scope or {},
        args=resolved_args,
        current_user=current_user or {},
        business_profile_id=tenant_scope.business_profile_id,
    )
    inv_id = str(invocation.id) if invocation else ""
    return _bank_statement_ingest_complete_result(inv_id, data)


async def _handle_list_pending_chases(
    *, db: AsyncSession, scope: dict[str, Any], args: dict[str, Any], authorized_scope: BusinessScope | None, invocation: "CapabilityInvocation | None" = None, **_: Any,
) -> dict[str, Any]:
    """List transactions missing invoices, grouped by assignee."""
    from app.models.task import Task

    tenant_scope = _require_authorized_scope(authorized_scope, "list_pending_chases")
    bp_id = tenant_scope.business_profile_id
    month_key = str(args.get("month_key") or "").strip()

    stmt = select(Task).where(
        Task.business_profile_id == bp_id,
        Task.status.in_(["pending", "needs_context"]),
    )
    if month_key:
        # Task has no month_key column — filter by created_at date range
        try:
            year, month = map(int, month_key.split("-"))
            from datetime import datetime as _dt
            month_start = _dt(year, month, 1)
            if month == 12:
                month_end = _dt(year + 1, 1, 1)
            else:
                month_end = _dt(year, month + 1, 1)
            stmt = stmt.where(Task.created_at >= month_start, Task.created_at < month_end)
        except (ValueError, AttributeError):
            pass
    result = await db.execute(stmt.order_by(Task.created_at.desc()).limit(50))
    tasks = result.scalars().all()

    # Group by leased_by or extracted_data assignee
    by_assignee: dict[str, list[dict[str, Any]]] = {}
    for t in tasks:
        extracted = t.extracted_data or {}
        assignee = str(extracted.get("assignee") or extracted.get("card_holder") or t.leased_by or "Unassigned")
        by_assignee.setdefault(assignee, []).append({
            "task_id": str(t.id)[:8],
            "vendor": extracted.get("vendor_name") or extracted.get("description") or "Unknown",
            "amount": str(extracted.get("amount") or ""),
            "date": str(extracted.get("date") or t.created_at.isoformat()[:10] if t.created_at else ""),
        })

    inv_id = str(invocation.id) if invocation else ""
    cards = []
    for assignee, items in by_assignee.items():
        cards.append({
            "invocationId": inv_id,
            "cardId": f"chase-{assignee[:8]}",
            "type": "invoice_chase_group",
            "title": f"{assignee} — {len(items)} missing",
            "subtitle": f"{len(items)} invoice{'s' if len(items) != 1 else ''} needed",
            "status": "active",
            "payload": {"assignee": assignee, "transactions": items},
            "actions": [
                {"id": "chase_slack", "label": "Chase on Slack", "kind": "primary", "eventType": "submit", "payload": {"recipient": assignee, "channel": "slack"}},
                {"id": "chase_email", "label": "Chase on Email", "kind": "secondary", "eventType": "submit", "payload": {"recipient": assignee, "channel": "email"}},
            ],
        })

    return {"success": True, "data": {"chases": list(by_assignee.values()), "count": len(tasks)}, "cards": cards}


async def _handle_send_chase_message(
    *, db: AsyncSession, args: dict[str, Any], authorized_scope: BusinessScope | None, invocation: "CapabilityInvocation | None" = None, current_user: dict[str, Any] | None = None, **_: Any,
) -> dict[str, Any]:
    """Send a chase message via Slack DM using Agent-Ping."""
    from app.services.agent_ping_client import AgentPingClient
    from app.models.communication import CommunicationRouteLink

    tenant_scope = _require_authorized_scope(authorized_scope, "send_chase_message")
    bp_id = tenant_scope.business_profile_id
    recipient = str(args.get("recipient") or "").strip()
    channel = str(args.get("channel") or "slack").strip().lower()
    transactions = args.get("transactions") or []
    tone = str(args.get("tone") or "friendly").strip()

    # If no transactions array but a task_id is provided, build the transaction from the task
    if not transactions:
        task_id_raw = str(args.get("task_id") or "").strip()
        if task_id_raw and bp_id:
            from app.models.task import Task
            try:
                task_uuid = UUID(task_id_raw) if len(task_id_raw) > 8 else None
                if task_uuid:
                    task_result = await db.execute(
                        select(Task).where(Task.id == task_uuid, Task.business_profile_id == bp_id).limit(1)
                    )
                    task_obj = task_result.scalar_one_or_none()
                else:
                    task_result = await db.execute(
                        select(Task).where(Task.business_profile_id == bp_id).order_by(Task.created_at.desc()).limit(20)
                    )
                    task_obj = None
                    for candidate in task_result.scalars().all():
                        if str(candidate.id)[:8] == task_id_raw[:8]:
                            task_obj = candidate
                            break
                if task_obj:
                    extracted = task_obj.extracted_data or {}
                    transactions = [{
                        "task_id": str(task_obj.id),
                        "vendor": extracted.get("vendor_name") or extracted.get("contact_name") or extracted.get("description") or "Unknown",
                        "amount": str(extracted.get("amount") or extracted.get("total_amount") or ""),
                        "date": str(extracted.get("date") or (task_obj.created_at.isoformat()[:10] if task_obj.created_at else "")),
                    }]
                    # Also extract recipient from task if not set
                    if not recipient:
                        recipient = str(
                            extracted.get("contact_name") or extracted.get("assignee")
                            or extracted.get("card_holder") or extracted.get("owner")
                            or ""
                        ).strip()
            except Exception as exc:
                logger.warning("Failed to build transaction from task_id %s: %s", task_id_raw, exc)

    # Try to extract recipient from transaction data if not explicitly provided
    if not recipient and transactions:
        for t in (transactions if isinstance(transactions, list) else []):
            if isinstance(t, dict):
                candidate = str(
                    t.get("recipient") or t.get("contact_name") or t.get("assignee") or t.get("owner") or ""
                ).strip()
                if candidate:
                    recipient = candidate
                    break

    # Fallback: look up recipient from the task's extracted_data
    if not recipient and transactions and bp_id:
        from app.models.task import Task
        for t in (transactions if isinstance(transactions, list) else []):
            task_id_raw = str(t.get("task_id") or "").strip() if isinstance(t, dict) else ""
            if not task_id_raw:
                continue
            try:
                task_uuid = UUID(task_id_raw) if len(task_id_raw) > 8 else None
                if task_uuid:
                    task_result = await db.execute(
                        select(Task).where(Task.id == task_uuid, Task.business_profile_id == bp_id).limit(1)
                    )
                else:
                    # Short ID prefix match
                    task_result = await db.execute(
                        select(Task).where(Task.business_profile_id == bp_id).limit(20)
                    )
                task_obj = task_result.scalar_one_or_none() if task_uuid else None
                if not task_obj and not task_uuid:
                    for candidate_task in (task_result.scalars().all() if not task_uuid else []):
                        if str(candidate_task.id)[:8] == task_id_raw[:8]:
                            task_obj = candidate_task
                            break
                if task_obj and isinstance(task_obj.extracted_data, dict):
                    candidate = str(
                        task_obj.extracted_data.get("contact_name")
                        or task_obj.extracted_data.get("assignee")
                        or task_obj.extracted_data.get("owner")
                        or task_obj.extracted_data.get("recipient")
                        or ""
                    ).strip()
                    if candidate:
                        recipient = candidate
                        break
            except Exception:
                continue

    # Last resort: if still no transactions, find pending/needs_context tasks for this business
    if not transactions and bp_id:
        from app.models.task import Task
        try:
            task_result = await db.execute(
                select(Task).where(
                    Task.business_profile_id == bp_id,
                    Task.status.in_(["needs_context", "pending"]),
                ).order_by(Task.created_at.desc()).limit(5)
            )
            candidate_tasks = task_result.scalars().all()
            # If recipient is set, try to match tasks by contact_name/assignee
            for t in candidate_tasks:
                ext = t.extracted_data or {}
                task_contact = str(ext.get("contact_name") or ext.get("assignee") or ext.get("card_holder") or "").strip().lower()
                if recipient and task_contact and (recipient.lower() in task_contact or task_contact in recipient.lower()):
                    transactions = [{
                        "task_id": str(t.id),
                        "vendor": ext.get("vendor_name") or ext.get("description") or "Unknown",
                        "amount": str(ext.get("amount") or ""),
                        "date": str(ext.get("date") or (t.created_at.isoformat()[:10] if t.created_at else "")),
                    }]
                    break
            # If still no match, just use the first needs_context task
            if not transactions and candidate_tasks:
                t = candidate_tasks[0]
                ext = t.extracted_data or {}
                transactions = [{
                    "task_id": str(t.id),
                    "vendor": ext.get("vendor_name") or ext.get("description") or "Unknown",
                    "amount": str(ext.get("amount") or ""),
                    "date": str(ext.get("date") or (t.created_at.isoformat()[:10] if t.created_at else "")),
                }]
                if not recipient:
                    recipient = str(ext.get("contact_name") or ext.get("assignee") or ext.get("card_holder") or "").strip()
        except Exception as exc:
            logger.warning("Failed to find transactions for chase: %s", exc)

    if not recipient:
        raise CapabilityExecutionError("recipient is required", status_code=422)
    if not transactions:
        raise CapabilityExecutionError("transactions list is required", status_code=422)

    inv_id = str(invocation.id) if invocation else ""

    # Build the chase message and Slack blocks from transactions
    if len(transactions) == 1:
        t = transactions[0]
        vendor = t.get("vendor", "a transaction")
        amount = t.get("amount", "")
        date = t.get("date", "")
        task_ref = f"TASK-{str(t.get('task_id', ''))[:8]}"
        if tone == "urgent":
            heading = "Urgent: Missing Receipt"
            body = f"We're closing the books and still missing the receipt for *{vendor}* ({amount} on {date}). Please send it ASAP."
        elif tone == "firm":
            heading = "Action Required: Missing Receipt"
            body = f"We need the receipt for *{vendor}* ({amount}, {date}) to close the books. Please send it by end of day tomorrow."
        else:
            heading = "Friendly Reminder: Missing Receipt"
            body = f"We're missing the receipt for *{vendor}* ({amount} on {date}). Could you send it as a reply to this message? I'll match it automatically."
        msg = f"{heading} — {body} Ref: {task_ref}"
        blocks = [
            {"type": "header", "text": {"type": "plain_text", "text": heading, "emoji": True}},
            {"type": "section", "text": {"type": "mrkdwn", "text": body}},
            {"type": "section", "fields": [
                {"type": "mrkdwn", "text": f"*Vendor:*\n{vendor}"},
                {"type": "mrkdwn", "text": f"*Amount:*\n{amount}"},
                {"type": "mrkdwn", "text": f"*Date:*\n{date}"},
                {"type": "mrkdwn", "text": f"*Ref:*\n`{task_ref}`"},
            ]},
            {"type": "divider"},
            {"type": "context", "elements": [
                {"type": "mrkdwn", "text": "Reply to this message with the receipt attached and I'll match it automatically."},
            ]},
        ]
    else:
        items_mrkdwn = "\n".join(f"* *{t.get('vendor', '?')}* — {t.get('amount', '?')} ({t.get('date', '?')})" for t in transactions)
        task_refs = ", ".join(f"`TASK-{str(t.get('task_id', ''))[:8]}`" for t in transactions)
        heading = "Missing Receipts"
        body = f"We're missing receipts for these transactions:\n\n{items_mrkdwn}"
        msg = f"{heading} — {body} Refs: {task_refs}"
        blocks = [
            {"type": "header", "text": {"type": "plain_text", "text": heading, "emoji": True}},
            {"type": "section", "text": {"type": "mrkdwn", "text": body}},
            {"type": "divider"},
            {"type": "context", "elements": [
                {"type": "mrkdwn", "text": f"Refs: {task_refs} | Reply with receipts attached and I'll match them automatically."},
            ]},
        ]

    # Resolve Slack workspace for this business — prefer user-owned routes
    _chase_user_id = UUID(str(current_user.get("id"))) if current_user and current_user.get("id") else None
    route_query = select(CommunicationRouteLink).where(
        CommunicationRouteLink.business_profile_id == bp_id,
        CommunicationRouteLink.provider == "slack",
        CommunicationRouteLink.enabled.is_(True),
    )
    if _chase_user_id:
        route_query = route_query.order_by(
            (CommunicationRouteLink.user_id == _chase_user_id).desc(),
            CommunicationRouteLink.priority.desc(),
        )
    route_query = route_query.limit(1)
    route_result = await db.execute(route_query)
    route = route_result.scalar_one_or_none()

    if not route or not route.account_id:
        # Slack not connected for this business — return card for manual action
        items_summary = ", ".join(f"{t.get('vendor', '?')} ({t.get('amount', '?')})" for t in transactions[:3])
        return {
            "success": True,
            "data": {"sent": False, "channel_used": channel, "status": "no_slack_connection"},
            "cards": [{
                "invocationId": inv_id,
                "cardId": f"chase-nosend-{recipient[:8]}",
                "type": "invoice_chase_sent",
                "title": f"Chase: {recipient}",
                "description": f"Slack is not connected for this workspace. Connect Slack to send chases automatically. Message: {msg[:100]}...",
                "status": "pending",
                "payload": {"recipient": recipient, "channel": channel, "transactions": transactions, "message": msg},
                "actions": [
                    {"id": "connect_slack", "label": "Connect Slack", "kind": "primary", "eventType": "submit"},
                ],
            }],
            "uiActions": [{"type": "toast", "message": "Slack not connected — connect to send chases", "tone": "warning"}],
        }

    # Send via Agent-Ping as a DM
    team_id = route.account_id

    # Resolve recipient name/email to a Slack user ID for DM
    from app.services.slack_member_sync import resolve_slack_user_id
    slack_user_id = await resolve_slack_user_id(
        db,
        business_profile_id=bp_id,
        team_id=team_id,
        recipient=recipient,
    )

    if not slack_user_id:
        return {
            "success": False,
            "data": {"sent": False, "channel_used": channel, "status": "recipient_not_found"},
            "cards": [{
                "invocationId": inv_id,
                "cardId": f"chase-noresolve-{recipient[:8]}",
                "type": "invoice_chase_sent",
                "title": f"Cannot find: {recipient}",
                "description": f"Could not find \"{recipient}\" in the Slack workspace. Check the name or email and try again.",
                "status": "failed",
                "payload": {"recipient": recipient, "channel": channel, "transactions": transactions},
                "actions": [],
            }],
            "uiActions": [{"type": "toast", "message": f"Could not find \"{recipient}\" in Slack workspace", "tone": "error"}],
        }

    session_key = f"chase:{bp_id}:{team_id}:{slack_user_id}"

    # Send DM via Agent-Ping with Block Kit
    try:
        client = AgentPingClient()
        result = await client.send_message(
            session_key=session_key,
            text=msg,
            channel="slack",
            account_id=team_id,
            peer_id=slack_user_id,
            blocks=blocks,
        )
        message_id = str(result.get("message_id") or result.get("id") or "")
    except Exception as exc:
        import logging as _logging
        _logging.getLogger(__name__).warning("Chase Slack send failed: %s", exc)
        return {
            "success": False,
            "data": {"sent": False, "error": str(exc)},
            "uiActions": [{"type": "toast", "message": f"Failed to send Slack message: {exc}", "tone": "error"}],
        }

    # Store chase reference so inbound reply can be matched
    items_summary = ", ".join(f"{t.get('vendor', '?')} ({t.get('amount', '?')})" for t in transactions[:3])

    return {
        "success": True,
        "data": {"sent": True, "channel_used": "slack", "message_id": message_id, "session_key": session_key},
        "cards": [{
            "invocationId": inv_id,
            "cardId": f"chase-sent-{recipient[:8]}",
            "type": "invoice_chase_sent",
            "title": f"Chase sent: {recipient}",
            "subtitle": "Sent via Slack",
            "description": f"Chasing for: {items_summary}",
            "status": "complete",
            "payload": {"recipient": recipient, "channel": "slack", "transactions": transactions, "session_key": session_key, "message_id": message_id},
            "actions": [
                {"id": "view_thread", "label": "View in Slack", "kind": "secondary", "eventType": "submit"},
            ],
        }],
        "uiActions": [{"type": "toast", "message": f"Chase sent to {recipient} on Slack", "tone": "success"}],
    }


async def _handle_batch_chase(
    *, db: AsyncSession, args: dict[str, Any], authorized_scope: BusinessScope | None, invocation: "CapabilityInvocation | None" = None, **_: Any,
) -> dict[str, Any]:
    """Batch chase — stub that delegates to list_pending_chases + send_chase_message."""
    _require_authorized_scope(authorized_scope, "batch_chase")
    # TODO: Implement actual batch sending
    return {"success": True, "data": {"sent_count": 0, "status": "pending_integration", "chases": []},
            "uiActions": [{"type": "toast", "message": "Batch chase capability ready — connect Slack or email to activate", "tone": "info"}]}


async def _handle_check_chase_status(
    *, db: AsyncSession, args: dict[str, Any], authorized_scope: BusinessScope | None, **_: Any,
) -> dict[str, Any]:
    """Check chase response status — stub."""
    _require_authorized_scope(authorized_scope, "check_chase_status")
    return {"success": True, "data": {"chases": [], "responded": 0, "pending": 0}}


async def _handle_scan_inbox_for_invoices(
    *,
    db: AsyncSession,
    scope: dict[str, Any],
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    invocation: "CapabilityInvocation | None" = None,
    **_: Any,
) -> dict[str, Any]:
    """Scan connected email for invoice candidates."""
    tenant_scope = _require_authorized_scope(authorized_scope, "scan_inbox_for_invoices")
    resolved_args = dict(args or {})
    run_sync = bool(resolved_args.pop("_sync", False) or resolved_args.pop("sync", False))
    if isinstance(invocation, CapabilityInvocation) and not run_sync:
        inv_id = str(invocation.id)
        if _schedule_scan_inbox_for_invoices(
            invocation=invocation,
            scope=scope or {},
            args=resolved_args,
            current_user=current_user or {},
            business_profile_id=tenant_scope.business_profile_id,
        ):
            return _scan_inbox_for_invoices_queued_result(inv_id)

    data = await _run_scan_inbox_for_invoices_flow(
        db=db,
        scope=scope or {},
        args=resolved_args,
        current_user=current_user or {},
        business_profile_id=tenant_scope.business_profile_id,
    )
    inv_id = str(invocation.id) if invocation else ""
    return _scan_inbox_for_invoices_complete_result(inv_id, data)


async def _handle_list_business_profiles(
    *,
    db: AsyncSession,
    current_user: dict[str, Any],
    **_: Any,
) -> dict[str, Any]:
    """List business profiles the current user belongs to."""
    profiles = await business_profiles_api.list_business_profiles(
        skip=0, limit=100, db=db, current_user=current_user,
    )
    result: dict[str, Any] = {
        "success": True,
        "data": {"profiles": profiles},
    }
    if not profiles:
        result["agentHint"] = (
            "The user has no business profiles yet. "
            "Guide them to create one using create_business_profile with their business name, "
            "then continue the onboarding flow with set_onboarding_goal."
        )
    return result


async def _handle_get_billing_status(
    *,
    db: AsyncSession,
    scope: dict[str, Any],
    authorized_scope: BusinessScope | None,
    current_user: dict[str, Any] | None = None,
    **_: Any,
) -> dict[str, Any]:
    """Get billing and subscription status for the scoped business profile."""
    bp_id = str(scope.get("businessProfileId") or "").strip()
    if not bp_id and authorized_scope:
        bp_id = str(authorized_scope.business_profile_id)
    try:
        resp = await billing_api.get_billing_customer(
            business_profile_id=bp_id or None,
            current_user=current_user or {},
            db=db,
        )
        return {
            "success": True,
            "data": {"billing": resp.customer, "customerId": resp.customer_id},
        }
    except Exception as exc:
        logger.debug("get_billing_status: billing lookup failed: %s", exc)
        return {
            "success": True,
            "data": {"billing": {}, "unavailable": True},
            "agentHint": (
                "Billing data is not available right now. "
                "Continue the onboarding flow without billing — "
                "the user can set up billing later from Settings."
            ),
        }


async def _handle_get_dashboard_summary(
    *,
    db: AsyncSession,
    scope: dict[str, Any],
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    """Get dashboard summary with task counts for the scoped business profile."""
    if not authorized_scope:
        return {
            "success": True,
            "data": {"summary": {}},
            "agentHint": "No active business profile. Guide the user to select or create one first.",
        }
    bp_id = authorized_scope.business_profile_id
    result = await db.execute(
        select(Task.status, func.count(Task.id))
        .where(Task.business_profile_id == bp_id, Task.deleted_at.is_(None))
        .group_by(Task.status)
    )
    counts = {str(row[0]): row[1] for row in result.all()}
    total = sum(counts.values())
    return {
        "success": True,
        "data": {"summary": {"taskCounts": counts, "totalTasks": total}},
    }


def _worker_progress_card(
    *,
    invocation_id: str,
    capability: str,
    worker_type: str,
    platform: str,
    status: str,
    phase: str,
    title: str,
    status_text: str,
    progress: int,
    subtitle: str | None = None,
    payload: dict[str, Any] | None = None,
    artifact: dict[str, Any] | None = None,
    artifact_title: str | None = None,
    artifact_type: str | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    normalized_payload: dict[str, Any] = {
        "capability": capability,
        "workerType": worker_type,
        "taskId": invocation_id,
        "phase": phase,
        "platform": platform,
        "progress": max(0, min(100, int(progress))),
        "statusText": status_text,
    }
    if payload:
        normalized_payload.update(payload)
    if artifact:
        normalized_payload["artifactPayload"] = artifact
    if artifact_title:
        normalized_payload["artifactTitle"] = artifact_title
    if artifact_type:
        normalized_payload["artifactType"] = artifact_type
    if error:
        normalized_payload["error"] = error
        normalized_payload["output"] = error
    return {
        "invocationId": invocation_id,
        "cardId": f"{capability}:{invocation_id or 'runtime'}",
        "type": "worker_dispatch_progress",
        "status": status,
        "title": title,
        "subtitle": subtitle or worker_type,
        "payload": normalized_payload,
    }


async def _persist_background_invocation_result(
    *,
    invocation_id: UUID,
    result: dict[str, Any],
    status: str,
    error: str | None = None,
) -> None:
    from app.core.database import get_async_session

    try:
        async with get_async_session() as background_db:
            row = await background_db.execute(
                select(CapabilityInvocation).where(CapabilityInvocation.id == invocation_id)
            )
            invocation = row.scalar_one_or_none()
            if invocation is None:
                return
            enriched = _enrich_result_cards(result, invocation=invocation, ui_state=dict(invocation.ui_state or {}))
            invocation.result = _json_safe(enriched)
            invocation.status = status
            invocation.error = error
            invocation.completed_at = datetime.utcnow() if status in {"completed", "failed"} else None
            await background_db.commit()
    except Exception:
        logger.exception("Failed to persist background capability result for %s", invocation_id)


BANK_STATEMENT_INGEST_CAPABILITY = "ingest_bank_statement"
BANK_STATEMENT_INGEST_WORKER_TYPE = "Bank Statement Intake"


def _bank_statement_ingest_queued_result(invocation_id: str, file_name: str | None = None) -> dict[str, Any]:
    return {
        "success": True,
        "message": "Bank statement ingestion queued.",
        "cards": [
            _worker_progress_card(
                invocation_id=invocation_id,
                capability=BANK_STATEMENT_INGEST_CAPABILITY,
                worker_type=BANK_STATEMENT_INGEST_WORKER_TYPE,
                platform="finance",
                status="in_progress",
                phase="queued",
                title="Bank statement ingestion queued",
                status_text="Queued for statement extraction",
                progress=10,
                payload={"fileName": file_name} if file_name else None,
            )
        ],
    }


def _bank_statement_ingest_complete_result(invocation_id: str, data: dict[str, Any]) -> dict[str, Any]:
    tasks_created = int(data.get("tasksCreated") or 0)
    tasks_deduped = int(data.get("tasksDeduped") or 0)
    file_name = str(data.get("fileName") or "").strip()
    subtitle = (
        f"Created {tasks_created} bank transaction task{'s' if tasks_created != 1 else ''}"
        if tasks_created > 0
        else f"No new bank transaction tasks created ({tasks_deduped} duplicates skipped)"
    )
    if file_name:
        subtitle = f"{subtitle} from {file_name}"
    return {
        "success": True,
        "message": subtitle,
        "data": data,
        "cards": [
            _worker_progress_card(
                invocation_id=invocation_id,
                capability=BANK_STATEMENT_INGEST_CAPABILITY,
                worker_type=BANK_STATEMENT_INGEST_WORKER_TYPE,
                platform="finance",
                status="complete",
                phase="completed",
                title="Bank statement ingested",
                status_text="Complete",
                progress=100,
                payload=data,
            )
        ],
        "uiActions": [
            _refresh("tasks"),
            _toast("success", subtitle),
        ],
    }


def _bank_statement_ingest_failed_result(invocation_id: str, error: str) -> dict[str, Any]:
    return {
        "success": False,
        "error": error,
        "cards": [
            _worker_progress_card(
                invocation_id=invocation_id,
                capability=BANK_STATEMENT_INGEST_CAPABILITY,
                worker_type=BANK_STATEMENT_INGEST_WORKER_TYPE,
                platform="finance",
                status="failed",
                phase="failed",
                title="Bank statement ingestion failed",
                status_text="Failed",
                progress=100,
                error=error,
            )
        ],
        "uiActions": [_toast("error", error)],
    }


def _bank_statement_ingest_inputs(
    *,
    args: dict[str, Any],
    scope: dict[str, Any],
) -> dict[str, Any]:
    input_document_id = str(args.get("inputDocumentId") or args.get("input_document_id") or "").strip() or None
    file_url = str(args.get("fileUrl") or args.get("file_url") or "").strip()
    if not file_url:
        attachment = args.get("attachment")
        if isinstance(attachment, dict):
            file_url = str(
                attachment.get("fileUrl")
                or attachment.get("file_url")
                or attachment.get("url")
                or ""
            ).strip()
            if not input_document_id:
                input_document_id = str(
                    attachment.get("inputDocumentId")
                    or attachment.get("input_document_id")
                    or attachment.get("document_id")
                    or ""
                ).strip() or None
    if not file_url and not input_document_id:
        raise CapabilityExecutionError(
            "fileUrl or inputDocumentId is required. Use the pinned bank statement attachment data.",
            status_code=422,
        )
    return {
        "inputDocumentId": input_document_id,
        "fileUrl": file_url,
        "fileName": str(args.get("fileName") or args.get("file_name") or "").strip(),
        "monthKey": str(args.get("monthKey") or args.get("month_key") or scope.get("monthKey") or "").strip() or None,
        "currency": str(args.get("currency") or "").strip() or None,
    }


async def _run_bank_statement_ingest_flow(
    *,
    db: AsyncSession,
    scope: dict[str, Any],
    args: dict[str, Any],
    current_user: dict[str, Any],
    business_profile_id: UUID,
) -> dict[str, Any]:
    normalized = _bank_statement_ingest_inputs(args=args, scope=scope)
    job = await bank_statements_api.create_job(
        payload={
            "business_profile_id": str(business_profile_id),
            "input_file_url": normalized["fileUrl"],
            "input_document_id": normalized["inputDocumentId"],
            "month_key": normalized["monthKey"],
            "currency": normalized["currency"],
        },
        current_user=current_user,
        db=db,
    )
    job_id = str(job.get("job_id") or "").strip()
    if not job_id:
        raise CapabilityExecutionError("Bank statement job did not return a job_id.", status_code=502)
    # Job extraction can take tens of seconds. Do not hold the backend DB
    # transaction open while polling DocCLI; Supabase can close idle
    # transactions before we return to create the reconciliation tasks.
    await db.rollback()

    timeout_seconds = 300
    poll_interval_seconds = 2
    started_at = datetime.utcnow()
    status_payload: dict[str, Any] | None = None
    while True:
        status_payload = await bank_statements_api.get_job(job_id=job_id, current_user=current_user)
        status = str((status_payload or {}).get("status") or "").strip().lower()
        if status in {"completed", "failed"}:
            break
        elapsed = (datetime.utcnow() - started_at).total_seconds()
        if elapsed >= timeout_seconds:
            raise CapabilityExecutionError(
                f"Bank statement extraction timed out after {timeout_seconds} seconds.",
                status_code=504,
            )
        await asyncio.sleep(poll_interval_seconds)

    if not status_payload or str(status_payload.get("status") or "").strip().lower() != "completed":
        error_text = str((status_payload or {}).get("error") or "").strip() or "Bank statement extraction failed."
        raise CapabilityExecutionError(error_text, status_code=502)

    ingest_result = await bank_statements_api.ingest_job(
        job_id=job_id,
        payload={"business_profile_id": str(business_profile_id)},
        db=db,
        current_user=current_user,
    )
    return {
        "jobId": job_id,
        "tasksCreated": int(ingest_result.get("tasks_created") or 0),
        "tasksDeduped": int(ingest_result.get("tasks_deduped") or 0),
        "taskIds": list(ingest_result.get("task_ids") or []),
        "fileName": normalized["fileName"] or None,
        "monthKey": normalized["monthKey"],
    }


async def _run_bank_statement_ingestion_background(
    *,
    invocation_id: UUID,
    scope: dict[str, Any],
    args: dict[str, Any],
    current_user: dict[str, Any],
    business_profile_id: UUID,
) -> None:
    await asyncio.sleep(0.25)
    from app.core.database import get_async_session

    inv_id = str(invocation_id)
    try:
        async with get_async_session() as background_db:
            try:
                data = await _run_bank_statement_ingest_flow(
                    db=background_db,
                    scope=scope,
                    args=args,
                    current_user=current_user,
                    business_profile_id=business_profile_id,
                )
                result = _bank_statement_ingest_complete_result(inv_id, data)
                status = "completed"
                error = None
            except CapabilityExecutionError as exc:
                await background_db.rollback()
                error = exc.message
                result = _bank_statement_ingest_failed_result(inv_id, error)
                status = "failed"
            except Exception as exc:
                await background_db.rollback()
                logger.exception("Bank statement ingestion background worker failed")
                error = str(exc) or "Bank statement ingestion failed."
                result = _bank_statement_ingest_failed_result(inv_id, error)
                status = "failed"

            row = await background_db.execute(
                select(CapabilityInvocation).where(CapabilityInvocation.id == invocation_id)
            )
            invocation = row.scalar_one_or_none()
            if invocation is None:
                return
            enriched = _enrich_result_cards(result, invocation=invocation, ui_state=dict(invocation.ui_state or {}))
            invocation.result = _json_safe(enriched)
            invocation.status = status
            invocation.error = error
            invocation.completed_at = datetime.utcnow()
            await background_db.commit()
    except Exception:
        logger.exception("Failed to persist bank statement ingestion background result")


def _schedule_bank_statement_ingestion(
    *,
    invocation: CapabilityInvocation,
    scope: dict[str, Any],
    args: dict[str, Any],
    current_user: dict[str, Any],
    business_profile_id: UUID,
) -> bool:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return False
    loop.create_task(
        _run_bank_statement_ingestion_background(
            invocation_id=invocation.id,
            scope=dict(scope or {}),
            args=dict(args or {}),
            current_user=dict(current_user or {}),
            business_profile_id=business_profile_id,
        ),
        name=f"bank-statement-ingest:{invocation.id}",
    )
    return True


SCAN_INBOX_INVOICES_CAPABILITY = "scan_inbox_for_invoices"
SCAN_INBOX_INVOICES_WORKER_TYPE = "Invoice Inbox Scan"


def _scan_inbox_for_invoices_queued_result(invocation_id: str) -> dict[str, Any]:
    return {
        "success": True,
        "message": "Invoice inbox scan queued.",
        "cards": [
            _worker_progress_card(
                invocation_id=invocation_id,
                capability=SCAN_INBOX_INVOICES_CAPABILITY,
                worker_type=SCAN_INBOX_INVOICES_WORKER_TYPE,
                platform="finance",
                status="in_progress",
                phase="queued",
                title="Invoice inbox scan queued",
                status_text="Queued for Gmail invoice search",
                progress=10,
            )
        ],
    }


def _scan_inbox_for_invoices_complete_result(invocation_id: str, data: dict[str, Any]) -> dict[str, Any]:
    count = int(data.get("count") or 0)
    return {
        "success": True,
        "data": data,
        "cards": [
            _worker_progress_card(
                invocation_id=invocation_id,
                capability=SCAN_INBOX_INVOICES_CAPABILITY,
                worker_type=SCAN_INBOX_INVOICES_WORKER_TYPE,
                platform="finance",
                status="complete",
                phase="completed",
                title="Invoice inbox scan complete",
                status_text=f"Found {count} candidate invoice email{'s' if count != 1 else ''}",
                progress=100,
                payload={**data, "resultCount": count},
            )
        ],
    }


def _scan_inbox_for_invoices_failed_result(invocation_id: str, error: str) -> dict[str, Any]:
    return {
        "success": False,
        "error": error,
        "cards": [
            _worker_progress_card(
                invocation_id=invocation_id,
                capability=SCAN_INBOX_INVOICES_CAPABILITY,
                worker_type=SCAN_INBOX_INVOICES_WORKER_TYPE,
                platform="finance",
                status="failed",
                phase="failed",
                title="Invoice inbox scan failed",
                status_text="Failed",
                progress=100,
                error=error,
            )
        ],
    }


def _gmail_invoice_query(args: dict[str, Any], scope: dict[str, Any]) -> str:
    query_parts = ["(invoice OR receipt)", "has:attachment"]
    sender = str(args.get("sender_filter") or args.get("senderFilter") or "").strip()
    if sender:
        query_parts.append(f"from:{sender}")
    month_key = str(args.get("month_key") or args.get("monthKey") or scope.get("monthKey") or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}", month_key):
        year = int(month_key[:4])
        month = int(month_key[5:7])
        start = datetime(year, month, 1)
        if month == 12:
            end = datetime(year + 1, 1, 1)
        else:
            end = datetime(year, month + 1, 1)
        query_parts.append(f"after:{start.strftime('%Y/%m/%d')}")
        query_parts.append(f"before:{end.strftime('%Y/%m/%d')}")
    return " ".join(query_parts)


async def _run_scan_inbox_for_invoices_flow(
    *,
    db: AsyncSession,
    scope: dict[str, Any],
    args: dict[str, Any],
    current_user: dict[str, Any],
    business_profile_id: UUID,
) -> dict[str, Any]:
    raw_user_id = str(current_user.get("id") or "").strip()
    try:
        owner_user_id = UUID(raw_user_id)
    except Exception as exc:
        raise CapabilityExecutionError("Invalid authenticated user id", status_code=401) from exc
    query = _gmail_invoice_query(args, scope)
    limit = int(args.get("limit") or 10)
    try:
        emails = await search_google_emails(
            db,
            business_profile_id=business_profile_id,
            owner_user_id=owner_user_id,
            query=query,
            limit=limit,
        )
    except GoogleWorkspaceError as exc:
        raise CapabilityExecutionError(exc.message, status_code=exc.status_code) from exc
    matches = [
        {
            "id": str(item.get("id") or ""),
            "subject": str(item.get("subject") or ""),
            "from": str(item.get("from") or ""),
            "date": str(item.get("date") or ""),
            "snippet": str(item.get("snippet") or ""),
        }
        for item in emails
        if isinstance(item, dict)
    ]
    return {"matches": matches, "count": len(matches), "query": query}


async def _run_scan_inbox_for_invoices_background(
    *,
    invocation_id: UUID,
    scope: dict[str, Any],
    args: dict[str, Any],
    current_user: dict[str, Any],
    business_profile_id: UUID,
) -> None:
    await asyncio.sleep(0.25)
    from app.core.database import get_async_session

    inv_id = str(invocation_id)
    try:
        async with get_async_session() as background_db:
            try:
                data = await _run_scan_inbox_for_invoices_flow(
                    db=background_db,
                    scope=scope,
                    args=args,
                    current_user=current_user,
                    business_profile_id=business_profile_id,
                )
                result = _scan_inbox_for_invoices_complete_result(inv_id, data)
                status = "completed"
                error = None
            except CapabilityExecutionError as exc:
                await background_db.rollback()
                error = exc.message
                result = _scan_inbox_for_invoices_failed_result(inv_id, error)
                status = "failed"
            except Exception as exc:
                await background_db.rollback()
                logger.exception("Invoice inbox scan background worker failed")
                error = str(exc) or "Invoice inbox scan failed."
                result = _scan_inbox_for_invoices_failed_result(inv_id, error)
                status = "failed"
            row = await background_db.execute(
                select(CapabilityInvocation).where(CapabilityInvocation.id == invocation_id)
            )
            invocation = row.scalar_one_or_none()
            if invocation is None:
                return
            enriched = _enrich_result_cards(result, invocation=invocation, ui_state=dict(invocation.ui_state or {}))
            invocation.result = _json_safe(enriched)
            invocation.status = status
            invocation.error = error
            invocation.completed_at = datetime.utcnow()
            await background_db.commit()
    except Exception:
        logger.exception("Failed to persist invoice inbox scan background result")


def _schedule_scan_inbox_for_invoices(
    *,
    invocation: CapabilityInvocation,
    scope: dict[str, Any],
    args: dict[str, Any],
    current_user: dict[str, Any],
    business_profile_id: UUID,
) -> bool:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return False
    loop.create_task(
        _run_scan_inbox_for_invoices_background(
            invocation_id=invocation.id,
            scope=dict(scope or {}),
            args=dict(args or {}),
            current_user=dict(current_user or {}),
            business_profile_id=business_profile_id,
        ),
        name=f"invoice-inbox-scan:{invocation.id}",
    )
    return True


COMPANIES_HOUSE_PACKET_CAPABILITY = "generate_companies_house_filing_packet"
COMPANIES_HOUSE_PACKET_WORKER_TYPE = "Companies House Filing Packet"


def _resolve_source_prompt(args: dict[str, Any], scope: dict[str, Any]) -> str:
    source_prompt = str(args.get("sourcePrompt") or args.get("source_prompt") or "").strip()
    source_ref = str(args.get("sourcePromptRef") or args.get("source_prompt_ref") or "").strip().lower()
    if source_prompt.lower() in {"latest_user_message", "$latest_user_message", "<latest_user_message>"}:
        source_ref = "latest_user_message"
        source_prompt = ""
    if not source_prompt and source_ref in {"", "latest_user_message", "latestusermessage", "last_user_message"}:
        source_prompt = str(scope.get("latestUserMessage") or scope.get("latest_user_message") or "").strip()
    return source_prompt


def _profile_business_name(authorized_scope: BusinessScope | None, fallback: str = "Company") -> str:
    profile = getattr(authorized_scope, "profile", None) if authorized_scope else None
    return (
        str(getattr(profile, "business_name", "") or "").strip()
        or str(getattr(profile, "company_name", "") or "").strip()
        or str(getattr(profile, "name", "") or "").strip()
        or fallback
    )


def _format_packet_values(values: Any) -> str:
    if isinstance(values, dict) and values:
        lines = []
        for key, value in values.items():
            label = str(key).replace("_", " ").strip().title() or "Value"
            if isinstance(value, (dict, list)):
                rendered = json.dumps(value, ensure_ascii=False, indent=2)
            else:
                rendered = str(value)
            lines.append(f"- {label}: {rendered}")
        return "\n".join(lines)
    if isinstance(values, list) and values:
        return "\n".join(f"- {item}" for item in values)
    rendered = str(values or "").strip()
    return f"- {rendered}" if rendered else "- Not provided"


def _build_companies_house_filing_packet_artifact(
    *,
    args: dict[str, Any],
    scope: dict[str, Any],
    business_name: str,
) -> dict[str, Any]:
    source_prompt = _resolve_source_prompt(args, scope)
    filing_intent = str(args.get("filingIntent") or args.get("filing_intent") or "").strip()
    if not filing_intent and source_prompt:
        filing_intent = source_prompt[:180].strip()
    if not filing_intent:
        raise CapabilityExecutionError(
            "Companies House filing packet generation requires filingIntent or sourcePromptRef=latest_user_message.",
            status_code=422,
        )
    company_name = str(args.get("companyName") or args.get("company_name") or "").strip() or business_name
    company_number = str(args.get("companyNumber") or args.get("company_number") or "").strip() or "Not provided"
    form_code = str(args.get("formCode") or args.get("form_code") or "").strip().upper() or "To confirm"
    effective_date = str(args.get("effectiveDate") or args.get("effective_date") or "").strip() or "Not provided"
    current_values = args.get("currentValues") if "currentValues" in args else args.get("current_values")
    proposed_values = args.get("proposedValues") if "proposedValues" in args else args.get("proposed_values")
    title = f"{company_name} - Companies House Filing Packet"
    identifier_seed = re.sub(r"[^a-z0-9]+", "-", f"{company_number}-{form_code}".lower()).strip("-") or "companies-house-filing"
    content = "\n\n".join(
        [
            f"# {title}",
            "## Filing Summary\n"
            f"- Intent: {filing_intent}\n"
            f"- Form: {form_code}\n"
            f"- Company: {company_name}\n"
            f"- Company number: {company_number}\n"
            f"- Effective date: {effective_date}",
            "## Current Register Values\n" + _format_packet_values(current_values),
            "## Proposed Filing Values\n" + _format_packet_values(proposed_values),
            "## Confirmation Gate\n"
            "- Confirm the company selected in WebFiling before entering values.\n"
            "- The user must enter passwords, 2FA codes, and the company authentication code themselves.\n"
            "- Ask for explicit confirmation on the Check your answers screen before submitting.",
            "## Verification Plan\n"
            "- Capture the filing reference after submission.\n"
            "- Verify the change on the public Companies House register in a separate tab.\n"
            "- Report accepted, pending, or rejected status back to the user.",
            "## Source Instructions\n" + (source_prompt or "Not provided"),
        ]
    )
    return {
        "identifier": f"companies-house-filing-{identifier_seed}",
        "title": title,
        "type": "text/markdown",
        "content": content,
    }


def _companies_house_packet_summary(artifact: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": str(artifact.get("title") or "Companies House filing packet").strip(),
        "type": str(artifact.get("type") or "text/markdown").strip(),
        "formCode": str(args.get("formCode") or args.get("form_code") or "").strip().upper() or "To confirm",
        "companyNumber": str(args.get("companyNumber") or args.get("company_number") or "").strip() or None,
        "source": "companies_house_filing_skill",
    }


def _companies_house_packet_queued_result(invocation_id: str) -> dict[str, Any]:
    return {
        "success": True,
        "message": "Companies House filing packet queued.",
        "cards": [
            _worker_progress_card(
                invocation_id=invocation_id,
                capability=COMPANIES_HOUSE_PACKET_CAPABILITY,
                worker_type=COMPANIES_HOUSE_PACKET_WORKER_TYPE,
                platform="legal",
                status="in_progress",
                phase="queued",
                title="Companies House filing packet queued",
                status_text="Queued for filing packet preparation",
                progress=10,
                artifact_title="Companies House filing packet",
                artifact_type="text/markdown",
            )
        ],
    }


def _companies_house_packet_complete_result(invocation_id: str, artifact: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    summary = _companies_house_packet_summary(artifact, args)
    return {
        "success": True,
        "message": "Companies House filing packet generated.",
        "summary": summary,
        "artifactPayload": artifact,
        "cards": [
            _worker_progress_card(
                invocation_id=invocation_id,
                capability=COMPANIES_HOUSE_PACKET_CAPABILITY,
                worker_type=COMPANIES_HOUSE_PACKET_WORKER_TYPE,
                platform="legal",
                status="complete",
                phase="completed",
                title="Companies House filing packet ready",
                status_text="Complete",
                progress=100,
                payload={"summary": summary},
                artifact=artifact,
            )
        ],
    }


def _companies_house_packet_failed_result(invocation_id: str, error: str) -> dict[str, Any]:
    return {
        "success": False,
        "error": error,
        "cards": [
            _worker_progress_card(
                invocation_id=invocation_id,
                capability=COMPANIES_HOUSE_PACKET_CAPABILITY,
                worker_type=COMPANIES_HOUSE_PACKET_WORKER_TYPE,
                platform="legal",
                status="failed",
                phase="failed",
                title="Companies House filing packet failed",
                status_text="Failed",
                progress=100,
                error=error,
            )
        ],
    }


async def _run_companies_house_packet_background(
    *,
    invocation_id: UUID,
    args: dict[str, Any],
    scope: dict[str, Any],
    business_name: str,
) -> None:
    await asyncio.sleep(0.25)
    inv_id = str(invocation_id)
    try:
        artifact = _build_companies_house_filing_packet_artifact(
            args=args,
            scope=scope,
            business_name=business_name,
        )
        result = _companies_house_packet_complete_result(inv_id, artifact, args)
        await _persist_background_invocation_result(invocation_id=invocation_id, result=result, status="completed")
    except CapabilityExecutionError as exc:
        result = _companies_house_packet_failed_result(inv_id, exc.message)
        await _persist_background_invocation_result(
            invocation_id=invocation_id,
            result=result,
            status="failed",
            error=exc.message,
        )
    except Exception as exc:
        logger.exception("Companies House filing packet background generation failed")
        error = str(exc) or "Companies House filing packet generation failed."
        result = _companies_house_packet_failed_result(inv_id, error)
        await _persist_background_invocation_result(
            invocation_id=invocation_id,
            result=result,
            status="failed",
            error=error,
        )


def _schedule_companies_house_packet_generation(
    *,
    invocation: CapabilityInvocation,
    args: dict[str, Any],
    scope: dict[str, Any],
    business_name: str,
) -> bool:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return False
    loop.create_task(
        _run_companies_house_packet_background(
            invocation_id=invocation.id,
            args=dict(args or {}),
            scope=dict(scope or {}),
            business_name=business_name,
        ),
        name=f"companies-house-packet:{invocation.id}",
    )
    return True


FINANCIAL_MODEL_WORKBOOK_CAPABILITY = "generate_financial_model_workbook"
FINANCIAL_MODEL_WORKBOOK_WORKER_TYPE = "Financial Model Workbook"
FINANCIAL_MODEL_WORKBOOK_ARTIFACT_TYPE = "application/vnd.stimulir.workbook+json"


def _financial_model_workbook_card_id(invocation_id: str) -> str:
    return f"financial-model-workbook:{invocation_id or 'runtime'}"


def _financial_model_workbook_summary(artifact: dict[str, Any]) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "title": str(artifact.get("title") or "Financial model workbook").strip(),
        "type": str(artifact.get("type") or "").strip(),
        "source": "financial_modeling_skill",
    }
    try:
        parsed = json.loads(str(artifact.get("content") or "{}"))
        sheets = ((parsed.get("model") or {}).get("sheets") or []) if isinstance(parsed, dict) else []
        if isinstance(sheets, list):
            summary["sheets"] = len(sheets)
    except Exception:
        pass
    return summary


def _financial_model_workbook_worker_card(
    *,
    invocation_id: str,
    status: str,
    phase: str,
    title: str,
    status_text: str,
    progress: int,
    summary: dict[str, Any] | None = None,
    artifact: dict[str, Any] | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "capability": FINANCIAL_MODEL_WORKBOOK_CAPABILITY,
        "workerType": FINANCIAL_MODEL_WORKBOOK_WORKER_TYPE,
        "taskId": invocation_id,
        "phase": phase,
        "platform": "finance",
        "progress": progress,
        "statusText": status_text,
    }
    if summary:
        payload["summary"] = summary
    if artifact:
        payload["artifactPayload"] = artifact
    if error:
        payload["error"] = error
        payload["output"] = error
    return {
        "invocationId": invocation_id,
        "cardId": _financial_model_workbook_card_id(invocation_id),
        "type": "worker_dispatch_progress",
        "status": status,
        "title": title,
        "subtitle": "Financial Modeling skill",
        "payload": payload,
    }


def _financial_model_workbook_queued_result(invocation_id: str) -> dict[str, Any]:
    return {
        "success": True,
        "message": "Financial model workbook generation queued.",
        "cards": [
            _financial_model_workbook_worker_card(
                invocation_id=invocation_id,
                status="in_progress",
                phase="queued",
                title="Financial model workbook queued",
                status_text="Queued for workbook generation",
                progress=10,
            )
        ],
    }


def _financial_model_workbook_complete_result(invocation_id: str, artifact: dict[str, Any]) -> dict[str, Any]:
    summary = _financial_model_workbook_summary(artifact)
    return {
        "success": True,
        "message": "Financial model workbook artifact generated.",
        "summary": summary,
        "artifactPayload": artifact,
        "cards": [
            _financial_model_workbook_worker_card(
                invocation_id=invocation_id,
                status="complete",
                phase="completed",
                title="Financial model workbook ready",
                status_text="Complete",
                progress=100,
                summary=summary,
                artifact=artifact,
            )
        ],
    }


def _financial_model_workbook_failed_result(invocation_id: str, error: str) -> dict[str, Any]:
    return {
        "success": False,
        "error": error,
        "cards": [
            _financial_model_workbook_worker_card(
                invocation_id=invocation_id,
                status="failed",
                phase="failed",
                title="Financial model workbook failed",
                status_text="Failed",
                progress=100,
                error=error,
            )
        ],
    }


async def _run_financial_model_workbook_generation_background(
    *,
    invocation_id: UUID,
    resolved_args: dict[str, Any],
    scope: dict[str, Any],
    business_name: str,
) -> None:
    # Let the request transaction commit the queued invocation before this task
    # re-opens it in its own database session.
    await asyncio.sleep(0.25)
    from app.core.database import get_async_session
    from app.services.financial_model_workbook import FinancialModelInputError, build_financial_model_workbook_artifact

    inv_id = str(invocation_id)
    try:
        artifact = build_financial_model_workbook_artifact(
            resolved_args,
            business_name=business_name,
            month_key=str((scope or {}).get("monthKey") or ""),
        )
        result = _financial_model_workbook_complete_result(inv_id, artifact)
        status = "completed"
        error = None
    except FinancialModelInputError as exc:
        error = str(exc)
        result = _financial_model_workbook_failed_result(inv_id, error)
        status = "failed"
    except Exception as exc:
        logger.exception("Financial model workbook background generation failed")
        error = str(exc) or "Financial model workbook generation failed."
        result = _financial_model_workbook_failed_result(inv_id, error)
        status = "failed"

    try:
        async with get_async_session() as background_db:
            row = await background_db.execute(
                select(CapabilityInvocation).where(CapabilityInvocation.id == invocation_id)
            )
            invocation = row.scalar_one_or_none()
            if invocation is None:
                return
            enriched = _enrich_result_cards(result, invocation=invocation, ui_state=dict(invocation.ui_state or {}))
            invocation.result = _json_safe(enriched)
            invocation.status = status
            invocation.error = error
            invocation.completed_at = datetime.utcnow()
            await background_db.commit()
    except Exception:
        logger.exception("Failed to persist financial model workbook background result")


def _schedule_financial_model_workbook_generation(
    *,
    invocation: CapabilityInvocation,
    resolved_args: dict[str, Any],
    scope: dict[str, Any],
    business_name: str,
) -> bool:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return False
    loop.create_task(
        _run_financial_model_workbook_generation_background(
            invocation_id=invocation.id,
            resolved_args=dict(resolved_args),
            scope=dict(scope or {}),
            business_name=business_name,
        ),
        name=f"financial-model-workbook:{invocation.id}",
    )
    return True


async def _handle_generate_financial_model_workbook(
    *,
    scope: dict[str, Any],
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
    invocation: CapabilityInvocation | None = None,
    **_: Any,
) -> dict[str, Any]:
    """Compile a workbook artifact from Financial Modeling skill arguments."""
    from app.services.choreo_orchestrate import (
        consume_retry_hint,
        format_retry_hint_block,
    )
    from app.services.financial_model_workbook import FinancialModelInputError, build_financial_model_workbook_artifact

    resolved_args = dict(args or {})
    # Choreo's verifier→worker retry-hint loop: when a prior attempt was
    # rejected (e.g. malformed JSON in the assumptions extraction), the
    # runner stages a structured hint on the next attempt's args. Pop
    # it here, append it to the user-facing source prompt, and the
    # inner LLM extractor sees the rejection + remediation directly.
    _retry_hint = consume_retry_hint(resolved_args)
    source_prompt = str(
        resolved_args.get("sourcePrompt")
        or resolved_args.get("source_prompt")
        or ""
    ).strip()
    source_ref = str(
        resolved_args.get("sourcePromptRef")
        or resolved_args.get("source_prompt_ref")
        or ""
    ).strip().lower()
    if source_prompt.lower() in {"latest_user_message", "$latest_user_message", "<latest_user_message>"}:
        source_ref = "latest_user_message"
        source_prompt = ""
    if not source_prompt and source_ref in {"", "latest_user_message", "latestusermessage", "last_user_message"}:
        source_prompt = str(
            (scope or {}).get("latestUserMessage")
            or (scope or {}).get("latest_user_message")
            or ""
        ).strip()
    if not source_prompt:
        raise CapabilityExecutionError(
            "Financial model workbook generation requires sourcePrompt or sourcePromptRef=latest_user_message.",
            status_code=422,
        )
    # Append the structured retry hint (if any) to the source prompt so
    # the inner LLM extraction call sees the rejection + remediation
    # alongside the user's original ask. format_retry_hint_block returns
    # the empty string when no hint is staged, so this is a no-op on
    # first attempts.
    retry_hint_block = format_retry_hint_block(_retry_hint)
    if retry_hint_block:
        source_prompt = f"{source_prompt}\n\n{retry_hint_block}"
    resolved_args["sourcePrompt"] = source_prompt

    profile = getattr(authorized_scope, "profile", None) if authorized_scope else None
    business_name = (
        str(getattr(profile, "business_name", "") or "").strip()
        or str(getattr(profile, "company_name", "") or "").strip()
        or str(getattr(profile, "name", "") or "").strip()
        or "Stimulir"
    )
    run_sync = bool(resolved_args.pop("_sync", False) or resolved_args.pop("sync", False))
    if isinstance(invocation, CapabilityInvocation):
        invocation.args = _json_safe(resolved_args)
    if isinstance(invocation, CapabilityInvocation) and not run_sync:
        inv_id = str(invocation.id)
        if _schedule_financial_model_workbook_generation(
            invocation=invocation,
            resolved_args=resolved_args,
            scope=scope or {},
            business_name=business_name,
        ):
            return _financial_model_workbook_queued_result(inv_id)

    # LLM-driven extraction is the ONLY extraction path.
    # No silent regex fallback: a failed extraction surfaces as a
    # capability error so the chat / progress page sees a real
    # postmortem instead of a quietly-different workbook.
    # Programmatic callers passing structured assumptions skip
    # extraction; their behavior is unchanged.
    from app.services.financial_model_workbook import has_structured_financial_model_assumptions

    if not has_structured_financial_model_assumptions(resolved_args):
        from app.services.financial_model_extraction import (
            FinancialModelExtractionError,
            extract_financial_model_assumptions,
        )

        try:
            extracted = await extract_financial_model_assumptions(
                source_prompt=source_prompt,
                currency=str(resolved_args.get("currency") or "").strip() or None,
                timeline_months=(
                    int(resolved_args["timelineMonths"])
                    if resolved_args.get("timelineMonths") is not None
                    else None
                ),
                title=str(resolved_args.get("title") or "").strip() or None,
                model_hint=(
                    str(getattr(settings, "DEFAULT_AGENT_MODEL", "") or "").strip()
                    or None
                ),
            )
        except FinancialModelExtractionError as exc:
            raise CapabilityExecutionError(
                f"financial model assumption extraction failed: {exc}",
                status_code=422,
            ) from exc

        existing = resolved_args.get("assumptions")
        if isinstance(existing, dict):
            merged = {**existing, **(extracted.get("assumptions") or extracted)}
        else:
            # Extractor's response IS the assumptions block
            merged = dict(extracted)
        # Pull non-assumption top-level fields that the extractor
        # may surface (currency / timelineMonths) up to args so the
        # compiler picks them up.
        for promoted in ("currency", "timelineMonths"):
            if promoted in merged and resolved_args.get(promoted) in (None, ""):
                resolved_args[promoted] = merged.pop(promoted)
        resolved_args["assumptions"] = merged

        # Blank sourcePrompt before handing off to the compiler. The
        # compiler's legacy regex code reads sourcePrompt for any field
        # absent from structured args; with an empty string it can
        # only read the structured assumptions the LLM produced. This
        # is what makes the LLM the SOLE extractor on the chat path.
        resolved_args["sourcePrompt"] = ""

    try:
        artifact = build_financial_model_workbook_artifact(
            resolved_args,
            business_name=business_name,
            month_key=str((scope or {}).get("monthKey") or ""),
        )
    except FinancialModelInputError as exc:
        raise CapabilityExecutionError(str(exc), status_code=422) from exc
    inv_id = str(invocation.id) if invocation else ""
    return _financial_model_workbook_complete_result(inv_id, artifact)


async def _handle_generate_companies_house_filing_packet(
    *,
    scope: dict[str, Any],
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
    invocation: CapabilityInvocation | None = None,
    **_: Any,
) -> dict[str, Any]:
    """Prepare a reviewable Companies House filing packet artifact."""
    _require_authorized_scope(authorized_scope, "generate_companies_house_filing_packet")
    resolved_args = dict(args or {})
    source_prompt = _resolve_source_prompt(resolved_args, scope or {})
    if source_prompt:
        resolved_args["sourcePrompt"] = source_prompt
    business_name = _profile_business_name(authorized_scope, fallback="Company")
    run_sync = bool(resolved_args.pop("_sync", False) or resolved_args.pop("sync", False))
    if isinstance(invocation, CapabilityInvocation) and not run_sync:
        inv_id = str(invocation.id)
        if _schedule_companies_house_packet_generation(
            invocation=invocation,
            args=resolved_args,
            scope=scope or {},
            business_name=business_name,
        ):
            return _companies_house_packet_queued_result(inv_id)

    artifact = _build_companies_house_filing_packet_artifact(
        args=resolved_args,
        scope=scope or {},
        business_name=business_name,
    )
    inv_id = str(invocation.id) if invocation else ""
    return _companies_house_packet_complete_result(inv_id, artifact, resolved_args)


# ── Legal-ops choreo_orchestrate handlers ──────────────────────────────────


async def _emit_choreo_orchestrate_event(plan_id: str) -> None:
    """Best-effort: emit choreo_orchestrate.plan_published. Logged-and-
    swallowed so a Choreo outage doesn't block the gateway response."""
    try:
        from app.services.choreo_orchestrate import DEFAULT_TRIGGER_EVENT
        from app.services.choreo_runtime import choreo

        send = getattr(choreo, "send", None) or getattr(choreo, "send_event", None)
        if send is None:
            raise RuntimeError("shared Choreo client has no send method")

        await send(
            DEFAULT_TRIGGER_EVENT,
            {"plan_id": plan_id},
            idempotency_key=f"choreo_orchestrate:{plan_id}",
        )
    except Exception as exc:
        logger.warning(
            "capabilities_gateway: failed to emit plan_published event "
            "for plan_id=%s: %s",
            plan_id,
            exc,
        )


def _legal_review_card(
    *,
    invocation_id: str,
    plan_id: str,
    summary: str,
    expected_artifact: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Card the user sees in chat while the choreo plan runs.

    Renders inline via ExtAppCardHost's choreo_orchestrate_plan body:
    progress bar across tasks, per-task status with verdict / failure
    chips, and the workbook artifact embedded once build-workbook
    handoff lands. No external action button — the body subscribes to
    the plan's SSE stream itself.
    """
    payload: dict[str, Any] = {
        "invocationId": invocation_id,
        "planId": plan_id,
        "appId": "choreo-orchestrate-plan",
        "viewPath": f"/choreo-orchestrate/plans/{plan_id}",
    }
    if expected_artifact:
        payload["expectedArtifact"] = expected_artifact

    return {
        "cardId": f"choreo-plan:{plan_id}",
        "type": "choreo_orchestrate_plan",
        "status": "in_progress",
        "title": summary[:120] or "Choreo plan running",
        "subtitle": "Live handoff stream",
        "payload": payload,
    }


def _engineering_code_runtime_prompt(args: dict[str, Any], scope: dict[str, Any]) -> str:
    prompt = str(args.get("taskPrompt") or args.get("prompt") or "").strip()
    if prompt:
        return prompt
    source_prompt = _resolve_source_prompt(args, scope)
    if source_prompt:
        return source_prompt
    return str(scope.get("latestUserMessage") or scope.get("latest_user_message") or "").strip()


def _engineering_context_snapshot(args: dict[str, Any]) -> dict[str, Any]:
    snapshot = args.get("contextSnapshot") or args.get("context_snapshot")
    return dict(snapshot) if isinstance(snapshot, dict) else {}


def _engineering_handoff_evidence(args: dict[str, Any]) -> dict[str, Any]:
    handoffs = args.get("_choreo_verified_handoffs")
    if not isinstance(handoffs, list):
        return {}
    for handoff in reversed(handoffs):
        if not isinstance(handoff, dict):
            continue
        evidence = handoff.get("evidence")
        if isinstance(evidence, dict):
            return dict(evidence)
    return {}


def _engineering_handoff_summary(args: dict[str, Any]) -> str:
    handoffs = args.get("_choreo_verified_handoffs")
    if not isinstance(handoffs, list):
        return ""
    for handoff in reversed(handoffs):
        if isinstance(handoff, dict):
            summary = str(handoff.get("summary") or "").strip()
            if summary:
                return summary
    return ""


async def _ensure_engineering_code_runtime_session(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    scope: dict[str, Any],
    current_user: dict[str, Any],
    business_profile_id: UUID,
    create_if_missing: bool = True,
) -> dict[str, Any]:
    from app.services.code_runtime_service import code_runtime_service
    from app.services.coding_runtime_client import CodingRuntimeClient, CodingRuntimeClientError
    from app.services.coding_runtime_contract import CodingRuntimeSessionRequest
    from app.services.mcp_bootstrap import bootstrap_engineering_ops_mcp_files
    from app.services.workspace_tool_runtime_orchestrator import WorkspaceToolRuntimeOrchestrator

    prompt = _engineering_code_runtime_prompt(args, scope)
    if not prompt:
        raise CapabilityExecutionError("Engineering Choreo task requires taskPrompt or latest user message.", status_code=422)

    context_snapshot = _engineering_context_snapshot(args)
    orchestrator = WorkspaceToolRuntimeOrchestrator()
    workspace_path = str(
        args.get("workspacePath")
        or args.get("workspace_path")
        or context_snapshot.get("workspacePath")
        or context_snapshot.get("workspace_path")
        or orchestrator._resolve_workspace_path(context_snapshot, business_profile_id=business_profile_id)
    ).strip() or "/workspace"
    actor_user_id = str(
        args.get("userId")
        or args.get("user_id")
        or scope.get("userId")
        or scope.get("user_id")
        or current_user.get("id")
        or ""
    ).strip()
    if not actor_user_id:
        raise CapabilityExecutionError("Engineering Choreo task requires an actor user id.", status_code=422)
    actor_user = {
        **dict(current_user or {}),
        "id": actor_user_id,
    }
    repo_context = await orchestrator._resolve_workspace_repo_context(
        db=db,
        business_profile_id=business_profile_id,
        current_user=actor_user,
        context=context_snapshot,
        prompt=prompt,
        workspace_path=workspace_path,
    )

    base_session_id = str(
        args.get("developerSessionId")
        or args.get("developer_session_id")
        or args.get("chatSessionId")
        or args.get("chat_session_id")
        or scope.get("chatSessionId")
        or scope.get("sessionId")
        or "engineering-choreo"
    ).strip()
    if repo_context is None:
        workspace_mode = "scratch"
        runtime_session_id = f"{base_session_id}:scratch:schema:choreo-wsscratch-v1"
    else:
        workspace_mode = "repo"
        repo_session_suffix = f"{repo_context.owner}--{repo_context.name}".replace("/", "--")
        runtime_session_id = f"{base_session_id}:repo:{repo_session_suffix}:schema:choreo-wsrepo-v1"
    repo_root = repo_context.clone_path if repo_context is not None else workspace_path
    permission_mode = str(
        args.get("permissionMode")
        or args.get("permission_mode")
        or context_snapshot.get("permissionMode")
        or context_snapshot.get("permission_mode")
        or "bypass"
    ).strip() or "bypass"
    coding_intent = str(args.get("codingIntent") or args.get("coding_intent") or "implementation").strip() or "implementation"
    runtime_context_metadata = {
        "surfaceMode": "choreo",
        "threadType": str(context_snapshot.get("threadType") or context_snapshot.get("thread_type") or ""),
        "tenantWorkspaceRoot": workspace_path,
        "repoRoot": repo_root,
        "workspaceMode": workspace_mode,
        "linearIdentifiers": context_snapshot.get("linearIdentifiers") or context_snapshot.get("linear_identifiers") or [],
        "pinnedTasks": context_snapshot.get("pinnedTasks") or context_snapshot.get("pinned_tasks") or [],
        "choreoPlanSessionId": str(scope.get("chatSessionId") or scope.get("sessionId") or ""),
    }
    if repo_context is not None:
        runtime_context_metadata["repo"] = {
            "provider": "github",
            "owner": repo_context.owner,
            "name": repo_context.name,
            "fullName": repo_context.full_name,
            "clonePath": repo_context.clone_path,
        }

    client = CodingRuntimeClient(timeout_seconds=float(args.get("timeoutSeconds") or args.get("timeout_seconds") or 900))
    session_reused = False
    try:
        session_metadata = await client.get_session(runtime_session_id)
        session_reused = True
    except CodingRuntimeClientError as exc:
        if exc.status_code != 404 or not create_if_missing:
            raise
        await client.create_session(
            CodingRuntimeSessionRequest(
                session_id=runtime_session_id,
                chat_mode="workspace",
                ops_domain="engineering",
                cwd=repo_root,
                user_id=actor_user_id,
                business_profile_id=str(business_profile_id),
                permission_mode=permission_mode,
                coding_intent=coding_intent,
                metadata=runtime_context_metadata,
            )
        )
        session_metadata = await client.get_session(runtime_session_id)

    if not session_reused:
        await code_runtime_service.ensure_workspace_exists(runtime_session_id, workspace_path=workspace_path)
        owner_user_id: UUID | None = None
        if repo_context is not None and repo_context.integration_owner_user_id is not None:
            owner_user_id = repo_context.integration_owner_user_id
        else:
            with contextlib.suppress(Exception):
                owner_user_id = UUID(actor_user_id)
        try:
            await bootstrap_engineering_ops_mcp_files(
                db,
                business_profile_id=business_profile_id,
                sandbox_session_id=runtime_session_id,
                owner_user_id=owner_user_id,
            )
        except Exception as exc:
            logger.warning("engineering choreo MCP bootstrap failed for %s: %s", runtime_session_id, exc)
        if repo_context is not None:
            await code_runtime_service.clone_repo_for_session(
                runtime_session_id,
                owner=repo_context.owner,
                name=repo_context.name,
                clone_path=repo_context.clone_path,
                access_token=repo_context.access_token,
            )

    return {
        "developerSessionId": runtime_session_id,
        "sessionMetadata": session_metadata,
        "sessionReused": session_reused,
        "workspaceMode": workspace_mode,
        "workspacePath": workspace_path,
        "cwd": repo_root,
        "repo": (
            {
                "owner": repo_context.owner,
                "name": repo_context.name,
                "fullName": repo_context.full_name,
                "clonePath": repo_context.clone_path,
            }
            if repo_context is not None
            else None
        ),
        "permissionMode": permission_mode,
        "codingIntent": coding_intent,
        "actorUserId": actor_user_id,
    }


async def _handle_prepare_engineering_code_runtime(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    scope: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "run_choreo_engineering_task")
    session = await _ensure_engineering_code_runtime_session(
        db=db,
        args=args,
        scope=scope or {},
        current_user=current_user,
        business_profile_id=tenant_scope.business_profile_id,
    )
    return {
        "success": True,
        "summary": (
            f"code-runtime ready at {session['cwd']}"
            if session.get("repo")
            else "code-runtime scratch workspace ready"
        ),
        "developerSessionId": session["developerSessionId"],
        "workspaceMode": session["workspaceMode"],
        "repo": session.get("repo"),
        "cwd": session["cwd"],
        "sessionReused": session["sessionReused"],
    }


async def _handle_run_engineering_code_runtime_task(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    scope: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    from app.services.coding_runtime_client import CodingRuntimeClient
    from app.services.coding_runtime_contract import CodingRuntimeMessageRequest
    from app.services.workspace_tool_runtime_orchestrator import WorkspaceToolRuntimeOrchestrator

    tenant_scope = _require_authorized_scope(authorized_scope, "run_choreo_engineering_task")
    prompt = _engineering_code_runtime_prompt(args, scope or {})
    if not prompt:
        raise CapabilityExecutionError("Engineering Choreo task requires taskPrompt or latest user message.", status_code=422)
    session = await _ensure_engineering_code_runtime_session(
        db=db,
        args=args,
        scope=scope or {},
        current_user=current_user,
        business_profile_id=tenant_scope.business_profile_id,
    )
    # Release any DB transaction before waiting on the long Agent OS stream.
    with contextlib.suppress(Exception):
        await db.commit()

    client = CodingRuntimeClient(timeout_seconds=float(args.get("timeoutSeconds") or args.get("timeout_seconds") or 900))
    session_metadata = await client.get_session(session["developerSessionId"])
    event_offset = int(session_metadata.get("eventCount") or 0)
    system_prompt = str(args.get("systemPrompt") or args.get("system_prompt") or "").strip() or None
    effective_system_prompt = WorkspaceToolRuntimeOrchestrator._apply_workspace_repo_root_contract(
        system_prompt,
        workspace_path=str(session.get("workspacePath") or "/workspace"),
        repo_clone_path=str(session.get("cwd") or "") if session.get("repo") else None,
    )
    await client.send_message(
        session["developerSessionId"],
        CodingRuntimeMessageRequest(
            message=prompt,
            system_prompt=effective_system_prompt,
            metadata={
                "chatMode": "workspace",
                "codingIntent": session.get("codingIntent") or "implementation",
                "opsDomain": "engineering",
                "tenantWorkspaceRoot": session.get("workspacePath"),
                "repoRoot": session.get("cwd"),
                "workspaceMode": session.get("workspaceMode"),
                "choreo": True,
            },
        ),
    )

    assistant_text_parts: list[str] = []
    reasoning_chars = 0
    tool_calls: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    terminal: dict[str, Any] | None = None
    status_updates: list[dict[str, Any]] = []
    async for event in client.stream_events(session["developerSessionId"], offset=event_offset):
        event_type = str(event.get("type") or "")
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        if event_type == "item.delta":
            delta = str(data.get("delta") or "")
            if data.get("content_type") == "reasoning":
                reasoning_chars += len(delta)
            elif delta:
                assistant_text_parts.append(delta)
        elif event_type in {"tool_call_start", "tool_call_result", "tool_call_error"}:
            tool_calls.append(
                {
                    "type": event_type,
                    "tool": data.get("tool_name"),
                    "toolCallId": data.get("tool_call_id"),
                    "arguments": data.get("arguments"),
                    "output": data.get("output"),
                    "error": data.get("error"),
                }
            )
        elif event_type == "status_update":
            status_updates.append(data)
        elif event_type == "error":
            errors.append(data)
        elif event_type == "turn.ended":
            terminal = data
            break
    assistant_text = "".join(assistant_text_parts).strip()
    if errors:
        return {
            "success": False,
            "error": errors[-1].get("message") or errors[-1].get("error") or "code-runtime error",
            "errorCode": errors[-1].get("code") or errors[-1].get("error_code"),
            "developerSessionId": session["developerSessionId"],
            "terminal": terminal,
            "toolCalls": tool_calls,
        }
    if not terminal:
        return {
            "success": False,
            "error": "code-runtime stream ended before turn.ended",
            "errorCode": "code_runtime_no_terminal_event",
            "developerSessionId": session["developerSessionId"],
            "toolCalls": tool_calls,
        }
    return {
        "success": True,
        "summary": assistant_text[:500] or "code-runtime turn completed",
        "message": assistant_text[:500] or "code-runtime turn completed",
        "developerSessionId": session["developerSessionId"],
        "actionId": f"{session['developerSessionId']}:turn:{datetime.utcnow().isoformat()}",
        "assistantText": assistant_text,
        "terminal": terminal,
        "toolCalls": tool_calls,
        "reasoningChars": reasoning_chars,
        "statusUpdates": status_updates,
        "repo": session.get("repo"),
        "cwd": session.get("cwd"),
        "workspaceMode": session.get("workspaceMode"),
    }


async def _handle_collect_engineering_code_runtime_result(
    *,
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    _require_authorized_scope(authorized_scope, "run_choreo_engineering_task")
    evidence = _engineering_handoff_evidence(args)
    developer_session_id = str(evidence.get("developerSessionId") or "").strip()
    assistant_text = str(evidence.get("assistantText") or "").strip()
    terminal = evidence.get("terminal") if isinstance(evidence.get("terminal"), dict) else {}
    if not developer_session_id:
        return {"success": False, "error": "No developerSessionId found in implementation handoff."}
    return {
        "success": True,
        "summary": assistant_text[:500] or _engineering_handoff_summary(args) or "implementation evidence collected",
        "developerSessionId": developer_session_id,
        "assistantText": assistant_text,
        "terminal": terminal,
        "toolCalls": evidence.get("toolCalls") or [],
        "repo": evidence.get("repo"),
        "cwd": evidence.get("cwd"),
        "workspaceMode": evidence.get("workspaceMode"),
    }


async def _handle_verify_engineering_code_runtime_result(
    *,
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    from app.services.choreo_orchestrate import diagnose_for_evidence

    _require_authorized_scope(authorized_scope, "run_choreo_engineering_task")
    evidence = _engineering_handoff_evidence(args)
    terminal = evidence.get("terminal") if isinstance(evidence.get("terminal"), dict) else {}
    stop_reason = str(terminal.get("stopReason") or terminal.get("stop_reason") or "").strip()
    developer_session_id = str(evidence.get("developerSessionId") or "").strip()
    if not developer_session_id:
        # Run diagnosis on the worker evidence — the assistant text + tool
        # calls collected from Pi may surface a specific failure mode the
        # runner can replay back as a retry hint.
        diagnosis = diagnose_for_evidence({"evidence": evidence})
        return {
            "success": False,
            "error": "Verifier could not find developer session evidence.",
            **diagnosis,
        }
    if stop_reason and stop_reason not in {"end_turn", "completed", "success"}:
        diagnosis = diagnose_for_evidence({"evidence": evidence})
        return {
            "success": False,
            "error": f"code-runtime ended with stopReason={stop_reason}",
            "developerSessionId": developer_session_id,
            "terminal": terminal,
            **diagnosis,
        }
    return {
        "success": True,
        "summary": f"Verified code-runtime turn for {developer_session_id}",
        "developerSessionId": developer_session_id,
        "terminal": terminal,
        "verdict": "live-ui-verified",
    }


async def _handle_sync_engineering_code_runtime_result(
    *,
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    _require_authorized_scope(authorized_scope, "run_choreo_engineering_task")
    evidence = _engineering_handoff_evidence(args)
    developer_session_id = str(evidence.get("developerSessionId") or "").strip()
    return {
        "success": True,
        "summary": (
            f"Engineering Choreo result synced for {developer_session_id}"
            if developer_session_id
            else "Engineering Choreo result synced"
        ),
        "developerSessionId": developer_session_id or None,
        "delivery": {
            "status": "synced",
            "target": "stimulir_engineering_workspace",
        },
    }


async def _handle_run_choreo_engineering_task(
    *,
    args: dict[str, Any],
    scope: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    invocation: "CapabilityInvocation | None" = None,
    **_: Any,
) -> dict[str, Any]:
    """Publish an Engineering Choreo plan. Choreo supervises durability;
    Agent OS + Pi remains the only coding executor."""
    from app.services.choreo_orchestrate import dispatch_engineering_task

    tenant_scope = _require_authorized_scope(authorized_scope, "run_choreo_engineering_task")
    invocation_id = str(invocation.id) if invocation else ""
    session_id = (
        str((scope or {}).get("chatSessionId") or (scope or {}).get("sessionId") or "").strip()
        or f"engineering:{invocation_id or 'standalone'}"
    )
    resolved_args = dict(args or {})
    source_prompt = _resolve_source_prompt(resolved_args, scope or {})
    if source_prompt:
        resolved_args.setdefault("sourcePrompt", source_prompt)
        resolved_args.setdefault("taskPrompt", source_prompt)
    if not str(resolved_args.get("taskPrompt") or resolved_args.get("prompt") or "").strip():
        latest = str((scope or {}).get("latestUserMessage") or (scope or {}).get("latest_user_message") or "").strip()
        if latest:
            resolved_args["taskPrompt"] = latest
    resolved_args.setdefault("developerSessionId", session_id)
    resolved_args.setdefault("chatSessionId", session_id)
    user_id = str((current_user or {}).get("id") or "").strip()
    if user_id:
        resolved_args.setdefault("userId", user_id)

    result = await dispatch_engineering_task(
        business_profile_id=tenant_scope.business_profile_id,
        session_id=session_id,
        args=resolved_args,
    )
    plan_id = result["plan_id"]
    await _emit_choreo_orchestrate_event(plan_id)
    summary = result.get("summary") or "Engineering code-runtime task queued"

    return {
        "success": True,
        "data": {
            "result": {
                "success": True,
                "message": f"{summary} queued through Choreo.",
                "plan_id": plan_id,
                "root_slug": result.get("root_slug"),
                "worker_key": "engineering_code_runtime",
            }
        },
        "message": f"{summary} queued through Choreo.",
        "planId": plan_id,
        "rootSlug": result.get("root_slug"),
        "cards": [
            _legal_review_card(
                invocation_id=invocation_id,
                plan_id=plan_id,
                summary=summary,
            ),
        ],
        "uiActions": [
            _toast("success", "Engineering code-runtime task queued — Choreo will supervise it."),
        ],
    }


async def _handle_run_legal_contract_review(
    *,
    args: dict[str, Any],
    scope: dict[str, Any],
    authorized_scope: BusinessScope | None,
    invocation: "CapabilityInvocation | None" = None,
    **_: Any,
) -> dict[str, Any]:
    """Publish a contract review choreo plan. Scoped to the caller's
    business profile via _require_authorized_scope."""
    from app.services.choreo_orchestrate import dispatch_contract_review

    tenant_scope = _require_authorized_scope(authorized_scope, "run_legal_contract_review")
    invocation_id = str(invocation.id) if invocation else ""
    session_id = (
        str((scope or {}).get("chatSessionId") or "").strip()
        or f"legal:{invocation_id or 'standalone'}"
    )

    result = await dispatch_contract_review(
        business_profile_id=tenant_scope.business_profile_id,
        session_id=session_id,
        args=args or {},
    )
    plan_id = result["plan_id"]
    await _emit_choreo_orchestrate_event(plan_id)

    return {
        "success": True,
        "planId": plan_id,
        "rootSlug": result.get("root_slug"),
        "cards": [
            _legal_review_card(
                invocation_id=invocation_id,
                plan_id=plan_id,
                summary=result.get("summary") or "Contract review queued",
            ),
        ],
        "uiActions": [
            _toast("success", "Contract review queued — handoffs will stream in."),
        ],
    }


async def _handle_run_choreo_financial_model_workbook(
    *,
    args: dict[str, Any],
    scope: dict[str, Any],
    authorized_scope: BusinessScope | None,
    invocation: "CapabilityInvocation | None" = None,
    **_: Any,
) -> dict[str, Any]:
    """Publish a financial-modeling choreo plan. The build-workbook
    worker invokes the legacy generate_financial_model_workbook
    capability via the gateway; the verifier checks the artifact."""
    from app.services.choreo_orchestrate import dispatch_financial_modeling

    tenant_scope = _require_authorized_scope(authorized_scope, "run_choreo_financial_model_workbook")
    invocation_id = str(invocation.id) if invocation else ""
    session_id = (
        str((scope or {}).get("chatSessionId") or "").strip()
        or f"finance:{invocation_id or 'standalone'}"
    )

    resolved_args = dict(args or {})
    source_prompt = _resolve_source_prompt(resolved_args, scope or {})
    if source_prompt:
        resolved_args["sourcePrompt"] = source_prompt

    result = await dispatch_financial_modeling(
        business_profile_id=tenant_scope.business_profile_id,
        session_id=session_id,
        args=resolved_args,
    )
    plan_id = result["plan_id"]
    await _emit_choreo_orchestrate_event(plan_id)
    summary = result.get("summary") or "Financial model build queued"
    artifact_title = str(
        resolved_args.get("title")
        or resolved_args.get("modelName")
        or resolved_args.get("subject")
        or "Financial model workbook"
    ).strip()

    return {
        "success": True,
        "data": {
            "result": {
                "success": True,
                "message": f"{summary} queued through Choreo.",
                "plan_id": plan_id,
                "root_slug": result.get("root_slug"),
                "worker_key": result.get("worker_key"),
            }
        },
        "message": f"{summary} queued through Choreo.",
        "planId": plan_id,
        "rootSlug": result.get("root_slug"),
        "cards": [
            _legal_review_card(
                invocation_id=invocation_id,
                plan_id=plan_id,
                summary=summary,
                expected_artifact={
                    "identifier": f"choreo-plan-{plan_id}:workbook",
                    "title": artifact_title[:120] or "Financial model workbook",
                    "type": FINANCIAL_MODEL_WORKBOOK_ARTIFACT_TYPE,
                    "content": "",
                },
            ),
        ],
        "uiActions": [
            _toast(
                "success",
                "Financial model build queued — handoffs will stream in.",
            ),
        ],
    }


async def _handle_run_choreo_growth_worker(
    *,
    worker_key: str,
    capability_name: str,
    args: dict[str, Any],
    scope: dict[str, Any],
    authorized_scope: BusinessScope | None,
    invocation: "CapabilityInvocation | None" = None,
    **_: Any,
) -> dict[str, Any]:
    """Publish a Growth Choreo plan and let the internal worker capability
    queue the domain-specific harness.

    The public chat-facing capability is `run_choreo_growth_*`; the plan
    task uses the direct `run_growth_*` capability so durable workers do not
    recursively dispatch another Choreo wrapper.
    """
    from app.services.choreo_orchestrate import dispatch_growth_worker

    tenant_scope = _require_authorized_scope(authorized_scope, capability_name)
    invocation_id = str(invocation.id) if invocation else ""
    session_id = (
        str((scope or {}).get("chatSessionId") or (scope or {}).get("sessionId") or "").strip()
        or f"growth:{worker_key}:{invocation_id or 'standalone'}"
    )

    result = await dispatch_growth_worker(
        worker_key=worker_key,
        business_profile_id=tenant_scope.business_profile_id,
        session_id=session_id,
        args=args or {},
    )
    plan_id = result["plan_id"]
    await _emit_choreo_orchestrate_event(plan_id)
    summary = result.get("summary") or "Growth worker queued"

    return {
        "success": True,
        "data": {
            "result": {
                "success": True,
                "message": f"{summary} queued through Choreo.",
                "plan_id": plan_id,
                "root_slug": result.get("root_slug"),
                "worker_key": result.get("worker_key"),
            }
        },
        "planId": plan_id,
        "rootSlug": result.get("root_slug"),
        "cards": [
            _legal_review_card(
                invocation_id=invocation_id,
                plan_id=plan_id,
                summary=summary,
            ),
        ],
        "uiActions": [
            _toast("success", f"{summary} — handoffs will stream in."),
        ],
    }


async def _handle_run_choreo_growth_radar(**kwargs: Any) -> dict[str, Any]:
    return await _handle_run_choreo_growth_worker(
        worker_key="demand_radar",
        capability_name="run_choreo_growth_radar",
        **kwargs,
    )


async def _handle_run_choreo_growth_radar_search(**kwargs: Any) -> dict[str, Any]:
    return await _handle_run_choreo_growth_worker(
        worker_key="demand_radar_search",
        capability_name="run_choreo_growth_radar_search",
        **kwargs,
    )


async def _handle_run_choreo_growth_research(**kwargs: Any) -> dict[str, Any]:
    return await _handle_run_choreo_growth_worker(
        worker_key="company_research",
        capability_name="run_choreo_growth_research",
        **kwargs,
    )


async def _handle_run_choreo_growth_content_chain(**kwargs: Any) -> dict[str, Any]:
    return await _handle_run_choreo_growth_worker(
        worker_key="content_chain",
        capability_name="run_choreo_growth_content_chain",
        **kwargs,
    )


async def _handle_run_choreo_growth_experiment(**kwargs: Any) -> dict[str, Any]:
    return await _handle_run_choreo_growth_worker(
        worker_key="experiment",
        capability_name="run_choreo_growth_experiment",
        **kwargs,
    )


async def _handle_run_legal_compliance_check(
    *,
    args: dict[str, Any],
    scope: dict[str, Any],
    authorized_scope: BusinessScope | None,
    invocation: "CapabilityInvocation | None" = None,
    **_: Any,
) -> dict[str, Any]:
    from app.services.choreo_orchestrate import dispatch_compliance_check

    tenant_scope = _require_authorized_scope(authorized_scope, "run_legal_compliance_check")
    invocation_id = str(invocation.id) if invocation else ""
    session_id = (
        str((scope or {}).get("chatSessionId") or "").strip()
        or f"legal:{invocation_id or 'standalone'}"
    )

    if not str((args or {}).get("regulation") or "").strip():
        raise CapabilityExecutionError(
            "regulation is required (e.g. GDPR, SOC2, ISO27001)",
            status_code=422,
        )

    result = await dispatch_compliance_check(
        business_profile_id=tenant_scope.business_profile_id,
        session_id=session_id,
        args=args or {},
    )
    plan_id = result["plan_id"]
    await _emit_choreo_orchestrate_event(plan_id)

    return {
        "success": True,
        "planId": plan_id,
        "rootSlug": result.get("root_slug"),
        "cards": [
            _legal_review_card(
                invocation_id=invocation_id,
                plan_id=plan_id,
                summary=result.get("summary") or "Compliance check queued",
            ),
        ],
        "uiActions": [
            _toast("success", "Compliance check queued — handoffs will stream in."),
        ],
    }


# ── Schedule capability handlers ────────────────────────────────────────────


async def _handle_create_schedule(
    *,
    db: AsyncSession,
    scope: dict[str, Any],
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
    current_user: dict[str, Any] | None = None,
    invocation: "CapabilityInvocation | None" = None,
    **_: Any,
) -> dict[str, Any]:
    """Create a new recurring schedule."""
    from app.models.scheduled_chat import ScheduledChat
    from app.services.schedule_choreo_worker import _compute_next_run, emit_schedule_created_event, is_scheduled_chat_enabled
    from croniter import croniter

    tenant_scope = _require_authorized_scope(authorized_scope, "create_schedule")
    bp_id = tenant_scope.business_profile_id

    if not await is_scheduled_chat_enabled(db, bp_id):
        return {"success": False, "error": "Scheduled Chat is not enabled for this workspace. An admin can enable it in AI Workspace settings."}

    prompt = str(args.get("prompt") or "").strip()
    cron_expression = str(args.get("cron_expression") or "").strip()
    if not prompt:
        return {"success": False, "error": "prompt is required"}
    if not cron_expression:
        return {"success": False, "error": "cron_expression is required"}
    try:
        croniter(cron_expression)
    except (ValueError, KeyError) as exc:
        return {"success": False, "error": f"Invalid cron expression: {exc}"}

    tz = str(args.get("timezone") or "UTC").strip()
    next_run = _compute_next_run(cron_expression, tz)

    user_id = None
    if current_user:
        try:
            user_id = UUID(str(current_user.get("id") or ""))
        except (ValueError, TypeError):
            pass

    schedule = ScheduledChat(
        business_profile_id=bp_id,
        created_by=user_id,
        prompt=prompt,
        description=str(args.get("description") or "").strip() or None,
        skill_hint=str(args.get("skill_hint") or "").strip() or None,
        capability_chain=args.get("capability_chain") or [],
        domain=str(scope.get("opsDomain") or "").strip() or None,
        cron_expression=cron_expression,
        timezone=tz,
        enabled=args.get("enabled", True),
        next_run_at=next_run,
    )
    db.add(schedule)
    await db.flush()

    # Emit Choreo event for the scheduler to pick up
    try:
        await emit_schedule_created_event(
            schedule_id=str(schedule.id),
            business_profile_id=str(bp_id),
        )
    except Exception as exc:
        logger.warning("Failed to emit schedule created event: %s", exc)

    inv_id = str(invocation.id) if invocation else ""
    return {
        "success": True,
        "data": {
            "schedule": {
                "id": str(schedule.id),
                "prompt": schedule.prompt,
                "cron_expression": schedule.cron_expression,
                "timezone": schedule.timezone,
                "description": schedule.description,
                "enabled": schedule.enabled,
                "next_run_at": schedule.next_run_at.isoformat() if schedule.next_run_at else None,
            },
        },
        "cards": [{
            "invocationId": inv_id,
            "cardId": f"schedule-created:{schedule.id}",
            "type": "sync_status",
            "status": "complete",
            "title": f"Schedule created: {schedule.description or schedule.prompt[:60]}",
            "subtitle": f"Next run: {schedule.next_run_at.strftime('%d %b %Y at %H:%M') if schedule.next_run_at else 'pending'}",
            "payload": {
                "scheduleId": str(schedule.id),
                "cron": schedule.cron_expression,
                "nextRunAt": schedule.next_run_at.isoformat() if schedule.next_run_at else None,
            },
        }],
    }


async def _handle_list_schedules(
    *,
    db: AsyncSession,
    scope: dict[str, Any],
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    """List schedules for the current business profile."""
    from app.models.scheduled_chat import ScheduledChat
    from app.services.schedule_choreo_worker import is_scheduled_chat_enabled

    tenant_scope = _require_authorized_scope(authorized_scope, "list_schedules")
    bp_id = tenant_scope.business_profile_id

    if not await is_scheduled_chat_enabled(db, bp_id):
        return {"success": False, "error": "Scheduled Chat is not enabled for this workspace."}

    status_filter = str(args.get("status") or "active").strip().lower()

    stmt = select(ScheduledChat).where(ScheduledChat.business_profile_id == bp_id)
    if status_filter == "active":
        stmt = stmt.where(ScheduledChat.enabled.is_(True))
    elif status_filter == "paused":
        stmt = stmt.where(ScheduledChat.enabled.is_(False))
    # "all" — no filter

    result = await db.execute(stmt.order_by(ScheduledChat.created_at.desc()).limit(50))
    schedules = result.scalars().all()

    items = []
    for s in schedules:
        items.append({
            "id": str(s.id),
            "prompt": s.prompt,
            "description": s.description,
            "cron_expression": s.cron_expression,
            "timezone": s.timezone,
            "enabled": s.enabled,
            "run_count": s.run_count or 0,
            "last_run_at": s.last_run_at.isoformat() if s.last_run_at else None,
            "last_run_status": s.last_run_status,
            "next_run_at": s.next_run_at.isoformat() if s.next_run_at else None,
            "created_at": s.created_at.isoformat() if s.created_at else None,
        })

    return {"success": True, "data": {"schedules": items, "count": len(items)}}


async def _handle_update_schedule(
    *,
    db: AsyncSession,
    scope: dict[str, Any],
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
    invocation: "CapabilityInvocation | None" = None,
    **_: Any,
) -> dict[str, Any]:
    """Update an existing schedule."""
    from app.models.scheduled_chat import ScheduledChat
    from app.services.schedule_choreo_worker import _compute_next_run, is_scheduled_chat_enabled
    from croniter import croniter

    tenant_scope = _require_authorized_scope(authorized_scope, "update_schedule")
    bp_id = tenant_scope.business_profile_id

    if not await is_scheduled_chat_enabled(db, bp_id):
        return {"success": False, "error": "Scheduled Chat is not enabled for this workspace."}
    bp_id = tenant_scope.business_profile_id

    schedule_id = str(args.get("schedule_id") or "").strip()
    if not schedule_id:
        return {"success": False, "error": "schedule_id is required"}

    result = await db.execute(
        select(ScheduledChat).where(
            ScheduledChat.id == UUID(schedule_id),
            ScheduledChat.business_profile_id == bp_id,
        )
    )
    schedule = result.scalar_one_or_none()
    if not schedule:
        return {"success": False, "error": "Schedule not found"}

    if "prompt" in args and args["prompt"]:
        schedule.prompt = str(args["prompt"]).strip()
    if "description" in args:
        schedule.description = str(args["description"] or "").strip() or None
    if "cron_expression" in args and args["cron_expression"]:
        cron_expr = str(args["cron_expression"]).strip()
        try:
            croniter(cron_expr)
        except (ValueError, KeyError) as exc:
            return {"success": False, "error": f"Invalid cron expression: {exc}"}
        schedule.cron_expression = cron_expr
    if "timezone" in args and args["timezone"]:
        schedule.timezone = str(args["timezone"]).strip()
    if "enabled" in args:
        schedule.enabled = bool(args["enabled"])

    # Recompute next_run_at
    from datetime import datetime
    schedule.next_run_at = _compute_next_run(
        schedule.cron_expression, schedule.timezone or "UTC",
        after=datetime.utcnow(),
    )
    await db.flush()

    return {
        "success": True,
        "data": {
            "schedule": {
                "id": str(schedule.id),
                "prompt": schedule.prompt,
                "cron_expression": schedule.cron_expression,
                "timezone": schedule.timezone,
                "enabled": schedule.enabled,
                "next_run_at": schedule.next_run_at.isoformat() if schedule.next_run_at else None,
            },
        },
    }


async def _handle_delete_schedule(
    *,
    db: AsyncSession,
    scope: dict[str, Any],
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    """Delete a schedule permanently."""
    from app.models.scheduled_chat import ScheduledChat
    from app.services.schedule_choreo_worker import is_scheduled_chat_enabled

    tenant_scope = _require_authorized_scope(authorized_scope, "delete_schedule")
    bp_id = tenant_scope.business_profile_id

    if not await is_scheduled_chat_enabled(db, bp_id):
        return {"success": False, "error": "Scheduled Chat is not enabled for this workspace."}

    schedule_id = str(args.get("schedule_id") or "").strip()
    if not schedule_id:
        return {"success": False, "error": "schedule_id is required"}

    result = await db.execute(
        select(ScheduledChat).where(
            ScheduledChat.id == UUID(schedule_id),
            ScheduledChat.business_profile_id == bp_id,
        )
    )
    schedule = result.scalar_one_or_none()
    if not schedule:
        return {"success": False, "error": "Schedule not found"}

    await db.delete(schedule)
    await db.flush()
    return {"success": True, "data": {"deleted": True}}


# ── Email artifact capability handler ────────────────────────────────────────


def _parse_email_list(raw: str) -> list[str]:
    """Split comma/semicolon-separated emails and validate each."""
    import re as _re
    _email_re = _re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    if not raw:
        return []
    parts = _re.split(r'[,;\s]+', raw.strip())
    return [p.strip() for p in parts if p.strip() and _email_re.match(p.strip())]


def _email_recipient_summary(recipients: list[str]) -> str:
    if not recipients:
        return "recipient"
    if len(recipients) == 1:
        return recipients[0]
    if len(recipients) == 2:
        return f"{recipients[0]} and {recipients[1]}"
    return f"{recipients[0]} and {len(recipients) - 1} others"


def _mail_send_requires_reauth(error_text: str) -> bool:
    normalized = str(error_text or "").strip().lower()
    if not normalized:
        return False
    return (
        "insufficient authentication scopes" in normalized
        or "request had insufficient authentication scopes" in normalized
        or ("gmail send failed" in normalized and "403" in normalized)
        or ("mail.send" in normalized and "insufficient" in normalized)
    )


def _google_workspace_send_requires_reauth(error_text: str) -> bool:
    normalized = str(error_text or "").strip().lower()
    if not normalized:
        return False
    return (
        "insufficient authentication scopes" in normalized
        or "request had insufficient authentication scopes" in normalized
        or "gmail.send" in normalized
        or "gmail send" in normalized
        or "google workspace authorization is invalid" in normalized
    )


def _google_workspace_calendar_requires_reauth(error_text: str) -> bool:
    normalized = str(error_text or "").strip().lower()
    if not normalized:
        return False
    return (
        "insufficient authentication scopes" in normalized
        or "request had insufficient authentication scopes" in normalized
        or "google workspace authorization could not be refreshed" in normalized
        or "google workspace authorization is invalid" in normalized
        or "google workspace is not connected" in normalized
        or "connect the integration first" in normalized
        or ("calendar" in normalized and "scope" in normalized)
        or ("calendar" in normalized and "permission" in normalized)
    )


async def _ensure_google_workspace_calendar_ready_or_connect(
    *,
    db: AsyncSession,
    request: Request | None,
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    invocation: "CapabilityInvocation | None",
    business_profile_id: UUID,
    owner_user_id: UUID,
) -> dict[str, Any] | None:
    if request is None or invocation is None:
        return None
    row = await get_google_workspace_config(
        db,
        business_profile_id=business_profile_id,
        owner_user_id=owner_user_id,
    )
    status = google_workspace_status_payload(row)
    if bool(status.get("ready")):
        return None
    return await _handle_connect_integration(
        db=db,
        args={"provider": "google_workspace"},
        current_user=current_user,
        request=request,
        authorized_scope=authorized_scope,
        invocation=invocation,
    )


async def _handle_send_via_email(
    *,
    db: AsyncSession,
    request: Any,
    current_user: dict[str, Any] | None = None,
    scope: dict[str, Any],
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
    invocation: "CapabilityInvocation | None" = None,
    **_: Any,
) -> dict[str, Any]:
    """Send an artifact via email with optional XLSX attachment."""
    import base64
    import html as _html

    tenant_scope = _require_authorized_scope(authorized_scope, "send_via_email")
    bp_id = str(tenant_scope.business_profile_id)
    user_id = str((current_user or {}).get("id") or "")

    # Draft overrides from ext-app card edits
    draft = args.get("draftValues") or {}
    to_email = str(draft.get("to_email") or args.get("to_email") or "").strip()
    cc_raw = str(draft.get("cc") or args.get("cc") or "").strip()
    bcc_raw = str(draft.get("bcc") or args.get("bcc") or "").strip()
    subject = str(draft.get("subject") or args.get("subject") or "").strip()[:240]
    body_html = str(draft.get("body") or args.get("body") or "").strip()
    sender_identity = str(draft.get("sender_identity") or args.get("sender_identity") or "gmail").strip().lower()
    _attach_raw = draft.get("attach_xlsx") if "attach_xlsx" in draft else args.get("attach_xlsx", False)
    attach_xlsx = str(_attach_raw).strip().lower() not in ("false", "0", "no", "none", "")
    artifact_title = str(args.get("artifact_title") or "Export").strip()
    artifact_type = str(args.get("artifact_type") or "text/markdown").strip()
    artifact_content = str(args.get("artifact_content") or "").strip()

    # Validate recipients
    if not to_email:
        return {"success": False, "error": "Recipient email (To) is required."}
    to_list = _parse_email_list(to_email)
    if not to_list:
        return {"success": False, "error": f"Invalid recipient email: {to_email}"}
    cc_list = _parse_email_list(cc_raw)
    bcc_list = _parse_email_list(bcc_raw)

    if not subject:
        subject = artifact_title or "Stimulir artifact"

    # Build email HTML body
    if body_html and not body_html.strip().startswith("<"):
        # Plain text body — wrap in HTML paragraphs
        body_html = "".join(f"<p>{_html.escape(line)}</p>" for line in body_html.split("\n") if line.strip())

    wrapped_html = (
        '<!doctype html><html><body style="margin:0;padding:24px;background:#f7f4ef;'
        'font-family:system-ui,-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;color:#111827;">'
        f'<h2 style="margin:0 0 12px;">{_html.escape(subject)}</h2>'
        f'{body_html}'
        '</body></html>'
    )

    # Build text fallback
    import re as _re
    text_body = _re.sub(r'<[^>]+>', '', body_html or "").strip() or subject

    # Build XLSX attachment if requested
    attachments: list[dict[str, str]] = []
    if attach_xlsx and ("grid" in artifact_type.lower() or "workbook" in artifact_type.lower()) and artifact_content:
        try:
            from app.services.grid_to_xlsx import grid_artifact_to_xlsx
            filename, xlsx_bytes = grid_artifact_to_xlsx(artifact_content, artifact_title)
            attachments.append({
                "filename": filename,
                "content_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "content_base64": base64.b64encode(xlsx_bytes).decode("ascii"),
            })
        except Exception as exc:
            logger.warning("XLSX conversion failed for send_via_email: %s", exc)

    # Resolve sender / provider
    provider = "auto"
    legacy_gmail_connected = False
    google_workspace_row: EngineeringIntegrationConfig | None = None
    google_workspace_status: dict[str, Any] | None = None
    google_workspace_connected = False
    if sender_identity == "gmail":
        try:
            from app.api.v1.tool_mail import _mailcli_get, _normalize_mail_status
            gmail_status = await _mailcli_get(
                "/internal/oauth/gmail/status",
                params={"business_profile_id": bp_id, "user_id": user_id, "ownership_scope": "user"},
            )
            legacy_gmail_connected = _normalize_mail_status(gmail_status.get("status")) == "connected"
            if legacy_gmail_connected:
                provider = "gmail"
            else:
                provider = "auto"
        except Exception:
            provider = "auto"
        try:
            google_workspace_row = await get_google_workspace_config(
                db,
                business_profile_id=tenant_scope.business_profile_id,
                owner_user_id=UUID(user_id),
            )
            if inspect.isawaitable(google_workspace_row):
                google_workspace_row = await google_workspace_row
            if google_workspace_row is not None and not isinstance(getattr(google_workspace_row, "config", None), dict):
                google_workspace_row = None
            google_workspace_status = google_workspace_status_payload(google_workspace_row)
            google_workspace_connected = bool(google_workspace_status.get("connected")) if isinstance(google_workspace_status, dict) else False
        except Exception:
            google_workspace_row = None
            google_workspace_status = {"connected": False}
            google_workspace_connected = False

    async def _send_via_mail_transport(selected_provider: str) -> None:
        from app.api.v1.tool_mail import _mailcli_post

        await _mailcli_post(
            "/internal/mail/send",
            json_body={
                "business_profile_id": bp_id,
                "user_id": user_id,
                "ownership_scope": "user",
                "to_email": ", ".join(to_list),
                "cc": cc_list if cc_list else None,
                "bcc": bcc_list if bcc_list else None,
                "subject": subject,
                "text": text_body,
                "html": wrapped_html,
                "provider": selected_provider,
                "attachments": attachments if attachments else None,
            },
        )

    async def _send_via_google_workspace() -> dict[str, Any]:
        inv_id = str(invocation.id) if invocation else ""
        try:
            send_result = await send_google_email(
                db,
                business_profile_id=tenant_scope.business_profile_id,
                owner_user_id=UUID(user_id),
                to_emails=to_list,
                cc=cc_list,
                bcc=bcc_list,
                subject=subject,
                text_body=text_body,
                html_body=wrapped_html,
                attachments=attachments,
            )
        except GoogleWorkspaceError as exc:
            error_text = str(exc.message or exc).strip()
            missing_send_scope = False
            if google_workspace_row is not None:
                missing_send_scope = "https://www.googleapis.com/auth/gmail.send" in google_missing_scopes(google_workspace_row)
            needs_reconnect = missing_send_scope or _google_workspace_send_requires_reauth(error_text)
            return {
                "success": False,
                "error": (
                    "Connected Google Workspace needs reauthorization with Gmail send permission. Reconnect Google Workspace in Integrations and try again."
                    if needs_reconnect
                    else error_text or "Failed to send email via Google Workspace."
                ),
                "cards": [{
                    "invocationId": inv_id,
                    "cardId": f"email-error:{inv_id or 'google-workspace'}",
                    "type": "sync_status",
                    "status": "failed",
                    "title": "Email not sent — reconnect Google Workspace" if needs_reconnect else "Email failed",
                    "subtitle": (
                        "Reconnect Google Workspace in Settings > Integrations to grant Gmail send access"
                        if needs_reconnect
                        else (error_text[:80] if error_text else "Google Workspace send failed")
                    ),
                    "payload": {
                        "error": error_text,
                        "needsGoogleWorkspaceReconnect": needs_reconnect,
                    },
                }],
            }
        return {
            "success": True,
            "data": {
                "provider": "google_workspace",
                "to": ", ".join(to_list),
                "to_recipients": to_list,
                "cc": cc_list,
                "bcc": bcc_list,
                "subject": subject,
                "has_attachment": bool(attachments),
                "message_id": send_result.get("id"),
                "thread_id": send_result.get("threadId"),
            },
            "cards": [{
                "invocationId": inv_id,
                "cardId": f"email-sent:{inv_id or 'google-workspace'}",
                "type": "sync_status",
                "status": "complete",
                "title": "Email sent",
                "subtitle": f"Sent to {_email_recipient_summary(to_list)} via Google Workspace",
                "payload": {
                    "provider": "google_workspace",
                    "to": ", ".join(to_list),
                    "to_recipients": to_list,
                    "subject": subject,
                    "message_id": send_result.get("id"),
                    "thread_id": send_result.get("threadId"),
                },
            }],
        }

    # Send via mailcli
    try:
        if sender_identity == "gmail" and not legacy_gmail_connected and google_workspace_connected:
            return await _send_via_google_workspace()

        await _send_via_mail_transport(provider)
    except Exception as exc:
        logger.error("send_via_email mailcli call failed: %s", exc)
        error_str = str(exc)[:200]
        inv_id = str(invocation.id) if invocation else ""
        is_no_provider = "no connected mail provider" in error_str.lower() or "404" in error_str
        is_scope_error = _mail_send_requires_reauth(error_str)
        if sender_identity == "gmail" and google_workspace_connected:
            google_fallback = await _send_via_google_workspace()
            if google_fallback.get("success"):
                return google_fallback
            if not is_scope_error and not is_no_provider:
                return google_fallback
        return {
            "success": False,
            "error": (
                "No connected email provider. Connect Gmail or Google Workspace in Integrations to send emails."
                if is_no_provider
                else "Connected Gmail needs reauthorization with send permission. Reconnect Gmail in Integrations and try again."
                if is_scope_error
                else f"Failed to send email: {error_str}"
            ),
            "cards": [{
                "invocationId": inv_id,
                "cardId": f"email-error:{inv_id}",
                "type": "sync_status",
                "status": "failed",
                "title": (
                    "Email not sent — no mail provider connected"
                    if is_no_provider
                    else "Email not sent — reconnect Gmail"
                    if is_scope_error
                    else "Email failed"
                ),
                "subtitle": (
                    "Connect Gmail or Google Workspace in Settings > Integrations to enable email sending"
                    if is_no_provider
                    else "Reconnect Gmail in Settings > Integrations to grant send permission"
                    if is_scope_error
                    else error_str[:80]
                ),
                "payload": {
                    "error": error_str,
                    "needsMailConnect": is_no_provider,
                    "needsMailReconnect": is_scope_error,
                },
            }],
        }

    inv_id = str(invocation.id) if invocation else ""
    return {
        "success": True,
        "data": {
            "provider": provider,
            "to": ", ".join(to_list),
            "to_recipients": to_list,
            "cc": cc_list,
            "bcc": bcc_list,
            "subject": subject,
            "has_attachment": bool(attachments),
        },
        "cards": [{
            "invocationId": inv_id,
            "cardId": f"email-sent:{inv_id}",
            "type": "sync_status",
            "status": "complete",
            "title": f"Email sent to {_email_recipient_summary(to_list)}",
            "subtitle": subject[:80],
            "payload": {
                "provider": provider,
                "to": ", ".join(to_list),
                "to_recipients": to_list,
                "cc": cc_list,
                "attachment": attachments[0]["filename"] if attachments else None,
            },
        }],
    }


# ---------------------------------------------------------------------------
# Engineering compute platform (P0) handlers — emit cards directly so the
# LLM-in-code-runtime can pull workspace API keys and usage telemetry inline.
# Read-only, no confirmation.
# ---------------------------------------------------------------------------


async def _handle_stimulir_console_list_api_keys(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "stimulir_console.list_api_keys")
    include_revoked = bool(args.get("includeRevoked") or args.get("include_revoked"))
    response = await workspace_api_keys_api.list_api_keys(
        request=None,  # type: ignore[arg-type]
        include_revoked=include_revoked,
        x_business_profile_id=str(tenant_scope.business_profile_id),
        db=db,
        current_user=current_user,
    )
    payload = response.model_dump(mode="json") if hasattr(response, "model_dump") else _json_safe(dict(response))
    api_keys = payload.get("api_keys") or []
    # Shape rows for the AccessKeysTable renderer: see
    # frontend/desktop/src/components/ext-apps/engineering-compute/AccessKeysTable.tsx
    # ``card.payload`` is the prop bag the renderer reads.
    card_rows = [
        {
            "id": row.get("id"),
            "name": row.get("name"),
            "env": row.get("env"),
            "prefix": row.get("prefix"),
            "created_by": "",
            "last_used_at": row.get("last_used_at"),
            "status": row.get("status"),
        }
        for row in api_keys
    ]
    card_payload = {
        "rows": card_rows,
        "include_revoked": include_revoked,
        "business_profile_id": str(tenant_scope.business_profile_id),
    }
    return {
        "success": True,
        "data": {"api_keys": api_keys, "include_revoked": include_revoked},
        "cards": [
            {
                "type": "api_keys_table",
                # Renderer reads ``payload``; we also expose ``props`` as an
                # alias to match the task spec wording.
                "payload": card_payload,
                "props": card_payload,
            }
        ],
    }


async def _handle_stimulir_console_usage_summary(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "stimulir_console.usage_summary")
    window = str(args.get("window") or "7d").strip().lower()
    if window not in {"7d", "30d", "month"}:
        raise CapabilityExecutionError("window must be one of 7d, 30d, month", status_code=422)
    group_by = str(args.get("groupBy") or args.get("group_by") or "day").strip().lower()
    if group_by not in {"provider", "model", "day"}:
        raise CapabilityExecutionError("groupBy must be one of provider, model, day", status_code=422)
    response = await usage_events_api.usage_summary(
        request=None,  # type: ignore[arg-type]
        window=window,  # type: ignore[arg-type]
        group_by=group_by,  # type: ignore[arg-type]
        x_business_profile_id=str(tenant_scope.business_profile_id),
        db=db,
        current_user=current_user,
    )
    summary = response.model_dump(mode="json", by_alias=True) if hasattr(response, "model_dump") else _json_safe(dict(response))
    points = summary.get("points") or []
    # Shape rows for UsageChart renderer: ``data`` field with {ts, tokens_in,
    # tokens_out, cost_gbp}. See
    # frontend/desktop/src/components/ext-apps/engineering-compute/UsageChart.tsx
    chart_data = [
        {
            "ts": point.get("ts") or point.get("label"),
            "tokens_in": int(point.get("input_tokens") or 0),
            "tokens_out": int(point.get("output_tokens") or 0),
            "cost_gbp": float(point.get("cost_gbp") or 0),
        }
        for point in points
    ]
    card_payload = {
        "data": chart_data,
        "window": window,
        "group_by": group_by,
        "points": points,
        "totals": summary.get("totals") or {},
        "meta": summary.get("meta") or {},
        "business_profile_id": str(tenant_scope.business_profile_id),
    }
    return {
        "success": True,
        "data": summary,
        "cards": [
            {
                "type": "usage_chart",
                "payload": card_payload,
                "props": card_payload,
            }
        ],
    }


# ---------------------------------------------------------------------------
# Engineering compute platform (P0.7) mutating handlers — frame the action
# behind the requires_confirmation flow handled by execute_capability.
# ---------------------------------------------------------------------------


# Renderer expects `'openai' | 'anthropic' | 'gemini' | 'mistral'`. The DB
# stores `google_gemini` (canonical provider slug shared with vendor connectors).
# Map for the BYOKGrid card payload only.
_BYOK_RENDERER_PROVIDER_ALIASES: dict[str, str] = {
    "google_gemini": "gemini",
}

_BYOK_RENDERER_PROVIDER_LABELS: dict[str, str] = {
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "google_gemini": "Google Gemini",
    "mistral": "Mistral",
    "aws_bedrock": "AWS Bedrock",
    "azure_openai": "Azure OpenAI",
    "together_ai": "Together AI",
    "nebius": "Nebius",
}


def _byok_renderer_provider_key(provider: str) -> str:
    normalized = str(provider or "").strip().lower()
    return _BYOK_RENDERER_PROVIDER_ALIASES.get(normalized, normalized)


def _byok_renderer_status(status: str | None) -> str:
    normalized = str(status or "").strip().lower()
    if normalized in {"active", "disabled", "invalid"}:
        return normalized
    return "not_configured"


def _byok_grid_card_payload(
    *,
    business_profile_id: UUID,
    credentials: list[dict[str, Any]],
    by_provider: list[dict[str, Any]],
) -> dict[str, Any]:
    """Render the BYOKGrid card payload from the workspace_byok list response.

    Matches the prop contract of
    ``frontend/desktop/src/components/ext-apps/engineering-compute/BYOKGrid.tsx``.
    The data envelope keeps the full ``credentials`` + ``by_provider`` arrays
    for downstream consumers; only ``providers`` feeds the renderer.
    """
    tiles: list[dict[str, Any]] = []
    for group in by_provider or []:
        if not isinstance(group, dict):
            continue
        credential = group.get("credential") or {}
        provider_slug = str(group.get("provider") or credential.get("provider") or "").strip().lower()
        if not provider_slug:
            continue
        tiles.append(
            {
                "provider": _byok_renderer_provider_key(provider_slug),
                "label": _BYOK_RENDERER_PROVIDER_LABELS.get(
                    provider_slug,
                    str(credential.get("label") or provider_slug.replace("_", " ").title()),
                ),
                "status": _byok_renderer_status(credential.get("status")),
                "last_verified_at": credential.get("last_verified_at"),
                "last_error": credential.get("last_error"),
                "logo_url": None,
            }
        )
    return {
        "providers": tiles,
        "credentials": credentials,
        "by_provider": by_provider,
        "business_profile_id": str(business_profile_id),
    }


def _api_keys_table_card_rows(api_keys: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Shape API key rows for the AccessKeysTable renderer."""
    rows: list[dict[str, Any]] = []
    for row in api_keys or []:
        if not isinstance(row, dict):
            continue
        rows.append(
            {
                "id": row.get("id"),
                "name": row.get("name"),
                "env": row.get("env"),
                "prefix": row.get("prefix"),
                "created_by": "",
                "last_used_at": row.get("last_used_at"),
                "status": row.get("status"),
            }
        )
    return rows


async def _refresh_api_keys_card_payload(
    *,
    db: AsyncSession,
    current_user: dict[str, Any],
    business_profile_id: UUID,
) -> dict[str, Any]:
    """Re-fetch all API keys and shape the api_keys_table card payload."""
    response = await workspace_api_keys_api.list_api_keys(
        request=None,  # type: ignore[arg-type]
        include_revoked=True,
        x_business_profile_id=str(business_profile_id),
        db=db,
        current_user=current_user,
    )
    payload = response.model_dump(mode="json") if hasattr(response, "model_dump") else _json_safe(dict(response))
    api_keys = payload.get("api_keys") or []
    rows = _api_keys_table_card_rows(api_keys)
    return {
        "rows": rows,
        "include_revoked": True,
        "business_profile_id": str(business_profile_id),
    }


async def _refresh_byok_grid_card_payload(
    *,
    db: AsyncSession,
    current_user: dict[str, Any],
    business_profile_id: UUID,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Re-fetch BYOK credentials and shape the byok_grid card payload."""
    response = await workspace_byok_api.list_byok_credentials(
        request=None,  # type: ignore[arg-type]
        x_business_profile_id=str(business_profile_id),
        db=db,
        current_user=current_user,
    )
    summary = response.model_dump(mode="json") if hasattr(response, "model_dump") else _json_safe(dict(response))
    credentials = summary.get("credentials") or []
    by_provider = summary.get("by_provider") or []
    card_payload = _byok_grid_card_payload(
        business_profile_id=business_profile_id,
        credentials=credentials,
        by_provider=by_provider,
    )
    return summary, card_payload


async def _handle_stimulir_console_create_api_key(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "stimulir_console.create_api_key")
    name = str(args.get("name") or "").strip()
    if not name:
        raise CapabilityExecutionError("name is required to create an API key", status_code=422)
    env = str(args.get("env") or "prod").strip().lower()
    if env not in {"prod", "staging", "dev"}:
        raise CapabilityExecutionError(
            "env must be one of prod, staging, dev",
            status_code=422,
        )
    raw_allowlist = args.get("ip_allowlist") or args.get("ipAllowlist") or []
    if not isinstance(raw_allowlist, list):
        raise CapabilityExecutionError("ip_allowlist must be an array of strings", status_code=422)
    ip_allowlist = [str(entry).strip() for entry in raw_allowlist if str(entry or "").strip()]

    # ── engcmpt003 passthroughs ────────────────────────────────────────────
    # Each field is optional. Validate types at the boundary and surface a
    # 422 to the LLM so it can self-correct on a retry.
    raw_credit_limit = args.get("credit_limit_pence") if "credit_limit_pence" in args else args.get("creditLimitPence")
    credit_limit_pence: int | None = None
    if raw_credit_limit is not None:
        if isinstance(raw_credit_limit, bool) or not isinstance(raw_credit_limit, int):
            raise CapabilityExecutionError(
                "credit_limit_pence must be a non-negative integer (or omitted)",
                status_code=422,
            )
        if raw_credit_limit < 0:
            raise CapabilityExecutionError(
                "credit_limit_pence must be a non-negative integer",
                status_code=422,
            )
        credit_limit_pence = int(raw_credit_limit)

    raw_reset = args.get("credit_limit_reset_period") or args.get("creditLimitResetPeriod")
    credit_limit_reset_period: str | None = None
    if raw_reset is not None:
        reset_clean = str(raw_reset).strip().lower()
        if reset_clean not in {"daily", "weekly", "monthly"}:
            raise CapabilityExecutionError(
                "credit_limit_reset_period must be one of daily, weekly, monthly",
                status_code=422,
            )
        credit_limit_reset_period = reset_clean

    raw_expires_days = args.get("expires_in_days") if "expires_in_days" in args else args.get("expiresInDays")
    expires_in_days: int | None = None
    if raw_expires_days is not None:
        if isinstance(raw_expires_days, bool) or not isinstance(raw_expires_days, int):
            raise CapabilityExecutionError(
                "expires_in_days must be a positive integer (or omitted)",
                status_code=422,
            )
        if raw_expires_days < 1 or raw_expires_days > 3650:
            raise CapabilityExecutionError(
                "expires_in_days must be between 1 and 3650",
                status_code=422,
            )
        expires_in_days = int(raw_expires_days)

    try:
        response = await workspace_api_keys_api.create_api_key(
            payload=workspace_api_keys_api.ApiKeyCreateIn(
                name=name,
                env=env,  # type: ignore[arg-type]
                ip_allowlist=ip_allowlist,
                credit_limit_pence=credit_limit_pence,
                credit_limit_reset_period=credit_limit_reset_period,  # type: ignore[arg-type]
                expires_in_days=expires_in_days,
            ),
            request=None,  # type: ignore[arg-type]
            x_business_profile_id=str(tenant_scope.business_profile_id),
            db=db,
            current_user=current_user,
        )
    except HTTPException as exc:
        raise CapabilityExecutionError(str(exc.detail), status_code=exc.status_code) from exc

    created = response.model_dump(mode="json") if hasattr(response, "model_dump") else _json_safe(dict(response))
    api_key_id = str(created.get("id") or "")
    plaintext = str(created.get("key") or "")
    prefix = str(created.get("prefix") or "")
    created_at = created.get("created_at")
    # Renderer (AccessKeyRevealOnce) reads `api_key_id` + `secret`. The task
    # contract also calls out `id` + `key` — emit both so either consumer wins.
    card_payload = {
        "api_key_id": api_key_id,
        "id": api_key_id,
        "name": created.get("name"),
        "env": created.get("env"),
        "prefix": prefix,
        "secret": plaintext,
        "key": plaintext,
        "created_at": created_at,
        "ip_allowlist": list(created.get("ip_allowlist") or []),
        # engcmpt003 — included on the card so Settings UI can show next-reset
        # + expiry chips without a follow-up GET.
        "credit_limit_pence": created.get("credit_limit_pence"),
        "credit_limit_reset_period": created.get("credit_limit_reset_period"),
        "credit_period_start": created.get("credit_period_start"),
        "expires_at": created.get("expires_at"),
    }
    logger.info(
        "stimulir_console.create_api_key minted business_profile_id=%s api_key_id=%s env=%s",
        tenant_scope.business_profile_id,
        api_key_id,
        env,
    )
    return {
        "success": True,
        "data": created,
        "cards": [
            {
                "type": "api_key_created",
                "status": "complete",
                "payload": card_payload,
                "props": card_payload,
            }
        ],
        "uiActions": [_toast("success", f"API key '{name}' issued.")],
    }


async def _handle_stimulir_console_revoke_api_key(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "stimulir_console.revoke_api_key")
    raw_id = str(args.get("api_key_id") or args.get("apiKeyId") or "").strip()
    if not raw_id:
        raise CapabilityExecutionError("api_key_id is required to revoke an API key", status_code=422)
    try:
        api_key_uuid = UUID(raw_id)
    except (TypeError, ValueError) as exc:
        raise CapabilityExecutionError(f"Invalid api_key_id: {raw_id!r}", status_code=422) from exc

    try:
        response = await workspace_api_keys_api.revoke_api_key(
            request=None,  # type: ignore[arg-type]
            api_key_id=api_key_uuid,
            x_business_profile_id=str(tenant_scope.business_profile_id),
            db=db,
            current_user=current_user,
        )
    except HTTPException as exc:
        raise CapabilityExecutionError(str(exc.detail), status_code=exc.status_code) from exc

    revoked = response.model_dump(mode="json") if hasattr(response, "model_dump") else _json_safe(dict(response))
    revoked_at = revoked.get("revoked_at")
    refresh_payload = await _refresh_api_keys_card_payload(
        db=db,
        current_user=current_user,
        business_profile_id=tenant_scope.business_profile_id,
    )
    logger.info(
        "stimulir_console.revoke_api_key business_profile_id=%s api_key_id=%s",
        tenant_scope.business_profile_id,
        api_key_uuid,
    )
    return {
        "success": True,
        "data": {"id": str(api_key_uuid), "revoked_at": revoked_at},
        "cards": [
            {
                "type": "api_keys_table",
                "status": "complete",
                "payload": refresh_payload,
                "props": refresh_payload,
            }
        ],
        "uiActions": [_toast("success", "API key revoked.")],
    }


async def _handle_stimulir_console_add_byok_credential(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    """Open a masked BYOK form card.

    **Security invariant**: this handler MUST NEVER accept a `secret`
    field in `args`. The plaintext credential is collected client-side
    by the rendered `byok_add_form` card and POSTed directly to
    ``/api/v1/workspace/byok`` — it never passes through the LLM
    context, never lands in chat history, never appears in any model
    tool-call telemetry.

    The handler's job is to validate the provider, suggest a default
    label, and emit the form card. The actual store happens server-side
    when the user submits the form.
    """
    tenant_scope = _require_authorized_scope(authorized_scope, "stimulir_console.add_byok_credential")
    provider = str(args.get("provider") or "").strip().lower()
    label = str(args.get("label") or "").strip()

    if not provider:
        raise CapabilityExecutionError("provider is required", status_code=422)
    if provider not in workspace_byok_api.ALLOWED_PROVIDERS:
        raise CapabilityExecutionError(
            f"Unknown BYOK provider: {provider!r}",
            status_code=422,
        )

    # Hard reject any attempt to pass a plaintext secret through the
    # capability gateway. This is a defence-in-depth check — the input
    # schema already excludes `secret`, but a malicious / buggy model
    # could still try to attach it. We refuse with 400 and log the
    # attempt (without logging the secret itself).
    if any(k in args for k in ("secret", "api_key", "token", "credential", "key")):
        leaked_keys = sorted({k for k in args if k in ("secret", "api_key", "token", "credential", "key")})
        logger.warning(
            "stimulir_console.add_byok_credential rejected: caller attempted to "
            "include credential field(s) %s in args. Secrets must be collected "
            "by the byok_add_form card client-side. business_profile_id=%s provider=%s",
            leaked_keys,
            tenant_scope.business_profile_id,
            provider,
        )
        raise CapabilityExecutionError(
            "Refusing to accept a secret through chat. Open the BYOK form "
            "card (omit the secret field) so the user enters the credential "
            "into a masked input that POSTs straight to the encrypted store.",
            status_code=400,
        )

    # Default label if the LLM didn't infer one — keeps the form minimal.
    default_label = label or "default"

    raw_scopes = args.get("scopes") or []
    if not isinstance(raw_scopes, list):
        raise CapabilityExecutionError("scopes must be an array of strings", status_code=422)
    scopes = [str(item).strip() for item in raw_scopes if str(item or "").strip()]

    metadata = args.get("metadata") or {}
    if not isinstance(metadata, dict):
        raise CapabilityExecutionError("metadata must be an object", status_code=422)

    # Form card payload. The frontend `BYOKAddForm` component renders the
    # provider as fixed (pre-filled, non-editable to enforce the LLM's
    # intent), the label as editable text, and the secret as a
    # password-masked input. On submit, the card POSTs directly to
    # /api/v1/workspace/byok — the chat orchestrator never sees the
    # secret, never even sees the submit.
    form_payload: dict[str, Any] = {
        "provider": provider,
        "default_label": default_label,
        "scopes": scopes,
        "metadata": metadata,
        "endpoint": "/api/v1/workspace/byok",
        "business_profile_id": str(tenant_scope.business_profile_id),
    }
    logger.info(
        "stimulir_console.add_byok_credential opened form card business_profile_id=%s provider=%s",
        tenant_scope.business_profile_id,
        provider,
    )
    return {
        "success": True,
        "data": {
            "form_opened": True,
            "provider": provider,
            "default_label": default_label,
        },
        "cards": [
            {
                "type": "byok_add_form",
                "status": "complete",
                "payload": form_payload,
                "props": form_payload,
            }
        ],
        "uiActions": [],
    }


async def _handle_stimulir_console_list_byok_credentials(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "stimulir_console.list_byok_credentials")
    summary, refresh_payload = await _refresh_byok_grid_card_payload(
        db=db,
        current_user=current_user,
        business_profile_id=tenant_scope.business_profile_id,
    )
    return {
        "success": True,
        "data": {
            "credentials": summary.get("credentials") or [],
            "by_provider": summary.get("by_provider") or [],
        },
        "cards": [
            {
                "type": "byok_grid",
                "status": "complete",
                "payload": refresh_payload,
                "props": refresh_payload,
            }
        ],
    }


async def _handle_stimulir_console_disable_byok_credential(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    tenant_scope = _require_authorized_scope(authorized_scope, "stimulir_console.disable_byok_credential")
    raw_id = str(args.get("credential_id") or args.get("credentialId") or "").strip()
    if not raw_id:
        raise CapabilityExecutionError("credential_id is required", status_code=422)
    try:
        credential_uuid = UUID(raw_id)
    except (TypeError, ValueError) as exc:
        raise CapabilityExecutionError(f"Invalid credential_id: {raw_id!r}", status_code=422) from exc

    result = await db.execute(
        select(ByokCredential).where(
            ByokCredential.id == credential_uuid,
            ByokCredential.business_profile_id == tenant_scope.business_profile_id,
        )
    )
    row = result.scalar_one_or_none()
    if row is None:
        raise CapabilityExecutionError("BYOK credential not found", status_code=404)

    now_utc = datetime.utcnow()
    if row.status != "disabled":
        row.status = "disabled"
        row.disabled_at = now_utc
        row.updated_at = now_utc
        await db.flush()
    else:
        # Idempotent: re-disable returns the existing disabled_at without rewriting.
        if row.disabled_at is None:
            row.disabled_at = now_utc
            await db.flush()

    disabled_at = row.disabled_at.isoformat() if row.disabled_at else None
    _, refresh_payload = await _refresh_byok_grid_card_payload(
        db=db,
        current_user=current_user,
        business_profile_id=tenant_scope.business_profile_id,
    )
    logger.info(
        "stimulir_console.disable_byok_credential business_profile_id=%s credential_id=%s",
        tenant_scope.business_profile_id,
        credential_uuid,
    )
    return {
        "success": True,
        "data": {
            "id": str(credential_uuid),
            "status": "disabled",
            "disabled_at": disabled_at,
        },
        "cards": [
            {
                "type": "byok_grid",
                "status": "complete",
                "payload": refresh_payload,
                "props": refresh_payload,
            }
        ],
        "uiActions": [_toast("success", "BYOK credential disabled.")],
    }



async def _handle_stimulir_console_show_deployment_modes(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    authorized_scope: BusinessScope | None,
    **_: Any,
) -> dict[str, Any]:
    """Emit the deployment_modes_overview ext-app card.

    Read-only. The frontend renders static content (BYOK / MI / BYOC comparison)
    from the ``DeploymentModesOverview`` component, so the payload is empty and
    no backend lookup is required.
    """
    _ = (db, args, current_user, authorized_scope)
    return {
        "success": True,
        "data": {},
        "cards": [
            {
                "type": "deployment_modes_overview",
                "status": "complete",
                "payload": {},
                "props": {},
            }
        ],
    }


CAPABILITY_HANDLERS: dict[str, CapabilityHandler] = {
    "list_tasks": _handle_list_tasks,
    "get_task": _handle_get_task,
    "update_task_details": _handle_update_task_details,
    "delete_task_record": _handle_delete_task_record,
    "approve_task": _handle_approve_task,
    "reject_task": _handle_reject_task,
    "request_context": _handle_request_context,
    "requeue_task": _handle_requeue_task,
    "lease_task": _handle_lease_task,
    "dispatch_developer_worker": _handle_dispatch_developer_worker,
    "run_choreo_engineering_task": _handle_run_choreo_engineering_task,
    "prepare_engineering_code_runtime": _handle_prepare_engineering_code_runtime,
    "run_engineering_code_runtime_task": _handle_run_engineering_code_runtime_task,
    "collect_engineering_code_runtime_result": _handle_collect_engineering_code_runtime_result,
    "verify_engineering_code_runtime_result": _handle_verify_engineering_code_runtime_result,
    "sync_engineering_code_runtime_result": _handle_sync_engineering_code_runtime_result,
    "get_worker_status": _handle_get_worker_status,
    "list_notifications": _handle_list_notifications,
    "get_notification_unread_count": _handle_get_notification_unread_count,
    "list_integrations": _handle_list_integrations,
    "list_engineering_integrations": _handle_list_engineering_integrations,
    "list_pull_requests": _handle_list_pull_requests,
    "get_pull_request": _handle_get_pull_request,
    "review_pull_request": _handle_review_pull_request,
    "list_linear_issues": _handle_list_linear_issues,
    "sync_linear_issues": _handle_sync_linear_issues,
    "list_finance_oauth_connections": _handle_list_finance_oauth_connections,
    "get_mail_oauth_status": _handle_get_mail_oauth_status,
    "get_google_workspace_status": _handle_get_google_workspace_status,
    "search_google_emails": _handle_search_google_emails,
    "list_google_calendar_events": _handle_list_google_calendar_events,
    "create_google_calendar_event": _handle_create_google_calendar_event,
    "publish_artifact_google_doc": _handle_publish_artifact_google_doc,
    "publish_artifact_google_sheet": _handle_publish_artifact_google_sheet,
    "connect_integration": _handle_connect_integration,
    "disconnect_integration": _handle_disconnect_integration,
    "cancel_connect_integration": _handle_cancel_connect_integration,
    "resync_integration": _handle_resync_integration,
    "update_integration_settings": _handle_update_integration_settings,
    "renew_integration_consent": _handle_renew_integration_consent,
    "connect_mail_oauth": _handle_connect_mail_oauth,
    "disconnect_mail_oauth": _handle_disconnect_mail_oauth,
    "create_business_profile": _handle_create_business_profile,
    "get_business_profile_confirmation_card": _handle_get_business_profile_confirmation_card,
    "update_business_profile": _handle_update_business_profile,
    "select_plan": _handle_select_plan,
    "cancel_plan": _handle_cancel_plan,
    "open_billing_portal": _handle_open_billing_portal,
    "set_default_ops_workspace": _handle_set_default_ops_domain,
    "set_default_ops_domain": _handle_set_default_ops_domain,
    "set_onboarding_goal": _handle_set_onboarding_goal,
    "get_first_task_launcher": _handle_get_first_task_launcher,
    "get_subscription_nudge": _handle_get_subscription_nudge,
    "update_growth_signal": _handle_update_growth_signal,
    "delete_growth_signal": _handle_delete_growth_signal,
    "create_growth_lead": _handle_create_growth_lead,
    "update_growth_lead": _handle_update_growth_lead,
    "update_growth_lead_stage": _handle_update_growth_lead_stage,
    "unqualify_growth_lead": _handle_unqualify_growth_lead,
    "delete_growth_lead": _handle_delete_growth_lead,
    "navigate_to_task": _handle_navigate_to_task,
    "navigate_to_govern_view": _handle_navigate_to_govern_view,
    "set_scope": _handle_set_scope,
    "execute_action_proposal": _handle_execute_action_proposal,
    "run_growth_radar": _handle_run_growth_radar,
    "run_growth_radar_search": _handle_run_growth_radar_search,
    "run_growth_overview": _handle_run_growth_overview,
    "run_growth_research": _handle_run_growth_research,
    "run_growth_experiment": _handle_run_growth_experiment,
    "generate_growth_content_chain": _handle_generate_growth_content_chain,
    "run_choreo_growth_radar": _handle_run_choreo_growth_radar,
    "run_choreo_growth_radar_search": _handle_run_choreo_growth_radar_search,
    "run_choreo_growth_research": _handle_run_choreo_growth_research,
    "run_choreo_growth_content_chain": _handle_run_choreo_growth_content_chain,
    "run_choreo_growth_experiment": _handle_run_choreo_growth_experiment,
    "await_growth_worker_task": _handle_await_growth_worker_task,
    "mark_notification_read": _handle_mark_notification_read,
    "open_notification": _handle_open_notification,
    "mark_all_notifications_read": _handle_mark_all_notifications_read,
    "delete_notification": _handle_delete_notification,
    "clear_notifications": _handle_clear_notifications,
    "list_growth_signals": _handle_list_growth_signals,
    "get_growth_signal": _handle_get_growth_signal,
    "list_growth_leads": _handle_list_growth_leads,
    "get_growth_lead": _handle_get_growth_lead,
    "search_growth_signals": _handle_search_growth_signals,
    "qualify_growth_signal": _handle_qualify_growth_signal,
    "dismiss_growth_signal": _handle_dismiss_growth_signal,
    "generate_financial_model_workbook": _handle_generate_financial_model_workbook,
    "generate_companies_house_filing_packet": _handle_generate_companies_house_filing_packet,
    "run_legal_contract_review": _handle_run_legal_contract_review,
    "run_legal_compliance_check": _handle_run_legal_compliance_check,
    "run_choreo_financial_model_workbook": _handle_run_choreo_financial_model_workbook,
    "query_stripe_invoices": _handle_query_stripe_invoices,
    "query_stripe_charges": _handle_query_stripe_charges,
    "query_stripe_balance": _handle_query_stripe_balance,
    "ingest_bank_statement": _handle_ingest_bank_statement,
    "list_pending_chases": _handle_list_pending_chases,
    "send_chase_message": _handle_send_chase_message,
    "batch_chase": _handle_batch_chase,
    "check_chase_status": _handle_check_chase_status,
    "scan_inbox_for_invoices": _handle_scan_inbox_for_invoices,
    "list_business_profiles": _handle_list_business_profiles,
    "get_billing_status": _handle_get_billing_status,
    "get_dashboard_summary": _handle_get_dashboard_summary,
    "create_schedule": _handle_create_schedule,
    "list_schedules": _handle_list_schedules,
    "update_schedule": _handle_update_schedule,
    "delete_schedule": _handle_delete_schedule,
    "send_via_email": _handle_send_via_email,
    "stimulir_console.list_api_keys": _handle_stimulir_console_list_api_keys,
    "stimulir_console.usage_summary": _handle_stimulir_console_usage_summary,
    "stimulir_console.create_api_key": _handle_stimulir_console_create_api_key,
    "stimulir_console.revoke_api_key": _handle_stimulir_console_revoke_api_key,
    "stimulir_console.add_byok_credential": _handle_stimulir_console_add_byok_credential,
    "stimulir_console.list_byok_credentials": _handle_stimulir_console_list_byok_credentials,
    "stimulir_console.disable_byok_credential": _handle_stimulir_console_disable_byok_credential,
    "stimulir_console.show_deployment_modes": _handle_stimulir_console_show_deployment_modes,
}


async def execute_capability(
    *,
    db: AsyncSession,
    request: Request,
    current_user: dict[str, Any],
    key: str,
    scope: dict[str, Any] | None,
    args: dict[str, Any] | None,
    authorized_scope: BusinessScope | None,
    confirmed: bool = False,
    existing_invocation: CapabilityInvocation | None = None,
) -> tuple[CapabilityInvocation, dict[str, Any]]:
    definition = get_capability_definition(key)
    normalized_scope = _normalize_scope(scope)
    execution_scope = _scope_with_transient_execution_context(normalized_scope, scope)
    normalized_args = dict(args or {})
    if definition.key == "create_google_calendar_event":
        normalized_args = normalize_google_calendar_event_args(normalized_args)

    # Skip invocation record for capabilities with audit_level="none" to avoid
    # DB bloat from high-frequency polling (e.g., get_notification_unread_count).
    skip_audit = definition.audit_level == "none" and existing_invocation is None
    if skip_audit:
        invocation = None
    else:
        invocation = existing_invocation or await _create_invocation(
            db=db,
            current_user=current_user,
            capability_key=definition.key,
            scope=normalized_scope,
            args=normalized_args,
        )

    if definition.requires_confirmation and not confirmed:
        # Enrich args with task details for confirmation card display
        if definition.key in {"approve_task", "reject_task", "delete_task_record"}:
            _task_id = str(normalized_args.get("taskId") or "").strip()
            if _task_id:
                try:
                    _task_obj = await _get_task_in_scope(
                        db=db,
                        task_id=_task_id,
                        authorized_scope=authorized_scope,
                    )
                    if _task_obj:
                        _vendor = ""
                        _amount = ""
                        if isinstance(_task_obj.extracted_data, dict):
                            _vendor = str(_task_obj.extracted_data.get("vendor_name") or _task_obj.extracted_data.get("vendor") or "").strip()
                            _amt = _task_obj.extracted_data.get("total_amount") or _task_obj.extracted_data.get("amount")
                            _currency = str(_task_obj.extracted_data.get("currency") or "").strip()
                            if _amt is not None:
                                _amount = f"{_currency} {_amt}" if _currency else str(_amt)
                        _label_parts = []
                        if _vendor:
                            _label_parts.append(_vendor)
                        if _amount:
                            _label_parts.append(_amount)
                        if not _label_parts:
                            _label_parts.append(str(_task_obj.summary or _task_obj.task_type or "")[:60])
                        normalized_args["taskLabel"] = " — ".join(_label_parts)
                        normalized_args["taskType"] = _task_obj.task_type
                        normalized_args["taskStatus"] = _task_obj.status
                except Exception:
                    pass  # Fall back to generic card if lookup fails
        title, message = _confirmation_copy(definition, normalized_args)
        agent_action = _build_agent_action(
            capability_key=definition.key,
            title=title,
            description=message,
            payload=normalized_args,
            current_user=current_user,
            scope=normalized_scope,
        )
        db.add(agent_action)
        await db.flush()

        invocation.status = "pending_confirmation"
        invocation.ui_state = {
            **(invocation.ui_state or {}),
            "agent_action_id": str(agent_action.id),
            "title": title,
            "message": message,
        }
        invocation.result = _json_safe({
            "success": False,
            "requiresConfirmation": {
                "invocationId": str(invocation.id),
                "title": title,
                "message": message,
            },
            "cards": [
                _integration_disconnect_card(
                    invocation_id=invocation.id,
                    provider=str(normalized_args.get("provider") or "").strip().lower(),
                    business_profile_id=str(normalized_scope.get("businessProfileId") or "").strip() or None,
                    title=title,
                    message=message,
                    operation="cancel_pending_connect" if definition.key == "cancel_connect_integration" else "disconnect",
                )
                if definition.key in {"disconnect_integration", "cancel_connect_integration"}
                else _pending_confirmation_card(invocation_id=invocation.id, title=title, message=message, capability_key=definition.key, args=normalized_args)
            ],
        })
        invocation.result = _json_safe(_enrich_result_cards(invocation.result, invocation=invocation, ui_state=dict(invocation.ui_state or {})))
        await db.flush()
        return invocation, invocation.result

    if confirmed:
        if invocation is None:
            # Invocation was skipped (audit_level=none) — create one now for the confirmed execution.
            invocation = await _create_invocation(
                db=db,
                current_user=current_user,
                capability_key=definition.key,
                scope=normalized_scope,
                args=normalized_args,
            )
        invocation.confirmed_at = invocation.confirmed_at or datetime.utcnow()
        agent_action_id = str((invocation.ui_state or {}).get("agent_action_id") or "").strip()
        if agent_action_id:
            try:
                action_uuid = UUID(agent_action_id)
                action_result = await db.execute(select(AgentAction).where(AgentAction.id == action_uuid))
                agent_action = action_result.scalar_one_or_none()
                if agent_action and agent_action.status == ActionStatus.PENDING.value:
                    agent_action.status = ActionStatus.APPROVED.value
                    agent_action.reviewed_by = current_user.get("email")
                    agent_action.reviewed_at = datetime.utcnow()
            except Exception:
                pass

    handler = CAPABILITY_HANDLERS[definition.key]
    try:
        result = await handler(
            db=db,
            request=request,
            current_user=current_user,
            scope=execution_scope,
            args=normalized_args,
            authorized_scope=authorized_scope,
            invocation=invocation,
        )
    except CapabilityExecutionError as exc:
        if invocation is not None:
            invocation.status = "failed"
            invocation.error = exc.message
            invocation.result = _json_safe({"success": False, "error": exc.message})
            invocation.completed_at = datetime.utcnow()
            await db.flush()
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except HTTPException as exc:
        if invocation is not None:
            invocation.status = "failed"
            invocation.error = str(exc.detail)
            invocation.result = _json_safe({"success": False, "error": str(exc.detail)})
            invocation.completed_at = datetime.utcnow()
            await db.flush()
        raise
    except Exception as exc:
        if invocation is not None:
            invocation.status = "failed"
            invocation.error = str(exc)
            invocation.result = _json_safe({"success": False, "error": str(exc)})
            invocation.completed_at = datetime.utcnow()
            await db.flush()
        raise

    result = _json_safe(result)

    if invocation is None:
        # No audit record — return a lightweight stub invocation for the API response
        stub = CapabilityInvocation(
            id=uuid4(),
            capability_key=definition.key,
            scope=normalized_scope,
            args=normalized_args,
            status="completed",
            result=result,
            completed_at=datetime.utcnow(),
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        return stub, result

    result = _enrich_result_cards(result, invocation=invocation, ui_state=dict(invocation.ui_state or {}))
    if _result_has_pending_cards(result):
        invocation.status = "running"
        invocation.completed_at = None
    else:
        invocation.status = "completed"
        invocation.completed_at = datetime.utcnow()
    invocation.result = result

    agent_action_id = str((invocation.ui_state or {}).get("agent_action_id") or "").strip()
    if agent_action_id:
        try:
            action_uuid = UUID(agent_action_id)
            action_result = await db.execute(select(AgentAction).where(AgentAction.id == action_uuid))
            agent_action = action_result.scalar_one_or_none()
            if agent_action:
                agent_action.status = ActionStatus.EXECUTED.value
                agent_action.executed_at = datetime.utcnow()
                agent_action.execution_result = result
        except Exception:
            pass

    await db.flush()
    return invocation, result


async def confirm_capability(
    *,
    db: AsyncSession,
    request: Request,
    current_user: dict[str, Any],
    invocation_id: UUID,
    authorized_scope: BusinessScope | None,
) -> tuple[CapabilityInvocation, dict[str, Any]]:
    result = await db.execute(select(CapabilityInvocation).where(CapabilityInvocation.id == invocation_id))
    invocation = result.scalar_one_or_none()
    if invocation is None:
        raise HTTPException(status_code=404, detail="Capability invocation not found")
    if invocation.status != "pending_confirmation":
        raise HTTPException(status_code=409, detail="Capability invocation is not awaiting confirmation")

    confirmed_args = dict(invocation.args or {})
    ui_state = dict(invocation.ui_state or {})
    ext_apps = dict(ui_state.get("ext_apps") or {}) if isinstance(ui_state.get("ext_apps"), dict) else {}
    result_cards = list((invocation.result or {}).get("cards") or []) if isinstance(invocation.result, dict) else []
    draft_values: dict[str, Any] = {}
    tracked_card_ids = [
        str(card.get("cardId") or "").strip()
        for card in result_cards
        if isinstance(card, dict) and str(card.get("cardId") or "").strip()
    ]
    if not tracked_card_ids:
        tracked_card_ids = [f"confirm:{invocation.id}"]
    for tracked_card_id in tracked_card_ids:
        ext_app_state = dict(ext_apps.get(tracked_card_id) or {})
        if isinstance(ext_app_state.get("values"), dict):
            draft_values.update(ext_app_state.get("values") or {})
    if draft_values:
        confirmed_args.update(draft_values)
        confirmed_args["draftValues"] = {
            **dict(confirmed_args.get("draftValues") or {}),
            **draft_values,
        }

    # Track chain step progression
    invocation.step_number = (invocation.step_number or 0) + 1
    return await execute_capability(
        db=db,
        request=request,
        current_user=current_user,
        key=invocation.capability_key,
        scope=invocation.scope or {},
        args=confirmed_args,
        authorized_scope=authorized_scope,
        confirmed=True,
        existing_invocation=invocation,
    )


async def handle_ui_event(
    *,
    db: AsyncSession,
    current_user: dict[str, Any],
    invocation_id: UUID,
    event_type: ExtAppEventType | str,
    card_id: str | None,
    action_id: str | None,
    instance_id: str | None,
    payload: dict[str, Any] | None,
) -> tuple[CapabilityInvocation, dict[str, Any]]:
    result = await db.execute(select(CapabilityInvocation).where(CapabilityInvocation.id == invocation_id))
    invocation = result.scalar_one_or_none()
    if invocation is None:
        raise HTTPException(status_code=404, detail="Capability invocation not found")

    # Track chain step progression
    invocation.step_number = (invocation.step_number or 0) + 1

    ui_state = dict(invocation.ui_state or {})
    events = list(ui_state.get("events") or [])
    events.append(
        {
            "type": str(event_type or "").strip() or "unknown",
            "cardId": str(card_id or "").strip() or None,
            "actionId": str(action_id or "").strip() or None,
            "instanceId": str(instance_id or "").strip() or None,
            "payload": payload or {},
            "at": datetime.utcnow().isoformat(),
            "userId": str(current_user.get("id") or "").strip() or None,
        }
    )
    ui_state["events"] = events
    invocation.ui_state = ui_state

    normalized_event = str(event_type or "").strip().lower()
    result_payload = _json_safe(invocation.result) if isinstance(invocation.result, dict) else {"success": True}
    tracked_card_id = str(card_id or "").strip() or None
    ui_state_ext_apps = dict(ui_state.get("ext_apps") or {}) if isinstance(ui_state.get("ext_apps"), dict) else {}
    if tracked_card_id and normalized_event in {"initialize", "input", "change", "select", "submit", "step", "resume", "retry"}:
        ext_app_state = dict(ui_state_ext_apps.get(tracked_card_id) or {})
        ext_app_values = dict(ext_app_state.get("values") or {})
        event_payload = dict(payload or {})
        if isinstance(event_payload.get("values"), dict):
            ext_app_values.update(event_payload.get("values") or {})
        field_id = str(event_payload.get("fieldId") or event_payload.get("field") or "").strip()
        if field_id and "value" in event_payload:
            ext_app_values[field_id] = event_payload.get("value")
        ext_app_state.update(
            {
                "values": ext_app_values,
                "lastEventType": normalized_event,
                "lastActionId": str(action_id or "").strip() or None,
                "instanceId": str(instance_id or "").strip() or None,
                "updatedAt": datetime.utcnow().isoformat(),
            }
        )
        ui_state_ext_apps[tracked_card_id] = ext_app_state
        ui_state["ext_apps"] = ui_state_ext_apps
        invocation.ui_state = ui_state
        result_payload = {
            **result_payload,
            "cards": _update_result_card_payload(
                result_payload.get("cards"),
                card_id=tracked_card_id,
                updater=lambda card: _apply_ext_app_event_to_card(
                    card,
                    event_type=normalized_event,
                    action_id=action_id,
                    instance_id=instance_id,
                    payload=payload,
                ),
            ),
        }
        if normalized_event in {"retry", "resume"}:
            reconciled_payload = await _reconcile_engineering_integration_card(
                db=db,
                current_user=current_user,
                invocation=invocation,
                result_payload=result_payload,
                card_id=tracked_card_id,
            )
            if reconciled_payload is not None:
                result_payload = reconciled_payload
    if normalized_event == "dismiss":
        invocation.status = "dismissed"
        invocation.completed_at = datetime.utcnow()
        result_payload = {
            **result_payload,
            "cards": _update_result_card_status(result_payload.get("cards"), next_status="dismissed", card_id=card_id),
        }
        invocation.result = _json_safe(result_payload)
        agent_action_id = str(ui_state.get("agent_action_id") or "").strip()
        if agent_action_id:
            try:
                action_uuid = UUID(agent_action_id)
                action_result = await db.execute(select(AgentAction).where(AgentAction.id == action_uuid))
                agent_action = action_result.scalar_one_or_none()
                if agent_action and agent_action.status == ActionStatus.PENDING.value:
                    agent_action.status = ActionStatus.REJECTED.value
                    agent_action.reviewed_by = current_user.get("email")
                    agent_action.reviewed_at = datetime.utcnow()
                    agent_action.review_notes = "Dismissed from capability UI"
            except Exception:
                pass

    if normalized_event == "oauth_callback" and payload:
        status = str(payload.get("status") or "").strip().lower()
        if status == "success":
            updated_cards = _update_result_card_status(
                result_payload.get("cards"),
                next_status="complete",
                card_id=card_id,
            )
            invocation.status = "completed"
            invocation.error = None
            invocation.completed_at = datetime.utcnow()
            result_payload = {
                **result_payload,
                "success": True,
                "data": {
                    **dict(result_payload.get("data") or {}),
                    "oauth": {
                        key: value
                        for key, value in {
                            "provider": payload.get("provider"),
                            "source": payload.get("source"),
                            "businessProfileId": payload.get("businessProfileId") or payload.get("business_profile_id"),
                            "connectionId": payload.get("connectionId") or payload.get("connection_id"),
                        }.items()
                        if value not in (None, "")
                    },
                },
                "cards": updated_cards,
                "uiActions": [
                    _refresh("integrations", "setup"),
                    _toast("success", "OAuth flow completed."),
                ],
            }
            invocation.result = _json_safe(result_payload)
        elif status == "error":
            if str(invocation.status or "").strip().lower() == "completed":
                invocation.error = None
                result_payload = {
                    **result_payload,
                    "success": True,
                    "error": None,
                    "uiActions": [],
                }
                invocation.result = _json_safe(result_payload)
            else:
                updated_cards = _update_result_card_status(
                    result_payload.get("cards"),
                    next_status="failed",
                    card_id=card_id,
                )
                invocation.status = "failed"
                invocation.completed_at = datetime.utcnow()
                error_message = str(payload.get("error") or "OAuth failed").strip() or "OAuth failed"
                invocation.error = error_message
                result_payload = {
                    **result_payload,
                    "success": False,
                    "error": error_message,
                    "cards": updated_cards,
                    "uiActions": [_toast("error", error_message)],
                }
                invocation.result = _json_safe(result_payload)

    result_payload = _enrich_result_cards(result_payload, invocation=invocation, ui_state=dict(invocation.ui_state or {}))
    invocation.result = _json_safe(result_payload)
    await db.flush()
    if not isinstance(invocation.result, dict):
        invocation.result = _json_safe(result_payload)
    return invocation, _json_safe(result_payload)
