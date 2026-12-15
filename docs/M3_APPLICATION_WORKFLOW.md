# Milestone 3 — Application Workflow, Team Assignments & Internal Notes

## Application Creation Rules (`POST /api/v1/applications`)

1. Target `job_id` must belong to the caller's active `organization_id` and be in `open` status (`400 BadRequest` for `draft`, `paused`, `closed`, `archived`).
2. Target `candidate_id` must belong to the same `organization_id` and be `active` (`400 BadRequest` if `archived` or `anonymized`).
3. **Concurrency-Safe Duplicate Prevention**: Partial unique index `uq_applications_active_job_candidate` (`(organization_id, job_id, candidate_id) WHERE status NOT IN ('withdrawn', 'rejected')`) plus `IntegrityError` -> `409 Conflict` prevents duplicate active applications even under concurrent submissions.
4. **Reapplication Control**: If a prior `withdrawn` or `rejected` application exists for `(job_id, candidate_id)`, callers must explicitly pass `allow_reapplication: true` to create a new application (`409` otherwise).
5. Every created application receives a unique `reference_number` (`APP-...`) and an initial `ApplicationStatusHistory` entry (`previous_status=null`, `new_status='received'`).

## Centralized Application Status State Machine

Enforced in `app/modules/applications/service.py` with `SELECT ... FOR UPDATE` row locking and `validate_application_transition()`:

| Current Status | Allowed Next Statuses | Notes |
|---|---|---|
| `received` | `under_review`, `withdrawn` | Initial stage after submission |
| `under_review` | `shortlisted`, `on_hold`, `rejected`, `withdrawn` | Screening & review stage |
| `shortlisted` | `on_hold`, `rejected`, `hired`, `withdrawn` | Ready for interviews / final selection |
| `on_hold` | `under_review`, `shortlisted`, `rejected`, `withdrawn` | Paused candidate progression |
| `rejected` | `under_review` *(reopen only)* | Requires `reopen=true`, `reason`, and `organization_admin`/`platform_admin` (`403` otherwise) |
| `withdrawn` | `under_review` *(reopen only)* | Requires `reopen=true`, `reason`, and `organization_admin`/`platform_admin` (`403` otherwise) |
| `hired` | *(terminal)* | Strictly terminal (`409 Conflict`) |

Every transition appends an immutable `ApplicationStatusHistory` row (`previous_status`, `new_status`, `changed_by_user_id`, `changed_at`, `reason`, `comment`, `is_reopen`) and emits an `application.status_changed` audit event.

## Team Assignments (`/assign-recruiter`, `/assign-hr`)

- Assignees must exist, have `UserStatus.ACTIVE`, hold an **active membership in the exact same `organization_id`**, and hold a qualifying organization role:
  - Recruiter assignment: `recruiter` or `organization_admin`
  - HR Manager assignment: `hr_manager` or `organization_admin`
- Cross-organization users and unqualified roles (e.g., `candidate` or assigning an `hr_manager`-only user as recruiter) are rejected with `400 BadRequest`.

## Internal Recruitment Notes (`app/modules/notes/`)

- Private internal notes can be attached to candidates (`POST /candidates/{id}/notes`) and/or applications (`POST /applications/{id}/notes`).
- Completely inaccessible to `candidate` role (`403 Forbidden`).
- Editing or soft-deleting a note is restricted to the **original author** or an **`organization_admin` / `platform_admin`** within that organization (`403 Forbidden` for other recruiters/HR users).
