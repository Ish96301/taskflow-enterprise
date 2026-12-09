"""Real-time WebSocket connection manager for live dashboard and notification updates."""

import asyncio
import logging
from typing import Any, Dict, Iterable, Set

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class RealtimeConnectionManager:
    """Tracks active WebSocket connections per user_id and broadcasts live events."""

    def __init__(self) -> None:
        self._connections: Dict[str, Set[WebSocket]] = {}
        self._loop: asyncio.AbstractEventLoop | None = None

    async def connect(self, user_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        self._loop = asyncio.get_running_loop()
        self._connections.setdefault(user_id, set()).add(websocket)
        logger.debug("WebSocket connected for user %s (total=%d)", user_id, len(self._connections[user_id]))

    def disconnect(self, user_id: str, websocket: WebSocket) -> None:
        conns = self._connections.get(user_id)
        if not conns:
            return
        conns.discard(websocket)
        if not conns:
            self._connections.pop(user_id, None)

    async def send_to_user(self, user_id: str, payload: Dict[str, Any]) -> None:
        conns = list(self._connections.get(str(user_id), set()))
        for ws in conns:
            try:
                await ws.send_json(payload)
            except Exception:
                self.disconnect(str(user_id), ws)

    async def broadcast_to_users(self, user_ids: Iterable[str], payload: Dict[str, Any]) -> None:
        unique_ids = {str(uid) for uid in user_ids if uid}
        for uid in unique_ids:
            await self.send_to_user(uid, payload)

    def emit_sync(self, user_ids: Iterable[str], event_type: str, data: Dict[str, Any] | None = None) -> None:
        """Schedule a real-time event broadcast from synchronous FastAPI route handlers."""
        unique_ids = [str(uid) for uid in set(user_ids) if uid]
        if not unique_ids:
            return
        payload = {"event": event_type, "data": data or {}}
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self.broadcast_to_users(unique_ids, payload))
        except RuntimeError:
            # Called from a worker thread (standard sync FastAPI route)
            if self._loop and self._loop.is_running():
                asyncio.run_coroutine_threadsafe(
                    self.broadcast_to_users(unique_ids, payload),
                    self._loop,
                )


realtime_manager = RealtimeConnectionManager()
