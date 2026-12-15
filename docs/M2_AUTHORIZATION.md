# Milestone 2 — Authorization Architecture

## Overview

Authorization is enforced strictly on the backend (`app/modules/authorization/`, `app/api/v1/auth_dependencies.py`). Client-supplied headers, roles, or organization fields in JWT claims are never trusted; every request resolves its authoritative `PrincipalContext` from PostgreSQL.

## Principal Resolution Flow

1. `require_authenticated_user` validates the Bearer JWT signature, `alg`, `kid`, `iss`, `aud`, `exp`, and `nbf`.
2. It fetches the `User` row from PostgreSQL, verifying the account exists, `status == "active"`, `locked_until` is unset/expired, and `user.token_version == claims.ver`.
3. If `claims.sid` is present, `SessionService.is_session_revoked()` checks Redis and `auth_sessions.revoked_at`.
4. `AuthorizationService.resolve_principal()` queries active `organization_memberships` (`membership_status = 'active'` and `organization.status = 'active'`), `user_role_assignments`, and `role_permissions` to build an immutable `PrincipalContext` with:
   - `platform_roles` and `platform_permissions`
   - Per-organization `OrganizationGrant` (`roles`, `permissions`, `membership_status`)

## Reusable FastAPI Dependencies

- `require_authenticated_user`: Authenticated active user with valid session and current `token_version`.
- `require_platform_admin`: Requires `platform_admin` platform role; logs `authz.platform_admin_denied` and returns `403` otherwise.
- `require_permission("resource.action")`: Resolves target `org_id` path parameter, verifies `principal.is_platform_admin or principal.has_org_permission(org_id, permission_key)`, logs `authz.permission_denied` on denial, and raises `403`.
- `require_role(...)`: Enforces explicit role membership either at platform or organization scope.

## Anti-Escalation & Self-Protection Controls

- **Public Registration Hardening**: `RegisterRequest` forbids extra fields (`ConfigDict(extra="forbid")`), always assigns the `candidate` role, and never creates staff/admin accounts.
- **Controlled Provisioning**: `platform_admin` accounts are created only via `scripts/bootstrap_platform_admin.py` or another `platform_admin`. Organization staff (`organization_admin`, `recruiter`, `hr_manager`) are provisioned within a single organization by authorized admins (`users.invite`).
- **Role Scope Guardrails**: Assigning a `platform`-scoped role via organization endpoints or by a non-`platform_admin` raises `403` and logs `authz.privilege_escalation_denied`.
- **Self-Modification Prevention**: Users cannot assign or revoke their own roles (`authz.self_role_assignment_denied`, `authz.self_role_revocation_denied`) and cannot modify or suspend their own organization membership (`authz.self_membership_mutation_denied`).
- **Immediate Effect on Revocation**: Updating a membership to `suspended`/`revoked` or revoking a role assignment increments `target_user.token_version` so stale access tokens fail immediately.
