from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect, status
from pydantic import BaseModel, Field

from app.api import deps, rbac
from app.core.config import settings
from app.core.auth import AuthService
from app.core.database import AsyncSessionLocal
from app.services.mcp_bootstrap import (
    bootstrap_engineering_ops_mcp_files,
    try_extract_business_profile_id_from_engineering_dev_chat_session_id,
)
from app.services.sandbox_agent_service import (
    SandboxAgentUnavailableError,
    sandbox_agent_service,
)

router = APIRouter()
logger = logging.getLogger(__name__)


def _service_error(exc: Exception) -> HTTPException:
    if isinstance(exc, SandboxAgentUnavailableError):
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
    return await sandbox_agent_service.get_capabilities()


@router.get("/sessions")
async def list_sessions(
    chat_session_id: Optional[str] = Query(default=None, alias="chatSessionId"),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    user_id: str = Depends(_require_engineering_ops_user_id),
):
    try:
        return await sandbox_agent_service.list_sessions(user_id, chat_session_id, status_filter, limit)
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
        res = await sandbox_agent_service.create_session(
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
        return await sandbox_agent_service.get_session(user_id, session_id)
    except Exception as exc:
        raise _service_error(exc)


@router.post("/sessions/{session_id}/terminate")
async def terminate_session(
    session_id: str,
    user_id: str = Depends(_require_engineering_ops_user_id),
):
    try:
        await sandbox_agent_service.terminate(user_id, session_id)
        return {"success": True}
    except Exception as exc:
        raise _service_error(exc)


@router.post("/sessions/{session_id}/keepalive")
async def keepalive_session(
    session_id: str,
    user_id: str = Depends(_require_engineering_ops_user_id),
):
    try:
        return await sandbox_agent_service.keepalive(user_id, session_id)
    except Exception as exc:
        raise _service_error(exc)


@router.get("/sessions/{session_id}/environment")
async def get_session_environment(
    session_id: str,
    user_id: str = Depends(_require_engineering_ops_user_id),
):
    try:
        return await sandbox_agent_service.get_environment(user_id, session_id)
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
        return await sandbox_agent_service.execute_action(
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
        return await sandbox_agent_service.get_action(user_id, action_id)
    except Exception as exc:
        raise _service_error(exc)


@router.post("/actions/{action_id}/cancel")
async def cancel_action(
    action_id: str,
    user_id: str = Depends(_require_engineering_ops_user_id),
):
    try:
        await sandbox_agent_service.cancel_action(user_id, action_id)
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
        return await sandbox_agent_service.get_action_output(user_id, action_id, offset)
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
        return await sandbox_agent_service.list_files(user_id, session_id, path)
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
        return await sandbox_agent_service.read_file(user_id, session_id, path)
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
        return await sandbox_agent_service.search_files(user_id, session_id, pattern, path, include)
    except Exception as exc:
        raise _service_error(exc)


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
        queue = await sandbox_agent_service.subscribe(user_id, session_id)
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
                await sandbox_agent_service.unsubscribe(user_id, session_id, queue)
