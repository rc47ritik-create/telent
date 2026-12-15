# Security Boundaries & Operational Controls

## 1. Secret Management & Configuration Validation

- `.env` is excluded from Git (`.gitignore`) and Docker build context (`.dockerignore`).
- Only `.env.example` with non-secret placeholders is committed.
- `app/core/config.py` enforces fail-fast checks when `APP_ENV=production`:
  - `DEBUG=true` is rejected.
  - `DB_ECHO=true` is rejected.
  - `SECRET_KEY` must be at least 32 characters and free of placeholder markers.
  - `CORS_ORIGINS` must list explicit origins (`*` is rejected).
  - Placeholder database/Redis passwords are rejected.
  - Swagger UI (`/docs`, `/redoc`, `/openapi.json`) is disabled by default in production.

## 2. Network & Container Hardening

- `docker/Dockerfile` uses a multi-stage build and runs as non-root `appuser` (`uid=10001`).
- `docker-compose.yml` places `postgres`, `redis`, and `api` on an isolated bridge network (`talentpulse_internal`).
- PostgreSQL (`5432`) and Redis (`6379`) are **not** published on host ports by default.
- The `api` host port binds to `127.0.0.1` by default rather than `0.0.0.0`.
- Containers enforce `no-new-privileges:true`; `api` and `redis` drop all Linux capabilities (`cap_drop: [ALL]`), and `api` mounts its root filesystem read-only with a `/tmp` tmpfs.

## 3. Data Protection, Redaction & Error Safety

- **Parameterized Queries**: All database probes and future queries run through SQLAlchemy parameterized queries.
- **Log Redaction**: `RequestContextAndRedactionFilter` masks keys such as `authorization`, `password`, `secret_key`, `api_key`, `token`, `resume_text`, `transcript`, `email`, and `phone`, and scrubs inline Bearer tokens and DSN credentials.
- **Error Responses**: `app/core/error_handlers.py` returns structured `ErrorResponse` payloads with `request_id` and safe messages, suppressing stack traces and internal hosts/paths from HTTP responses.
- **Header Sanitization**: Incoming `X-Request-ID` and `X-Correlation-ID` values are strictly validated (`^[A-Za-z0-9._-]{1,128}$`) to prevent header/log injection.
- **Future Multi-Tenant Isolation (M2+)**: `OrganizationScopedMixin` and `AuthContext` establish mandatory organization-scoped boundaries for upcoming RBAC and data access layers.
