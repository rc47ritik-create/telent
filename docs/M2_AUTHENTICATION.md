# Milestone 2 — Authentication Architecture

## Overview

Milestone 2 implements stateful, revocable enterprise authentication integrated into the Milestone 1 modular monolith (`app/modules/authentication/`, `app/modules/sessions/`, `app/modules/identity/`).

## Credential Security (Argon2id)

- **Algorithm**: Argon2id (`argon2-cffi`, `Type.ID`) with configurable memory (`PASSWORD_ARGON2_MEMORY_COST_KIB=65536`), time (`PASSWORD_ARGON2_TIME_COST=3`), and parallelism (`PASSWORD_ARGON2_PARALLELISM=1`).
- **Length & DoS Protection**: Enforces `PASSWORD_MIN_LENGTH` (default 10), `PASSWORD_MAX_LENGTH` (default 128), a 1024-byte UTF-8 ceiling, non-blank check, and >= 4 distinct characters without arbitrary special-character composition rules.
- **Transparent Rehashing**: `PasswordService.needs_rehash()` upgrades older parameter hashes on successful login.

## Dual-Token Lifecycle (Access JWT + Opaque Refresh)

### Access Tokens (Short-Lived JWT)

- **Default TTL**: 15 minutes (`ACCESS_TOKEN_EXPIRE_MINUTES=15`).
- **Algorithm & Key Rotation**: Explicit single-algorithm enforcement (`JWT_ALGORITHM=HS256` by default) with key ring (`JWT_SIGNING_KEYS` JSON mapping `kid -> secret`) and active signing `JWT_ACTIVE_KID`. Unsigned (`alg="none"`) or mismatched algorithms and unknown `kid` headers are rejected.
- **Required Claims**: `sub`, `jti`, `ver` (`users.token_version`), `sid` (`auth_sessions.id`), `iat`, `nbf`, `exp`, `iss`, `aud`.
- **Immediate Revocation**: Every authenticated request checks `user.token_version == claims.ver`, active user status, and `SessionService.is_session_revoked(db_session, claims.sid)` (Redis fast-path denylist backed by authoritative PostgreSQL `auth_sessions.revoked_at`).

### Refresh Tokens (Opaque, Hashed, Rotated, Replay-Protected)

- **Generation & Storage**: 384-bit CSPRNG URL-safe token (`secrets.token_urlsafe(48)`). Only its HMAC-SHA256 hex digest (`REFRESH_TOKEN_HMAC_SECRET`) is stored in `auth_sessions.token_hash`.
- **Atomic Rotation**: `POST /api/v1/auth/refresh` locks the session row with `SELECT ... FOR UPDATE`, rotates into a new `AuthSession` sharing the same `family_id`, links `replaced_by_token_id`, and marks the previous row `revoked_reason="rotated"`.
- **Replay Detection**: Presenting an already-rotated or revoked refresh token immediately revokes all sessions in `family_id`, increments `users.token_version`, caches revocation in Redis, and appends an `auth.refresh_reuse_detected` audit log.

## Browser Cookie + CSRF vs Non-Browser Bearer Clients

- **Non-Browser API Clients** (default): Refresh token is returned in JSON (`TokenPairResponse.refresh_token`) and sent in request bodies to `/refresh` and `/logout`.
- **Browser Clients** (`X-Client-Type: browser`): Refresh token is stored in an `HttpOnly`, `SameSite=Lax` (configurable) cookie scoped to `/api/v1/auth` (`tp_refresh_token`) and omitted from the JSON body. A companion CSRF cookie (`tp_csrf_token`) is issued; state-changing endpoints enforce double-submit `X-CSRF-Token` comparison and `Origin` matching against `CORS_ORIGINS`.

## Verification, Recovery & Account Protection

- **Registration**: `POST /api/v1/auth/register` creates `candidate` accounts only (`ConfigDict(extra="forbid")` rejects `role`, `status`, or admin flags), normalizes email to trimmed lowercase, and issues single-use HMAC-SHA256 `email_verification_tokens`.
- **Email Delivery Adapter**: `EmailProviderProtocol` uses `DevCaptureEmailProvider` in `development`/`test` (explicitly forbidden in `production`) and fails honestly with HTTP `503` via `DisabledEmailProvider` when no mail transport is configured.
- **Brute-Force & Rate Limiting**: Redis-backed sliding/window rate limiter (`AuthRateLimiter`) evaluates composite dimensions (`email` and `ip_prefix:email`) with configurable outage behavior (`RATE_LIMIT_REDIS_OUTAGE_POLICY`: `fallback_memory` or `fail_closed`), paired with PostgreSQL `failed_login_attempts` / `locked_until` account lockout.
