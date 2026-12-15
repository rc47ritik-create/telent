# TalentPulse AI Recruitment & Intelligent Interviewing Platform (Milestones 1, 2 & 3)

TalentPulse is an enterprise modular-monolith backend built with Python 3.12+, FastAPI, PostgreSQL 16 (`pgvector`), SQLAlchemy 2.x async ORM, Alembic migrations, Redis, Argon2id, PyJWT, and structured JSON logging.

## Implemented Milestones

- **Milestone 1 — Core Infrastructure**: Layered modular monolith (`app/core/`, `app/database/`, `app/integrations/`, `app/api/v1/`, `app/workers/`), `pydantic-settings` validation, trace/correlation IDs, security headers, health/readiness checks, and `pgvector` baseline migration (`20261215_0001`).
- **Milestone 2 — Enterprise Auth, RBAC, Multi-Tenancy & Audit**:
  - Modules: `app/modules/identity/`, `app/modules/organizations/`, `app/modules/authorization/`, `app/modules/sessions/`, `app/modules/authentication/`, `app/modules/audit/`.
  - Schema & Seeding (`20261215_0002`): `users`, `organizations`, `organization_memberships`, `roles`, `permissions`, `role_permissions`, `user_role_assignments`, `auth_sessions`, `email_verification_tokens`, `password_reset_tokens`, and `audit_logs`, seeded with 5 system roles and 19 baseline permissions.
  - Auth & Session Security: Argon2id password hashing, short-lived JWTs with `kid` key-ring rotation, immediate revocation via `token_version` + `auth_sessions` + Redis denylist, atomic `FOR UPDATE` refresh rotation with family-wide replay revocation, dual browser cookie+CSRF vs Bearer API modes, Redis rate limiting, and brute-force account lockout.
- **Milestone 3 — Enterprise Job, Candidate & Application Management**:
  - Modules: `app/modules/jobs/`, `app/modules/candidates/`, `app/modules/applications/`, `app/modules/notes/`, and `app/services/recruitment_service.py`.
  - Schema & Seeding (`20261215_0003`): `jobs`, `job_requirements`, `candidates`, `applications`, `application_status_history`, and `recruitment_notes`, adding 17 granular M3 permissions (**36 total**).
  - Capabilities: Job lifecycle state machine (`draft`/`open`/`paused`/`closed`/`archived`), structured requirements, reusable candidate profiles with same-org duplicate detection and soft-delete vs controlled PII anonymization, concurrency-safe application creation & chronological status history, same-org recruiter/HR team assignment, private internal recruitment notes, server-side search/filter/sort/pagination, pipeline statistics, and complete audit trails.

See [`docs/M2_AUTHENTICATION.md`](docs/M2_AUTHENTICATION.md), [`docs/M2_AUTHORIZATION.md`](docs/M2_AUTHORIZATION.md), [`docs/M2_MULTI_TENANCY.md`](docs/M2_MULTI_TENANCY.md), [`docs/M3_JOB_MANAGEMENT.md`](docs/M3_JOB_MANAGEMENT.md), [`docs/M3_CANDIDATE_MANAGEMENT.md`](docs/M3_CANDIDATE_MANAGEMENT.md), [`docs/M3_APPLICATION_WORKFLOW.md`](docs/M3_APPLICATION_WORKFLOW.md), [`docs/M3_RBAC_PERMISSION_MATRIX.md`](docs/M3_RBAC_PERMISSION_MATRIX.md), [`docs/M3_DATABASE_SCHEMA.md`](docs/M3_DATABASE_SCHEMA.md), [`docs/M3_API_REFERENCE.md`](docs/M3_API_REFERENCE.md), [`docs/M3_SECURITY_REVIEW.md`](docs/M3_SECURITY_REVIEW.md), and [`docs/M3_TEST_REPORT.md`](docs/M3_TEST_REPORT.md).

## Quick Start (Docker Compose)

### 1. Configure Environment Variables

**Linux / WSL (bash):**
```bash
cp .env.example .env
# Edit .env to set POSTGRES_PASSWORD, REDIS_PASSWORD, SECRET_KEY,
# JWT_SIGNING_KEYS, and REFRESH_TOKEN_HMAC_SECRET
```

**Windows PowerShell:**
```powershell
Copy-Item .env.example .env
# Edit .env to set POSTGRES_PASSWORD, REDIS_PASSWORD, SECRET_KEY,
# JWT_SIGNING_KEYS, and REFRESH_TOKEN_HMAC_SECRET
```

### 2. Start Services, Run Migrations & Bootstrap `platform_admin`

```bash
docker compose config
docker compose build
docker compose up -d
docker compose exec api alembic upgrade head
```

Bootstrap the initial `platform_admin` via CLI (never via public `/auth/register`):

**Linux / WSL (bash):**
```bash
docker compose exec api python scripts/bootstrap_platform_admin.py \
  --email "admin@example.com" \
  --password "StrongAdminPassword_2026!" \
  --first-name "Platform" \
  --last-name "Admin"
```

**Windows PowerShell:**
```powershell
docker compose exec api python scripts/bootstrap_platform_admin.py `
  --email "admin@example.com" `
  --password "StrongAdminPassword_2026!" `
  --first-name "Platform" `
  --last-name "Admin"
```

### 3. Verify Health & OpenAPI Docs

- Liveness: `GET http://127.0.0.1:8000/api/v1/health/live`
- Readiness: `GET http://127.0.0.1:8000/api/v1/health/ready`
- Swagger UI (dev/test only): `http://127.0.0.1:8000/docs`
- OpenAPI JSON (dev/test only): `http://127.0.0.1:8000/openapi.json`

## Local Testing, Linting & Type Checking

**Linux / WSL (bash):**
```bash
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/mypy app
TEST_DATABASE_URL="postgresql+asyncpg://postgres:password@127.0.0.1:5432/recruitment_test" \
TEST_REDIS_URL="redis://127.0.0.1:6379/15" \
.venv/bin/pytest -v
```

**Windows PowerShell:**
```powershell
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\ruff.exe format --check .
.\.venv\Scripts\mypy.exe app
$env:TEST_DATABASE_URL="postgresql+asyncpg://postgres:password@127.0.0.1:5432/recruitment_test"
$env:TEST_REDIS_URL="redis://127.0.0.1:6379/15"
.\.venv\Scripts\pytest.exe -v
```

See [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) for local virtual environment setup and troubleshooting.
