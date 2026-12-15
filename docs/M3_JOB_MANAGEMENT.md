# Milestone 3 — Job Management Architecture & Workflow

## Overview

The `app/modules/jobs/` module manages tenant-scoped job requisitions, structured role requirements (`job_requirements`), centralized job lifecycle transitions, server-side search/filter/sort/pagination, and job-level application pipeline reporting (coordinated via `RecruitmentStatisticsService`).

## Domain Model (`jobs` & `job_requirements`)

- **`jobs`**: Scoped to `organization_id` (`FK -> organizations.id ON DELETE CASCADE`) with unique `(organization_id, job_code)`. Captures `title`, `department`, `category`, `description`, `responsibilities`, JSONB arrays (`required_skills`, `preferred_skills`, `required_qualifications`, `preferred_qualifications`), experience range (`min_experience_years <= max_experience_years`), `employment_type`, `work_arrangement`, `location`, `openings_count >= 1`, salary band (`salary_min <= salary_max`, `salary_currency`), `application_deadline`, `priority`, `status`, timestamps (`published_at`, `closed_at`, `archived_at`), and actor attribution (`created_by_user_id`, `updated_by_user_id`).
- **`job_requirements`**: Structured competency entries (`technical_skill`, `soft_skill`, `education`, `certification`, `experience`, `tool_technology`, `additional`) with `requirement_level` (`required` | `preferred`), `importance` (`must_have` | `high` | `medium` | `low`), `min_years`, `weight` (0–100), and `display_order`, laying the foundation for M5 RAG knowledge bases and M6 semantic matching.

## Centralized Job Status State Machine

Transitions are enforced in `app/modules/jobs/service.py` using `SELECT ... FOR UPDATE` row locking and `validate_job_status_transition()`:

| Current Status | Allowed Target Statuses | Side Effects & Audit Events |
|---|---|---|
| `draft` | `open`, `archived` | `job.published` (sets `published_at`) / `job.archived` (sets `archived_at`) |
| `open` | `paused`, `closed` | `job.paused` / `job.closed` (sets `closed_at`) |
| `paused` | `open`, `closed`, `archived` | `job.reopened` / `job.closed` / `job.archived` |
| `closed` | `open`, `archived` | `job.reopened` (clears `closed_at`) / `job.archived` |
| `archived` | *(terminal)* | Rejects edits, requirement updates, and transitions (`409 Conflict`) |

## Search, Filtering, Sorting & Pagination

`GET /api/v1/jobs` supports:
- `search` (case-insensitive escaped `ILIKE` across `title`, `job_code`, `department`, `category`, `location`, `description`)
- Exact/bounded filters: `department`, `category`, `status`, `include_archived` (default `false` — archived jobs are hidden unless `include_archived=true` or `status=archived`), `employment_type`, `work_arrangement`, `location`, `priority`, `min_experience_lte`, `max_experience_gte`, `created_from`/`created_to`, `deadline_from`/`deadline_to`
- Whitelisted `sort_by` (`created_at`, `updated_at`, `title`, `priority`, `application_deadline`, `openings_count`, `status`) and `sort_order` (`asc` | `desc`)
- Bounded offset pagination (`limit` 1–100, `offset` >= 0) returning `PageMeta`.
