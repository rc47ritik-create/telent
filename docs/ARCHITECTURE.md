# Architecture Guide

## System Topology

```
                  +--------------------------------------+
                  |          HTTP Client / Gateway       |
                  +------------------+-------------------+
                                     |
                          HTTPS / REST (/api/v1)
                                     |
                  +------------------v-------------------+
                  |       FastAPI (app.main:create_app)  |
                  |  - RequestContextMiddleware (ASGI)   |
                  |  - CORSMiddleware (env-restricted)   |
                  |  - Global Exception Handlers         |
                  +------------------+-------------------+
                                     |
                  +------------------v-------------------+
                  |       API v1 & DI (app.api.v1)       |
                  |  - /health/live, /health/ready       |
                  |  - /system                           |
                  +-------+--------------------+---------+
                          |                    |
         +----------------v----+         +-----v----------------+
         |   HealthService     |         |    SystemService     |
         |   (app.services)    |         |    (app.services)    |
         +----+-----------+----+         +----------------------+
              |           |
   +----------v--+     +--v---------------+
   | DatabaseMgr |     | RedisManager     |
   | asyncpg pool|     | Cache & Queue    |
   +------+------+     +--------+---------+
          |                     |
+---------v---------+  +--------v---------+
| PostgreSQL 16     |  | Redis 7          |
| + pgvector        |  | (isolated net)   |
| (isolated net)    |  +------------------+
+-------------------+
```

## Request & Error Flow

1. **Ingress (`RequestContextMiddleware`)**: Validates or generates `X-Request-ID` and `X-Correlation-ID`, binds them to `contextvars`, and starts a high-resolution timer.
2. **Routing & Validation**: FastAPI routes under `/api/v1` validate inputs via Pydantic v2. Invalid payloads raise `RequestValidationError` -> normalized `422 ErrorResponse`.
3. **Service Execution**: Thin handlers delegate to injected services (`HealthService`, `SystemService`), which interact with `DatabaseManager` or `RedisManager` using bounded timeouts.
4. **Exception Handling**: `AppError`, `SQLAlchemyError`, `StarletteHTTPException`, and unexpected `Exception` instances are caught globally, logged internally with trace IDs and redaction, and returned as safe `ErrorResponse` JSON without stack traces.
5. **Egress**: `RequestContextMiddleware` attaches `X-Request-ID`, `X-Correlation-ID`, `X-Process-Time-Ms`, and security headers, then emits a redacted structured JSON completion log.

## Modular Monolith Extension Path (M2–M10)

- **M2 (Identity & Organizations)**: Implement `AuthContextResolver` in `app/core/security.py` / `app/modules/identity/`, inject via `get_auth_context` in `app/api/v1/dependencies.py`, and use `OrganizationScopedMixin` for tenant-isolated models.
- **M4–M10 (Resumes, Knowledge Base, AI Interviews, Avatars)**: Implement `app/integrations/contracts.py` protocols and dispatch asynchronous jobs via `app/workers/contracts.py` backed by `RedisQueueBackend`.
