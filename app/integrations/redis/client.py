"""Redis connection pool lifecycle, health probes, and separated cache/queue facades."""

from __future__ import annotations

import asyncio
import logging
import time

from redis.asyncio import ConnectionPool, Redis
from redis.exceptions import RedisError

from app.core.config import Settings
from app.core.exceptions import RedisConnectionError

logger = logging.getLogger("app.redis")


class RedisCacheStore:
    """Namespaced cache operations isolated from background queue keys."""

    def __init__(self, client: Redis, *, key_prefix: str) -> None:
        self._client = client
        self._key_prefix = key_prefix

    def _build_key(self, namespace: str, key: str) -> str:
        return f"{self._key_prefix}:cache:{namespace}:{key}"

    async def get(self, namespace: str, key: str) -> str | None:
        """Retrieve a cached string value or None if absent."""
        try:
            result = await self._client.get(self._build_key(namespace, key))
            return str(result) if result is not None else None
        except RedisError as exc:
            logger.warning(
                "redis.cache.get_failed",
                extra={"namespace": namespace, "error_type": type(exc).__name__},
            )
            raise RedisConnectionError(internal_message=str(exc)) from exc

    async def set(
        self,
        namespace: str,
        key: str,
        value: str,
        *,
        ttl_seconds: int = 300,
    ) -> None:
        """Store a cached string value with explicit TTL."""
        try:
            await self._client.set(self._build_key(namespace, key), value, ex=ttl_seconds)
        except RedisError as exc:
            logger.warning(
                "redis.cache.set_failed",
                extra={"namespace": namespace, "error_type": type(exc).__name__},
            )
            raise RedisConnectionError(internal_message=str(exc)) from exc

    async def delete(self, namespace: str, key: str) -> int:
        """Delete a cached key and return removed key count."""
        try:
            deleted = await self._client.delete(self._build_key(namespace, key))
            return int(deleted)
        except RedisError as exc:
            logger.warning(
                "redis.cache.delete_failed",
                extra={"namespace": namespace, "error_type": type(exc).__name__},
            )
            raise RedisConnectionError(internal_message=str(exc)) from exc


class RedisQueueBackend:
    """Separate queue namespace facade reserved for future background worker dispatch."""

    def __init__(self, client: Redis, *, key_prefix: str) -> None:
        self._client = client
        self._key_prefix = key_prefix

    def _build_queue_key(self, queue_name: str) -> str:
        return f"{self._key_prefix}:queue:{queue_name}"

    async def enqueue_raw(self, queue_name: str, payload: str) -> int:
        """Push a serialized task payload onto a named queue and return new depth."""
        try:
            depth = await self._client.rpush(self._build_queue_key(queue_name), payload)  # type: ignore[misc]
            return int(depth)
        except RedisError as exc:
            logger.warning(
                "redis.queue.enqueue_failed",
                extra={"queue_name": queue_name, "error_type": type(exc).__name__},
            )
            raise RedisConnectionError(internal_message=str(exc)) from exc

    async def queue_depth(self, queue_name: str) -> int:
        """Return current pending message count for a queue."""
        try:
            length = await self._client.llen(self._build_queue_key(queue_name))  # type: ignore[misc]
            return int(length)
        except RedisError as exc:
            logger.warning(
                "redis.queue.depth_failed",
                extra={"queue_name": queue_name, "error_type": type(exc).__name__},
            )
            raise RedisConnectionError(internal_message=str(exc)) from exc


class RedisManager:
    """Lifecycle-managed Redis connection pool, health check, and cache/queue facades."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._pool: ConnectionPool | None = None
        self._client: Redis | None = None

    @property
    def client(self) -> Redis:
        """Return active Redis client or raise RuntimeError."""
        if self._client is None:
            raise RuntimeError("RedisManager has not been started.")
        return self._client

    @property
    def cache(self) -> RedisCacheStore:
        """Return cache facade isolated from queue storage."""
        return RedisCacheStore(self.client, key_prefix=self._settings.REDIS_KEY_PREFIX)

    @property
    def queue(self) -> RedisQueueBackend:
        """Return queue facade isolated from cache storage."""
        return RedisQueueBackend(self.client, key_prefix=self._settings.REDIS_KEY_PREFIX)

    async def startup(self) -> None:
        """Initialize the Redis connection pool."""
        if self._pool is not None:
            return

        self._pool = ConnectionPool.from_url(
            self._settings.redis_connection_url,
            max_connections=self._settings.REDIS_MAX_CONNECTIONS,
            socket_timeout=self._settings.REDIS_SOCKET_TIMEOUT_SECONDS,
            socket_connect_timeout=self._settings.REDIS_SOCKET_CONNECT_TIMEOUT_SECONDS,
            decode_responses=True,
            health_check_interval=30,
        )
        self._client = Redis(connection_pool=self._pool)
        logger.info(
            "redis.pool.initialized",
            extra={"max_connections": self._settings.REDIS_MAX_CONNECTIONS},
        )

    async def shutdown(self) -> None:
        """Close the Redis client and disconnect all pooled connections."""
        if self._client is not None:
            await self._client.aclose()
            self._client = None
        if self._pool is not None:
            await self._pool.disconnect(inuse_connections=True)
            self._pool = None
            logger.info("redis.pool.disconnected")

    async def check_health(self, timeout_seconds: float) -> tuple[bool, float, str | None]:
        """Execute a bounded PING check; never reports healthy when disconnected."""
        start = time.perf_counter()
        if self._client is None:
            return False, 0.0, "Redis client is not initialized."

        try:
            pong = await asyncio.wait_for(self._client.ping(), timeout=timeout_seconds)
            latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
            if pong is True:
                return True, latency_ms, "ok"
            return False, latency_ms, "Unexpected Redis PING response."
        except TimeoutError:
            latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
            logger.warning("redis.health_check.timeout", extra={"latency_ms": latency_ms})
            return False, latency_ms, "Redis health check timed out."
        except (RedisError, OSError) as exc:
            latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
            logger.warning(
                "redis.health_check.failed",
                extra={"latency_ms": latency_ms, "error_type": type(exc).__name__},
            )
            return False, latency_ms, "Redis connection failed."
