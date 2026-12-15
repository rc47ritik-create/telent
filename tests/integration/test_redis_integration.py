"""Integration tests against real Redis instance."""

from __future__ import annotations

import pytest
from app.integrations.redis.client import RedisManager


@pytest.mark.integration
async def test_redis_health_cache_and_queue_separation(
    live_redis_manager: RedisManager,
) -> None:
    ok, latency, detail = await live_redis_manager.check_health(timeout_seconds=2.0)
    assert ok is True
    assert latency >= 0.0
    assert detail == "ok"

    # Cache roundtrip
    await live_redis_manager.cache.set("m1_test", "probe", "ok", ttl_seconds=30)
    cached = await live_redis_manager.cache.get("m1_test", "probe")
    assert cached == "ok"
    deleted = await live_redis_manager.cache.delete("m1_test", "probe")
    assert deleted == 1

    # Queue roundtrip isolated under queue namespace
    depth = await live_redis_manager.queue.enqueue_raw("m1_test_queue", '{"ping":true}')
    assert depth >= 1
    assert await live_redis_manager.queue.queue_depth("m1_test_queue") >= 1
    # Clean up test queue key
    await live_redis_manager.client.delete(
        live_redis_manager.queue._build_queue_key("m1_test_queue")
    )
