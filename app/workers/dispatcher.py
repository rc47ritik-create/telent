"""Redis-backed BackgroundTaskDispatcher implementation for M4 async job queues."""

from __future__ import annotations

from app.core.config import Settings
from app.integrations.redis.client import RedisManager
from app.workers.contracts import BackgroundTaskDispatcher, QueueNamespace, TaskEnvelope


class RedisTaskDispatcher(BackgroundTaskDispatcher):
    """Enqueues versioned TaskEnvelope JSON messages onto Redis list queues."""

    def __init__(self, *, settings: Settings, redis_manager: RedisManager) -> None:
        self._settings = settings
        self._redis = redis_manager

    def queue_key(self, queue: QueueNamespace) -> str:
        """Build namespaced Redis list key isolated from cache keys."""
        return f"{self._settings.REDIS_KEY_PREFIX}:queue:{queue.value}"

    async def dispatch(self, envelope: TaskEnvelope) -> str:
        """Push task envelope JSON to tail of Redis list and return task_id."""
        key = self.queue_key(envelope.queue)
        await self._redis.client.rpush(key, envelope.model_dump_json())  # type: ignore[misc]
        return str(envelope.task_id)

    async def pop_next(
        self, queue: QueueNamespace, *, timeout_seconds: int = 1
    ) -> TaskEnvelope | None:
        """Pop the next TaskEnvelope from queue with short blocking timeout."""
        key = self.queue_key(queue)
        if timeout_seconds > 0:
            item = await self._redis.client.blpop([key], timeout=timeout_seconds)  # type: ignore[misc]
            if not item:
                return None
            raw = item[1]
        else:
            raw = await self._redis.client.lpop(key)  # type: ignore[misc]
            if not raw:
                return None
        return TaskEnvelope.model_validate_json(raw)
