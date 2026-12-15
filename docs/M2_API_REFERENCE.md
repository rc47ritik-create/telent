# Milestone 2 — API Reference

Base prefix: `/api/v1`

## Authentication & Session Endpoints (`/api/v1/auth`)

| Method & Path | Auth | Request / Headers | Success | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `POST /auth/register` | Public | `RegisterRequest` (no role/status fields) | `201` `RegisterResponse` | Normalizes email, assigns `candidate`, sends verification token. |
| `POST /auth/login` | Public | `LoginRequest`; optional `X-Client-Type: browser` | `200` `TokenPairResponse` | Sets `HttpOnly` refresh + CSRF cookies in browser mode; omits `refresh_token` from JSON. |
| `POST /auth/refresh` | Refresh token / Cookie + CSRF | `RefreshRequest` or refresh cookie + `X-CSRF-Token` | `200` `TokenPairResponse` | Atomic rotation; replay revokes full token family. |
| `POST /auth/logout` | Optional Bearer + Refresh / Cookie + CSRF | `LogoutRequest` or cookie + `X-CSRF-Token` | `200` `MessageResponse` | Revokes current session & clears browser cookies. |
| `POST /auth/logout-all` | Bearer (+ CSRF if cookie) | — | `200` `MessageResponse` | Revokes all caller sessions and increments `token_version`. |
| `POST /auth/verify-email` | Public | `VerifyEmailRequest` (`token`) | `200` `MessageResponse` | Activates `pending_verification` user via single-use token. |
| `POST /auth/resend-verification` | Public | `ResendVerificationRequest` (`email`) | `202` `MessageResponse` | Rate-limited, anti-enumeration; returns `503` if email provider fails. |
| `POST /auth/forgot-password` | Public | `ForgotPasswordRequest` (`email`) | `202` `MessageResponse` | Rate-limited, anti-enumeration; returns `503` if email provider fails. |
| `POST /auth/reset-password` | Public | `ResetPasswordRequest` (`token`, `new_password`) | `200` `MessageResponse` | Single-use token; updates password and revokes all sessions. |
| `POST /auth/change-password` | Bearer (+ CSRF if cookie) | `ChangePasswordRequest` | `200` `MessageResponse` | Verifies current password, updates hash, revokes sessions. |
| `GET /auth/me` | Bearer | — | `200` `MeResponse` | Returns user profile, platform roles, and per-org grants. |
| `GET /auth/sessions` | Bearer | — | `200` `SessionListResponse` | Lists active sessions (never exposes token hashes). |
| `DELETE /auth/sessions/{session_id}` | Bearer (+ CSRF if cookie) | — | `200` `MessageResponse` | Revokes caller's targeted session immediately. |

## Organizations & RBAC Endpoints (`/api/v1/organizations`)

| Method & Path | Required Permission / Role | Request | Success |
| :--- | :--- | :--- | :--- |
| `POST /organizations` | `platform_admin` | `OrganizationCreate` | `201` `OrganizationRead` |
| `GET /organizations/{org_id}` | `organization.read` | — | `200` `OrganizationRead` |
| `PATCH /organizations/{org_id}` | `organization.update` | `OrganizationUpdate` | `200` `OrganizationRead` |
| `GET /organizations/{org_id}/members` | `users.read` | — | `200` `list[OrganizationMemberRead]` |
| `POST /organizations/{org_id}/members` | `users.invite` | `MemberInviteRequest` | `201` `OrganizationMemberRead` |
| `PATCH /organizations/{org_id}/members/{user_id}` | `users.update` or `users.disable` | `MembershipStatusUpdate` | `200` `OrganizationMemberRead` |
| `GET /organizations/{org_id}/roles` | `roles.read` | — | `200` `list[RoleRead]` |
| `POST /organizations/{org_id}/role-assignments` | `roles.assign` | `RoleAssignmentCreate` | `201` `RoleAssignmentRead` |
| `DELETE /organizations/{org_id}/role-assignments/{assignment_id}` | `roles.assign` | — | `200` `MessageResponse` |

## Audit Log Endpoint (`/api/v1/audit-logs`)

| Method & Path | Scope & Permission | Query Params | Success |
| :--- | :--- | :--- | :--- |
| `GET /audit-logs` | `platform_admin` (global) or `audit.read` (when `organization_id` provided) | `organization_id`, `event_type`, `limit`, `offset` | `200` `AuditLogListResponse` |
