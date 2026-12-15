# Milestone 3 — API Reference (`/api/v1`)

All M3 endpoints require `Authorization: Bearer <access_token>`. Multi-organization users and `platform_admin` actors specify the active tenant via `X-Organization-ID: <org_uuid>` (single-membership users default automatically unless `X-Organization-ID` is supplied). Never send `organization_id` in request bodies (`extra="forbid"` rejects mass-assignment attempts with `422`).

## Jobs Endpoints

| Method | Path | Permission | Summary |
|---|---|---|---|
| `POST` | `/api/v1/jobs` | `jobs.create` | Create draft job opening + optional structured requirements |
| `GET` | `/api/v1/jobs` | `jobs.read` | Search, filter, sort, and paginate jobs (excludes archived by default) |
| `GET` | `/api/v1/jobs/{job_id}` | `jobs.read` | Get job opening + requirements by ID |
| `PATCH` | `/api/v1/jobs/{job_id}` | `jobs.update` | Update non-archived job fields |
| `POST` | `/api/v1/jobs/{job_id}/publish` | `jobs.publish` | Transition `draft -> open` |
| `POST` | `/api/v1/jobs/{job_id}/pause` | `jobs.pause` | Transition `open -> paused` |
| `POST` | `/api/v1/jobs/{job_id}/reopen` | `jobs.publish` | Transition `paused \| closed -> open` |
| `POST` | `/api/v1/jobs/{job_id}/close` | `jobs.close` | Transition `open \| paused -> closed` |
| `POST` | `/api/v1/jobs/{job_id}/archive` | `jobs.archive` | Transition `draft \| paused \| closed -> archived` (terminal) |
| `PUT` | `/api/v1/jobs/{job_id}/requirements` | `jobs.manage_requirements` | Replace structured job requirements |
| `GET` | `/api/v1/jobs/{job_id}/requirements` | `jobs.read` | List structured job requirements |
| `GET` | `/api/v1/jobs/{job_id}/statistics` | `jobs.view_statistics` | Aggregated pipeline statistics for the job |
| `GET` | `/api/v1/jobs/{job_id}/applications` | `applications.read` | Filter, sort, and paginate applications for the job |

## Candidates Endpoints

| Method | Path | Permission | Summary |
|---|---|---|---|
| `POST` | `/api/v1/candidates` | `candidates.create` | Create organization-scoped candidate profile |
| `GET` | `/api/v1/candidates` | `candidates.read` | Search, filter (incl. JSONB skill), sort, and paginate candidates |
| `GET` | `/api/v1/candidates/duplicates` | `candidates.read` | Check exact email & normalized phone matches in organization |
| `GET` | `/api/v1/candidates/{candidate_id}` | `candidates.read` | Get candidate profile by ID |
| `PATCH` | `/api/v1/candidates/{candidate_id}` | `candidates.update` | Update active candidate profile |
| `DELETE` | `/api/v1/candidates/{candidate_id}` | `candidates.delete` | Soft-delete (0 apps) or anonymize PII (>= 1 app) |
| `GET` | `/api/v1/candidates/{candidate_id}/applications` | `applications.read` | List applications for candidate |
| `GET` | `/api/v1/candidates/{candidate_id}/history` | `candidates.view_history` | Complete candidate profile + application transition timeline |
| `POST` | `/api/v1/candidates/{candidate_id}/notes` | `candidates.manage_notes` | Create private internal note on candidate |
| `GET` | `/api/v1/candidates/{candidate_id}/notes` | `candidates.read` | List private internal notes on candidate |
| `PATCH` | `/api/v1/candidates/{candidate_id}/notes/{note_id}` | `candidates.manage_notes` | Edit candidate note (author or org_admin) |
| `DELETE` | `/api/v1/candidates/{candidate_id}/notes/{note_id}` | `candidates.manage_notes` | Soft-delete candidate note (author or org_admin) |

## Applications Endpoints

| Method | Path | Permission | Summary |
|---|---|---|---|
| `POST` | `/api/v1/applications` | `applications.create` | Link active candidate to open job (concurrency-safe duplicate guard) |
| `GET` | `/api/v1/applications` | `applications.read` | Filter, sort, and paginate applications across organization |
| `GET` | `/api/v1/applications/{application_id}` | `applications.read` | Get application by ID |
| `PATCH` | `/api/v1/applications/{application_id}` | `applications.update` | Update application metadata (`source`, `internal_remarks`) |
| `POST` | `/api/v1/applications/{application_id}/status` | `applications.change_status` | Transition workflow status + append immutable status history |
| `POST` | `/api/v1/applications/{application_id}/assign-recruiter` | `applications.assign_recruiter` | Assign/unassign same-org recruiter |
| `POST` | `/api/v1/applications/{application_id}/assign-hr` | `applications.assign_hr` | Assign/unassign same-org HR manager |
| `GET` | `/api/v1/applications/{application_id}/history` | `applications.view_history` | Chronological immutable status transition history |
| `POST` | `/api/v1/applications/{application_id}/notes` | `applications.manage_notes` | Create private internal note on application |
| `GET` | `/api/v1/applications/{application_id}/notes` | `applications.read` | List private internal notes on application |
| `PATCH` | `/api/v1/applications/{application_id}/notes/{note_id}` | `applications.manage_notes` | Edit application note (author or org_admin) |
| `DELETE` | `/api/v1/applications/{application_id}/notes/{note_id}` | `applications.manage_notes` | Soft-delete application note (author or org_admin) |

## Statistics Endpoint

| Method | Path | Permission | Summary |
|---|---|---|---|
| `GET` | `/api/v1/statistics/recruitment` | `jobs.view_statistics` | Organization-wide job, candidate, and application pipeline dashboard |
