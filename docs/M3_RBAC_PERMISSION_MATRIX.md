# Milestone 3 — RBAC Permission Matrix

Milestone 3 extends Milestone 2's database-backed RBAC (`roles`, `permissions`, `role_permissions`, `user_role_assignments`) with 17 new granular M3 permissions (36 total permissions across 5 system roles).

## Full M3 Permission Matrix

| Permission Key | `platform_admin` | `organization_admin` | `recruiter` | `hr_manager` | `candidate` |
|---|:---:|:---:|:---:|:---:|:---:|
| `jobs.read` | Yes | Yes | Yes | Yes | No |
| `jobs.create` | Yes | Yes | Yes | No | No |
| `jobs.update` | Yes | Yes | Yes | No | No |
| `jobs.publish` | Yes | Yes | Yes | No | No |
| `jobs.pause` | Yes | Yes | Yes | No | No |
| `jobs.close` | Yes | Yes | Yes | No | No |
| `jobs.archive` | Yes | Yes | **No** | No | No |
| `jobs.manage_requirements` | Yes | Yes | Yes | No | No |
| `jobs.view_statistics` | Yes | Yes | Yes | Yes | No |
| `candidates.read` | Yes | Yes | Yes | Yes | No |
| `candidates.create` | Yes | Yes | Yes | No | No |
| `candidates.update` | Yes | Yes | Yes | No | No |
| `candidates.delete` | Yes | Yes | **No** | No | No |
| `candidates.view_history` | Yes | Yes | Yes | Yes | No |
| `candidates.manage_notes` | Yes | Yes | Yes | Yes | No |
| `applications.create` | Yes | Yes | Yes | No | No |
| `applications.read` | Yes | Yes | Yes | Yes | No |
| `applications.update` | Yes | Yes | Yes | No | No |
| `applications.change_status` | Yes | Yes | Yes | Yes | No |
| `applications.assign_recruiter` | Yes | Yes | Yes | No | No |
| `applications.assign_hr` | Yes | Yes | Yes | Yes | No |
| `applications.view_history` | Yes | Yes | Yes | Yes | No |
| `applications.manage_notes` | Yes | Yes | Yes | Yes | No |

## Secondary Workflow & Ownership Guards

In addition to endpoint permission checks via `require_org_permission(...)`:
1. **Application Reopen (`rejected`/`withdrawn` -> `under_review`)**: Requires `reopen=true` AND `organization_admin` or `platform_admin` (`403` for `recruiter` / `hr_manager`).
2. **Recruitment Note Edit/Delete**: Requires either `note.author_user_id == actor.user_id` OR `organization_admin` / `platform_admin` (`403` for other internal staff).
3. **Multi-Org Tenant Resolution (`TenantContext`)**: Single-membership users resolve automatically unless `X-Organization-ID` is provided; multi-membership users must supply `X-Organization-ID` (`400` if omitted); unauthorized org headers fail with `403` and record `authz.tenant_spoofing_denied`.
