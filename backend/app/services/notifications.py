"""
In-memory SSE notification manager.
Workers broadcast events → FastAPI forwards to connected browser clients.
"""
import asyncio
import logging

logger = logging.getLogger(__name__)


class NotificationManager:
    def __init__(self):
        self._queues: list[asyncio.Queue] = []

    async def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=50)
        self._queues.append(queue)
        return queue

    async def unsubscribe(self, queue: asyncio.Queue):
        try:
            self._queues.remove(queue)
        except ValueError:
            pass

    async def broadcast(self, event: dict):
        dead = []
        for queue in self._queues:
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                # 訂閱者消化太慢：丟最舊事件塞新事件，保住連線；
                # 直接踢掉會讓該 SSE 連線變殭屍（generator 還掛在 queue.get() 上）
                try:
                    queue.get_nowait()
                    queue.put_nowait(event)
                    logger.warning(
                        "SSE queue full, dropped oldest event (type=%s)", event.get("type")
                    )
                except Exception as exc:
                    logger.warning(f"SSE queue full and recovery failed, dropping subscriber: {exc}")
                    dead.append(queue)
            except Exception as exc:
                logger.warning(f"Broadcast error: {exc}")
                dead.append(queue)
        for q in dead:
            self._queues.remove(q)


notification_manager = NotificationManager()
