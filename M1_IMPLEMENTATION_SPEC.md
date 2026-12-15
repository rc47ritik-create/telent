# Milestone 1 Implementation Specification

## 1. Scope & Intent

Milestone 1 establishes the production-grade backend infrastructure for the TalentPulse AI Recruitment & Intelligent Interviewing Platform. Per milestone scope rules, **no M2–M10 business logic or speculative domain tables** are implemented; instead, clean extension points, contracts, and mixins are provided.

## 2. Technical Decisions

| Area | Decision | Rationale |
| --- | --- | --- |
| Application Factory | `app.main:create_app` with `FastAPI` `lifespan` | Eliminates import-time side effects and global mutable engine/pool state; simplifies isolated testing. |
| Configuration | `pydantic-settings` (`Settings`) with `@model_validator` | Enforces fail-fast startup when `APP_ENV=production` has weak secrets, `DEBUG=true`, `DB_ECHO=true`, or wildcard CORS. |
| Database ORM | SQLAlchemy 2.x async (`asyncpg`) via `DatabaseManager` | Explicit connection pool sizing, `pool_pre_ping=True`, `command_timeout`, and deterministic PostgreSQL constraint naming. |
| Vector Support | `pgvector` enabled via Alembic migration `20261215_0001` | Version-controlled, reversible infrastructure setup without hardcoded container init scripts. |
| Redis | `RedisManager` with `ConnectionPool` + separated `RedisCacheStore` & `RedisQueueBackend` | Isolates ephemeral cache keys (`tp:cache:...`) from future background job queues (`tp:queue:...`) and never masks outages as healthy. |
| Middleware | Pure ASGI `RequestContextMiddleware` | Propagates/sanitizes `X-Request-ID` & `X-Correlation-ID`, records `X-Process-Time-Ms`, and applies defensive security headers without `BaseHTTPMiddleware` overhead. |
| Serialization | `ORJSONResponse` + `orjson` JSON logger | High-throughput serialization with safe handling of UTC datetimes and UUIDs. |
| Logging | `RequestContextAndRedactionFilter` + `JsonLogFormatter` | Automatically injects trace IDs and scrubs Bearer tokens, DSN credentials, API keys, passwords, and candidate PII keys. |
| Dependency Pinning | Exact pins in `pyproject.toml`, `requirements.txt`, `requirements-dev.txt` | Ensures deterministic Docker and CI builds; upgrade policy documented in `docs/DEVELOPMENT.md`. |

## 3. Module Responsibilities & Import Rules

- `app/common/`: Pure, dependency-light primitives (`ids`, `pagination`, `protocols`). Must not import `core`, `database`, `services`, `api`, or `modules`.
- `app/core/`: Settings, exceptions, error handlers, logging, middleware, and M2 security port (`AuthContext`, `AuthContextResolver`). Must not import `api`, `services`, `modules`, or `workers`.
- `app/database/`: Declarative `Base`, mixins (`UUIDPrimaryKeyMixin`, `TimestampMixin`, `OrganizationScopedMixin`), `DatabaseManager`, and `pgvector` type exports.
- `app/integrations/`: `RedisManager` and future provider `Protocol` contracts (`LLMProviderProtocol`, `ASRProviderProtocol`, `TTSProviderProtocol`, `AvatarSessionProtocol`, `EmailIngestionProviderProtocol`, `ObjectStorageProtocol`).
- `app/modules/`: `registry.py` documenting future M2–M10 domain modules and cross-module isolation rules.
- `app/workers/`: `contracts.py` defining `QueueNamespace`, `TaskEnvelope`, and `BackgroundTaskDispatcher`.
- `app/schemas/`: Pydantic v2 request/response DTOs (`ErrorResponse`, `LivenessResponse`, `ReadinessResponse`, `SystemInfoResponse`).
- `app/services/`: Business/orchestration layer (`HealthService`, `SystemService`) decoupled from FastAPI HTTP transport.
- `app/api/v1/`: Route registration, FastAPI `Depends` providers, and thin endpoint handlers.

## 4. Resource Sizing Guidance

| Profile | API Workers | DB Pool (`pool_size` / `max_overflow`) | Redis Connections | Notes |
| --- | --- | --- | --- | --- |
| Development | 1 | 5–10 / 10–20 | 20 | Suitable for local Docker Desktop / WSL2 (2 vCPU, 2–4 GB RAM). |
| Production Baseline | 2–4 per replica | 10 / 20 per worker | 20–50 per worker | Size total DB connections (`replicas * workers * (pool_size + max_overflow)`) below PostgreSQL `max_connections` or front with PgBouncer. Validate under load tests before scaling claims. |
