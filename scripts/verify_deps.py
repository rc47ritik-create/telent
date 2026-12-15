"""Pre-flight dependency readiness verification script."""

from __future__ import annotations

import asyncio

from app.core.config import load_settings
from app.core.logging import configure_logging
from app.database.session import DatabaseManager
from app.integrations.redis.client import RedisManager


async def main() -> int:
    """Verify configuration, PostgreSQL (+ pgvector), and Redis connectivity."""
    settings = load_settings()
    configure_logging(settings)

    db = DatabaseManager(settings)
    redis = RedisManager(settings)

    await db.startup()
    await redis.startup()
    try:
        db_ok, db_ms, db_detail = await db.check_health(
            settings.HEALTH_CHECK_TIMEOUT_SECONDS, verify_pgvector=True
        )
        redis_ok, redis_ms, redis_detail = await redis.check_health(
            settings.HEALTH_CHECK_TIMEOUT_SECONDS
        )
        print(
            f"database: ok={db_ok} latency_ms={db_ms} detail={db_detail}\n"
            f"redis:    ok={redis_ok} latency_ms={redis_ms} detail={redis_detail}"
        )
        return 0 if (db_ok and redis_ok) else 1
    finally:
        await redis.shutdown()
        await db.shutdown()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
