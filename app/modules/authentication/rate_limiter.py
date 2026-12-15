"""Redis-backed rate limiting with explicit outage fallback or fail-closed policy."""

from __future__ import annotations

import hashlib
import logging
import time
from collections import deque
from dataclasses import dataclass

from redis.exceptions import RedisError

from app.core.config import Settings
from app.core.exceptions import DependencyUnavailableError, RateLimitExceededError
from app.integrations.redis.client import RedisManager

logger = logging.getLogger("app.ratelimit")


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    """Result of a rate-limit evaluation."""

    allowed: bool
    remaining: int
    retry_after_seconds: int
    backend: str


class AuthRateLimiter:
    """Distributed Redis rate limiter with documented Redis-outage fallback/fail-closed behavior."""

    def __init__(self, settings: Settings, redis_manager: RedisManager) -> None:
        self._settings = settings
        self._redis = redis_manager
        self._memory_windows: dict[str, deque[float]] = {}

    def _hash_dimension(self, raw: str) -> str:
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]

    async def enforce(
        self,
        *,
        action: str,
        dimensions: list[str],
        limit: int,
        window_seconds: int,
    ) -> RateLimitDecision:
        """Check and increment counters across all dimensions; raise 429 on limit exceeded."""
        worst_remaining = limit
        for dim in dimensions:
            decision = await self._check_single(
                action=action,
                dimension=dim,
                limit=limit,
                window_seconds=window_seconds,
            )
            if not decision.allowed:
                raise RateLimitExceededError(
                    retry_after_seconds=decision.retry_after_seconds,
                    internal_message=f"Rate limit exceeded for action={action}",
                )
            worst_remaining = min(worst_remaining, decision.remaining)
        return RateLimitDecision(
            allowed=True,
            remaining=worst_remaining,
            retry_after_seconds=0,
            backend="redis_or_fallback",
        )

    async def _check_single(
        self,
        *,
        action: str,
        dimension: str,
        limit: int,
        window_seconds: int,
    ) -> RateLimitDecision:
        key = (
            f"{self._settings.REDIS_KEY_PREFIX}:ratelimit:{action}:"
            f"{self._hash_dimension(dimension)}"
        )
        try:
            client = self._redis.client
            count = int(await client.incr(key))
            if count == 1:
                await client.expire(key, window_seconds)
            ttl = int(await client.ttl(key))
            retry_after = ttl if ttl > 0 else window_seconds
            if count > limit:
                return RateLimitDecision(
                    allowed=False,
                    remaining=0,
                    retry_after_seconds=retry_after,
                    backend="redis",
                )
            return RateLimitDecision(
                allowed=True,
                remaining=max(0, limit - count),
                retry_after_seconds=0,
                backend="redis",
            )
        except (RedisError, OSError, RuntimeError) as exc:
            logger.warning(
                "ratelimit.redis_unavailable",
                extra={
                    "action": action,
                    "policy": self._settings.RATE_LIMIT_REDIS_OUTAGE_POLICY,
                    "error_type": type(exc).__name__,
                },
            )
            if self._settings.RATE_LIMIT_REDIS_OUTAGE_POLICY == "fail_closed":
                raise DependencyUnavailableError(
                    message="Rate limiting protection store is temporarily unavailable.",
                    internal_message=f"Redis unavailable during rate limit check for {action}",
                ) from exc
            return self._check_memory_fallback(
                key=key,
                limit=limit,
                window_seconds=window_seconds,
            )

    def _check_memory_fallback(
        self,
        *,
        key: str,
        limit: int,
        window_seconds: int,
    ) -> RateLimitDecision:
        now = time.monotonic()
        cutoff = now - window_seconds
        if len(self._memory_windows) > 10_000:
            self._memory_windows.clear()
        bucket = self._memory_windows.setdefault(key, deque())
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= limit:
            retry_after = max(1, int(bucket[0] + window_seconds - now))
            return RateLimitDecision(
                allowed=False,
                remaining=0,
                retry_after_seconds=retry_after,
                backend="memory_fallback",
            )
        bucket.append(now)
        return RateLimitDecision(
            allowed=True,
            remaining=max(0, limit - len(bucket)),
            retry_after_seconds=0,
            backend="memory_fallback",
        )
