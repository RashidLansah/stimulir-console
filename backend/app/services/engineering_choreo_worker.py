"""
Choreo-based Engineering Worker

Replaces the manual dispatch_task endpoint with a durable, event-driven
pipeline that automatically picks up pending engineering tasks and
executes them in a code-runtime session.

Flow:
1. engineering_task.dispatch_needed event (emitted by Linear ingestion
   or communication channel gateway)
2. Choreo claims the function and runs durable steps:
   - step.run("load-task", ...) — load + lease the task
   - step.run("resolve-agent", ...) — pick opencode / claude-code / codex
   - step.run("create-session", ...) — spin up ACP code-runtime session
   - step.run("bootstrap", ...) — MCP tools + repo clone
   - step.run("execute", ...) — fire handoff prompt, stream output
   - step.run("finalize", ...) — mark result, sync back to Linear
"""
from __future__ import annotations

import asyncio
import logging
import traceback
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from uuid import UUID, uuid4

from app.core.config import settings
from app.core.database import get_async_session
from app.models.engineering_ops import EngineeringSandboxSession
from app.models.task import Task, TaskStatus
from app.services.choreo_runtime import choreo
from app.services.engineering_agent_resolver import resolve_agent_for_task, resolve_platform_default
from app.services.code_runtime_service import CodeRuntimeUnavailableError, code_runtime_service

from sqlalchemy import select

logger = logging.getLogger(__name__)

WORKER_ID = "engineering-choreo-worker"

STEP_TIMEOUTS = {
    "load-task": 30,
    "resolve-agent": 10,
    "create-session": 60,
    "bootstrap": 120,
    "execute": 600,  # 10 minutes for code-runtime execution
    "finalize": 60,
}

LEASE_DURATION_SECONDS = 900  # 15 min — code-runtime tasks can be long
LEASE_HEARTBEAT_INTERVAL_SECONDS = 30


def _now() -> datetime:
    return datetime.utcnow()


def _sanitize(value: Any) -> Any:
    """Lightweight sanitization for step outputs."""
    from app.services.choreo_worker import sanitize_for_json
    return sanitize_for_json(value)


async def _run_step(step, step_id: str, func, *, timeout: Optional[float] = None) -> Any:
    async def _wrapped():
        result = func()
        if asyncio.iscoroutine(result):
            result = await result
        return _sanitize(result)
    return await step.run(step_id, _wrapped, timeout=timeout)


# ---------------------------------------------------------------------------
# Step implementations
# ---------------------------------------------------------------------------

async def _load_and_lease_task(task_id: str) -> Optional[Dict[str, Any]]:
    """Load an engineering task and atomically lease it."""
    async with get_async_session() as db:
        result = await db.execute(select(Task).where(Task.id == UUID(task_id)))
        task = result.scalar_one_or_none()
        if not task:
            logger.warning("engineering_choreo: task %s not found", task_id)
            return None

        current_status = str(task.status or "").strip().lower()
        if current_status != TaskStatus.PENDING.value:
            logger.info(
                "engineering_choreo: task %s not pending (status=%s), skipping",
                task_id,
                current_status,
            )
            return None

        now = _now()
        task.status = TaskStatus.LEASED.value
        task.leased_by = WORKER_ID
        task.leased_at = now
        task.lease_expires_at = now + timedelta(seconds=LEASE_DURATION_SECONDS)
        task.attempt_count = (task.attempt_count or 0) + 1
        task.last_attempt_at = now
        await db.commit()

        extracted = task.extracted_data if isinstance(task.extracted_data, dict) else {}
        linear_data = extracted.get("linear") or {}

        return {
            "id": str(task.id),
            "task_type": str(task.task_type or "engineering_linear_issue"),
            "summary": str(task.summary or ""),
            "business_profile_id": str(task.business_profile_id or ""),
            "extracted_data": extracted,
            "linear": linear_data,
            "attempt_count": task.attempt_count or 1,
            "previous_status": current_status,
        }


async def _resolve_agent(task_id: str, business_profile_id: str) -> str:
    async with get_async_session() as db:
        result = await db.execute(select(Task).where(Task.id == UUID(task_id)))
        task = result.scalar_one_or_none()
        if not task:
            return resolve_platform_default()
        bp_id = UUID(business_profile_id) if business_profile_id else None
        return await resolve_agent_for_task(db, task, bp_id)


async def _resolve_agent_credential_env(agent: str, business_profile_id: str) -> Dict[str, str]:
    """Resolve per-business encrypted tokens for the agent, if stored."""
    env: Dict[str, str] = {}
    provider_map = {"claude": "anthropic", "codex": "openai_codex"}
    provider = provider_map.get(agent)
    if not provider or not business_profile_id:
        return env
    try:
        from app.models.engineering_ops import EngineeringIntegrationConfig
        from app.services.integration_crypto import decrypt_secret, has_configured_key
        if not has_configured_key():
            return env
        async with get_async_session() as db:
            result = await db.execute(
                select(EngineeringIntegrationConfig).where(
                    EngineeringIntegrationConfig.business_profile_id == UUID(business_profile_id),
                    EngineeringIntegrationConfig.provider == provider,
                    EngineeringIntegrationConfig.enabled.is_(True),
                )
            )
            config = result.scalar_one_or_none()
            if config and config.token_encrypted:
                token = decrypt_secret(config.token_encrypted)
                if token:
                    if agent == "claude":
                        env["CLAUDE_CODE_OAUTH_TOKEN"] = token
                    elif agent == "codex":
                        env["OPENAI_API_KEY"] = token
    except Exception as exc:
        logger.warning("engineering_choreo: credential resolve failed for %s/%s: %s", agent, business_profile_id, exc)
    return env


async def _create_sandbox_session(
    task_id: str,
    business_profile_id: str,
    agent: str,
) -> Dict[str, Any]:
    """Create or reuse an ACP sandbox session for this task."""
    server_id = f"engdev-choreo-{uuid4().hex[:12]}"

    # Resolve per-business credentials to inject into the session environment
    cred_env = await _resolve_agent_credential_env(agent, business_profile_id)

    upstream = await code_runtime_service.create_acp_session(
        server_id=server_id,
        cwd="/workspace",
        agent=agent,
        env_vars=cred_env if cred_env else None,
    )
    sandbox_session_id = code_runtime_service._encode_acp_key(
        server_id=str(upstream.get("serverId") or server_id),
        session_id=str(upstream.get("sessionId") or ""),
    )

    # Persist the session mapping
    async with get_async_session() as db:
        session_key = f"engineering-choreo:{task_id}"
        mapping = EngineeringSandboxSession(
            user_id=UUID("00000000-0000-0000-0000-000000000000"),  # system user
            business_profile_id=UUID(business_profile_id),
            chat_session_id=session_key,
            sandbox_session_id=sandbox_session_id,
            last_used_at=_now(),
        )
        db.add(mapping)
        await db.commit()

    return {
        "sandbox_session_id": sandbox_session_id,
        "server_id": server_id,
        "agent": agent,
    }


async def _bootstrap_session(
    sandbox_session_id: str,
    business_profile_id: str,
    linear_data: Dict[str, Any],
) -> Dict[str, Any]:
    """Bootstrap MCP tools and clone repo."""
    from app.services.mcp_bootstrap import (
        bootstrap_engineering_ops_mcp_files,
        get_repo_for_linear_team,
    )

    bp_id = UUID(business_profile_id)
    github_repo = None

    linear_team_id = str((linear_data.get("team") or {}).get("id") or "").strip()
    if linear_team_id:
        try:
            async with get_async_session() as db:
                github_repo = await get_repo_for_linear_team(
                    db,
                    business_profile_id=bp_id,
                    linear_team_id=linear_team_id,
                    # System user for choreo worker
                    owner_user_id=UUID("00000000-0000-0000-0000-000000000000"),
                )
        except Exception as exc:
            logger.warning("engineering_choreo: repo lookup failed for team %s: %s", linear_team_id, exc)

    # Bootstrap MCP
    try:
        async with get_async_session() as db:
            await bootstrap_engineering_ops_mcp_files(
                db,
                business_profile_id=bp_id,
                sandbox_session_id=sandbox_session_id,
                owner_user_id=UUID("00000000-0000-0000-0000-000000000000"),
            )
    except Exception as exc:
        logger.warning("engineering_choreo: MCP bootstrap failed: %s", exc)

    # Clone repo
    if github_repo and isinstance(github_repo, dict):
        owner = str(github_repo.get("owner") or "").strip()
        name = str(github_repo.get("name") or "").strip()
        clone_path = str(github_repo.get("clone_path") or f"/workspace/{name}").strip()
        if owner and name:
            try:
                await code_runtime_service.clone_repo_for_session(
                    sandbox_session_id,
                    owner=owner,
                    name=name,
                    clone_path=clone_path,
                )
            except Exception as exc:
                logger.warning("engineering_choreo: repo clone failed: %s", exc)

    return {"github_repo": github_repo}


async def _execute_task_handoff(
    sandbox_session_id: str,
    task_data: Dict[str, Any],
    github_repo: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Fire the task handoff prompt via ACP and collect the response.

    All agents (opencode, claude-code, codex) run through code-runtime's ACP
    proxy. The agent was selected at session creation time via create_acp_session.
    """
    extracted = task_data.get("extracted_data") or {}
    linear_data = task_data.get("linear") or {}
    full_description = str(
        linear_data.get("description") or extracted.get("description") or ""
    ).strip()

    acceptance_criteria = ""
    if full_description:
        import re
        match = re.search(
            r"##\s*acceptance criteria\s*\n(.*?)(?=\n##|\Z)",
            full_description,
            re.IGNORECASE | re.DOTALL,
        )
        if match:
            acceptance_criteria = match.group(1).strip()[:2000]

    handoff_params = {
        "task_id": task_data.get("id"),
        "summary": task_data.get("summary"),
        "status": TaskStatus.LEASED.value,
        "lane": "executing",
        "business_profile_id": task_data.get("business_profile_id"),
        "task_type": task_data.get("task_type"),
        "full_description": full_description,
        "acceptance_criteria": acceptance_criteria,
        "github_repo": github_repo,
    }

    prompt = code_runtime_service._build_task_handoff_prompt(handoff_params)
    chunks: List[str] = []

    try:
        async for event in code_runtime_service.iter_prompt_events(
            sandbox_session_id=sandbox_session_id,
            prompt=prompt,
            timeout_seconds=STEP_TIMEOUTS["execute"],
            business_profile_id=task_data.get("business_profile_id"),
            workspace_domain="engineering",
            task_id=task_data.get("id"),
        ):
            if isinstance(event, dict) and str(event.get("type") or "") == "item.delta":
                data = event.get("data") if isinstance(event.get("data"), dict) else {}
                delta = str(data.get("delta") or event.get("delta") or "")
                if delta:
                    chunks.append(delta)
    except Exception as exc:
        logger.warning("engineering_choreo: handoff prompt failed: %s", exc)
        return {
            "status": "error",
            "error": str(exc)[:500],
            "assistant_text": "".join(chunks).strip(),
        }

    assistant_text = "".join(chunks).strip()
    return {
        "status": "completed",
        "assistant_text": assistant_text[:4000],
    }


async def _finalize_task(
    task_id: str,
    execution_result: Dict[str, Any],
    previous_status: str,
) -> Dict[str, Any]:
    """Mark the task with the execution outcome and sync back to Linear."""
    exec_status = str(execution_result.get("status") or "").strip()
    exec_error = str(execution_result.get("error") or "").strip()

    async with get_async_session() as db:
        result = await db.execute(select(Task).where(Task.id == UUID(task_id)))
        task = result.scalar_one_or_none()
        if not task:
            return {"outcome": "task_not_found"}

        if exec_status == "completed":
            # Move to needs_context (human review) — mirrors the existing pattern
            task.status = TaskStatus.NEEDS_CONTEXT.value
        else:
            task.status = TaskStatus.FAILED.value

        # Store execution metadata
        extracted = task.extracted_data if isinstance(task.extracted_data, dict) else {}
        extracted["choreo_execution"] = {
            "worker_id": WORKER_ID,
            "status": exec_status,
            "error": exec_error[:500] if exec_error else None,
            "completed_at": _now().isoformat(),
        }
        task.extracted_data = extracted
        task.leased_by = None
        task.lease_expires_at = None
        await db.commit()

        # Sync back to Linear
        try:
            from app.services.engineering_ops_sync import enqueue_linear_sync_for_task_status_change
            await enqueue_linear_sync_for_task_status_change(
                db,
                task=task,
                previous_status=previous_status,
            )
        except Exception as exc:
            logger.warning("engineering_choreo: linear sync-back failed for task %s: %s", task_id, exc)

    return {"outcome": exec_status, "final_status": task.status}


async def _release_lease(task_id: str) -> None:
    """Best-effort: release lease on failure so task returns to pending."""
    try:
        async with get_async_session() as db:
            result = await db.execute(select(Task).where(Task.id == UUID(task_id)))
            task = result.scalar_one_or_none()
            if task and str(task.status or "") == TaskStatus.LEASED.value:
                task.status = TaskStatus.PENDING.value
                task.leased_by = None
                task.leased_at = None
                task.lease_expires_at = None
                await db.commit()
    except Exception as exc:
        logger.warning("engineering_choreo: lease release failed for %s: %s", task_id, exc)


def _start_lease_heartbeat(task_id: str) -> asyncio.Task:
    """Keep the lease alive while the pipeline runs."""
    async def _heartbeat():
        while True:
            await asyncio.sleep(LEASE_HEARTBEAT_INTERVAL_SECONDS)
            try:
                async with get_async_session() as db:
                    result = await db.execute(select(Task).where(Task.id == UUID(task_id)))
                    task = result.scalar_one_or_none()
                    if task and str(task.status or "") == TaskStatus.LEASED.value:
                        task.lease_expires_at = _now() + timedelta(seconds=LEASE_DURATION_SECONDS)
                        await db.commit()
                    else:
                        break
            except Exception:
                break

    return asyncio.create_task(_heartbeat())


# ---------------------------------------------------------------------------
# Choreo function registration
# ---------------------------------------------------------------------------

@choreo.function(
    "execute-engineering-task",
    trigger="engineering_task.dispatch_needed",
    retries=2,
    timeout=STEP_TIMEOUTS["execute"] + 300,  # execution + overhead
    concurrency=int(getattr(settings, "ENGINEERING_CHOREO_CONCURRENCY", 3)),
)
async def execute_engineering_task(ctx, step):
    """
    Durable entrypoint for engineering task execution.

    Event data:
        task_id: str
        business_profile_id: str
        source: str  (linear | communication_channel)
    """
    task_id = str(ctx.data.get("task_id") or "").strip()
    business_profile_id = str(ctx.data.get("business_profile_id") or "").strip()

    if not task_id:
        logger.warning("engineering_choreo: missing task_id in event data")
        return {"outcome": "skipped", "reason": "missing_task_id"}

    logger.info(
        "engineering_choreo: starting pipeline task=%s business=%s source=%s",
        task_id,
        business_profile_id,
        ctx.data.get("source", "unknown"),
    )

    heartbeat_task: Optional[asyncio.Task] = None
    try:
        # Step 1: Load and lease task
        task_data = await _run_step(
            step, "load-task",
            lambda: _load_and_lease_task(task_id),
            timeout=STEP_TIMEOUTS["load-task"],
        )
        if not task_data:
            return {"outcome": "skipped", "reason": "not_pending_or_not_found"}

        business_profile_id = task_data.get("business_profile_id") or business_profile_id
        previous_status = task_data.get("previous_status", "pending")

        # Start heartbeat
        heartbeat_task = _start_lease_heartbeat(task_id)

        # Step 2: Resolve agent (opencode / claude-code / codex)
        agent = await _run_step(
            step, "resolve-agent",
            lambda: _resolve_agent(task_id, business_profile_id),
            timeout=STEP_TIMEOUTS["resolve-agent"],
        )
        logger.info("engineering_choreo: task=%s agent=%s", task_id, agent)

        # Step 3: Create ACP sandbox session (all agents go through code-runtime)
        session_data = await _run_step(
            step, "create-session",
            lambda: _create_sandbox_session(task_id, business_profile_id, agent),
            timeout=STEP_TIMEOUTS["create-session"],
        )
        sandbox_session_id = session_data.get("sandbox_session_id")
        if not sandbox_session_id:
            await _release_lease(task_id)
            return {"outcome": "error", "reason": "session_creation_failed"}

        # Step 4: Bootstrap MCP + clone repo
        bootstrap_result = await _run_step(
            step, "bootstrap",
            lambda: _bootstrap_session(
                sandbox_session_id,
                business_profile_id,
                task_data.get("linear") or {},
            ),
            timeout=STEP_TIMEOUTS["bootstrap"],
        )
        github_repo = bootstrap_result.get("github_repo") if isinstance(bootstrap_result, dict) else None

        # Step 5: Execute task handoff via ACP
        execution_result = await _run_step(
            step, "execute",
            lambda: _execute_task_handoff(sandbox_session_id, task_data, github_repo),
            timeout=STEP_TIMEOUTS["execute"],
        )

        # Step 6: Finalize (mark task, sync to Linear)
        finalize_result = await _run_step(
            step, "finalize",
            lambda: _finalize_task(task_id, execution_result or {}, previous_status),
            timeout=STEP_TIMEOUTS["finalize"],
        )

        logger.info(
            "engineering_choreo: completed task=%s outcome=%s agent=%s",
            task_id,
            (finalize_result or {}).get("outcome"),
            agent,
        )
        return {
            "outcome": (finalize_result or {}).get("outcome", "unknown"),
            "task_id": task_id,
            "agent": agent,
        }

    except CodeRuntimeUnavailableError as exc:
        logger.warning("engineering_choreo: sandbox unavailable for task %s: %s", task_id, exc)
        await _release_lease(task_id)
        raise  # Choreo will retry
    except Exception as exc:
        logger.error(
            "engineering_choreo: pipeline failed for task %s: %s\n%s",
            task_id,
            exc,
            traceback.format_exc(),
        )
        # Best-effort: release lease and mark failed
        try:
            await _finalize_task(
                task_id,
                {"status": "error", "error": str(exc)[:500]},
                "leased",
            )
        except Exception:
            await _release_lease(task_id)
        return {"outcome": "error", "task_id": task_id, "error": str(exc)[:200]}
    finally:
        if heartbeat_task and not heartbeat_task.done():
            heartbeat_task.cancel()
