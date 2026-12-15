# Milestone 3 — Verification & Test Report

## Environment & Test Execution Summary

All automated checks were executed against Python 3.12.16 (`uv` virtual environment), live PostgreSQL 16.16 with `pgvector` 1.0.0 (`127.0.0.1:55432`), and live Redis 7.0.15 (`127.0.0.1:56379`).

| Check | Result | Scope |
|---|---|---|
| `ruff format --check .` | **PASSED** | 133 files verified formatted |
| `ruff check .` | **PASSED** | Zero lint errors across `app/`, `alembic/`, `tests/`, `scripts/` |
| `mypy app` | **PASSED** | Strict type checking across 105 source files |
| `alembic upgrade / downgrade -1 / upgrade head` | **PASSED** | Verified `0002 -> 0003` (36 perms), `0003 -> 0002` (19 perms), `0002 -> 0001 -> base -> head` |
| `pytest -v` (Full M1 + M2 + M3 Suite) | **PASSED (64/64)** | 38 unit/API tests + 26 live PG16/Redis integration tests (0 skipped, 0 failed) |
| Live Uvicorn Startup + OpenAPI Check | **PASSED** | `/api/v1/health/ready` (`200`), 50 total paths (26 M3 paths / 36 operations) |
| `docker-compose.yml` YAML Validation | **PASSED** | Valid YAML structure for `api`, `postgres`, and `redis` services |
| `docker compose build / up` Runtime | **NOT VERIFIED** | Docker daemon is unavailable inside this gVisor container environment |

## M3 Test Coverage Highlights

- **Unit (`tests/unit/test_m3_workflows_and_validation.py`)**:
  - Job & application state-machine transition matrices (`draft`/`open`/`paused`/`closed`/`archived`, `received`/`under_review`/`shortlisted`/`on_hold`/`rejected`/`withdrawn`/`hired`, reopen privilege checks).
  - Email/phone normalization, invalid phone & unsafe URL rejection, mass-assignment (`extra="forbid"`) rejection, range validation, requirement deduplication, RBAC invariants, and AST module-boundary assertions.
- **Live PostgreSQL Integration**:
  - `tests/integration/test_m3_jobs.py`: Job CRUD, `job_code` uniqueness per org, structured requirements replacement, lifecycle transitions, search/filter/sort/pagination, RBAC (`recruiter` vs `hr_manager` vs `organization_admin` vs `candidate`), cross-tenant IDOR (`404`), `X-Organization-ID` spoofing (`403`), and audit logs.
  - `tests/integration/test_m3_candidates.py`: Candidate CRUD, case-insensitive email uniqueness per org, cross-org email reuse, phone duplicate signals + `/candidates/duplicates`, JSONB skill & experience filtering, soft deletion (0 apps) vs PII anonymization (>= 1 app) retaining application history, and candidate timeline.
  - `tests/integration/test_m3_applications_notes_stats.py`: Rejecting applications to non-open jobs, concurrent duplicate submission race (`asyncio.gather` -> `[201, 409]`), reapplication after `withdrawn`, chronological `ApplicationStatusHistory`, admin-only reopen, terminal `hired` lock, same-org vs cross-org/wrong-role recruiter & HR assignments, candidate/application internal notes (author/admin guards, candidate role `403`), job & organization statistics isolation, and multi-org `X-Organization-ID` header enforcement.
