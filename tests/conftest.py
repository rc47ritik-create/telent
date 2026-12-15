"""Pytest fixtures providing isolated test settings, ASGI clients, and stub/live managers."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx
import pytest
from app.core.config import AppEnv, LogFormat, Settings, load_settings
from app.database.session import DatabaseManager
from app.integrations.redis.client import RedisManager
from app.main import create_app
from httpx import ASGITransport


@dataclass
class FakeDatabaseManager:
    """Deterministic stub DatabaseManager for isolated API tests."""

    healthy: bool = True
    latency_ms: float = 1.2
    detail: str | None = "ok"
    started: bool = False
    stopped: bool = False

    async def startup(self) -> None:
        self.started = True

    async def shutdown(self) -> None:
        self.stopped = True

    async def check_health(
        self,
        timeout_seconds: float,
        *,
        verify_pgvector: bool = True,
    ) -> tuple[bool, float, str | None]:
        _ = (timeout_seconds, verify_pgvector)
        return self.healthy, self.latency_ms, self.detail


@dataclass
class FakeRedisManager:
    """Deterministic stub RedisManager for isolated API tests."""

    healthy: bool = True
    latency_ms: float = 0.8
    detail: str | None = "ok"
    started: bool = False
    stopped: bool = False

    async def startup(self) -> None:
        self.started = True

    async def shutdown(self) -> None:
        self.stopped = True

    async def check_health(self, timeout_seconds: float) -> tuple[bool, float, str | None]:
        _ = timeout_seconds
        return self.healthy, self.latency_ms, self.detail


@pytest.fixture
def test_settings() -> Settings:
    """Return isolated test Settings that never read production credentials."""
    db_url = os.environ.get(
        "TEST_DATABASE_URL",
        "postgresql+asyncpg://recruitment_test:test_password@localhost:5432/recruitment_test",
    )
    redis_url = os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/15")
    if "prod" in db_url.lower():
        raise RuntimeError("Refusing to run tests against a database URL containing 'prod'.")
    return load_settings(
        _env_file=None,
        APP_ENV=AppEnv.TEST,
        DEBUG=False,
        LOG_FORMAT=LogFormat.JSON,
        LOG_LEVEL="INFO",
        DOCS_ENABLED=True,
        DATABASE_URL=db_url,
        REDIS_URL=redis_url,
        CORS_ORIGINS=["http://localhost:3000"],
        SECRET_KEY="test-only-secret-key-not-for-production-32chars",
    )


@pytest.fixture
def fake_db() -> FakeDatabaseManager:
    return FakeDatabaseManager()


@pytest.fixture
def fake_redis() -> FakeRedisManager:
    return FakeRedisManager()


@pytest.fixture
async def api_client(
    test_settings: Settings,
    fake_db: FakeDatabaseManager,
    fake_redis: FakeRedisManager,
) -> AsyncIterator[httpx.AsyncClient]:
    """Yield an async HTTPX client wired to the FastAPI app with deterministic stubs."""
    app = create_app(
        settings=test_settings,
        db_manager=fake_db,  # type: ignore[arg-type]
        redis_manager=fake_redis,  # type: ignore[arg-type]
    )
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            yield client


@pytest.fixture
async def live_db_manager(test_settings: Settings) -> AsyncIterator[DatabaseManager]:
    """Connect to real PostgreSQL test instance or skip if unavailable."""
    if not os.environ.get("TEST_DATABASE_URL"):
        pytest.skip("TEST_DATABASE_URL is not configured for integration tests.")
    manager = DatabaseManager(test_settings)
    await manager.startup()
    ok, _, detail = await manager.check_health(timeout_seconds=2.0, verify_pgvector=False)
    if not ok:
        await manager.shutdown()
        pytest.skip(f"PostgreSQL test instance unavailable: {detail}")
    try:
        yield manager
    finally:
        await manager.shutdown()


@pytest.fixture
async def live_redis_manager(test_settings: Settings) -> AsyncIterator[RedisManager]:
    """Connect to real Redis test instance or skip if unavailable."""
    if not os.environ.get("TEST_REDIS_URL"):
        pytest.skip("TEST_REDIS_URL is not configured for integration tests.")
    manager = RedisManager(test_settings)
    await manager.startup()
    ok, _, detail = await manager.check_health(timeout_seconds=2.0)
    if not ok:
        await manager.shutdown()
        pytest.skip(f"Redis test instance unavailable: {detail}")
    try:
        yield manager
    finally:
        await manager.shutdown()
