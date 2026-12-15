# Milestone 2 — Verification & Test Report

## Executed Environment

- **Python**: `3.12.16` (`.venv`)
- **Database**: Live local PostgreSQL `16.16` with `pgvector` `1.0.0` (`127.0.0.1:55432`)
- **Cache / Rate Limit Store**: Live local Redis `7.0.15` (`127.0.0.1:56379`)
- **Docker Daemon**: Unavailable in container runtime (`docker compose build` / `up` / `exec` are **NOT VERIFIED**; `docker-compose.yml` YAML structure was validated via PyYAML).

## Verification Matrix

| Check | Command / Scope | Outcome |
| :--- | :--- | :--- |
| Lint | `.venv/bin/ruff check .` | **PASSED** (0 errors) |
| Formatting | `.venv/bin/ruff format --check .` | **PASSED** (0 diffs after formatting) |
| Type Check | `.venv/bin/mypy app` | **PASSED** (77 source files, 0 errors) |
| Alembic Migrations | `alembic upgrade head` -> `downgrade -1` -> `downgrade base` -> `upgrade head` | **PASSED** (5 roles, 19 permissions, 56 role-permission links seeded cleanly) |
| Unit & API Tests | `pytest -v` (`tests/unit/*`, `tests/api/*`) | **PASSED** (24 unit + 9 API tests) |
| M1 + M2 Integration Tests | `pytest -v` against live PG16 + Redis 7 (`tests/integration/*`) | **PASSED** (13 integration tests: 55 total passed, 0 skipped, 0 failed) |
| CLI Bootstrap + Live Uvicorn | `scripts/bootstrap_platform_admin.py` + `uvicorn app.main:create_app --factory` | **PASSED** (24 OpenAPI paths, `/docs`, `/health/ready`, `platform_admin` login + `/auth/me`) |
| Docker Compose YAML | `yaml.safe_load(open("docker-compose.yml"))` | **PASSED** |
| Docker Compose Runtime | `docker compose build`, `docker compose up -d`, `docker compose exec` | **NOT VERIFIED** (no Docker daemon in sandbox) |

## M2 Scenarios Verified Against Real PostgreSQL 16 + Redis 7

- Candidate registration email normalization, duplicate rejection (`409`), mass-assignment rejection (`422`), and single-use verification (`200` then `400`).
- Anti-enumeration (`202`) for `resend-verification` / `forgot-password` plus honest `503` failure when email transport is unconfigured (`DisabledEmailProvider`).
- Login generic `401` errors, unverified/suspended status blocking, DB brute-force lockout (`auth.account_locked`), and Redis rate limiting (`429`) plus unit-tested Redis outage policies (`fallback_memory` vs `fail_closed` `503`).
- Refresh token HMAC-SHA256 storage, atomic rotation (`SELECT ... FOR UPDATE`), replay detection revoking the full session family + bumping `token_version` + logging `auth.refresh_reuse_detected`, and concurrent refresh race test (`asyncio.gather` yielding `[200, 401]`).
- Immediate access-token invalidation upon `logout`, `logout-all`, `DELETE /auth/sessions/{id}`, `reset-password`, `change-password`, role revocation, and membership suspension.
- Browser cookie mode (`X-Client-Type: browser`) HttpOnly refresh cookie + CSRF double-submit + `Origin` validation (`403` on missing/bad CSRF or cross-origin), `413` payload size limit, `TrustedHostMiddleware`, and log redaction hygiene.
- Full RBAC matrix across `platform_admin`, `organization_admin`, `recruiter`, `hr_manager`, and `candidate`, anti-escalation guards, self-modification blocks, cross-tenant isolation, cross-org IDOR protection (`404`), and multi-org distinct role resolution.
