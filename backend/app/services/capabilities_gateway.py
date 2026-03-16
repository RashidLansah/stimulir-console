from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import datetime
from types import SimpleNamespace
from typing import Any, Awaitable, Callable, Iterable, Literal
from uuid import UUID

from fastapi import HTTPException, Request
from fastapi.encoders import jsonable_encoder
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1 import billing as billing_api
from app.api.v1 import business_profiles as business_profiles_api
from app.api.v1 import developer_worker as developer_worker_api
from app.api.v1 import finance_chat as finance_chat_api
from app.api.v1 import finance_oauth as finance_oauth_api
from app.api.v1 import growth as growth_api
from app.api.v1 import integrations as integrations_api
from app.api.v1 import notifications as notifications_api
from app.api.v1 import notion_tools as notion_tools_api
from app.api.v1 import tasks as tasks_api
from app.api.v1 import tool_mail as tool_mail_api
from app.api.business_scope import BusinessScope
from app.core.auth import AuthService
from app.models.agent_actions import AgentAction, ActionStatus
from app.models.capability_invocation import CapabilityInvocation
from app.models.context import ContextRequest, ContextRequestStatus
from app.models.growth import DemandSignal, GrowthLead, PipelineStage
from app.models.task import Task, TaskStatus
from app.services.audit_mode import infer_task_audit_domain

CapabilityKind = Literal["query", "action", "ui"]
CapabilityAuditLevel = Literal["none", "standard", "high"]
CapabilityStatus = Literal["pending", "running", "pending_confirmation", "completed", "failed", "dismissed"]
OpsDomain = Literal["finance_ops", "growth_ops", "engineering_ops"]
UiTone = Literal["info", "success", "warning", "error"]
CardType = Literal[
    "business_profile_confirm",
    "plan_selection",
    "integration_connect",
    "domain_preferences",
    "enter_workspace",
    "pending_confirmation",
]


class CapabilityExecutionError(Exception):
    def __init__(self, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _json_safe(value: Any) -> Any:
    """Normalize capability payloads before writing them into JSONB columns."""
    return jsonable_encoder(value)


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
        domains=("finance_ops", "growth_ops", "engineering_ops"),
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
        domains=("finance_ops", "growth_ops", "engineering_ops"),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema({"taskId": {"type": "string"}}, required=("taskId",)),
        output_schema=_object_schema({"task": {"type": "object"}}, required=("task",)),
    ),
    "update_task_details": CapabilityDefinition(
        key="update_task_details",
        kind="action",
        title="Update task details",
        description="Update editable task detail fields for a scoped task.",
        domains=("finance_ops", "growth_ops", "engineering_ops"),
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
        domains=("finance_ops", "growth_ops", "engineering_ops"),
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
        domains=("finance_ops", "growth_ops", "engineering_ops"),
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
        domains=("finance_ops", "growth_ops", "engineering_ops"),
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
        domains=("finance_ops", "growth_ops", "engineering_ops"),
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
        domains=("finance_ops", "growth_ops", "engineering_ops"),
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
    "get_worker_status": CapabilityDefinition(
        key="get_worker_status",
        kind="query",
        title="Get worker status",
        description="Return scoped worker activity and task counts for the current domain.",
        domains=("finance_ops", "growth_ops", "engineering_ops"),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema({}),
        output_schema=_object_schema({"status": {"type": "object"}}, required=("status",)),
    ),
    "list_notifications": CapabilityDefinition(
        key="list_notifications",
        kind="query",
        title="List notifications",
        description="List notifications for the current user, optionally scoped to the active business profile.",
        domains=("finance_ops", "growth_ops", "engineering_ops"),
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
        domains=("finance_ops", "growth_ops", "engineering_ops"),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema({}),
        output_schema=_object_schema({"count": {"type": "integer"}}, required=("count",)),
    ),
    "list_integrations": CapabilityDefinition(
        key="list_integrations",
        kind="query",
        title="List integrations",
        description="List integrations visible to the current user in the active business scope.",
        domains=("finance_ops", "growth_ops", "engineering_ops"),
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
        domains=("finance_ops", "growth_ops", "engineering_ops"),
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
    "connect_integration": CapabilityDefinition(
        key="connect_integration",
        kind="action",
        title="Connect integration",
        description="Start an OAuth connection flow for a scoped provider.",
        domains=("finance_ops", "engineering_ops"),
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
        domains=("finance_ops", "growth_ops", "engineering_ops"),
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
        domains=("finance_ops", "growth_ops", "engineering_ops"),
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
        domains=("finance_ops", "growth_ops", "engineering_ops"),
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
        domains=("finance_ops", "growth_ops", "engineering_ops"),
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
    "select_plan": CapabilityDefinition(
        key="select_plan",
        kind="action",
        title="Select billing plan",
        description="Attach or checkout a plan for the scoped business profile.",
        domains=("finance_ops", "growth_ops", "engineering_ops"),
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
        domains=("finance_ops", "growth_ops", "engineering_ops"),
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
        domains=("finance_ops", "growth_ops", "engineering_ops"),
        mutates=False,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema({"returnUrl": {"type": "string"}}),
        output_schema=_object_schema({"url": {"type": "string"}, "customerId": {"type": "string"}}),
    ),
    "set_default_ops_domain": CapabilityDefinition(
        key="set_default_ops_domain",
        kind="action",
        title="Set default workspace",
        description="Persist the user default ops domain for chat-first routing.",
        domains=("finance_ops", "growth_ops", "engineering_ops"),
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=True,
        input_schema=_object_schema({"defaultOpsDomain": {"type": "string"}}, required=("defaultOpsDomain",)),
        output_schema=_object_schema({"defaultOpsDomain": {"type": "string"}}),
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
    "qualify_growth_signal": CapabilityDefinition(
        key="qualify_growth_signal",
        kind="action",
        title="Qualify growth signal",
        description="Qualify a scoped growth signal into a lead.",
        domains=("growth_ops",),
        mutates=True,
        requires_confirmation=False,
        audit_level="high",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "signalId": {"type": "string"},
                "lead": {"type": "object"},
            },
            required=("signalId",),
        ),
        output_schema=_object_schema({"lead": {"type": "object"}}, required=("lead",)),
    ),
    "dismiss_growth_signal": CapabilityDefinition(
        key="dismiss_growth_signal",
        kind="action",
        title="Dismiss growth signal",
        description="Dismiss a scoped growth signal.",
        domains=("growth_ops",),
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema(
            {
                "signalId": {"type": "string"},
                "reason": {"type": "string"},
            },
            required=("signalId",),
        ),
        output_schema=_object_schema({"success": {"type": "boolean"}}),
    ),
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
    "update_growth_lead": CapabilityDefinition(
        key="update_growth_lead",
        kind="action",
        title="Update growth lead",
        description="Update a scoped growth lead.",
        domains=("growth_ops",),
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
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
        ext_app_supported=False,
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
        domains=("finance_ops", "growth_ops", "engineering_ops"),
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
        domains=("finance_ops", "growth_ops", "engineering_ops"),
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
        domains=("finance_ops", "growth_ops", "engineering_ops"),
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
        domains=("finance_ops", "growth_ops", "engineering_ops"),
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
    "mark_notification_read": CapabilityDefinition(
        key="mark_notification_read",
        kind="action",
        title="Mark notification read",
        description="Mark a notification as read for the current user.",
        domains=("finance_ops", "growth_ops", "engineering_ops"),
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
        domains=("finance_ops", "growth_ops", "engineering_ops"),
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
        domains=("finance_ops", "growth_ops", "engineering_ops"),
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
        domains=("finance_ops", "growth_ops", "engineering_ops"),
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
        domains=("finance_ops", "growth_ops", "engineering_ops"),
        mutates=True,
        requires_confirmation=False,
        audit_level="standard",
        ext_app_supported=False,
        input_schema=_object_schema({}),
        output_schema=_object_schema({"result": {"type": "object"}}, required=("result",)),
    ),
}


def get_capability_definition(key: str) -> CapabilityDefinition:
    definition = CAPABILITY_REGISTRY.get(str(key or "").strip())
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
        if definition.key in {"dispatch_developer_worker", "run_growth_radar", "run_growth_experiment"} and not role_is_superadmin:
            continue
        if definition.key in {"connect_integration", "disconnect_integration"} and ops_domain == "growth_ops":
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
    }


def _normalize_scope(scope: dict[str, Any] | None) -> dict[str, Any]:
    raw = dict(scope or {})
    normalized: dict[str, Any] = {}
    normalized["businessProfileId"] = str(raw.get("businessProfileId") or raw.get("business_profile_id") or "").strip() or None
    ops_domain = str(raw.get("opsDomain") or raw.get("ops_domain") or "").strip()
    normalized["opsDomain"] = ops_domain or None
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
        completed_at=datetime.utcnow() if status in {"completed", "failed", "dismissed"} else None,
    )
    db.add(invocation)
    await db.flush()
    return invocation


def _toast(tone: UiTone, message: str) -> dict[str, Any]:
    return {"type": "toast", "tone": tone, "message": message}


def _refresh(*targets: str) -> dict[str, Any]:
    return {"type": "refresh", "targets": [target for target in targets if target]}


def _navigate(path: str) -> dict[str, Any]:
    return {"type": "navigate", "path": path}


def _pending_confirmation_card(
    *,
    invocation_id: UUID,
    title: str,
    message: str,
) -> dict[str, Any]:
    return {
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
        "title": f"Connect {provider.title()}",
        "payload": {
            "provider": provider,
            "authUrl": auth_url,
            "businessProfileId": business_profile_id,
        },
        "resumeToken": resume_token,
        "requiresConfirmation": False,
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
        raise CapabilityExecutionError("Invalid taskId", status_code=422) from exc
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
        raise CapabilityExecutionError("Invalid leadId", status_code=422) from exc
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


def _build_govern_path(scope: dict[str, Any], view: str) -> str:
    raw_domain = str(scope.get("opsDomain") or "finance_ops").strip().lower()
    domain = "finance"
    if raw_domain == "growth_ops":
        domain = "growth"
    elif raw_domain == "engineering_ops":
        domain = "engineering"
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
    return {"success": True, "data": {"task": _task_payload(task)}}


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
    response = await growth_api.update_signal(
        signal_id=signal.id,
        signal=growth_api.SignalUpdate(**payload),
        db=db,
        current_user=current_user,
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
    response = await growth_api.qualify_signal(
        signal_id=signal.id,
        lead_data=growth_api.LeadCreate(**lead_payload),
        db=db,
        current_user=current_user,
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
    await growth_api.dismiss_signal(
        signal_id=signal.id,
        reason=str(args.get("reason") or "").strip() or None,
        db=db,
        current_user=current_user,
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
    response = await growth_api.delete_signal(signal_id=signal.id, db=db, current_user=current_user)
    payload = response if isinstance(response, dict) else {"success": True, "deleted_id": str(signal.id)}
    return {
        "success": True,
        "data": {"result": payload},
        "uiActions": [_refresh("tasks", "growth"), _toast("success", "Signal deleted.")],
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
    response = await growth_api.update_lead(
        lead_id=lead.id,
        lead=growth_api.LeadUpdate(**payload),
        db=db,
        current_user=current_user,
    )
    lead_payload = response.model_dump() if hasattr(response, "model_dump") else {}
    return {
        "success": True,
        "data": {"lead": lead_payload},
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
    response = await growth_api.update_lead_stage(
        lead_id=lead.id,
        stage_update=growth_api.LeadStageUpdate(
            stage=str(args.get("stage") or "").strip(),
            notes=str(args.get("notes") or "").strip() or None,
        ),
        db=db,
        current_user=current_user,
    )
    lead_payload = response.model_dump() if hasattr(response, "model_dump") else {}
    return {
        "success": True,
        "data": {"lead": lead_payload},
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
    response = await growth_api.unqualify_lead(
        lead_id=lead.id,
        db=db,
        current_user=current_user,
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
    else:
        raise CapabilityExecutionError("Unsupported provider for connect_integration", status_code=422)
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
        "uiActions": [_toast("info", f"Continue {provider.title()} OAuth to complete the connection.")],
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
    else:
        raise CapabilityExecutionError("Unsupported provider for disconnect_integration", status_code=422)
    return {
        "success": True,
        "data": {"connection": payload},
        "uiActions": [_refresh("integrations", "setup"), _toast("success", message)],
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
    return {
        "success": True,
        "data": {"businessProfile": profile_dict},
        "cards": [
            {
                "cardId": f"business-profile:{profile_dict.get('id')}",
                "type": "business_profile_confirm",
                "status": "complete",
                "title": "Business profile created",
                "payload": profile_dict,
                "resumeToken": profile_dict.get("id"),
                "requiresConfirmation": False,
            }
        ],
        "uiActions": [_refresh("business_profiles", "setup"), _toast("success", "Draft business profile created.")],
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
    return {
        "success": True,
        "data": {"businessProfile": profile_dict},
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
    default_domain = str(args.get("defaultOpsDomain") or "").strip().lower()
    if default_domain not in {"finance", "growth", "engineering"}:
        raise CapabilityExecutionError("defaultOpsDomain must be finance, growth, or engineering", status_code=422)

    auth_service = AuthService()
    admin = getattr(getattr(auth_service.supabase, "auth", None), "admin", None)
    update_fn = getattr(admin, "update_user_by_id", None)
    if callable(update_fn):
        raw_user_id = str(current_user.get("id") or "").strip()
        metadata = {
            "default_ops_domain": default_domain,
            "stimulir_default_ops_domain": default_domain,
        }
        try:
            update_fn(raw_user_id, {"user_metadata": metadata})
        except TypeError:
            update_fn(raw_user_id, {"data": metadata})
        except Exception as exc:
            raise CapabilityExecutionError(f"Failed to persist default ops domain: {exc}", status_code=502) from exc

    return {
        "success": True,
        "data": {"defaultOpsDomain": default_domain},
        "cards": [
            {
                "cardId": f"default-domain:{default_domain}",
                "type": "domain_preferences",
                "status": "complete",
                "title": "Default workspace updated",
                "payload": {"defaultOpsDomain": default_domain},
                "resumeToken": default_domain,
                "requiresConfirmation": False,
            }
        ],
        "uiActions": [_toast("success", "Default workspace saved.")],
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
    return {
        "success": True,
        "data": {"result": result},
        "uiActions": [_refresh("growth", "tasks"), _toast("success", str(result.get("message") or "Growth radar queued."))],
    }


async def _handle_run_growth_experiment(
    *,
    db: AsyncSession,
    args: dict[str, Any],
    current_user: dict[str, Any],
    scope: dict[str, Any],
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
    return {
        "success": True,
        "data": {"result": result},
        "uiActions": [_refresh("growth", "tasks", "experiments"), _toast("success", str(result.get("message") or "Experiment queued."))],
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
    "get_worker_status": _handle_get_worker_status,
    "list_notifications": _handle_list_notifications,
    "get_notification_unread_count": _handle_get_notification_unread_count,
    "list_integrations": _handle_list_integrations,
    "list_finance_oauth_connections": _handle_list_finance_oauth_connections,
    "get_mail_oauth_status": _handle_get_mail_oauth_status,
    "connect_integration": _handle_connect_integration,
    "disconnect_integration": _handle_disconnect_integration,
    "resync_integration": _handle_resync_integration,
    "update_integration_settings": _handle_update_integration_settings,
    "renew_integration_consent": _handle_renew_integration_consent,
    "connect_mail_oauth": _handle_connect_mail_oauth,
    "disconnect_mail_oauth": _handle_disconnect_mail_oauth,
    "create_business_profile": _handle_create_business_profile,
    "update_business_profile": _handle_update_business_profile,
    "select_plan": _handle_select_plan,
    "cancel_plan": _handle_cancel_plan,
    "open_billing_portal": _handle_open_billing_portal,
    "set_default_ops_domain": _handle_set_default_ops_domain,
    "update_growth_signal": _handle_update_growth_signal,
    "qualify_growth_signal": _handle_qualify_growth_signal,
    "dismiss_growth_signal": _handle_dismiss_growth_signal,
    "delete_growth_signal": _handle_delete_growth_signal,
    "update_growth_lead": _handle_update_growth_lead,
    "update_growth_lead_stage": _handle_update_growth_lead_stage,
    "unqualify_growth_lead": _handle_unqualify_growth_lead,
    "delete_growth_lead": _handle_delete_growth_lead,
    "navigate_to_task": _handle_navigate_to_task,
    "navigate_to_govern_view": _handle_navigate_to_govern_view,
    "set_scope": _handle_set_scope,
    "execute_action_proposal": _handle_execute_action_proposal,
    "run_growth_radar": _handle_run_growth_radar,
    "run_growth_experiment": _handle_run_growth_experiment,
    "mark_notification_read": _handle_mark_notification_read,
    "open_notification": _handle_open_notification,
    "mark_all_notifications_read": _handle_mark_all_notifications_read,
    "delete_notification": _handle_delete_notification,
    "clear_notifications": _handle_clear_notifications,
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
    normalized_args = dict(args or {})

    invocation = existing_invocation or await _create_invocation(
        db=db,
        current_user=current_user,
        capability_key=definition.key,
        scope=normalized_scope,
        args=normalized_args,
    )

    if definition.requires_confirmation and not confirmed:
        title = definition.title
        message = f"{definition.title} requires explicit confirmation before execution."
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
            "cards": [_pending_confirmation_card(invocation_id=invocation.id, title=title, message=message)],
        })
        await db.flush()
        return invocation, invocation.result

    if confirmed:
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
            scope=normalized_scope,
            args=normalized_args,
            authorized_scope=authorized_scope,
            invocation=invocation,
        )
    except CapabilityExecutionError as exc:
        invocation.status = "failed"
        invocation.error = exc.message
        invocation.result = _json_safe({"success": False, "error": exc.message})
        invocation.completed_at = datetime.utcnow()
        await db.flush()
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except HTTPException as exc:
        invocation.status = "failed"
        invocation.error = str(exc.detail)
        invocation.result = _json_safe({"success": False, "error": str(exc.detail)})
        invocation.completed_at = datetime.utcnow()
        await db.flush()
        raise
    except Exception as exc:
        invocation.status = "failed"
        invocation.error = str(exc)
        invocation.result = _json_safe({"success": False, "error": str(exc)})
        invocation.completed_at = datetime.utcnow()
        await db.flush()
        raise

    invocation.status = "completed"
    result = _json_safe(result)
    invocation.result = result
    invocation.completed_at = datetime.utcnow()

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
    return await execute_capability(
        db=db,
        request=request,
        current_user=current_user,
        key=invocation.capability_key,
        scope=invocation.scope or {},
        args=invocation.args or {},
        authorized_scope=authorized_scope,
        confirmed=True,
        existing_invocation=invocation,
    )


async def handle_ui_event(
    *,
    db: AsyncSession,
    current_user: dict[str, Any],
    invocation_id: UUID,
    event_type: str,
    card_id: str | None,
    payload: dict[str, Any] | None,
) -> tuple[CapabilityInvocation, dict[str, Any]]:
    result = await db.execute(select(CapabilityInvocation).where(CapabilityInvocation.id == invocation_id))
    invocation = result.scalar_one_or_none()
    if invocation is None:
        raise HTTPException(status_code=404, detail="Capability invocation not found")

    ui_state = dict(invocation.ui_state or {})
    events = list(ui_state.get("events") or [])
    events.append(
        {
            "type": str(event_type or "").strip() or "unknown",
            "cardId": str(card_id or "").strip() or None,
            "payload": payload or {},
            "at": datetime.utcnow().isoformat(),
            "userId": str(current_user.get("id") or "").strip() or None,
        }
    )
    ui_state["events"] = events
    invocation.ui_state = ui_state

    normalized_event = str(event_type or "").strip().lower()
    result_payload = _json_safe(invocation.result) if isinstance(invocation.result, dict) else {"success": True}
    if normalized_event == "dismiss":
        invocation.status = "dismissed"
        invocation.completed_at = datetime.utcnow()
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
            invocation.status = "completed"
            invocation.completed_at = datetime.utcnow()
            result_payload = {
                "success": True,
                "data": dict(result_payload.get("data") or {}),
                "cards": [],
                "uiActions": [
                    _refresh("integrations", "setup"),
                    _toast("success", "OAuth flow completed."),
                ],
            }
            invocation.result = _json_safe(result_payload)
        elif status == "error":
            invocation.status = "failed"
            invocation.completed_at = datetime.utcnow()
            error_message = str(payload.get("error") or "OAuth failed").strip() or "OAuth failed"
            result_payload = {
                "success": False,
                "error": error_message,
                "cards": [],
                "uiActions": [_toast("error", error_message)],
            }
            invocation.result = _json_safe(result_payload)

    await db.flush()
    if not isinstance(invocation.result, dict):
        invocation.result = _json_safe(result_payload)
    return invocation, _json_safe(result_payload)
