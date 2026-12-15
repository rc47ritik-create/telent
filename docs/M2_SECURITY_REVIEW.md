# Milestone 2 — Security Design Review

## 1. Access & Object-Level Authorization
- All organization, membership, role-assignment, and audit endpoints enforce server-side authentication (`require_authenticated_user`) and tenant-bound RBAC (`require_permission`, `require_platform_admin`).
- Direct object operations verify resource ownership (`revoke_own_session` restricts to `user_id == principal.user_id`; `revoke_role_assignment` checks `assignment.organization_id == org_id`).

## 2. Authentication & Session Controls
- **Passwords**: Argon2id hashing (`Type.ID`), 10–128 character bounds, 1024-byte UTF-8 ceiling, transparent cost upgrades, and constant-time verification.
- **JWT Verification**: Explicit single algorithm (`HS256`), key-ring `kid` validation, `iss`/`aud`/`exp`/`nbf`/`ver`/`sid` checks, rejecting `alg="none"` and unknown signing keys.
- **Immediate Revocation**: Logout, logout-all, single-session revocation, password change/reset, role revocation, and membership suspension immediately invalidate active access tokens via `users.token_version` and `auth_sessions.revoked_at` (backed by Redis denylist).
- **Refresh Rotation & Concurrency**: 384-bit opaque tokens stored exclusively as HMAC-SHA256 digests (`REFRESH_TOKEN_HMAC_SECRET`), locked via PostgreSQL `SELECT ... FOR UPDATE` during rotation. Presenting a previously rotated/revoked token revokes the entire `family_id`, bumps `token_version`, and writes an `auth.refresh_reuse_detected` audit log.

## 3. Anti-Escalation, Mass Assignment & Browser Protections
- Public `/auth/register` uses `ConfigDict(extra="forbid")` to reject `role`, `status`, or privilege flags and always assigns `candidate`.
- `organization_admin` users cannot assign `platform`-scoped roles or modify their own roles/memberships.
- Browser cookie mode (`X-Client-Type: browser`) places refresh tokens in `HttpOnly` cookies, omits them from JSON responses, and enforces double-submit `X-CSRF-Token` + `Origin` validation on state-changing cookie endpoints.

## 4. Abuse Prevention, Data Minimization & Production Fail-Closed Defaults
- **Rate Limiting & Lockout**: Composite-dimension Redis rate limiter (`email`, `ip_prefix:email`) with configurable outage behavior (`RATE_LIMIT_REDIS_OUTAGE_POLICY=fallback_memory|fail_closed`) combined with DB-backed `failed_login_attempts` / `locked_until` account lockout.
- **Data & Log Hygiene**: Raw passwords, refresh tokens, verification tokens, and reset tokens are never persisted unhashed or returned in list endpoints; IP addresses stored in `auth_sessions` / `audit_logs` are minimized to `/24` (IPv4) or `/48` (IPv6) prefixes; JSON logs redact sensitive keys.
- **Request Limits & Host Binding**: `RequestSizeLimitMiddleware` rejects oversized JSON payloads (`413`), and `TrustedHostMiddleware` validates `Host` headers against `TRUSTED_HOSTS`.
- **Production Configuration Guards**: `APP_ENV=production` rejects placeholder/weak secrets, `DEBUG=true`, wildcard `CORS_ORIGINS`, `EMAIL_PROVIDER=dev_capture`, missing `JWT_ACTIVE_KID`, and `COOKIE_SAMESITE=none` without `COOKIE_SECURE=true`.
