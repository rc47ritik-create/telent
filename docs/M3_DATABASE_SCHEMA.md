# Milestone 3 — Database Schema & Migration Reference

Migration: `alembic/versions/20261215_0003_create_m3_jobs_candidates_applications_notes.py` (revises `20261215_0002`).

## Tables Created

1. **`jobs`**
   - PK: `id` (`UUID`)
   - FK: `organization_id -> organizations.id (ON DELETE CASCADE)`, `created_by_user_id -> users.id (SET NULL)`, `updated_by_user_id -> users.id (SET NULL)`
   - Unique: `uq_jobs_org_job_code (organization_id, job_code)`
   - Check constraints: `valid_job_status`, `valid_job_employment_type`, `valid_job_work_arrangement`, `valid_job_priority`, `non_negative_min_exp`, `valid_experience_range`, `positive_openings_count`, `non_negative_salary_min`, `valid_salary_range`
   - Indexes: `ix_jobs_org_status_created`, `ix_jobs_org_dept_status`, `ix_jobs_org_category_status`, plus column indexes on `organization_id`, `title`, `department`, `category`, `employment_type`, `location`, `application_deadline`, `status`.

2. **`job_requirements`**
   - PK: `id` (`UUID`)
   - FK: `organization_id -> organizations.id (CASCADE)`, `job_id -> jobs.id (CASCADE)`
   - Unique: `uq_job_req_job_cat_name (job_id, category, name)`
   - Check constraints: `valid_requirement_category`, `valid_requirement_level`, `valid_requirement_importance`, `non_negative_req_min_years`, `valid_req_weight`
   - Indexes: `ix_job_requirements_org_job_cat`.

3. **`candidates`**
   - PK: `id` (`UUID`)
   - FK: `organization_id -> organizations.id (CASCADE)`, `created_by_user_id -> users.id (SET NULL)`
   - Partial Unique Index: `uq_candidates_org_email_active` on `(organization_id, lower(email)) WHERE deleted_at IS NULL AND anonymized_at IS NULL`
   - Check constraints: `candidate_email_normalized`, `valid_candidate_source`, `valid_candidate_profile_status`, `non_negative_candidate_exp`
   - Indexes: `ix_candidates_org_phone`, `ix_candidates_org_status_created`, `ix_candidates_org_name`.

4. **`applications`**
   - PK: `id` (`UUID`)
   - FK: `organization_id -> organizations.id (CASCADE)`, `job_id -> jobs.id (RESTRICT)`, `candidate_id -> candidates.id (RESTRICT)`, `assigned_recruiter_id -> users.id (SET NULL)`, `assigned_hr_id -> users.id (SET NULL)`, `created_by_user_id -> users.id (SET NULL)`
   - Unique: `uq_applications_org_ref (organization_id, reference_number)`
   - Partial Unique Index: `uq_applications_active_job_candidate` on `(organization_id, job_id, candidate_id) WHERE status NOT IN ('withdrawn', 'rejected')`
   - Check constraints: `valid_application_status`, `valid_application_source`
   - Indexes: `ix_applications_org_job_status`, `ix_applications_org_candidate`, `ix_applications_org_recruiter`, `ix_applications_org_hr`.

5. **`application_status_history`**
   - PK: `id` (`UUID`)
   - FK: `organization_id -> organizations.id (CASCADE)`, `application_id -> applications.id (CASCADE)`, `changed_by_user_id -> users.id (SET NULL)`
   - Index: `ix_app_history_org_app_changed`.

6. **`recruitment_notes`**
   - PK: `id` (`UUID`)
   - FK: `organization_id -> organizations.id (CASCADE)`, `candidate_id -> candidates.id (CASCADE)`, `application_id -> applications.id (CASCADE)`, `author_user_id -> users.id (SET NULL)`
   - Check constraint: `note_has_target` (`candidate_id IS NOT NULL OR application_id IS NOT NULL`)
   - Indexes: `ix_notes_org_candidate_created`, `ix_notes_org_app_created`.

## Migration Seed Idempotency & Clean Rollback

- `upgrade()` creates all 6 tables/constraints/indexes and idempotently inserts the 17 new M3 permissions and maps them to system roles (`platform_admin`, `organization_admin`, `recruiter`, `hr_manager`).
- `downgrade()` removes the 17 M3 permissions (cascading `role_permissions`) and drops the 6 M3 tables in reverse FK order cleanly back to M2 (`20261215_0002`, 19 permissions).
