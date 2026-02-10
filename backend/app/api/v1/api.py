from fastapi import APIRouter
from app.api.v1 import tasks, sessions, business_profiles, users, admin, context, integrations, webhooks, business_settings, worker, browser_context, notifications, growth, agent_ping, finance_chat

api_router = APIRouter()
api_router.include_router(tasks.router, prefix="/tasks", tags=["tasks"])
api_router.include_router(sessions.router, prefix="/sessions", tags=["sessions"])
api_router.include_router(business_profiles.router, prefix="/business-profiles", tags=["business-profiles"])
api_router.include_router(business_settings.router, prefix="/business-settings", tags=["business-settings"])
api_router.include_router(users.router, prefix="/users", tags=["users"])
api_router.include_router(admin.router, prefix="/admin", tags=["admin"])
api_router.include_router(context.router, prefix="/context", tags=["context"])
api_router.include_router(integrations.router, prefix="/integrations", tags=["integrations"])
api_router.include_router(webhooks.router, prefix="/webhooks", tags=["webhooks"])
api_router.include_router(worker.router, prefix="/worker", tags=["worker"])
api_router.include_router(browser_context.router, prefix="/browser-context", tags=["browser-context"])
api_router.include_router(notifications.router, prefix="/notifications", tags=["notifications"])
api_router.include_router(growth.router, prefix="/growth", tags=["growth"])
api_router.include_router(agent_ping.router, prefix="/agent-ping", tags=["agent-ping"])
api_router.include_router(finance_chat.router, prefix="/finance-chat", tags=["finance-chat"])
