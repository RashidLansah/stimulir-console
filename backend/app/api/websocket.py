"""
DEPRECATED: WebSocket module for real-time task updates.

This module has been replaced by the lease-based worker loop system.
Browser extensions now poll for tasks via /api/v1/worker/lease-task endpoint.

Kept for reference but no longer registered in main.py.
To be removed in a future version.
"""

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query
from typing import List, Dict
import json
import uuid
import logging

from app.core.auth import AuthService
from app.core.database import AsyncSessionLocal
from app.models.user import User, ProfileMember
from sqlalchemy.future import select

router = APIRouter()
logger = logging.getLogger(__name__)

class ConnectionManager:
    """Generic connection manager for basic WebSocket connections"""
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: str):
        for connection in self.active_connections:
            try:
                await connection.send_text(message)
            except Exception:
                pass

manager = ConnectionManager()


class TaskConnectionManager:
    """
    Connection manager for task-specific WebSocket connections.
    Organizes connections by business profile for targeted broadcasting.
    """
    def __init__(self):
        # Dict of profile_id -> List[WebSocket]
        self.profile_connections: Dict[str, List[WebSocket]] = {}
        self.auth_service = AuthService()

    async def verify_token_and_profile_access(
        self,
        token: str,
        profile_id: str
    ) -> tuple[bool, dict | None]:
        """Verify JWT token and check user has access to the profile"""
        # Verify token
        user = await self.auth_service.verify_token(token)
        if not user:
            return False, None

        user_id = uuid.UUID(user["id"])
        profile_uuid = uuid.UUID(profile_id)

        # Check profile access using database
        async with AsyncSessionLocal() as db:
            # Check if user is superadmin
            result = await db.execute(select(User).where(User.id == user_id))
            db_user = result.scalar_one_or_none()

            if db_user and db_user.is_superadmin:
                return True, user

            # Check for membership in the profile
            result = await db.execute(
                select(ProfileMember).where(
                    ProfileMember.profile_id == profile_uuid,
                    ProfileMember.user_id == user_id
                )
            )
            membership = result.scalar_one_or_none()

            if membership:
                return True, user

        return False, None

    async def connect(self, websocket: WebSocket, profile_id: str, user: dict):
        """Accept connection and add to profile's connection list"""
        await websocket.accept()

        if profile_id not in self.profile_connections:
            self.profile_connections[profile_id] = []

        self.profile_connections[profile_id].append(websocket)
        logger.info(f"WebSocket connected for profile {profile_id}, user {user.get('email')}")

    def disconnect(self, websocket: WebSocket, profile_id: str):
        """Remove connection from profile's connection list"""
        if profile_id in self.profile_connections:
            if websocket in self.profile_connections[profile_id]:
                self.profile_connections[profile_id].remove(websocket)

            # Clean up empty lists
            if not self.profile_connections[profile_id]:
                del self.profile_connections[profile_id]

        logger.info(f"WebSocket disconnected from profile {profile_id}")

    async def broadcast_to_profile(self, profile_id: str, event: str, data: dict):
        """Broadcast a task event to all connections for a specific profile"""
        if profile_id not in self.profile_connections:
            return

        message = json.dumps({
            "event": event,
            "data": data
        })

        disconnected = []
        for connection in self.profile_connections[profile_id]:
            try:
                await connection.send_text(message)
            except Exception as e:
                logger.warning(f"Failed to send to connection: {e}")
                disconnected.append(connection)

        # Clean up disconnected websockets
        for conn in disconnected:
            if conn in self.profile_connections[profile_id]:
                self.profile_connections[profile_id].remove(conn)

    def get_connection_count(self, profile_id: str) -> int:
        """Get the number of active connections for a profile"""
        return len(self.profile_connections.get(profile_id, []))


# Global task connection manager instance
task_manager = TaskConnectionManager()


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """Basic WebSocket endpoint for general messages"""
    await manager.connect(websocket)
    try:
        while True:
            data = await websocket.receive_text()
            await manager.broadcast(f"Message text was: {data}")
    except WebSocketDisconnect:
        manager.disconnect(websocket)


@router.websocket("/ws/tasks")
async def websocket_tasks(
    websocket: WebSocket,
    token: str = Query(...),
    profile: str = Query(...),
):
    """
    WebSocket endpoint for real-time task updates.

    Clients connect with:
    - token: JWT access token for authentication
    - profile: Business profile ID to subscribe to

    Events broadcasted:
    - task_created: New task created
    - task_updated: Task status/data changed
    - task_deleted: Task was deleted

    Example connection: ws://localhost:8000/ws/tasks?token=xxx&profile=yyy
    """
    # Verify token and profile access
    has_access, user = await task_manager.verify_token_and_profile_access(token, profile)

    if not has_access:
        await websocket.close(code=4001, reason="Unauthorized: Invalid token or no profile access")
        return

    # Accept connection
    await task_manager.connect(websocket, profile, user)

    try:
        # Send welcome message
        await websocket.send_text(json.dumps({
            "event": "connected",
            "data": {
                "profile_id": profile,
                "message": "Connected to task stream"
            }
        }))

        # Keep connection alive and listen for client messages
        while True:
            data = await websocket.receive_text()

            # Handle ping/pong for keepalive
            try:
                message = json.loads(data)
                if message.get("type") == "ping":
                    await websocket.send_text(json.dumps({"type": "pong"}))
                elif message.get("type") == "sync":
                    # Client requesting a sync - they should use REST API
                    await websocket.send_text(json.dumps({
                        "event": "sync_hint",
                        "data": {"message": "Use REST API for full sync"}
                    }))
            except json.JSONDecodeError:
                pass

    except WebSocketDisconnect:
        task_manager.disconnect(websocket, profile)
    except Exception as e:
        logger.error(f"WebSocket error: {e}")
        task_manager.disconnect(websocket, profile)


# Helper functions for broadcasting task events (called from task endpoints)
async def broadcast_task_created(profile_id: str, task_data: dict):
    """Broadcast task_created event to all connected clients for the profile"""
    await task_manager.broadcast_to_profile(profile_id, "task_created", task_data)


async def broadcast_task_updated(profile_id: str, task_data: dict):
    """Broadcast task_updated event to all connected clients for the profile"""
    await task_manager.broadcast_to_profile(profile_id, "task_updated", task_data)


async def broadcast_task_deleted(profile_id: str, task_id: str):
    """Broadcast task_deleted event to all connected clients for the profile"""
    await task_manager.broadcast_to_profile(profile_id, "task_deleted", {"task_id": task_id})

