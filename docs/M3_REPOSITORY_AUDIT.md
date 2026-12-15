# Milestone 3 — Repository Audit (`docs/M3_REPOSITORY_AUDIT.md`)

## 1. Existing Architecture (M1 + M2)

The repository implements a Python 3.12+ FastAPI **modular monolith** backed by PostgreSQL 16 (`pgvector` + `asyncpg`), SQLAlchemy 2.x async ORM, Alembic migrations, Redis 7, Pydantic v2 (`pydantic-settings`), Argon2id, and PyJWT.

- `app/core/`: Strongly typed `Settings` (`pydantic-settings`), structured JSON logging with automatic PII/secret redaction (`redact_mapping`, `request_id_ctx`), custom exception hierarchy (`AppError`, `BadRequestError`, `AuthenticationError`, `AuthorizationError`, `ResourceNotFoundError`, `ConflictError`), global exception handlers, and ASGI middleware (`RequestContextMiddleware`, `RequestSizeLimitMiddleware`, `TrustedHostMiddleware`, `CORSMiddleware`).
- `app/database/`: Async `DatabaseManager` with connection pooling and transaction context manager (`db_manager.transaction()`, `db_manager.session()`), plus `Base` with `POSTGRES_NAMING_CONVENTION` and mixins (`UUIDPrimaryKeyMixin`, `TimestampMixin`, `OrganizationScopedMixin`).
- `app/common/`: Shared helpers including `PaginationParams` (`limit` 1–100, `offset >= 0`) and `PageMeta`.
- `app/modules/`: Self-contained domain modules (`identity`, `organizations`, `authorization`, `sessions`, `authentication`, `audit`) plus documented architectural boundaries in `app/modules/registry.py`.
- `app/api/v1/`: Versioned REST router (`api_v1_router`), service DI providers (`app/api/v1/dependencies.py`), and RBAC/auth guards (`app/api/v1/auth_dependencies.py`).

Boundary rule enforced by `tests/unit/test_common_and_boundaries.py`:
- `app/core`, `app/common`, and `app/database` MUST NOT import from `app.api`, `app.services`, `app.modules`, or `app.workers`.
- Domain modules (`app/modules/*`) MUST NOT import from `app.api`.

## 2. Existing Database Schema

- **`20261215_0001`**: Enables `vector` (`pgvector`) and `pgcrypto` extensions.
- **`20261215_0002`**: Creates `users`, `organizations`, `organization_memberships`, `roles`, `permissions`, `role_permissions`, `user_role_assignments`, `auth_sessions`, `email_verification_tokens`, `password_reset_tokens`, and `audit_logs`, and seeds:
  - 5 system roles (`platform_admin`, `organization_admin`, `recruiter`, `hr_manager`, `candidate`).
  - 19 permissions (including `jobs.read`, `jobs.create`, `jobs.update`, `candidates.read`, `candidates.create`, `candidates.update`, `reports.read`, `audit.read`).
  - 56 `role_permissions` associations.

## 3. Existing Authentication & Authorization Dependencies

- `require_authenticated_user` validates JWT signature (`HS256` + `kid`), `iss`, `aud`, `exp`, `nbf`, DB `user.status`, lock status, `user.token_version == claims.ver`, and `SessionService.is_session_revoked()`, returning an immutable server-resolved `PrincipalContext` containing `user`, `platform_roles`, `platform_permissions`, and `memberships: dict[UUID, OrganizationGrant]`.
- `require_permission` and `require_role` currently inspect optional `org_id` path parameters; M3 routes use `/api/v1/jobs`, `/api/v1/candidates`, and `/api/v1/applications` without `{org_id}` in the URL, so M3 requires a tenant-context dependency that derives `organization_id` exclusively from `principal.memberships` (auto-resolving single active memberships, validating explicit `X-Organization-ID` against `principal.memberships` for multi-org/platform admins, and rejecting spoofed or unauthorized tenants with `403` + audit logging).

## 4. Existing Reusable Services & Conventions

- **`AuditService.record_event(...)`**: Appends redacted, trace-linked events (`actor_user_id`, `organization_id`, `event_type`, `resource_type`, `resource_id`, `metadata`).
- **`OrganizationRepository` / `IdentityRepository`**: Can validate user existence, active status, and active organization membership when assigning recruiters or HR managers to applications.
- **Error Envelope**: All errors return `ErrorResponse` (`error_code`, `message`, `request_id`, `correlation_id`, `timestamp`, `details`).
- **Transaction Handling**: Services flush/commit explicitly in repositories/services or via route commits, and explicitly commit security denial audit logs before raising `AuthorizationError`.

## 5. Baseline Test Status

Executed against live PostgreSQL 16.16 (`pgvector` 1.0.0) and Redis 7.0.15 before any M3 changes:
- `pytest -v`: **55 passed, 0 failed, 0 skipped** (unit, API, and M1/M2 integration tests).
- `alembic upgrade head`: Verified at revision `20261215_0002`.

## 6. Identified Integration Requirements & Conflicts

1. **Permission Set Extension**: M2 already seeds 6 of the M3 permission keys (`jobs.read/create/update`, `candidates.read/create/update`). M3 migration `20261215_0003` must add only the 17 new granular M3 permissions (`jobs.publish/pause/close/archive/manage_requirements/view_statistics`, `candidates.delete/view_history/manage_notes`, `applications.create/read/update/change_status/assign_recruiter/assign_hr/view_history/manage_notes`) idempotently without duplicating existing M2 keys.
2. **Existing Migration Roundtrip Test (`tests/integration/test_postgres_and_migrations.py`)**: Currently asserts `perm_count == 19` after `alembic upgrade head`. Once `20261215_0003` adds 17 permissions (`total = 36`), this test must be updated to verify `0003 -> 0002` (`perm_count == 19`), `0002 -> 0001 -> base`, and `upgrade head` (`perm_count == 36`).
3. **Router Location Convention**: M1/M2 places FastAPI HTTP routers in `app/api/v1/endpoints/` and keeps `app/modules/<domain>/` free of `app.api` imports. M3 will place domain models, schemas, filters, workflow state machines, repositories, and services under `app/modules/{jobs,candidates,applications,notes}/` (notes can be under `app/modules/notes/` or shared with candidates/applications cleanly) and expose HTTP routers under `app/api/v1/endpoints/`.
4. **Candidate Portal / Future M4–M7 Compatibility**: M3 keeps `candidates` distinct from `users` (candidates in an org talent pool can exist before/without platform user accounts, while future M4/M7 can link or ingest resumes into `candidates` + `applications` and M6 can consume normalized `job_requirements` and candidate structured skills/experience).
