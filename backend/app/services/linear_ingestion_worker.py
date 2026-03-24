from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from uuid import UUID

from sqlalchemy import and_, desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_async_session
from app.models.engineering_ops import (
    EngineeringIntegrationConfig,
    EngineeringOpsLink,
    LinearIssue,
    LinearSyncState,
)
from app.models.task import Task, TaskStatus
from app.services.audit_mode import resolve_audit_mode_for_new_task
from app.services.integration_crypto import decrypt_secret, has_configured_key
from app.services.choreo_runtime import choreo
from app.services.linear_api import linear_graphql

logger = logging.getLogger(__name__)


ISSUES_QUERY = """
query Issues($updatedAfter: DateTimeOrDuration, $after: String) {
  issues(first: 50, after: $after, filter: { updatedAt: { gt: $updatedAfter } }, orderBy: updatedAt) {
    nodes {
      id
      identifier
      title
      description
      url
      priority
      createdAt
      updatedAt
      state { id name type }
      team { id name }
      project { id name lead { id name } }
      assignee { id name }
      creator { id name }
      labels { nodes { id name } }
    }
    pageInfo { hasNextPage endCursor }
  }
}
"""


def _norm_state_type(value: Optional[str]) -> str:
    return (value or "").strip().lower().replace(" ", "_")


def _task_status_for_linear_state(state_type: str) -> str:
    st = _norm_state_type(state_type)
    if st in {"completed", "done"}:
        return TaskStatus.APPROVED.value
    if st in {"canceled", "cancelled"}:
        return TaskStatus.FAILED.value
    if st in {"started", "in_progress"}:
        # Human-owned execution in Linear should not be auto-executed by Stimulir.
        return TaskStatus.NEEDS_CONTEXT.value
    if st in {"in_review", "review", "blocked"}:
        # Human Review lane: needs sign-off before merging.
        return TaskStatus.NEEDS_CONTEXT.value
    return TaskStatus.PENDING.value


def _choose_pm(issue: Dict[str, Any]) -> Dict[str, Optional[str]]:
    project = issue.get("project") or {}
    lead = project.get("lead") or project.get("leadUser") or project.get("owner") or {}
    if isinstance(lead, dict) and lead.get("id"):
        return {"pm_id": str(lead.get("id")), "pm_name": str(lead.get("name") or "") or None}
    creator = issue.get("creator") or {}
    if isinstance(creator, dict) and creator.get("id"):
        return {"pm_id": str(creator.get("id")), "pm_name": str(creator.get("name") or "") or None}
    return {"pm_id": None, "pm_name": None}


def _normalize_optional_uuid_text(value: object) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, UUID):
        return str(value)
    raw = str(value).strip()
    if not raw:
        return None
    try:
        return str(UUID(raw))
    except Exception:
        return None


def _with_owner_context(extracted: Dict[str, Any], owner_user_id: Optional[object]) -> Dict[str, Any]:
    owner_text = _normalize_optional_uuid_text(owner_user_id)
    if not owner_text:
        return extracted
    out = dict(extracted)
    out["owner_user_id"] = str(out.get("owner_user_id") or owner_text)
    out["source_connection_user_id"] = str(out.get("source_connection_user_id") or owner_text)
    out["source_connection_owner_user_id"] = str(out.get("source_connection_owner_user_id") or owner_text)

    linear_payload = out.get("linear")
    if isinstance(linear_payload, dict):
        linear_copy = dict(linear_payload)
        linear_copy["owner_user_id"] = str(linear_copy.get("owner_user_id") or owner_text)
        out["linear"] = linear_copy

    return out


async def _get_or_create_sync_state(db: AsyncSession, business_profile_id: UUID) -> LinearSyncState:
    result = await db.execute(
        select(LinearSyncState).where(
            LinearSyncState.business_profile_id == business_profile_id,
            LinearSyncState.provider == "linear_mcp",
        )
    )
    row = result.scalar_one_or_none()
    if row:
        return row
    row = LinearSyncState(
        business_profile_id=business_profile_id,
        provider="linear_mcp",
        watermark_updated_at=None,
        cursor=None,
        last_run_at=None,
        last_error=None,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


async def _upsert_issue(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    issue: Dict[str, Any],
) -> LinearIssue:
    issue_id = str(issue.get("id") or "").strip()
    identifier = str(issue.get("identifier") or "").strip()
    title = str(issue.get("title") or "").strip()
    url = str(issue.get("url") or "").strip()
    if not issue_id or not identifier or not title or not url:
        raise ValueError("Invalid Linear issue payload")

    result = await db.execute(
        select(LinearIssue).where(
            LinearIssue.business_profile_id == business_profile_id,
            LinearIssue.linear_issue_id == issue_id,
        )
    )
    row = result.scalar_one_or_none()
    now = datetime.utcnow()

    labels_nodes = (((issue.get("labels") or {}).get("nodes")) if isinstance(issue.get("labels"), dict) else None) or []
    labels = [{"id": str(x.get("id")), "name": str(x.get("name"))} for x in labels_nodes if isinstance(x, dict)]

    state = issue.get("state") or {}
    team = issue.get("team") or {}
    project = issue.get("project") or {}
    assignee = issue.get("assignee") or {}
    pm = _choose_pm(issue)

    def _parse_dt(value: Any) -> Optional[datetime]:
        if not value:
            return None
        try:
            # Linear returns ISO timestamps.
            return datetime.fromisoformat(str(value).replace("Z", "+00:00")).replace(tzinfo=None)
        except Exception:
            return None

    created_remote = _parse_dt(issue.get("createdAt"))
    updated_remote = _parse_dt(issue.get("updatedAt"))

    if not row:
        row = LinearIssue(
            business_profile_id=business_profile_id,
            linear_issue_id=issue_id,
            identifier=identifier,
            title=title,
            description=issue.get("description"),
            url=url,
            state=(state.get("name") if isinstance(state, dict) else None),
            state_type=(state.get("type") if isinstance(state, dict) else None),
            priority=issue.get("priority"),
            team_id=(team.get("id") if isinstance(team, dict) else None),
            team_name=(team.get("name") if isinstance(team, dict) else None),
            project_id=(project.get("id") if isinstance(project, dict) else None),
            project_name=(project.get("name") if isinstance(project, dict) else None),
            assignee_id=(assignee.get("id") if isinstance(assignee, dict) else None),
            assignee_name=(assignee.get("name") if isinstance(assignee, dict) else None),
            pm_id=pm["pm_id"],
            pm_name=pm["pm_name"],
            labels=labels,
            created_at_remote=created_remote,
            updated_at_remote=updated_remote,
            last_synced_at=now,
        )
        db.add(row)
        await db.flush()
        return row

    row.identifier = identifier
    row.title = title
    row.description = issue.get("description")
    row.url = url
    row.state = (state.get("name") if isinstance(state, dict) else None)
    row.state_type = (state.get("type") if isinstance(state, dict) else None)
    row.priority = issue.get("priority")
    row.team_id = (team.get("id") if isinstance(team, dict) else None)
    row.team_name = (team.get("name") if isinstance(team, dict) else None)
    row.project_id = (project.get("id") if isinstance(project, dict) else None)
    row.project_name = (project.get("name") if isinstance(project, dict) else None)
    row.assignee_id = (assignee.get("id") if isinstance(assignee, dict) else None)
    row.assignee_name = (assignee.get("name") if isinstance(assignee, dict) else None)
    row.pm_id = pm["pm_id"]
    row.pm_name = pm["pm_name"]
    row.labels = labels
    row.created_at_remote = created_remote
    row.updated_at_remote = updated_remote
    row.last_synced_at = now
    await db.flush()
    return row


async def _ensure_task_for_issue(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    issue: LinearIssue,
    owner_user_id: Optional[UUID] = None,
) -> Optional[Dict[str, Any]]:
    # Default filter: ignore terminal/skip states.
    st = _norm_state_type(issue.state_type)
    if st in {"completed", "done", "canceled", "cancelled", "duplicate"}:
        return

    # Find existing link
    link_result = await db.execute(
        select(EngineeringOpsLink).where(
            EngineeringOpsLink.business_profile_id == business_profile_id,
            EngineeringOpsLink.provider == "linear",
            EngineeringOpsLink.external_id == issue.linear_issue_id,
        )
    )
    link = link_result.scalar_one_or_none()

    def _compact_excerpt(value: Optional[str], limit: int = 420) -> Optional[str]:
        if not value:
            return None
        text = re.sub(r"\s+", " ", str(value)).strip()
        if not text:
            return None
        return (text[:limit] + "…") if len(text) > limit else text

    extracted_updated_at = issue.updated_at_remote.isoformat() if issue.updated_at_remote else None
    extracted = {
        # Shared domain key used by the Ops workspace UI to route tasks.
        "domain": "engineering_ops",
        "ops_domain": "engineering_ops",
        # Normalized root fields used by the existing TaskCard component.
        # These names intentionally match what TaskCard.tsx reads today.
        "vendor": issue.identifier,
        "category": issue.state or issue.state_type,
        "date": extracted_updated_at,
        "description": _compact_excerpt(issue.description) or issue.title,
        "external_url": issue.url,
        "external_url_label": "Open Linear issue",
        # Full structured payload for agents and deeper panels.
        "linear": {
            "issue_id": issue.linear_issue_id,
            "identifier": issue.identifier,
            "url": issue.url,
            "state": issue.state,
            "state_type": issue.state_type,
            "priority": issue.priority,
            "team": {"id": issue.team_id, "name": issue.team_name},
            "project": {"id": issue.project_id, "name": issue.project_name},
            "assignee": {"id": issue.assignee_id, "name": issue.assignee_name},
            "pm": {"id": issue.pm_id, "name": issue.pm_name},
            "labels": issue.labels or [],
            "updated_at": extracted_updated_at,
            "created_at": issue.created_at_remote.isoformat() if issue.created_at_remote else None,
        },
    }
    extracted = _with_owner_context(extracted, owner_user_id)

    status = _task_status_for_linear_state(issue.state_type or "")
    tags = ["engineering_ops"]
    if status == TaskStatus.NEEDS_CONTEXT.value:
        tags.append("needs_context")
    if status == TaskStatus.LEASED.value:
        tags.append("executing")
    audit_mode_preference = await resolve_audit_mode_for_new_task(
        db,
        business_profile_id,
        "engineering",
    )

    if not link:
        task = Task(
            task_type="engineering_linear_issue",
            summary=f"[LINEAR] {issue.identifier} {issue.title}",
            status=status,
            confidence_score=None,
            business_profile_id=business_profile_id,
            audit_mode_preference=audit_mode_preference,
            extracted_data=extracted,
            tags=tags,
        )
        db.add(task)
        await db.flush()
        link = EngineeringOpsLink(
            business_profile_id=business_profile_id,
            task_id=task.id,
            provider="linear",
            external_id=issue.linear_issue_id,
            external_url=issue.url,
            external_updated_at=issue.updated_at_remote,
            link_metadata={"owner_user_id": str(owner_user_id)} if owner_user_id else {},
        )
        db.add(link)
        await db.flush()
        # Signal that a new pending task was created for choreo dispatch
        if status == TaskStatus.PENDING.value:
            return {"task_id": str(task.id), "business_profile_id": str(business_profile_id), "is_new": True}
        return None

    task_result = await db.execute(select(Task).where(Task.id == link.task_id))
    task = task_result.scalar_one_or_none()
    if not task:
        # Link is stale; recreate task.
        task = Task(
            task_type="engineering_linear_issue",
            summary=f"[LINEAR] {issue.identifier} {issue.title}",
            status=status,
            confidence_score=None,
            business_profile_id=business_profile_id,
            audit_mode_preference=audit_mode_preference,
            extracted_data=extracted,
            tags=tags,
        )
        db.add(task)
        await db.flush()
        link.task_id = task.id
    else:
        task.summary = f"[LINEAR] {issue.identifier} {issue.title}"
        task.extracted_data = extracted
        task.status = status
        existing_tags = [str(t).lower().strip() for t in (task.tags or [])]
        for t in tags:
            if t not in existing_tags:
                existing_tags.append(t)
        task.tags = existing_tags

    if owner_user_id:
        metadata = dict(link.link_metadata) if isinstance(link.link_metadata, dict) else {}
        metadata["owner_user_id"] = str(metadata.get("owner_user_id") or str(owner_user_id))
        link.link_metadata = metadata

    link.external_url = issue.url
    link.external_updated_at = issue.updated_at_remote
    await db.flush()
    return None


async def _mark_existing_issue_task_human_blocked(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    issue_id: str,
    issue_identifier: Optional[str],
    issue_title: Optional[str],
    issue_url: Optional[str],
    state_name: Optional[str],
    state_type: Optional[str],
) -> None:
    """Mark existing linked task as blocked by human work in Linear.

    We intentionally do not create new tasks for in-progress Linear issues.
    If a task already exists, keep it visible as needs_context with a clear
    blocked reason so automation does not attempt to execute it.
    """
    normalized_issue_id = str(issue_id or "").strip()
    if not normalized_issue_id:
        return

    link_result = await db.execute(
        select(EngineeringOpsLink).where(
            EngineeringOpsLink.business_profile_id == business_profile_id,
            EngineeringOpsLink.provider == "linear",
            EngineeringOpsLink.external_id == normalized_issue_id,
        )
    )
    link = link_result.scalar_one_or_none()
    if not link:
        return

    task_result = await db.execute(select(Task).where(Task.id == link.task_id))
    task = task_result.scalar_one_or_none()
    if not task:
        return

    extracted = task.extracted_data if isinstance(task.extracted_data, dict) else {}
    linear_payload = extracted.get("linear") if isinstance(extracted.get("linear"), dict) else {}
    if not isinstance(linear_payload, dict):
        linear_payload = {}

    if issue_url:
        linear_payload["url"] = issue_url
    if state_name:
        linear_payload["state"] = state_name
    if state_type:
        linear_payload["state_type"] = state_type

    extracted = {
        **extracted,
        "linear_blocked_reason": "human_engineer_in_progress",
        "linear": linear_payload,
    }
    if issue_url:
        extracted["external_url"] = issue_url
        extracted["external_url_label"] = "Open Linear issue"
    if issue_identifier:
        extracted["vendor"] = issue_identifier
    if state_name or state_type:
        extracted["category"] = state_name or state_type
    if issue_title:
        task.summary = f"[LINEAR] {issue_identifier or normalized_issue_id} {issue_title}".strip()

    task.extracted_data = extracted
    task.status = TaskStatus.NEEDS_CONTEXT.value
    existing_tags = [str(t).lower().strip() for t in (task.tags or []) if str(t).strip()]
    for tag in ("engineering_ops", "needs_context", "blocked_human_in_progress"):
        if tag not in existing_tags:
            existing_tags.append(tag)
    task.tags = existing_tags
    await db.flush()


async def sync_linear_for_business(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    token: str,
    team_ids: Optional[List[str]] = None,
    owner_user_id: Optional[UUID] = None,
) -> int:
    state = await _get_or_create_sync_state(db, business_profile_id)
    watermark = state.watermark_updated_at or (datetime.utcnow() - timedelta(days=7))
    after: Optional[str] = None
    total = 0
    max_seen: Optional[datetime] = None
    pending_dispatches: List[Dict[str, Any]] = []

    while True:
        data = await linear_graphql(
            token=token,
            query=ISSUES_QUERY,
            variables={"updatedAfter": watermark.isoformat() + "Z", "after": after},
            timeout_seconds=30.0,
        )
        issues = (((data or {}).get("issues") or {}).get("nodes")) or []
        page = ((data or {}).get("issues") or {}).get("pageInfo") or {}

        for item in issues:
            if not isinstance(item, dict):
                continue
            team = item.get("team") or {}
            if team_ids:
                tid = str(team.get("id") or "").strip()
                if tid and tid not in team_ids:
                    continue

            issue_state = item.get("state") if isinstance(item.get("state"), dict) else {}
            state_type = _norm_state_type(str(issue_state.get("type") or ""))
            if state_type in {"started", "in_progress"}:
                await _mark_existing_issue_task_human_blocked(
                    db,
                    business_profile_id=business_profile_id,
                    issue_id=str(item.get("id") or ""),
                    issue_identifier=str(item.get("identifier") or ""),
                    issue_title=str(item.get("title") or ""),
                    issue_url=str(item.get("url") or ""),
                    state_name=str(issue_state.get("name") or ""),
                    state_type=str(issue_state.get("type") or ""),
                )
                continue

            row = await _upsert_issue(db, business_profile_id=business_profile_id, issue=item)
            dispatch_info = await _ensure_task_for_issue(
                db,
                business_profile_id=business_profile_id,
                issue=row,
                owner_user_id=owner_user_id,
            )
            if dispatch_info and dispatch_info.get("is_new"):
                pending_dispatches.append(dispatch_info)
            total += 1
            if row.updated_at_remote:
                if not max_seen or row.updated_at_remote > max_seen:
                    max_seen = row.updated_at_remote

        if page.get("hasNextPage") and page.get("endCursor"):
            after = str(page.get("endCursor"))
            continue
        break

    state.last_run_at = datetime.utcnow()
    state.last_error = None
    if max_seen:
        state.watermark_updated_at = max_seen
    await db.commit()

    # Emit Choreo triggers for newly created pending tasks (after commit)
    for dispatch in pending_dispatches:
        try:
            await choreo.send_event(
                "engineering_task.dispatch_needed",
                {
                    "task_id": dispatch["task_id"],
                    "business_profile_id": dispatch["business_profile_id"],
                    "source": "linear",
                },
            )
            logger.info("engineering_choreo: dispatched task %s from Linear sync", dispatch["task_id"])
        except Exception as exc:
            logger.warning("engineering_choreo: failed to emit dispatch event for task %s: %s", dispatch["task_id"], exc)

    return total


async def run_once() -> None:
    if not getattr(settings, "LINEAR_INGESTION_ENABLED", False):
        return
    if not has_configured_key():
        logger.warning("Linear ingestion disabled: INTEGRATION_ENCRYPTION_KEY not configured")
        return

    async with get_async_session() as db:
        result = await db.execute(
            select(EngineeringIntegrationConfig)
            .where(
                and_(
                    EngineeringIntegrationConfig.provider == "linear_mcp",
                    EngineeringIntegrationConfig.enabled.is_(True),
                    EngineeringIntegrationConfig.token_encrypted.is_not(None),
                )
            )
            .order_by(desc(EngineeringIntegrationConfig.updated_at))
        )
        all_configs = result.scalars().all()
        configs = []
        seen_business_ids: set[UUID] = set()
        for cfg in all_configs:
            if cfg.business_profile_id in seen_business_ids:
                continue
            seen_business_ids.add(cfg.business_profile_id)
            configs.append(cfg)
        skipped = max(0, len(all_configs) - len(configs))
        if skipped:
            logger.warning(
                "Linear ingestion found %s additional owner-scoped configs; using most recently updated per business",
                skipped,
            )
        for cfg in configs:
            try:
                token = decrypt_secret(cfg.token_encrypted or "")
                team_ids = None
                raw_team_ids = (cfg.config or {}).get("team_ids")
                if isinstance(raw_team_ids, list):
                    team_ids = [str(x) for x in raw_team_ids if str(x).strip()]
                count = await sync_linear_for_business(
                    db,
                    business_profile_id=cfg.business_profile_id,
                    token=token,
                    team_ids=team_ids,
                    owner_user_id=cfg.owner_user_id,
                )
                logger.info("Linear ingestion synced %s issues for business %s", count, cfg.business_profile_id)
            except Exception as exc:
                logger.error("Linear ingestion failed for business %s: %s", cfg.business_profile_id, exc, exc_info=True)
                # Best-effort: record error in sync state.
                try:
                    state = await _get_or_create_sync_state(db, cfg.business_profile_id)
                    state.last_run_at = datetime.utcnow()
                    state.last_error = str(exc)[:800]
                    await db.commit()
                except Exception:
                    pass


async def run_loop() -> None:
    poll = int(getattr(settings, "LINEAR_INGESTION_POLL_INTERVAL_SECONDS", 300) or 300)
    poll = max(30, poll)
    logger.info("Linear ingestion worker started (poll=%ss)", poll)
    while True:
        try:
            await run_once()
        except asyncio.CancelledError:
            logger.info("Linear ingestion worker cancelled - shutdown")
            raise
        except Exception as exc:
            logger.error("Linear ingestion worker error: %s", exc, exc_info=True)
        await asyncio.sleep(poll)
