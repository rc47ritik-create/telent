"""Unit tests for Redis outage behavior and cache/queue separation."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from app.core.exceptions import RedisConnectionError
from app.integrations.redis.client import RedisManager
from redis.exceptions import ConnectionError as RedisClientConnectionError


@pytest.mark.unit
async def test_redis_uninitialized_never_claims_healthy(test_settings) -> None:
    manager = RedisManager(test_settings)
    healthy, latency, detail = await manager.check_health(timeout_seconds=1.0)
    assert healthy is False
    assert latency == 0.0
    assert detail == "Redis client is not initialized."


@pytest.mark.unit
async def test_redis_connection_failure_returns_unhealthy(test_settings) -> None:
    manager = RedisManager(test_settings)
    fake_client = AsyncMock()
    fake_client.ping.side_effect = RedisClientConnectionError("Connection refused")
    manager._client = fake_client

    healthy, latency, detail = await manager.check_health(timeout_seconds=1.0)
    assert healthy is False
    assert latency >= 0.0
    assert detail == "Redis connection failed."


@pytest.mark.unit
async def test_redis_timeout_returns_unhealthy(test_settings) -> None:
    manager = RedisManager(test_settings)
    fake_client = AsyncMock()
    fake_client.ping.side_effect = TimeoutError()
    manager._client = fake_client

    healthy, _, detail = await manager.check_health(timeout_seconds=0.1)
    assert healthy is False
    assert detail == "Redis health check timed out."


@pytest.mark.unit
async def test_redis_cache_and_queue_use_separate_key_namespaces(test_settings) -> None:
    manager = RedisManager(test_settings)
    fake_client = AsyncMock()
    fake_client.get.return_value = "cached"
    fake_client.rpush.return_value = 1
    manager._client = fake_client

    val = await manager.cache.get("session", "abc")
    depth = await manager.queue.enqueue_raw("resume_parsing", '{"id":1}')

    assert val == "cached"
    assert depth == 1
    fake_client.get.assert_awaited_once_with("tp:cache:session:abc")
    fake_client.rpush.assert_awaited_once_with("tp:queue:resume_parsing", '{"id":1}')


@pytest.mark.unit
async def test_redis_cache_error_wraps_into_domain_exception(test_settings) -> None:
    manager = RedisManager(test_settings)
    fake_client = AsyncMock()
    fake_client.get.side_effect = RedisClientConnectionError("socket closed")
    manager._client = fake_client

    with pytest.raises(RedisConnectionError):
        await manager.cache.get("ns", "k")
