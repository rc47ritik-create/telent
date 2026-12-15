# Milestone 4 — Repository Audit & Implementation Plan (`docs/M4_REPOSITORY_AUDIT.md`)

## 1. Existing Architecture & Module Boundaries (M1 + M2 + M3)

The repository implements a Python 3.12+ FastAPI **modular monolith** backed by PostgreSQL 16 (`pgvector` 1.0.0 + `asyncpg`), SQLAlchemy 2.x async ORM, Alembic migrations, Redis 7, Pydantic v2 (`pydantic-settings`), Argon2id, and PyJWT:

- **`app/core/`**: Strongly typed `Settings` (`pydantic-settings`), structured JSON logging with PII/secret redaction (`redact_mapping`, `request_id_ctx`, `correlation_id_ctx`), custom exception hierarchy (`AppError` subclasses), global exception handlers, and ASGI middleware (`RequestContextMiddleware`, `RequestSizeLimitMiddleware`, `TrustedHostMiddleware`, `CORSMiddleware`).
- **`app/database/`**: Async `DatabaseManager` with connection pooling and transaction context managers (`session()`, `transaction()`), plus `Base` with `POSTGRES_NAMING_CONVENTION` and mixins (`UUIDPrimaryKeyMixin`, `TimestampMixin`, `OrganizationScopedMixin`).
- **`app/integrations/`**: Currently contains `contracts.py` (Protocols including `EmailIngestionProviderProtocol`, `ObjectStorageProtocol`, `LLMProviderProtocol`) and `redis/client.py` (`RedisManager` with separate `RedisCacheStore` and `RedisQueueBackend` namespaces).
- **`app/workers/`**: Currently contains `contracts.py` (`QueueNamespace.INGESTION`, `QueueNamespace.RESUME_PARSING`, `TaskEnvelope`, `BackgroundTaskDispatcher`). No worker runner process or `worker` container exists yet.
- **`app/modules/`**: Self-contained domain modules (`identity`, `organizations`, `authorization`, `sessions`, `authentication`, `audit`, `jobs`, `candidates`, `applications`, `notes`) + documented architectural rules in `app/modules/registry.py`.
- **`app/api/v1/`**: Versioned REST router (`api_v1_router`), DI providers (`dependencies.py`), and RBAC/tenant isolation guards (`auth_dependencies.py`, including `require_org_permission`).

Architectural boundary invariants enforced by `tests/unit/test_common_and_boundaries.py` and `tests/unit/test_m3_workflows_and_validation.py`:
1. `app/core`, `app/common`, `app/database` MUST NOT import from `app.api`, `app.services`, `app.modules`, or `app.workers`.
2. Domain modules (`app/modules/*`) MUST NOT import from `app.api`, and MUST NOT import another domain module's `.repository` or ORM models directly. Cross-module coordination uses explicit service methods (`CandidateService`, `JobService`, `ApplicationService`, `AuditService`) or `Protocol` ports.

---

## 2. Existing Database Schema & Migrations

- **`20261215_0001`**: Enables `vector` (`pgvector`) and `pgcrypto` extensions.
- **`20261215_0002`**: Creates M2 identity/auth/RBAC/audit tables; seeds 5 system roles (`platform_admin`, `organization_admin`, `recruiter`, `hr_manager`, `candidate`) and 19 permissions.
- **`20261215_0003`**: Creates `jobs`, `job_requirements`, `candidates`, `applications`, `application_status_history`, `recruitment_notes`; seeds 17 M3 permissions (`total = 36` permissions).

Notable M3 schema details M4 must integrate with cleanly:
- `candidates.source` and `applications.source` enforce `CHECK (... IN ('manual_entry', 'referral', 'company_website', 'job_portal', 'email', 'import', 'other'))` — `'email'` and `'manual_entry'` / `'import'` already exist!
- `candidates` enforces unique active normalized email per organization (`uq_candidates_org_email_active`: `organization_id, lower(email)` where `deleted_at IS NULL AND anonymized_at IS NULL`) and stores `normalized_phone`.
- `applications` enforces unique active `(organization_id, job_id, candidate_id)` (`uq_applications_active_job_candidate` where `status NOT IN ('withdrawn', 'rejected')`).
- `jobs` enforces unique `(organization_id, job_code)` and `status IN ('draft', 'open', 'paused', 'closed', 'archived')`.

---

## 3. Existing Authentication, Authorization & Middleware Integration Points

- **`require_org_permission(permission_key)`** in `app/api/v1/auth_dependencies.py` already resolves `TenantContext(principal, organization_id)` from `principal.memberships` + optional `X-Organization-ID` header (with anti-spoofing audit logging) and enforces organization-scoped RBAC.
- **`RequestSizeLimitMiddleware`** in `app/core/middleware.py` currently enforces a single global `MAX_REQUEST_BODY_BYTES` (`<= 10_485_760`, default `1_048_576`).
  - **Conflict Identified**: M4 multi-file resume upload supports up to 10 files at 10 MB each (~105 MB multipart payload). A global `1 MB` cap would reject resume uploads with `413 Payload Too Large`.
  - **Resolution**: Extend `RequestSizeLimitMiddleware` cleanly with path-scoped upload limits (keeping `MAX_REQUEST_BODY_BYTES` for all standard JSON/API routes while allowing `RESUME_MAX_UPLOAD_REQUEST_BYTES` specifically on `/api/v1/resumes/upload`), and enforce per-file `RESUME_MAX_FILE_SIZE_BYTES` + `RESUME_MAX_FILES_PER_UPLOAD` inside upload validation.
- **`tests/integration/test_postgres_and_migrations.py` & `tests/integration/_m2_helpers.py`**:
  - **Conflict Identified**: `test_postgres_and_migrations.py` asserts `perm_count == 36` after `upgrade head`. Adding 16 M4 permissions (`total = 52`) requires updating the roundtrip test (`0004 -> 0003 (36) -> 0002 (19) -> 0001 -> base -> head (52)`).
  - **Conflict Identified**: `prepare_clean_m2_state` in `_m2_helpers.py` deletes tables in FK order; M4 tables must be added ahead of M3/M2 tables in that cleanup tuple.

---

## 4. Existing Environment & External Dependency Audit

- **Runtime Environment**: Python 3.12.16 in `.venv`, `uv`, PostgreSQL 16.16 with `pgvector` 1.0.0, Redis 7.0.15.
- **Missing System Binaries on Host**: `tesseract`, `libreoffice`/`soffice`, `antiword`, `clamdscan`, `pdftoppm`, and `docker` daemon are not installed in this runtime container.
  - **Impact & Design**: All document extraction, OCR, malware scanning, email OAuth, object storage, and NVIDIA LLM integrations will be built behind clean protocol abstractions with working CPU-safe implementations (`pypdf`, `python-docx`, `striprtf`, `Pillow`, `pytesseract` with graceful `TesseractUnavailable` / mockable OCR fallback, ClamAV TCP/socket scanner adapter with explicit `QUARANTINED` state when scanner is disabled/unavailable, local confined filesystem + S3-compatible `boto3` storage, and deterministic rule-based parser + NVIDIA NIM `httpx` parser). Unavailable external binaries/services are never silently treated as passing security checks.
- **Python Dependencies Needed**: Promote `httpx` to runtime dependencies in `pyproject.toml` + `requirements.txt`, and add pinned `python-multipart`, `pypdf`, `python-docx`, `striprtf`, `pillow`, `pytesseract`, and `boto3`.

---

## 5. Baseline Test Results (Pre-M4)

Executed against live PostgreSQL 16.16 (`pgvector` 1.0.0) and Redis 7.0.15 before any M4 edits:
- `.venv/bin/pytest -v`: **64 passed, 0 failed, 0 skipped** (unit, API, and M1/M2/M3 integration tests).
- `alembic upgrade head`: Verified at revision `20261215_0003`.

---

## 6. M4 Implementation Plan

1. **Dependencies, Configuration & Middleware**: Pin M4 dependencies in `pyproject.toml` + `requirements.txt`; add M4 encryption, OAuth, upload, storage, malware scan, OCR, NVIDIA LLM, and worker settings to `app/core/config.py` + `.env.example`; add upload-path-aware limit support in `RequestSizeLimitMiddleware` + `app/core/logging.py` sensitive-key hygiene.
2. **Database Schema & RBAC (`20261215_0004`)**: Add ORM models for `email_accounts`, `email_sync_history`, `ingested_emails`, `email_attachments`, `resume_documents`, `resume_processing_jobs`, `resume_extractions`, `resume_extraction_evidence`, `candidate_profile_change_history`, and `resume_review_tasks`; add 16 M4 permissions in `app/modules/authorization/constants.py`; author reversible Alembic migration `20261215_0004`.
3. **Email Integration Engine (`app/integrations/email/` + `app/modules/email_ingestion/`)**: Implement `EmailProvider` abstraction, OAuth 2.0 state/nonce + PKCE + encrypted token storage (`cryptography.Fernet`), Gmail API & Microsoft Graph adapters via `httpx`, configurable ingestion filter rules, webhook + polling sync, attachment extraction, and idempotent deduplication.
4. **Secure File Validation, Malware Scan & Storage (`app/modules/resume_processing/`)**: Implement magic-byte/MIME validation, DOCX zip-bomb checks, filename sanitization, SHA-256 checksums, `ObjectStorageProvider` (`LocalFilesystemStorageProvider` + `S3StorageProvider`), and `MalwareScannerProvider` (marking unscanned files `QUARANTINED` rather than silently clean).
5. **Extraction, OCR, Intelligent Parsing & Reconciliation**: Implement PDF/DOCX/DOC-safe/RTF/TXT text extraction, `OCRProvider` (`TesseractOCRProvider` + pluggable mock/provider), deterministic `RuleBasedResumeParser` + `NvidiaLLMResumeParser` (with prompt-injection neutralization and strict Pydantic validation), field-level `ResumeExtractionEvidence`, candidate deduplication + M3 `CandidateService`/`JobService`/`ApplicationService` reconciliation preserving manually edited data, and `resume_review_tasks` workflow.
6. **Processing Pipeline, Redis Worker & REST Endpoints**: Implement centralized `ResumeProcessingPipeline` state machine + `app/workers/resume_worker.py` (retry/backoff, idempotent locking, crash recovery), expose `/api/v1/email-accounts/*`, `/api/v1/ingested-emails/*`, `/api/v1/resumes/*`, `/api/v1/resume-reviews/*`, and update `docker-compose.yml` (`worker` service + `minio` optional profile).
7. **Verification & Documentation**: Write comprehensive unit + live PG16/Redis integration tests covering all M4 failure modes, security checks, and regression against M1–M3; run `ruff`, `mypy`, and live `uvicorn`; produce all 13 `docs/M4_*.md` files.
