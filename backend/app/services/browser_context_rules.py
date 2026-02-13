"""Shared rules for determining browser context requirements."""
from __future__ import annotations

from typing import Iterable
from app.models.task import Task

# Domain mapping by task type - these domains are needed for browser mode execution
TASK_DOMAIN_MAP = {
    'email': ['.google.com', '.outlook.com'],
    'calendar': ['.google.com', '.outlook.com'],
    'slack_message': ['.slack.com'],
    'teams_message': ['.microsoft.com'],
    'bank_transaction': ['.xero.com', '.quickbooks.com', '.google.com'],
    'invoice': ['.xero.com', '.quickbooks.com', '.google.com'],
    'expense': ['.xero.com', '.quickbooks.com', '.google.com'],
    'reconciliation': ['.xero.com', '.quickbooks.com'],
    # Bookkeeper runs on the bookkeeping task type but still needs Xero session context.
    'bookkeeping': ['.xero.com', 'login.xero.com', 'go.xero.com'],
    # Growth Engine research tasks
    'growth_research': ['.linkedin.com', '.twitter.com', '.x.com', '.reddit.com'],
    'linkedin_research': ['.linkedin.com'],
    'twitter_research': ['.twitter.com', '.x.com'],
    'reddit_research': ['.reddit.com'],
}

# Task types that benefit from tabs/history context
BROWSER_CONTEXT_TASK_TYPES = [
    "email",
    "calendar",
    "slack_message",
    "vendor_research",
]


def get_required_domains(task: Task) -> list[str]:
    extracted_data = task.extracted_data or {}
    if extracted_data.get("requires_domains"):
        return list(extracted_data["requires_domains"])
    return TASK_DOMAIN_MAP.get(task.task_type, [])


def get_required_storage_types(task: Task) -> list[str]:
    storage_types = ["cookies", "localStorage"]
    extracted_data = task.extracted_data or {}
    use_browser_context = extracted_data.get("use_browser_context", False)

    if use_browser_context or task.task_type in BROWSER_CONTEXT_TASK_TYPES:
        storage_types.extend(["tabs", "history"])

    return storage_types


def summarize_domains(domains: Iterable[str]) -> str:
    return ", ".join(domains) if domains else ""
