# Milestone 2 — Multi-Tenancy & Tenant Isolation

## Tenancy Model

Every tenant-scoped entity (`organization_memberships`, `user_role_assignments`, custom `roles`, and tenant `audit_logs`) binds explicitly to `organization_id` (`organizations.id`).

## Isolation Guarantees

1. **Per-Organization Membership & Role Scoping**:
   - A user may belong to multiple organizations through `organization_memberships` and hold distinct roles in each via `user_role_assignments (user_id, role_id, organization_id)`.
   - `AuthorizationService.resolve_principal()` computes `OrganizationGrant` strictly per `organization_id` and ignores assignments for organizations where the user does not hold an `active` membership or where the organization itself is inactive.
   - Holding `organization_admin` in Organization A grants zero permissions in Organization B.

2. **Server-Side Tenant Path Binding**:
   - Organization routes (`/api/v1/organizations/{org_id}/...`) authorize via `require_permission(...)` using the `org_id` path parameter evaluated against `principal.memberships[org_id]`.
   - Client bodies cannot inject or override `organization_id` across tenant boundaries (`RoleAssignmentCreate` has `extra="forbid"` and binds `organization_id=org_id` from the verified route).

3. **Cross-Tenant IDOR Protection**:
   - `AuthorizationService.revoke_role_assignment()` verifies `assignment.organization_id == organization_id`, returning `404 ResourceNotFoundError` if an assignment UUID belonging to Organization B is targeted under Organization A's URL.
   - `OrganizationService.list_members()` queries `organization_memberships` filtered by `organization_id`.

4. **Tenant-Scoped Audit Visibility**:
   - `GET /api/v1/audit-logs` without `organization_id` requires `platform_admin`.
   - `GET /api/v1/audit-logs?organization_id={org_id}` requires either `platform_admin` or `audit.read` permission in that specific `org_id`.
