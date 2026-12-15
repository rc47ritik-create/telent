# Milestone 3 — Security & Multi-Tenancy Review

## Tenant Isolation & Anti-IDOR Controls

1. **Untrusted Client Tenant Rejection**: All M3 input schemas enforce `ConfigDict(extra="forbid")` and omit `organization_id`. Active tenant resolution runs exclusively through `require_org_permission(...)` in `app/api/v1/auth_dependencies.py`, deriving `TenantContext.organization_id` from verified database memberships (`PrincipalContext.memberships`).
2. **Cross-Tenant Spoofing Auditing**: Supplying an unauthorized `X-Organization-ID` header fails immediately with `403 Forbidden` and persists an `authz.tenant_spoofing_denied` audit log entry.
3. **Repository-Level Tenant Scoping**: Every query across `JobRepository`, `CandidateRepository`, `ApplicationRepository`, and `NoteRepository` enforces `Model.organization_id == organization_id`, returning `404 ResourceNotFoundError` for valid UUIDs belonging to another organization.
4. **Cross-Organization Assignment Prevention**: `ApplicationService._validate_assignee_in_org` verifies that assigned recruiters and HR managers exist, are `UserStatus.ACTIVE`, hold an active `OrganizationMembership` in the same `organization_id`, and hold an appropriate organization role.

## Access Control & Data Confidentiality

- **Candidate Role Segregation**: `SystemRole.CANDIDATE` holds zero M3 permissions; internal job requisitions, candidate talent pools, internal notes, and pipeline statistics return `403 Forbidden`.
- **Internal Notes Protection**: Notes are accessible only to authorized internal staff in the organization; editing or deleting requires authorship or `organization_admin`/`platform_admin` privilege.
- **Controlled PII Anonymization**: Candidates with historical applications are never hard-deleted; PII fields are scrubbed while preserving non-PII skills and application history (`ON DELETE RESTRICT` protects against accidental cascade loss).
- **Audit Trail Completeness**: All mutations (`job.*`, `candidate.*`, `application.*`, `note.*`, and authorization denials) emit redacted, request-ID-linked `audit_logs` records via M2 `AuditService`.

## Input & Query Safety

- **SQL Injection & LIKE Escaping**: All filtering uses parameterized SQLAlchemy ORM expressions; `ILIKE` search strings escape `\`, `%`, and `_`.
- **Sort Column Whitelisting**: `JobSortField`, `CandidateSortField`, and `ApplicationSortField` enums strictly whitelist sortable columns.
- **URL Scheme Validation**: Candidate profile URLs allow only `http://` and `https://`.
- **Concurrency Safety**: Status transitions acquire `SELECT ... FOR UPDATE` locks, and partial unique indexes enforce active application and candidate email uniqueness atomically under concurrent load.
