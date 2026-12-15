# Milestone 3 — Candidate Management, Duplicate Detection & Anonymization

## Overview

The `app/modules/candidates/` module manages reusable, organization-scoped talent-pool profiles independent of individual job applications (`candidates` table). A single candidate profile can be associated with multiple job applications across the organization.

## Data Normalization & Validation

- **Email Normalization**: All emails are validated with `EmailStr`, stripped, and lowercased (`normalize_candidate_email()`), backed by PostgreSQL constraint `email = lower(btrim(email))` and partial unique index `uq_candidates_org_email_active`.
- **Phone Normalization**: `normalize_phone_number()` validates 7–15 digits and allowed formatting characters, producing `phone_number` (display) and `normalized_phone` (canonical `+digits` or `digits`), rejecting malformed phone numbers (`422`).
- **URL Safety**: `portfolio_url`, `linkedin_url`, and `github_url` must use `http://` or `https://` with a valid host (`javascript:` / `data:` rejected).
- **Non-Discriminatory Design**: No protected demographic attributes (race, gender, age, DOB, religion, national origin) are stored.

## Same-Organization Duplicate Detection

1. **Exact Email Uniqueness (`409 Conflict`)**: Active non-deleted, non-anonymized candidates cannot share the same normalized email within the same organization. Different organizations may independently store candidates with the same email.
2. **Phone Duplicate Signal**: Creating or updating a candidate with a `normalized_phone` matching an existing active candidate in the same organization surfaces `potential_phone_duplicate: true` on the response and in the audit log without leaking cross-organization records.
3. **Authorized Duplicate Review (`GET /api/v1/candidates/duplicates`)**: Allows authorized recruiters/HR managers to inspect exact email and phone matches strictly within their active organization before creating profiles.

## Soft Deletion vs. Controlled Anonymization

Triggered by `DELETE /api/v1/candidates/{candidate_id}` (requires `candidates.delete`):

- **Zero Applications (`app_count == 0`)**: Performs **soft deletion** (`deleted_at = now`, `profile_status = 'archived'`). Emits `candidate.deleted` audit event. The partial unique index allows the same email to be newly created later if needed.
- **One or More Applications (`app_count >= 1`)**: Performs **controlled anonymization** (`deleted_at = now`, `anonymized_at = now`, `profile_status = 'anonymized'`). Scrubs PII (`first_name = "Anonymized"`, `last_name = "Candidate"`, `email = "anonymized-<id>@anonymized.invalid"`, clears phone, location, employer, headline, and profile URLs) while retaining the candidate row ID, non-PII skills/experience summary, and all historical applications and `application_status_history` timelines. Emits `candidate.anonymized` audit event.
