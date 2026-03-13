from __future__ import annotations

import asyncio
from collections import defaultdict

from .models import VoiceSession


class SessionRegistry:
    def __init__(self) -> None:
        self._sessions: dict[str, VoiceSession] = {}
        self._subscribers: dict[str, set[asyncio.Queue]] = defaultdict(set)

    def add(self, session: VoiceSession) -> None:
        self._sessions[session.session_id] = session

    def get(self, session_id: str) -> VoiceSession | None:
        return self._sessions.get(session_id)

    def count(self) -> int:
        return len(self._sessions)

    def subscribe(self, session_id: str) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue()
        self._subscribers[session_id].add(queue)
        return queue

    def unsubscribe(self, session_id: str, queue: asyncio.Queue) -> None:
        subscribers = self._subscribers.get(session_id)
        if not subscribers:
            return
        subscribers.discard(queue)
        if not subscribers:
            self._subscribers.pop(session_id, None)

    async def publish(self, session_id: str, event: dict) -> None:
        for queue in list(self._subscribers.get(session_id, ())):
            await queue.put(event)
