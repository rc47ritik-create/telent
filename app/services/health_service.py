"""Health and readiness service orchestrating bounded dependency probes."""

from __future__ import annotations

import asyncio

from app.core.config import Settings
from app.database.session import DatabaseManager
from app.integrations.redis.client import RedisManager
from app.schemas.health import (
    DependencyCheckResult,
    HealthStatus,
    LivenessResponse,
    ReadinessResponse,
)


class HealthService:
    """Evaluates process liveness and downstream dependency readiness."""

    def __init__(
        self,
        *,
        settings: Settings,
        db_manager: DatabaseManager,
        redis_manager: RedisManager,
    ) -> None:
        self._settings = settings
        self._db_manager = db_manager
        self._redis_manager = redis_manager

    def check_liveness(self) -> LivenessResponse:
        """Return immediate process liveness without external network I/O."""
        return LivenessResponse(
            status=HealthStatus.HEALTHY,
            service=self._settings.SERVICE_NAME,
        )

    async def check_readiness(self) -> tuple[ReadinessResponse, bool]:
        """Run bounded concurrent probes for PostgreSQL (+ pgvector) and Redis."""
        timeout = self._settings.HEALTH_CHECK_TIMEOUT_SECONDS
        db_task = self._db_manager.check_health(timeout_seconds=timeout, verify_pgvector=True)
        redis_task = self._redis_manager.check_health(timeout_seconds=timeout)

        (db_ok, db_ms, db_detail), (redis_ok, redis_ms, redis_detail) = await asyncio.gather(
            db_task,
            redis_task,
        )

        checks = {
            "database": DependencyCheckResult(
                status=HealthStatus.HEALTHY if db_ok else HealthStatus.UNHEALTHY,
                latency_ms=db_ms,
                detail=db_detail,
            ),
            "redis": DependencyCheckResult(
                status=HealthStatus.HEALTHY if redis_ok else HealthStatus.UNHEALTHY,
                latency_ms=redis_ms,
                detail=redis_detail,
            ),
        }

        all_healthy = db_ok and redis_ok
        response = ReadinessResponse(
            status=HealthStatus.HEALTHY if all_healthy else HealthStatus.UNHEALTHY,
            service=self._settings.SERVICE_NAME,
            checks=checks,
        )
        return response, all_healthy
