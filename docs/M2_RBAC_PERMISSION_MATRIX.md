# Milestone 2 — RBAC Role & Permission Matrix

Seeded via Alembic migration `20261215_0002_create_m2_identity_rbac_audit_schema.py` and mirrored in `app/modules/authorization/constants.py`.

## System Roles

| Role | Scope | Description |
| :--- | :--- | :--- |
| `platform_admin` | `platform` | Platform-wide administration across organizations and global audit logs. |
| `organization_admin` | `organization` | Manages members, memberships, roles, and workflows within an authorized organization. |
| `recruiter` | `organization` | Executes job, candidate, and interview scheduling workflows within an organization. |
| `hr_manager` | `organization` | Reviews candidates, interviews, and exports hiring reports within an organization. |
| `candidate` | `platform` | Self-service access limited to own profile, applications, and interview sessions (zero org admin permissions). |

## Permission Matrix

| Permission Key | `platform_admin` | `organization_admin` (own org) | `recruiter` (own org) | `hr_manager` (own org) | `candidate` (self only) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `organization.read` | Yes | Yes | Yes | Yes | No |
| `organization.update` | Yes | Yes | No | No | No |
| `users.read` | Yes | Yes | Yes | Yes | No |
| `users.invite` | Yes | Yes | No | No | No |
| `users.update` | Yes | Yes | No | No | No |
| `users.disable` | Yes | Yes | No | No | No |
| `roles.read` | Yes | Yes | No | No | No |
| `roles.assign` | Yes | Yes | No | No | No |
| `jobs.read` | Yes | Yes | Yes | Yes | No |
| `jobs.create` | Yes | Yes | Yes | No | No |
| `jobs.update` | Yes | Yes | Yes | No | No |
| `candidates.read` | Yes | Yes | Yes | Yes | No |
| `candidates.create` | Yes | Yes | Yes | No | No |
| `candidates.update` | Yes | Yes | Yes | No | No |
| `interviews.read` | Yes | Yes | Yes | Yes | No |
| `interviews.schedule` | Yes | Yes | Yes | No | No |
| `reports.read` | Yes | Yes | Yes | Yes | No |
| `reports.export` | Yes | Yes | No | Yes | No |
| `audit.read` | Yes (Global + Org) | Yes (Own Org only) | No | No | No |
