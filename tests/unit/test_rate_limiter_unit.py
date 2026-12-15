"""Unit tests for AuthRateLimiter Redis outage fallback_memory vs fail_closed policies."""

from __future__ import annotations

import pytest
from app.core.config import AppEnv, Settings, load_settings
from app.core.exceptions import DependencyUnavailableError, RateLimitExceededError
from app.modules.authentication.rate_limiter import AuthRateLimiter
from redis.exceptions import ConnectionError as RedisConnectionError


class _OfflineRedisClient:
    async def incr(self, key: str) -> int:
        _ = key
        raise RedisConnectionError("Simulated Redis outage")

    async def expire(self, key: str, seconds: int) -> bool:
        _ = (key, seconds)
        raise RedisConnectionError("Simulated Redis outage")

    async def ttl(self, key: str) -> int:
        _ = key
        raise RedisConnectionError("Simulated Redis outage")


class _OfflineRedisManager:
    @property
    def client(self) -> _OfflineRedisClient:
        return _OfflineRedisClient()


def _make_settings(policy: str) -> Settings:
    return load_settings(
        _env_file=None,
        APP_ENV=AppEnv.TEST,
        DATABASE_URL="postgresql+asyncpg://postgres:test_pass@localhost:5432/recruitment_test",
        REDIS_URL="redis://localhost:6379/15",
        SECRET_KEY="unit-test-secret-key-at-least-32-chars!!",
        RATE_LIMIT_REDIS_OUTAGE_POLICY=policy,
    )


async def test_rate_limiter_fallback_memory_enforces_composite_dimensions_on_outage() -> None:
    limiter = AuthRateLimiter(
        _make_settings("fallback_memory"),
        _OfflineRedisManager(),  # type: ignore[arg-type]
    )

    # Two distributed IPs targeting the same email are still blocked by the email dimension
    await limiter.enforce(
        action="login",
        dimensions=["email:target@example.com", "ip_email:10.0.1.0/24:target@example.com"],
        limit=2,
        window_seconds=60,
    )
    await limiter.enforce(
        action="login",
        dimensions=["email:target@example.com", "ip_email:10.0.2.0/24:target@example.com"],
        limit=2,
        window_seconds=60,
    )
    with pytest.raises(RateLimitExceededError) as exc_info:
        await limiter.enforce(
            action="login",
            dimensions=["email:target@example.com", "ip_email:10.0.3.0/24:target@example.com"],
            limit=2,
            window_seconds=60,
        )
    assert exc_info.value.status_code == 429

    # Different email on same IP remains unaffected
    decision = await limiter.enforce(
        action="login",
        dimensions=["email:other@example.com", "ip_email:10.0.3.0/24:other@example.com"],
        limit=2,
        window_seconds=60,
    )
    assert decision.allowed is True


async def test_rate_limiter_fail_closed_raises_503_on_redis_outage() -> None:
    limiter = AuthRateLimiter(
        _make_settings("fail_closed"),
        _OfflineRedisManager(),  # type: ignore[arg-type]
    )
    with pytest.raises(DependencyUnavailableError) as exc_info:
        await limiter.enforce(
            action="login",
            dimensions=["email:user@example.com"],
            limit=5,
            window_seconds=60,
        )
    assert exc_info.value.status_code == 503
