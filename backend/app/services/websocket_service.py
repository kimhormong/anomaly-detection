import asyncio
import logging

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class WebSocketHub:
    """Bounded queues isolate ingestion from slow dashboard consumers."""

    def __init__(self, queue_size: int):
        self.queue_size = queue_size
        self.clients: dict[WebSocket, asyncio.Queue] = {}

    async def connect(self, websocket: WebSocket) -> asyncio.Queue:
        await websocket.accept()
        queue: asyncio.Queue = asyncio.Queue(self.queue_size)
        self.clients[websocket] = queue
        logger.info("websocket_connected")
        return queue

    def disconnect(self, websocket: WebSocket) -> None:
        self.clients.pop(websocket, None)
        logger.info("websocket_disconnected")

    def broadcast(self, message: dict) -> None:
        for queue in list(self.clients.values()):
            if queue.full():
                # Dashboard must refetch history after this explicit gap notification.
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait({"type": "resync_required"})
            else:
                queue.put_nowait(message)
