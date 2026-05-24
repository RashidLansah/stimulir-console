from fastapi import APIRouter
from app.api.v1 import (
    admin,
    admin_managed_inference,
    agent_ping,
    skills,
    bank_statements,
    billing,
    browser_context,
    business_profiles,
    business_settings,
    capabilities,
    choreo_orchestrate as choreo_orchestrate_api,
    chat_attachments,
    chat_runs,
    chat_sessions,
    contacts,
    context,
    coding_runtime_internal,
    developer_worker,
    documents,
    engineering_chat,
    engineering_integrations,
    engineering_oauth,
    ext_app,
    finance_chat,
    finance_oauth,
    growth,
    growth_bulk_upload,
    google_workspace,
    inference_proxy,
    integrations,
    licenses,
    ops,
    notion_tools,
    notification_endpoints,
    notification_preferences,
    notifications,
    plaid_routes,
    plaid_webhooks,
    sessions,
    tasks,
    tutor,
    usage_events,
    users,
    webhooks,
    worker,
    workspace_api_keys,
    workspace_byok,
    internal_media,
    ledger,
    tool_accounting,
    tool_doc,
    tool_mail,
    voice_sessions,
    devices,
)

api_router = APIRouter()
api_router.include_router(tasks.router, prefix="/tasks", tags=["tasks"])
api_router.include_router(capabilities.router, prefix="/capabilities", tags=["capabilities"])
api_router.include_router(chat_attachments.router, prefix="/chat-attachments", tags=["chat-attachments"])
api_router.include_router(chat_runs.router, prefix="/chat-runs", tags=["chat-runs"])
api_router.include_router(chat_sessions.router, prefix="/chat-sessions", tags=["chat-sessions"])
api_router.include_router(contacts.router, prefix="/contacts", tags=["contacts"])
api_router.include_router(sessions.router, prefix="/sessions", tags=["sessions"])
api_router.include_router(business_profiles.router, prefix="/business-profiles", tags=["business-profiles"])
api_router.include_router(business_settings.router, prefix="/business-settings", tags=["business-settings"])
api_router.include_router(users.router, prefix="/users", tags=["users"])
api_router.include_router(admin.router, prefix="/admin", tags=["admin"])
api_router.include_router(skills.router, prefix="/admin/skills-manager", tags=["skills"])
api_router.include_router(context.router, prefix="/context", tags=["context"])
api_router.include_router(coding_runtime_internal.router, prefix="/internal/coding-runtime", tags=["coding-runtime-internal"])
api_router.include_router(integrations.router, prefix="/integrations", tags=["integrations"])
api_router.include_router(plaid_routes.router, prefix="/integrations/plaid", tags=["plaid"])
api_router.include_router(webhooks.router, prefix="/webhooks", tags=["webhooks"])
api_router.include_router(plaid_webhooks.router, prefix="/webhooks", tags=["plaid-webhooks"])
api_router.include_router(worker.router, prefix="/worker", tags=["worker"])
api_router.include_router(browser_context.router, prefix="/browser-context", tags=["browser-context"])
api_router.include_router(notifications.router, prefix="/notifications", tags=["notifications"])
api_router.include_router(notification_endpoints.router, prefix="/notification-endpoints", tags=["notification-endpoints"])
api_router.include_router(notification_preferences.router, prefix="/notification-preferences", tags=["notification-preferences"])
# Bulk upload routes registered before the main growth router so that
# /leads/bulk-upload and /leads/bulk-upload/template are matched before
# the parameterised /leads/{lead_id} routes.
api_router.include_router(growth_bulk_upload.router, prefix="/growth", tags=["growth"])
api_router.include_router(growth.router, prefix="/growth", tags=["growth"])
api_router.include_router(google_workspace.router)
api_router.include_router(ops.router, prefix="/ops", tags=["ops"])
api_router.include_router(agent_ping.router, prefix="/agent-ping", tags=["agent-ping"])
api_router.include_router(finance_chat.router, prefix="/finance-chat", tags=["finance-chat"])
api_router.include_router(finance_oauth.router, prefix="/finance-oauth", tags=["finance-oauth"])
api_router.include_router(developer_worker.router, prefix="/developer-worker", tags=["developer-worker"])
api_router.include_router(ext_app.router, prefix="/ext-app", tags=["ext-app"])
api_router.include_router(engineering_integrations.router, prefix="/engineering-integrations", tags=["engineering-integrations"])
api_router.include_router(engineering_chat.router, prefix="/engineering-chat", tags=["engineering-chat"])
api_router.include_router(engineering_oauth.router, prefix="/engineering-oauth", tags=["engineering-oauth"])
api_router.include_router(notion_tools.router)
api_router.include_router(internal_media.router, prefix="/internal/media", tags=["internal-media"])
api_router.include_router(bank_statements.router, prefix="/bank-statements", tags=["bank-statements"])
api_router.include_router(billing.router, prefix="/billing", tags=["billing"])
api_router.include_router(documents.router, tags=["documents"])
api_router.include_router(tool_mail.router, prefix="/tool-mail", tags=["tool-mail"])
api_router.include_router(tool_accounting.router, prefix="/tool-accounting", tags=["tool-accounting"])
api_router.include_router(tool_doc.router, prefix="/tool-doc", tags=["tool-doc"])
api_router.include_router(ledger.router, tags=["ledger"])
api_router.include_router(tutor.router, prefix="/tutor", tags=["tutor"])
api_router.include_router(voice_sessions.router, tags=["voice-sessions"])
api_router.include_router(devices.router, prefix="/devices", tags=["devices"])
api_router.include_router(licenses.router, tags=["licenses"])
# Engineering compute platform — P0 (api keys + BYOK creds + usage telemetry).
api_router.include_router(workspace_api_keys.router)
api_router.include_router(workspace_byok.router)
api_router.include_router(usage_events.router)
# OpenAI-compatible inference proxy (P0.7) — the OpenRouter-equivalent endpoint.
api_router.include_router(inference_proxy.router)
# Operator-side Managed Inference (MI) provider config (engcmpt004) --
# superadmin-gated rotation of the upstream Nebius/HybrIE bearer.
api_router.include_router(admin_managed_inference.router)
api_router.include_router(
    choreo_orchestrate_api.router,
    prefix="/choreo-orchestrate",
    tags=["choreo-orchestrate"],
)
