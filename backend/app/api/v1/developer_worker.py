from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Literal, Optional
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Header, Query, Request, WebSocket, WebSocketDisconnect, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api import deps, rbac
from app.api.business_scope import resolve_authorized_business_scope
from app.core.config import settings
from app.core.auth import AuthService
from app.core.database import AsyncSessionLocal, get_db
from app.models.engineering_ops import EngineeringSandboxSession
from app.models.task import Task, TaskStatus
from app.services.engineering_ops_sync import enqueue_linear_sync_for_task_status_change
from app.services.mcp_bootstrap import (
    bootstrap_engineering_ops_mcp_files,
    get_repo_for_linear_team,
    try_extract_business_profile_id_from_engineering_dev_chat_session_id,
)
from app.services.code_runtime_service import (
    CodeRuntimeUnavailableError,
    code_runtime_service,
)
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter()
logger = logging.getLogger(__name__)


def _service_error(exc: Exception) -> HTTPException:
    if isinstance(exc, CodeRuntimeUnavailableError):
        logger.warning(
            "Developer worker unavailable (code=%s retryable=%s status=%s): %s",
            exc.error_code,
            exc.retryable,
            exc.status_code,
            str(exc),
        )
        return HTTPException(status_code=503, detail=exc.to_payload())
    if isinstance(exc, KeyError):
        return HTTPException(status_code=404, detail=str(exc).strip("'"))
    if isinstance(exc, PermissionError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, FileNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, ValueError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=500, detail="Developer worker request failed")


async def _require_engineering_ops_user_id(
    current_user: dict = Depends(deps.get_current_user),
    _: Any = Depends(rbac.superadmin_only),
) -> str:
    if not getattr(settings, "ENGINEERING_OPS_ENABLED", False):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="EngineeringOps is disabled")
    return str(current_user["id"])


class CreateDevSessionRequest(BaseModel):
    chat_session_id: str = Field(alias="chatSessionId")
    working_directory: Optional[str] = Field(default="/workspace", alias="workingDirectory")
    execution_target: Literal["cloud", "local_project"] = Field(default="cloud", alias="executionTarget")
    permission_profile: Literal["default", "full"] = Field(default="default", alias="permissionProfile")
    workspace_path: Optional[str] = Field(default=None, alias="workspacePath")
    client_platform: Optional[Literal["web", "desktop", "mobile"]] = Field(default=None, alias="clientPlatform")
    image: Optional[str] = None
    env_vars: Optional[Dict[str, str]] = Field(default=None, alias="envVars")
    mounts: Optional[List[Dict[str, Any]]] = None

    class Config:
        populate_by_name = True


class ExecuteDevActionRequest(BaseModel):
    session_id: str = Field(alias="sessionId")
    action: Dict[str, Any]

    class Config:
        populate_by_name = True


def _detect_client_platform(request: Request, explicit: Optional[str]) -> str:
    if explicit in {"web", "desktop", "mobile"}:
        return explicit
    ua = (request.headers.get("user-agent") or "").lower()
    if "electron" in ua:
        return "desktop"
    if "iphone" in ua or "ipad" in ua or "android" in ua or "reactnative" in ua or "mobile" in ua:
        return "mobile"
    return "web"


def _map_permission_mode(permission_profile: str) -> str:
    # Keep default conservative; map full to the existing permissive mode.
    if permission_profile == "full":
        return "bypass"
    return "default"


@router.get("/capabilities")
async def get_capabilities(
    _: str = Depends(_require_engineering_ops_user_id),
):
    return await code_runtime_service.get_capabilities()


@router.get("/agents")
async def list_agents(
    _: str = Depends(_require_engineering_ops_user_id),
):
    """List available agents with credential/installation status from code-runtime."""
    try:
        return await code_runtime_service.list_agents()
    except Exception as exc:
        if isinstance(exc, CodeRuntimeUnavailableError):
            logger.warning(
                "Developer worker agents unavailable (code=%s retryable=%s status=%s): %s",
                exc.error_code,
                exc.retryable,
                exc.status_code,
                str(exc),
            )
            return []
        raise _service_error(exc)


@router.post("/agents/refresh-credentials")
async def refresh_agent_credentials(
    _: Any = Depends(rbac.superadmin_only),
    current_user: dict = Depends(deps.get_current_user),
):
    """
    Trigger credential refresh on code-runtime.

    This calls code-runtime's credential re-scan so it picks up tokens
    from CLI logins (claude auth login / codex auth login) without a
    server restart.

    Superadmin only — run after authenticating via CLI on the sandbox host.
    """
    try:
        # POST /v1/credentials/refresh triggers code-runtime to re-scan
        # config files (~/.claude.json, ~/.codex/auth.json, etc.)
        await code_runtime_service._request_json(
            method="POST",
            path="/v1/credentials/refresh",
            payload={},
            expected_statuses={200, 204},
            allow_empty=True,
        )
        # Re-fetch agent list to confirm updated credential status
        agents = await code_runtime_service.list_agents()
        return {
            "success": True,
            "agents": agents,
            "message": "Credential scan completed. Check agent credentialsAvailable status.",
        }
    except Exception:
        # Fallback: if /v1/credentials/refresh doesn't exist, just re-fetch agents
        try:
            agents = await code_runtime_service.list_agents()
            return {
                "success": True,
                "agents": agents,
                "message": "Agent status refreshed (credential re-scan not supported on this code-runtime version).",
            }
        except Exception as exc:
            raise _service_error(exc)


@router.get("/sessions")
async def list_sessions(
    chat_session_id: Optional[str] = Query(default=None, alias="chatSessionId"),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    user_id: str = Depends(_require_engineering_ops_user_id),
):
    try:
        return await code_runtime_service.list_sessions(user_id, chat_session_id, status_filter, limit)
    except Exception as exc:
        raise _service_error(exc)


@router.post("/sessions")
async def create_session(
    request: CreateDevSessionRequest,
    raw_request: Request,
    user_id: str = Depends(_require_engineering_ops_user_id),
):
    client_platform = _detect_client_platform(raw_request, request.client_platform)
    execution_target = request.execution_target
    if execution_target == "local_project" and client_platform != "desktop":
        raise HTTPException(
            status_code=400,
            detail={
                "message": "Local project execution is only available in the macOS desktop app.",
                "errorCode": "LOCAL_EXECUTION_NOT_ALLOWED",
                "retryable": False,
                "platform": client_platform,
                "executionTarget": execution_target,
            },
        )

    # Permission duality is only meaningful for local project runtime.
    # Cloud runtime always uses full/permissive policy in v1.
    effective_permission_profile = request.permission_profile
    if execution_target != "local_project":
        effective_permission_profile = "full"

    working_directory = request.workspace_path or request.working_directory or "/workspace"
    logger.info(
        "developer_worker_create_session user=%s platform=%s target=%s permission=%s chat_session_id=%s",
        user_id,
        client_platform,
        execution_target,
        effective_permission_profile,
        request.chat_session_id,
    )
    try:
        res = await code_runtime_service.create_session(
            user_id=user_id,
            chat_session_id=request.chat_session_id,
            working_directory=working_directory,
            execution_target=execution_target,
            permission_profile=effective_permission_profile,
            permission_mode=_map_permission_mode(effective_permission_profile),
            client_platform=client_platform,
        )
        # Best-effort: if this session is the EngineeringOps Context Studio handoff,
        # hydrate MCP tools (Linear/GitHub/Notion) into the sandbox session.
        business_profile_id = try_extract_business_profile_id_from_engineering_dev_chat_session_id(request.chat_session_id)
        if business_profile_id:
            sandbox_session_id = str((res or {}).get("session", {}).get("id") or "").strip()
            if sandbox_session_id:
                try:
                    async with AsyncSessionLocal() as db:
                        await bootstrap_engineering_ops_mcp_files(
                            db,
                            business_profile_id=business_profile_id,
                            sandbox_session_id=sandbox_session_id,
                            owner_user_id=UUID(user_id),
                        )
                except Exception:
                    pass
        return res
    except Exception as exc:
        raise _service_error(exc)


@router.get("/sessions/{session_id}")
async def get_session(
    session_id: str,
    user_id: str = Depends(_require_engineering_ops_user_id),
):
    try:
        return await code_runtime_service.get_session(user_id, session_id)
    except Exception as exc:
        raise _service_error(exc)


@router.post("/sessions/{session_id}/terminate")
async def terminate_session(
    session_id: str,
    user_id: str = Depends(_require_engineering_ops_user_id),
):
    try:
        await code_runtime_service.terminate(user_id, session_id)
        return {"success": True}
    except Exception as exc:
        raise _service_error(exc)


@router.post("/sessions/{session_id}/keepalive")
async def keepalive_session(
    session_id: str,
    user_id: str = Depends(_require_engineering_ops_user_id),
):
    try:
        return await code_runtime_service.keepalive(user_id, session_id)
    except Exception as exc:
        raise _service_error(exc)


@router.get("/sessions/{session_id}/environment")
async def get_session_environment(
    session_id: str,
    user_id: str = Depends(_require_engineering_ops_user_id),
):
    try:
        return await code_runtime_service.get_environment(user_id, session_id)
    except Exception as exc:
        raise _service_error(exc)


@router.post("/actions")
async def execute_action(
    request: ExecuteDevActionRequest,
    user_id: str = Depends(_require_engineering_ops_user_id),
):
    action = request.action or {}
    action_type = str(action.get("type") or "").strip()
    params = action.get("params") or {}
    try:
        return await code_runtime_service.execute_action(
            user_id=user_id,
            session_id=request.session_id,
            action_type=action_type,
            params=params,
        )
    except Exception as exc:
        raise _service_error(exc)


@router.get("/actions/{action_id}")
async def get_action(
    action_id: str,
    user_id: str = Depends(_require_engineering_ops_user_id),
):
    try:
        return await code_runtime_service.get_action(user_id, action_id)
    except Exception as exc:
        raise _service_error(exc)


@router.post("/actions/{action_id}/cancel")
async def cancel_action(
    action_id: str,
    user_id: str = Depends(_require_engineering_ops_user_id),
):
    try:
        await code_runtime_service.cancel_action(user_id, action_id)
        return {"success": True}
    except Exception as exc:
        raise _service_error(exc)


@router.get("/actions/{action_id}/output")
async def get_action_output(
    action_id: str,
    offset: int = Query(default=0, ge=0),
    user_id: str = Depends(_require_engineering_ops_user_id),
):
    try:
        return await code_runtime_service.get_action_output(user_id, action_id, offset)
    except Exception as exc:
        raise _service_error(exc)


@router.get("/sessions/{session_id}/files")
async def list_files(
    session_id: str,
    path: str = Query(default="/workspace"),
    user_id: str = Depends(_require_engineering_ops_user_id),
):
    if not getattr(settings, "ENGINEERING_OPS_FILES_ENABLED", False):
        raise HTTPException(status_code=400, detail="File browsing is disabled")
    try:
        return await code_runtime_service.list_files(user_id, session_id, path)
    except Exception as exc:
        raise _service_error(exc)


@router.get("/sessions/{session_id}/files/content")
async def read_file_content(
    session_id: str,
    path: str = Query(...),
    user_id: str = Depends(_require_engineering_ops_user_id),
):
    if not getattr(settings, "ENGINEERING_OPS_FILES_ENABLED", False):
        raise HTTPException(status_code=400, detail="File browsing is disabled")
    try:
        return await code_runtime_service.read_file(user_id, session_id, path)
    except Exception as exc:
        raise _service_error(exc)


@router.get("/sessions/{session_id}/files/search")
async def search_files(
    session_id: str,
    pattern: str = Query(...),
    path: Optional[str] = Query(default=None),
    include: Optional[str] = Query(default=None),
    user_id: str = Depends(_require_engineering_ops_user_id),
):
    if not getattr(settings, "ENGINEERING_OPS_FILES_ENABLED", False):
        raise HTTPException(status_code=400, detail="File search is disabled")
    try:
        return await code_runtime_service.search_files(user_id, session_id, pattern, path, include)
    except Exception as exc:
        raise _service_error(exc)


class DispatchTaskRequest(BaseModel):
    task_id: UUID = Field(alias="taskId")
    business_profile_id: UUID = Field(alias="businessProfileId")

    class Config:
        populate_by_name = True


def _extract_acceptance_criteria(description: str) -> str:
    """Best-effort extraction of an acceptance criteria section from markdown."""
    if not description:
        return ""
    import re
    match = re.search(
        r"##\s*acceptance criteria\s*\n(.*?)(?=\n##|\Z)",
        description,
        re.IGNORECASE | re.DOTALL,
    )
    if match:
        return match.group(1).strip()[:2000]
    return ""


@router.post("/dispatch-task")
async def dispatch_task(
    request: DispatchTaskRequest,
    http_request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    current_user: dict = Depends(deps.get_current_user),
    _: Any = Depends(rbac.superadmin_only),
    db: AsyncSession = Depends(get_db),
):
    """
    Dispatch a pending engineering_linear_issue task to the code-runtime agent (opencode).

    Steps:
    1. Atomically lease the task (pending → leased)
    2. Look up the GitHub repo for the task's Linear team
    3. Find or create a sandbox session for this task
    4. Bootstrap MCP files (GitHub + Linear tools)
    5. Clone / update the repo in the workspace
    6. Fire the enriched task handoff prompt
    7. Enqueue Linear sync-back (console comment + state transition)
    """
    if not getattr(settings, "ENGINEERING_OPS_ENABLED", False):
        raise HTTPException(status_code=404, detail="EngineeringOps is disabled")

    user_id = str(current_user["id"])
    user_uuid = UUID(user_id)
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=http_request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=request.business_profile_id,
        required=True,
        context="engineering developer worker dispatch",
    )
    if scope is None:
        raise HTTPException(status_code=500, detail="Missing business scope")
    business_profile_id = scope.business_profile_id

    # 1. Load and validate task
    task_result = await db.execute(select(Task).where(Task.id == request.task_id))
    task = task_result.scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.business_profile_id != business_profile_id:
        raise HTTPException(status_code=403, detail="Task does not belong to this business profile")
    if str(task.task_type or "") != "engineering_linear_issue":
        raise HTTPException(status_code=400, detail="Task is not an engineering_linear_issue")
    if str(task.status or "") != TaskStatus.PENDING.value:
        raise HTTPException(
            status_code=409,
            detail=f"Task is not in pending state (current: {task.status}). Cannot dispatch.",
        )

    # 2. Atomic lease: pending → leased
    previous_status = str(task.status)
    now = datetime.utcnow()
    task.status = TaskStatus.LEASED.value
    task.leased_by = "code-runtime"
    task.leased_at = now
    task.lease_expires_at = now + timedelta(seconds=600)
    task.attempt_count = (task.attempt_count or 0) + 1
    task.last_attempt_at = now
    await db.commit()
    await db.refresh(task)

    # 3. Extract Linear context from extracted_data
    extracted = task.extracted_data if isinstance(task.extracted_data, dict) else {}
    linear_data = extracted.get("linear") or {}
    linear_team_id = str((linear_data.get("team") or {}).get("id") or "").strip()
    full_description = str(linear_data.get("description") or extracted.get("description") or "").strip()
    acceptance_criteria = _extract_acceptance_criteria(full_description)

    # 4. Look up GitHub repo for this Linear team
    github_repo = None
    if linear_team_id:
        try:
            github_repo = await get_repo_for_linear_team(
                db,
                business_profile_id=business_profile_id,
                linear_team_id=linear_team_id,
                owner_user_id=user_uuid,
            )
        except Exception as exc:
            logger.warning("dispatch_task: repo lookup failed for team %s: %s", linear_team_id, exc)

    # 5. Find or create EngineeringSandboxSession
    session_key = f"engineering-dev:{user_id}:{business_profile_id}:{request.task_id}"
    sess_result = await db.execute(
        select(EngineeringSandboxSession).where(
            EngineeringSandboxSession.user_id == UUID(user_id),
            EngineeringSandboxSession.business_profile_id == business_profile_id,
            EngineeringSandboxSession.chat_session_id == session_key,
        )
    )
    mapping = sess_result.scalar_one_or_none()
    is_new_session = False
    if not mapping:
        server_id = f"engdev-{uuid4().hex[:12]}"
        upstream = await code_runtime_service.create_acp_opencode_session(
            server_id=server_id,
            cwd="/workspace",
        )
        upstream_id = code_runtime_service._encode_acp_key(
            server_id=str(upstream.get("serverId") or server_id),
            session_id=str(upstream.get("sessionId") or ""),
        )
        mapping = EngineeringSandboxSession(
            user_id=UUID(user_id),
            business_profile_id=business_profile_id,
            chat_session_id=session_key,
            sandbox_session_id=upstream_id,
            last_used_at=now,
        )
        db.add(mapping)
        await db.commit()
        await db.refresh(mapping)
        is_new_session = True
    else:
        mapping.last_used_at = now
        await db.commit()

    sandbox_session_id = mapping.sandbox_session_id

    # 6. Ensure code-runtime session exists (may have expired upstream)
    try:
        await code_runtime_service.ensure_remote_session(sandbox_session_id)
    except CodeRuntimeUnavailableError as exc:
        # Roll back lease so task returns to pending
        task.status = TaskStatus.PENDING.value
        task.leased_by = None
        task.leased_at = None
        task.lease_expires_at = None
        await db.commit()
        raise HTTPException(status_code=503, detail=exc.to_payload())
    except Exception:
        server_id = f"engdev-{uuid4().hex[:12]}"
        upstream = await code_runtime_service.create_acp_opencode_session(
            server_id=server_id,
            cwd="/workspace",
        )
        upstream_id = code_runtime_service._encode_acp_key(
            server_id=str(upstream.get("serverId") or server_id),
            session_id=str(upstream.get("sessionId") or ""),
        )
        mapping.sandbox_session_id = upstream_id
        await db.commit()
        sandbox_session_id = upstream_id

    # 7. Bootstrap MCP files for new sessions
    if is_new_session:
        try:
            await bootstrap_engineering_ops_mcp_files(
                db,
                business_profile_id=business_profile_id,
                sandbox_session_id=sandbox_session_id,
                owner_user_id=user_uuid,
            )
        except Exception as exc:
            logger.warning("dispatch_task: MCP bootstrap failed for session %s: %s", sandbox_session_id, exc)

    # 8. Clone / update the GitHub repo (best-effort, non-blocking on failure)
    if github_repo and isinstance(github_repo, dict):
        owner = str(github_repo.get("owner") or "").strip()
        name = str(github_repo.get("name") or "").strip()
        clone_path = str(github_repo.get("clone_path") or f"/workspace/{name}").strip()
        if owner and name:
            await code_runtime_service.clone_repo_for_session(
                sandbox_session_id,
                owner=owner,
                name=name,
                clone_path=clone_path,
            )

    # 9. Fire enriched task handoff prompt
    handoff_params = {
        "task_id": str(request.task_id),
        "summary": str(task.summary or ""),
        "status": TaskStatus.LEASED.value,
        "lane": "executing",
        "business_profile_id": str(business_profile_id),
        "task_type": str(task.task_type or "engineering_linear_issue"),
        "full_description": full_description,
        "acceptance_criteria": acceptance_criteria,
        "github_repo": github_repo,
    }

    try:
        from app.services.trace_logger import trace_chat

        prompt = code_runtime_service._build_task_handoff_prompt(handoff_params)
        chunks: List[str] = []
        async for event in code_runtime_service.iter_prompt_events(
            sandbox_session_id=sandbox_session_id,
            prompt=prompt,
            timeout_seconds=90,
        ):
            if isinstance(event, dict) and str(event.get("type") or "") == "item.delta":
                data = event.get("data") if isinstance(event.get("data"), dict) else {}
                delta = str(data.get("delta") or event.get("delta") or "")
                if delta:
                    chunks.append(delta)
        assistant_text = "".join(chunks).strip()

        async with trace_chat(
            db,
            task_id=request.task_id,
            business_profile_id=business_profile_id,
            context_type="engineering_ops_devworker",
            created_by=UUID(user_id),
        ) as trace:
            trace.set_model(
                getattr(settings, "CODE_RUNTIME_DEFAULT_MODEL", "hybrie-token-factory/MiniMaxAI/MiniMax-M2.5-fast"),
                "code-runtime/opencode",
            )
            trace.set_title(f"EngineeringOps: {str(task.summary or '')[:72]}")
            await trace.log_user_message(f"Dispatched task {task.id}: {task.summary}")
            await trace.log_assistant_message(assistant_text or "(no response)")
    except Exception as exc:
        logger.warning("dispatch_task: task handoff prompt failed for session %s: %s", sandbox_session_id, exc)

    # 10. Enqueue Linear sync-back
    try:
        await enqueue_linear_sync_for_task_status_change(
            db,
            task=task,
            previous_status=previous_status,
        )
    except Exception as exc:
        logger.warning("dispatch_task: linear sync-back enqueue failed for task %s: %s", request.task_id, exc)

    return {
        "success": True,
        "taskId": str(request.task_id),
        "status": task.status,
        "sessionId": sandbox_session_id,
        "sandboxSessionId": sandbox_session_id,
        "isNewSession": is_new_session,
        "githubRepo": github_repo,
    }


@router.websocket("/sessions/{session_id}/stream")
async def stream_session(
    websocket: WebSocket,
    session_id: str,
):
    try:
        if not getattr(settings, "ENGINEERING_OPS_ENABLED", False):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="EngineeringOps is disabled")

        token = websocket.query_params.get("token")
        if not token:
            auth_header = websocket.headers.get("authorization") or ""
            if auth_header.lower().startswith("bearer "):
                token = auth_header.split(" ", 1)[1].strip()

        current_user = await deps.get_current_user_from_token(
            token=token or "",
            auth_service=AuthService(),
        )
        async with AsyncSessionLocal() as db:
            db_user = await rbac.get_db_user(current_user=current_user, db=db)
            if not db_user.is_superadmin:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Requires Superadmin privileges")
        user_id = str(current_user["id"])
    except HTTPException as exc:
        close_code = 4400
        if exc.status_code == status.HTTP_401_UNAUTHORIZED:
            close_code = 4401
        elif exc.status_code == status.HTTP_403_FORBIDDEN:
            close_code = 4403
        elif exc.status_code == status.HTTP_404_NOT_FOUND:
            close_code = 4404
        await websocket.close(code=close_code, reason=str(exc.detail))
        return

    await websocket.accept()
    queue: Optional[asyncio.Queue] = None
    try:
        queue = await code_runtime_service.subscribe(user_id, session_id)
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=20)
                await websocket.send_json(event)
            except asyncio.TimeoutError:
                await websocket.send_text("ping")
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        with contextlib.suppress(Exception):
            await websocket.send_json(
                {
                    "type": "error",
                    "sessionId": session_id,
                    "data": {"error": str(exc)},
                    "timestamp": datetime.utcnow().isoformat(),
                }
            )
    finally:
        if queue is not None:
            with contextlib.suppress(Exception):
                await code_runtime_service.unsubscribe(user_id, session_id, queue)
