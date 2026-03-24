"""
Stimulir Link API — WebSocket endpoints for desktop ↔ cloud tunneling.

Provides:
  WS /api/v1/link/memory   — tunnel for local hybrie-memory
  WS /api/v1/link/inference — tunnel for local hybrie inference (future)
  GET /api/v1/link/status   — check active links for current user
"""
from __future__ import annotations

import asyncio
import logging

import uuid

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect

from app.api import deps
from app.core.auth import AuthService
from app.services.memory_link import link_registry

router = APIRouter()
logger = logging.getLogger(__name__)


async def _authenticate_ws(websocket: WebSocket) -> dict | None:
    """Authenticate WebSocket via token query param or first message."""
    token = websocket.query_params.get("token")
    if not token:
        await websocket.accept()
        try:
            init_msg = await asyncio.wait_for(websocket.receive_json(), timeout=10)
            token = init_msg.get("token")
        except Exception:
            await websocket.close(code=4001, reason="auth_timeout")
            return None

    if not token:
        try:
            await websocket.close(code=4001, reason="missing_token")
        except Exception:
            pass
        return None

    user = await AuthService.get_user_from_token(token)
    if not user:
        try:
            await websocket.close(code=4003, reason="invalid_token")
        except Exception:
            pass
        return None

    return user


@router.websocket("/memory")
async def memory_link_ws(websocket: WebSocket):
    """
    WebSocket tunnel for local hybrie-memory.

    Desktop connects here with auth token and business_profile_id.
    Backend proxies memory queries through this tunnel.

    Protocol:
      Client → Server:
        {"type": "init", "token": "...", "business_profile_id": "..."}
        {"type": "heartbeat"}
        {"type": "proxy_response", "request_id": "...", "response": {...}}

      Server → Client:
        {"type": "linked", "status": "ok"}
        {"type": "proxy_request", "request_id": "...", "method": "POST", "path": "/v1/query/daily-context", "body": {...}}
    """
    user = await _authenticate_ws(websocket)
    if not user:
        return

    # If we accepted above (no token in query params), ws is already accepted.
    # If token was in query params, accept now.
    if websocket.client_state.name != "CONNECTED":
        await websocket.accept()

    # Wait for init message with business_profile_id
    try:
        init_msg = await asyncio.wait_for(websocket.receive_json(), timeout=15)
    except Exception:
        await websocket.close(code=4002, reason="init_timeout")
        return

    business_profile_id = str(init_msg.get("business_profile_id") or "").strip()
    if not business_profile_id:
        await websocket.close(code=4002, reason="missing_business_profile_id")
        return

    user_id = str(user.get("id") or user.get("sub") or "")
    link_registry.register(websocket, business_profile_id, user_id, endpoint_type="memory")

    try:
        await websocket.send_json({"type": "linked", "status": "ok", "business_profile_id": business_profile_id})

        # Auto-seed: trigger rebuild + dispatch for this profile on first connection
        asyncio.create_task(_seed_memory_for_profile(business_profile_id, websocket))

        while True:
            data = await websocket.receive_json()
            msg_type = data.get("type")

            if msg_type == "heartbeat":
                link = link_registry.get("memory", business_profile_id)
                if link:
                    import time
                    link.last_heartbeat = time.time()
                await websocket.send_json({"type": "heartbeat_ack"})

            # proxy_response messages are consumed by proxy_request in LinkRegistry
            # (they stay in the WS receive buffer and _wait_for_response picks them up)

    except WebSocketDisconnect:
        logger.info("Memory link disconnected: profile=%s", business_profile_id)
    except Exception as exc:
        logger.warning("Memory link error: %s", exc)
    finally:
        link_registry.unregister("memory", business_profile_id)


@router.websocket("/inference")
async def inference_link_ws(websocket: WebSocket):
    """Future: WebSocket tunnel for local hybrie inference."""
    user = await _authenticate_ws(websocket)
    if not user:
        return

    if websocket.client_state.name != "CONNECTED":
        await websocket.accept()

    try:
        init_msg = await asyncio.wait_for(websocket.receive_json(), timeout=15)
    except Exception:
        await websocket.close(code=4002, reason="init_timeout")
        return

    business_profile_id = str(init_msg.get("business_profile_id") or "").strip()
    if not business_profile_id:
        await websocket.close(code=4002, reason="missing_business_profile_id")
        return

    user_id = str(user.get("id") or user.get("sub") or "")
    link_registry.register(websocket, business_profile_id, user_id, endpoint_type="inference")

    try:
        await websocket.send_json({"type": "linked", "status": "ok", "endpoint_type": "inference"})

        while True:
            data = await websocket.receive_json()
            if data.get("type") == "heartbeat":
                link = link_registry.get("inference", business_profile_id)
                if link:
                    import time
                    link.last_heartbeat = time.time()
                await websocket.send_json({"type": "heartbeat_ack"})

    except WebSocketDisconnect:
        logger.info("Inference link disconnected: profile=%s", business_profile_id)
    except Exception as exc:
        logger.warning("Inference link error: %s", exc)
    finally:
        link_registry.unregister("inference", business_profile_id)


async def _seed_memory_for_profile(business_profile_id: str, websocket: WebSocket) -> None:
    """Background task: rebuild finance memory projections when a link first connects."""
    try:
        await asyncio.sleep(2)  # give the tunnel a moment to stabilize
        if not link_registry.is_linked("memory", business_profile_id):
            return

        from app.core.database import get_async_session
        from app.services.finance_semantic_projection import sync_finance_semantic_memory
        from app.services.pattern_learning_service import sync_business_patterns_to_memory
        from app.services.memory_projection_dispatcher import dispatch_pending_memory_projections

        bp_uuid = uuid.UUID(business_profile_id)
        async with get_async_session() as db:
            semantic = await sync_finance_semantic_memory(db, business_profile_id=bp_uuid)
            patterns = await sync_business_patterns_to_memory(db, business_profile_id=bp_uuid)
            await db.commit()

        total_enqueued = sum(semantic.values()) + sum(patterns.values())
        if total_enqueued:
            await dispatch_pending_memory_projections(batch_size=50)
            logger.info("Memory seed completed for profile=%s: %s items projected", business_profile_id, total_enqueued)
            try:
                await websocket.send_json({
                    "type": "seed_complete",
                    "items_projected": total_enqueued,
                    "semantic": semantic,
                    "patterns": patterns,
                })
            except Exception:
                pass
        else:
            logger.info("Memory seed: no items to project for profile=%s", business_profile_id)
    except Exception as exc:
        logger.warning("Memory seed failed for profile=%s: %s", business_profile_id, exc)


@router.get("/status")
async def get_link_status(
    current_user: dict = Depends(deps.get_current_user),
):
    """Return active links visible to the current user."""
    links = link_registry.active_links()
    return {
        "success": True,
        "links": links,
    }
