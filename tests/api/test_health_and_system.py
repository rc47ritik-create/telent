"""API tests for startup/shutdown, health/readiness, system info, headers, and OpenAPI."""

from __future__ import annotations

import httpx
import pytest
from app.core.config import AppEnv, load_settings
from app.main import create_app
from tests.conftest import FakeDatabaseManager, FakeRedisManager


@pytest.mark.api
async def test_lifespan_starts_and_stops_managers_cleanly(
    test_settings,
    fake_db: FakeDatabaseManager,
    fake_redis: FakeRedisManager,
) -> None:
    app = create_app(
        settings=test_settings,
        db_manager=fake_db,  # type: ignore[arg-type]
        redis_manager=fake_redis,  # type: ignore[arg-type]
    )
    assert fake_db.started is False
    assert fake_redis.started is False
    async with app.router.lifespan_context(app):
        assert fake_db.started is True
        assert fake_redis.started is True
        assert fake_db.stopped is False
    assert fake_db.stopped is True
    assert fake_redis.stopped is True


@pytest.mark.api
async def test_liveness_endpoint_and_trace_headers(api_client: httpx.AsyncClient) -> None:
    resp = await api_client.get(
        "/api/v1/health/live",
        headers={"X-Request-ID": "req-live-001", "X-Correlation-ID": "corr-live-001"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "healthy"
    assert body["service"] == "recruitment-api"
    assert resp.headers["X-Request-ID"] == "req-live-001"
    assert resp.headers["X-Correlation-ID"] == "corr-live-001"
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["Cache-Control"] == "no-store"
    assert "X-Process-Time-Ms" in resp.headers


@pytest.mark.api
async def test_request_id_generated_when_missing_or_unsafe(
    api_client: httpx.AsyncClient,
) -> None:
    resp = await api_client.get(
        "/api/v1/health/live",
        headers={"X-Request-ID": "invalid header with spaces"},
    )
    assert resp.status_code == 200
    generated = resp.headers.get("X-Request-ID")
    assert generated is not None
    assert len(generated) == 32
    assert resp.headers.get("X-Correlation-ID") == generated


@pytest.mark.api
async def test_readiness_healthy_returns_200(api_client: httpx.AsyncClient) -> None:
    resp = await api_client.get("/api/v1/health/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "healthy"
    assert body["checks"]["database"]["status"] == "healthy"
    assert body["checks"]["redis"]["status"] == "healthy"


@pytest.mark.api
async def test_readiness_returns_503_when_redis_unhealthy(
    test_settings,
    fake_db: FakeDatabaseManager,
    fake_redis: FakeRedisManager,
) -> None:
    fake_redis.healthy = False
    fake_redis.detail = "Redis connection failed."
    app = create_app(
        settings=test_settings,
        db_manager=fake_db,  # type: ignore[arg-type]
        redis_manager=fake_redis,  # type: ignore[arg-type]
    )
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            resp = await client.get("/api/v1/health/ready")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "unhealthy"
    assert body["checks"]["database"]["status"] == "healthy"
    assert body["checks"]["redis"]["status"] == "unhealthy"


@pytest.mark.api
async def test_readiness_returns_503_when_database_unhealthy(
    test_settings,
    fake_db: FakeDatabaseManager,
    fake_redis: FakeRedisManager,
) -> None:
    fake_db.healthy = False
    fake_db.detail = "pgvector extension is not enabled."
    app = create_app(
        settings=test_settings,
        db_manager=fake_db,  # type: ignore[arg-type]
        redis_manager=fake_redis,  # type: ignore[arg-type]
    )
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            resp = await client.get("/api/v1/health/ready")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "unhealthy"
    assert body["checks"]["database"]["status"] == "unhealthy"


@pytest.mark.api
async def test_system_endpoint_returns_safe_metadata_without_secrets(
    api_client: httpx.AsyncClient,
) -> None:
    resp = await api_client.get("/api/v1/system")
    assert resp.status_code == 200
    body = resp.json()
    assert body["environment"] == "test"
    assert body["api_prefix"] == "/api/v1"
    assert "pgvector" in body["capabilities"]
    assert "test_password" not in resp.text
    assert "postgresql+asyncpg" not in resp.text
    assert "redis://" not in resp.text


@pytest.mark.api
async def test_openapi_and_docs_available_in_test_and_disabled_in_prod(
    api_client: httpx.AsyncClient,
) -> None:
    openapi_resp = await api_client.get("/openapi.json")
    docs_resp = await api_client.get("/docs")
    assert openapi_resp.status_code == 200
    assert "/api/v1/health/live" in openapi_resp.json()["paths"]
    assert "/api/v1/health/ready" in openapi_resp.json()["paths"]
    assert "/api/v1/system" in openapi_resp.json()["paths"]
    assert docs_resp.status_code == 200

    prod_settings = load_settings(
        _env_file=None,
        APP_ENV=AppEnv.PRODUCTION,
        DEBUG=False,
        SECRET_KEY="9f8a7b6c5d4e3f2a1b0c9d8e7f6a5b4c3d2e1f0a",
        CORS_ORIGINS=["https://app.talentpulse.example"],
        POSTGRES_PASSWORD="StrongPgPassword_9918!",
        REDIS_PASSWORD="StrongRedisPassword_9918!",
    )
    prod_app = create_app(
        settings=prod_settings,
        db_manager=FakeDatabaseManager(),  # type: ignore[arg-type]
        redis_manager=FakeRedisManager(),  # type: ignore[arg-type]
    )
    transport = httpx.ASGITransport(app=prod_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        assert (await client.get("/docs")).status_code == 404
        assert (await client.get("/openapi.json")).status_code == 404


@pytest.mark.api
async def test_unknown_route_returns_standard_404_error(
    api_client: httpx.AsyncClient,
) -> None:
    resp = await api_client.get("/api/v1/does-not-exist", headers={"X-Request-ID": "req-404"})
    assert resp.status_code == 404
    body = resp.json()
    assert body["error_code"] == "NOT_FOUND"
    assert body["request_id"] == "req-404"
