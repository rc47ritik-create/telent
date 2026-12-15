"""Core authentication service: registration, login, rotation, replay, recovery."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.ids import generate_uuid
from app.core.config import Settings
from app.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    BadRequestError,
    ConflictError,
)
from app.modules.audit.service import AuditService
from app.modules.authentication.email import EmailProviderProtocol
from app.modules.authentication.passwords import PasswordService
from app.modules.authentication.rate_limiter import AuthRateLimiter
from app.modules.authentication.repository import AuthTokenRepository
from app.modules.authentication.schemas import RegisterRequest
from app.modules.authentication.tokens import TokenService
from app.modules.authorization.constants import SystemRole
from app.modules.authorization.repository import AuthorizationRepository
from app.modules.identity.models import User, UserStatus
from app.modules.identity.repository import IdentityRepository, normalize_email
from app.modules.sessions.repository import (
    SessionRepository,
    minimize_ip_address,
    summarize_user_agent,
)
from app.modules.sessions.service import SessionService


@dataclass(frozen=True, slots=True)
class AuthTokenBundle:
    """Internal result holding newly minted access + refresh tokens and user/session info."""

    access_token: str
    expires_in: int
    refresh_token: str
    session_id: UUID
    user: User


class AuthService:
    """Orchestrates authentication flows with atomic refresh rotation and audit trails."""

    def __init__(
        self,
        *,
        settings: Settings,
        password_service: PasswordService,
        token_service: TokenService,
        email_provider: EmailProviderProtocol,
        rate_limiter: AuthRateLimiter,
        session_service: SessionService,
        identity_repo: IdentityRepository | None = None,
        auth_token_repo: AuthTokenRepository | None = None,
        authz_repo: AuthorizationRepository | None = None,
        session_repo: SessionRepository | None = None,
        audit_service: AuditService | None = None,
    ) -> None:
        self._settings = settings
        self._passwords = password_service
        self._tokens = token_service
        self._email_provider = email_provider
        self._rate_limiter = rate_limiter
        self._session_service = session_service
        self._identity_repo = identity_repo or IdentityRepository()
        self._token_repo = auth_token_repo or AuthTokenRepository()
        self._authz_repo = authz_repo or AuthorizationRepository()
        self._session_repo = session_repo or SessionRepository()
        self._audit = audit_service or AuditService()

    async def register_candidate(
        self,
        db_session: AsyncSession,
        *,
        payload: RegisterRequest,
    ) -> tuple[User, bool]:
        """Self-register a candidate account (never accepts role/privilege fields)."""
        if not self._settings.ALLOW_CANDIDATE_SELF_REGISTRATION:
            raise AuthorizationError("Public candidate registration is disabled.")

        norm_email = normalize_email(str(payload.email))
        existing = await self._identity_repo.get_by_email(db_session, norm_email)
        if existing is not None:
            raise ConflictError("An account with this email already exists.")

        password_hash = self._passwords.hash_password(payload.password)
        verification_required = self._settings.REQUIRE_EMAIL_VERIFICATION
        initial_status = (
            UserStatus.PENDING_VERIFICATION.value
            if verification_required
            else UserStatus.ACTIVE.value
        )

        user = await self._identity_repo.create(
            db_session,
            email=norm_email,
            password_hash=password_hash,
            first_name=payload.first_name,
            last_name=payload.last_name,
            phone_number=payload.phone_number,
            status=initial_status,
        )
        if not verification_required:
            user.email_verified_at = datetime.now(tz=UTC)
            await db_session.flush()

        candidate_role = await self._authz_repo.get_system_role_by_name(
            db_session, SystemRole.CANDIDATE.value
        )
        if candidate_role is None:
            raise RuntimeError("Seeded 'candidate' role is missing; run Alembic migrations.")

        await self._authz_repo.create_assignment(
            db_session,
            user_id=user.id,
            role_id=candidate_role.id,
            organization_id=None,
            assigned_by=None,
        )

        if verification_required:
            raw_token = self._tokens.generate_opaque_token()
            token_hash = self._tokens.hash_opaque_token(raw_token)
            expires_at = datetime.now(tz=UTC) + timedelta(
                minutes=self._settings.EMAIL_VERIFICATION_TOKEN_EXPIRE_MINUTES
            )
            await self._token_repo.create_verification_token(
                db_session,
                user_id=user.id,
                token_hash=token_hash,
                expires_at=expires_at,
            )
            await self._email_provider.send_verification_email(to_email=user.email, token=raw_token)

        await self._audit.record_event(
            db_session,
            event_type="auth.registered",
            resource_type="user",
            resource_id=user.id,
            actor_user_id=user.id,
            metadata={"verification_required": verification_required},
        )
        await db_session.commit()
        return user, verification_required

    async def login(
        self,
        db_session: AsyncSession,
        *,
        email: str,
        password: str,
        client_ip: str | None,
        user_agent: str | None,
    ) -> AuthTokenBundle:
        """Authenticate credentials with rate limiting, lockout tracking, and session creation."""
        norm_email = normalize_email(email)
        ip_prefix = minimize_ip_address(client_ip) or "unknown"

        await self._rate_limiter.enforce(
            action="login",
            dimensions=[f"email:{norm_email}", f"ip_email:{ip_prefix}:{norm_email}"],
            limit=self._settings.LOGIN_RATE_LIMIT_MAX_ATTEMPTS,
            window_seconds=self._settings.LOGIN_RATE_LIMIT_WINDOW_SECONDS,
        )

        user = await self._identity_repo.get_by_email(db_session, norm_email)
        now = datetime.now(tz=UTC)

        if user is None:
            await self._audit.record_event(
                db_session,
                event_type="auth.login_failed",
                resource_type="user",
                metadata={"reason": "invalid_credentials"},
            )
            await db_session.commit()
            raise AuthenticationError("Invalid email or password.")

        if user.locked_until is not None and user.locked_until > now:
            await self._audit.record_event(
                db_session,
                event_type="auth.login_failed",
                resource_type="user",
                resource_id=user.id,
                actor_user_id=user.id,
                metadata={"reason": "account_locked"},
            )
            await db_session.commit()
            raise AuthenticationError("Invalid email or password.")

        if not self._passwords.verify_password(password, user.password_hash):
            user.failed_login_attempts += 1
            reason = "invalid_credentials"
            if user.failed_login_attempts >= self._settings.LOGIN_MAX_FAILED_ATTEMPTS:
                user.locked_until = now + timedelta(minutes=self._settings.LOGIN_LOCKOUT_MINUTES)
                reason = "account_locked_threshold_reached"
                await self._audit.record_event(
                    db_session,
                    event_type="auth.account_locked",
                    resource_type="user",
                    resource_id=user.id,
                    actor_user_id=user.id,
                    metadata={"failed_attempts": user.failed_login_attempts},
                )
            await self._audit.record_event(
                db_session,
                event_type="auth.login_failed",
                resource_type="user",
                resource_id=user.id,
                actor_user_id=user.id,
                metadata={"reason": reason},
            )
            await db_session.commit()
            raise AuthenticationError("Invalid email or password.")

        if (
            user.status == UserStatus.PENDING_VERIFICATION.value
            and self._settings.REQUIRE_EMAIL_VERIFICATION
        ):
            await self._audit.record_event(
                db_session,
                event_type="auth.login_failed",
                resource_type="user",
                resource_id=user.id,
                actor_user_id=user.id,
                metadata={"reason": "email_unverified"},
            )
            await db_session.commit()
            raise AuthenticationError("Email verification is required before signing in.")

        if user.status in {UserStatus.SUSPENDED.value, UserStatus.DISABLED.value}:
            await self._audit.record_event(
                db_session,
                event_type="auth.login_failed",
                resource_type="user",
                resource_id=user.id,
                actor_user_id=user.id,
                metadata={"reason": f"status_{user.status}"},
            )
            await db_session.commit()
            raise AuthenticationError("Account is not active.")

        if self._passwords.needs_rehash(user.password_hash):
            user.password_hash = self._passwords.hash_password(password)

        user.failed_login_attempts = 0
        user.locked_until = None
        user.last_login_at = now
        await db_session.flush()

        raw_refresh = self._tokens.generate_opaque_token()
        refresh_hash = self._tokens.hash_opaque_token(raw_refresh)
        refresh_expires = now + timedelta(days=self._settings.REFRESH_TOKEN_EXPIRE_DAYS)

        auth_session = await self._session_repo.create_session(
            db_session,
            user_id=user.id,
            token_hash=refresh_hash,
            family_id=generate_uuid(),
            expires_at=refresh_expires,
            ip_prefix=ip_prefix if ip_prefix != "unknown" else None,
            user_agent_summary=summarize_user_agent(user_agent),
        )
        access_token, expires_in = self._tokens.create_access_token(
            user_id=user.id,
            token_version=user.token_version,
            session_id=auth_session.id,
        )

        await self._audit.record_event(
            db_session,
            event_type="auth.login_succeeded",
            resource_type="auth_session",
            resource_id=auth_session.id,
            actor_user_id=user.id,
            metadata={"family_id": str(auth_session.family_id)},
        )
        await db_session.commit()
        return AuthTokenBundle(
            access_token=access_token,
            expires_in=expires_in,
            refresh_token=raw_refresh,
            session_id=auth_session.id,
            user=user,
        )

    async def refresh_tokens(
        self,
        db_session: AsyncSession,
        *,
        raw_refresh_token: str,
        client_ip: str | None,
        user_agent: str | None,
    ) -> AuthTokenBundle:
        """Atomically rotate refresh token; revoke entire token family on replay detection."""
        token_hash = self._tokens.hash_opaque_token(raw_refresh_token)
        existing = await self._session_repo.get_by_token_hash_for_update(db_session, token_hash)
        if existing is None:
            raise AuthenticationError("Invalid or expired refresh token.")

        now = datetime.now(tz=UTC)
        if existing.revoked_at is not None or existing.replaced_by_token_id is not None:
            # Refresh-token reuse / replay detected: revoke whole family + bump user token_version
            revoked_count = await self._session_repo.revoke_family(
                db_session, existing.family_id, reason="refresh_token_reuse"
            )
            user = await self._identity_repo.get_by_id(db_session, existing.user_id)
            if user is not None:
                user.token_version += 1
            await self._session_service.mark_session_revoked_in_cache(existing.id)
            await self._audit.record_event(
                db_session,
                event_type="auth.refresh_reuse_detected",
                resource_type="auth_session",
                resource_id=existing.id,
                actor_user_id=existing.user_id,
                metadata={
                    "family_id": str(existing.family_id),
                    "revoked_sessions": revoked_count,
                },
            )
            await db_session.commit()
            raise AuthenticationError("Refresh token reuse detected; session family revoked.")

        if existing.expires_at <= now:
            existing.revoked_at = now
            existing.revoked_reason = "expired"
            await db_session.commit()
            raise AuthenticationError("Refresh token has expired.")

        user = await self._identity_repo.get_by_id(db_session, existing.user_id)
        if user is None or user.status != UserStatus.ACTIVE.value:
            existing.revoked_at = now
            existing.revoked_reason = "account_inactive"
            await db_session.commit()
            raise AuthenticationError("Account is not active.")

        if user.locked_until is not None and user.locked_until > now:
            raise AuthenticationError("Account is temporarily locked.")

        new_raw_refresh = self._tokens.generate_opaque_token()
        new_hash = self._tokens.hash_opaque_token(new_raw_refresh)
        new_expires = now + timedelta(days=self._settings.REFRESH_TOKEN_EXPIRE_DAYS)

        new_session = await self._session_repo.create_session(
            db_session,
            user_id=user.id,
            token_hash=new_hash,
            family_id=existing.family_id,
            expires_at=new_expires,
            ip_prefix=minimize_ip_address(client_ip),
            user_agent_summary=summarize_user_agent(user_agent),
        )
        existing.replaced_by_token_id = new_session.id
        existing.revoked_at = now
        existing.revoked_reason = "rotated"
        await db_session.flush()
        await self._session_service.mark_session_revoked_in_cache(existing.id)

        access_token, expires_in = self._tokens.create_access_token(
            user_id=user.id,
            token_version=user.token_version,
            session_id=new_session.id,
        )
        await self._audit.record_event(
            db_session,
            event_type="auth.token_refreshed",
            resource_type="auth_session",
            resource_id=new_session.id,
            actor_user_id=user.id,
            metadata={"family_id": str(existing.family_id)},
        )
        await db_session.commit()
        return AuthTokenBundle(
            access_token=access_token,
            expires_in=expires_in,
            refresh_token=new_raw_refresh,
            session_id=new_session.id,
            user=user,
        )

    async def logout(
        self,
        db_session: AsyncSession,
        *,
        raw_refresh_token: str | None,
        actor_user_id: UUID | None,
        current_session_id: UUID | None,
    ) -> None:
        """Revoke the active refresh session and deny its session ID immediately."""
        target_session_id: UUID | None = None
        resolved_user_id = actor_user_id

        if raw_refresh_token:
            token_hash = self._tokens.hash_opaque_token(raw_refresh_token)
            record = await self._session_repo.get_by_token_hash_for_update(db_session, token_hash)
            if record is not None:
                if actor_user_id is not None and record.user_id != actor_user_id:
                    raise AuthorizationError("Cannot revoke another user's session.")
                if record.revoked_at is None:
                    record.revoked_at = datetime.now(tz=UTC)
                    record.revoked_reason = "logout"
                target_session_id = record.id
                resolved_user_id = record.user_id
        elif current_session_id is not None and actor_user_id is not None:
            record = await self._session_repo.revoke_single_for_user(
                db_session,
                session_id=current_session_id,
                user_id=actor_user_id,
                reason="logout",
            )
            if record is not None:
                target_session_id = record.id

        if target_session_id is not None:
            await self._session_service.mark_session_revoked_in_cache(target_session_id)
            await self._audit.record_event(
                db_session,
                event_type="auth.logout",
                resource_type="auth_session",
                resource_id=target_session_id,
                actor_user_id=resolved_user_id,
            )
        await db_session.commit()

    async def logout_all(
        self,
        db_session: AsyncSession,
        *,
        user: User,
        current_session_id: UUID | None,
    ) -> int:
        """Revoke all active sessions and bump token_version for immediate access invalidation."""
        revoked_count = await self._session_repo.revoke_all_for_user(
            db_session, user.id, reason="logout_all"
        )
        user.token_version += 1
        await db_session.flush()

        if current_session_id is not None:
            await self._session_service.mark_session_revoked_in_cache(current_session_id)

        await self._audit.record_event(
            db_session,
            event_type="auth.logout_all",
            resource_type="user",
            resource_id=user.id,
            actor_user_id=user.id,
            metadata={"revoked_sessions": revoked_count},
        )
        await db_session.commit()
        return revoked_count

    async def verify_email(self, db_session: AsyncSession, *, raw_token: str) -> None:
        """Verify email address via single-use hashed token."""
        token_hash = self._tokens.hash_opaque_token(raw_token)
        record = await self._token_repo.get_verification_token_for_update(db_session, token_hash)
        now = datetime.now(tz=UTC)
        if record is None or record.used_at is not None or record.expires_at <= now:
            raise BadRequestError("Verification token is invalid or expired.")

        user = await self._identity_repo.get_by_id(db_session, record.user_id)
        if user is None:
            raise BadRequestError("Verification token is invalid or expired.")

        record.used_at = now
        user.email_verified_at = now
        if user.status == UserStatus.PENDING_VERIFICATION.value:
            user.status = UserStatus.ACTIVE.value
        await db_session.flush()

        await self._audit.record_event(
            db_session,
            event_type="auth.email_verified",
            resource_type="user",
            resource_id=user.id,
            actor_user_id=user.id,
        )
        await db_session.commit()

    async def resend_verification(
        self,
        db_session: AsyncSession,
        *,
        email: str,
        client_ip: str | None,
    ) -> None:
        """Rate-limited verification email resend without revealing account existence."""
        norm_email = normalize_email(email)
        ip_prefix = minimize_ip_address(client_ip) or "unknown"
        await self._rate_limiter.enforce(
            action="resend_verification",
            dimensions=[f"email:{norm_email}", f"ip_email:{ip_prefix}:{norm_email}"],
            limit=self._settings.RECOVERY_RATE_LIMIT_MAX_ATTEMPTS,
            window_seconds=self._settings.RECOVERY_RATE_LIMIT_WINDOW_SECONDS,
        )

        user = await self._identity_repo.get_by_email(db_session, norm_email)
        if user is None or user.status != UserStatus.PENDING_VERIFICATION.value:
            return

        await self._token_repo.invalidate_unused_verification_tokens(db_session, user.id)
        raw_token = self._tokens.generate_opaque_token()
        token_hash = self._tokens.hash_opaque_token(raw_token)
        expires_at = datetime.now(tz=UTC) + timedelta(
            minutes=self._settings.EMAIL_VERIFICATION_TOKEN_EXPIRE_MINUTES
        )
        await self._token_repo.create_verification_token(
            db_session,
            user_id=user.id,
            token_hash=token_hash,
            expires_at=expires_at,
        )
        await self._email_provider.send_verification_email(to_email=user.email, token=raw_token)
        await self._audit.record_event(
            db_session,
            event_type="auth.verification_resent",
            resource_type="user",
            resource_id=user.id,
            actor_user_id=user.id,
        )
        await db_session.commit()

    async def forgot_password(
        self,
        db_session: AsyncSession,
        *,
        email: str,
        client_ip: str | None,
    ) -> None:
        """Initiate password reset safely without account enumeration or false delivery claims."""
        norm_email = normalize_email(email)
        ip_prefix = minimize_ip_address(client_ip) or "unknown"
        await self._rate_limiter.enforce(
            action="forgot_password",
            dimensions=[f"email:{norm_email}", f"ip_email:{ip_prefix}:{norm_email}"],
            limit=self._settings.RECOVERY_RATE_LIMIT_MAX_ATTEMPTS,
            window_seconds=self._settings.RECOVERY_RATE_LIMIT_WINDOW_SECONDS,
        )

        user = await self._identity_repo.get_by_email(db_session, norm_email)
        if user is None or user.status == UserStatus.DISABLED.value:
            return

        await self._token_repo.invalidate_unused_reset_tokens(db_session, user.id)
        raw_token = self._tokens.generate_opaque_token()
        token_hash = self._tokens.hash_opaque_token(raw_token)
        expires_at = datetime.now(tz=UTC) + timedelta(
            minutes=self._settings.PASSWORD_RESET_TOKEN_EXPIRE_MINUTES
        )
        await self._token_repo.create_reset_token(
            db_session,
            user_id=user.id,
            token_hash=token_hash,
            expires_at=expires_at,
        )
        # If provider fails, EmailDeliveryError (503) propagates; never claim delivery succeeded.
        await self._email_provider.send_password_reset_email(to_email=user.email, token=raw_token)
        await self._audit.record_event(
            db_session,
            event_type="auth.password_reset_requested",
            resource_type="user",
            resource_id=user.id,
            actor_user_id=user.id,
        )
        await db_session.commit()

    async def reset_password(
        self,
        db_session: AsyncSession,
        *,
        raw_token: str,
        new_password: str,
    ) -> None:
        """Consume one-time reset token, rotate password, and revoke all active sessions."""
        token_hash = self._tokens.hash_opaque_token(raw_token)
        record = await self._token_repo.get_reset_token_for_update(db_session, token_hash)
        now = datetime.now(tz=UTC)
        if record is None or record.used_at is not None or record.expires_at <= now:
            raise BadRequestError("Password reset token is invalid or expired.")

        user = await self._identity_repo.get_by_id(db_session, record.user_id)
        if user is None or user.status == UserStatus.DISABLED.value:
            raise BadRequestError("Password reset token is invalid or expired.")

        new_hash = self._passwords.hash_password(new_password)
        record.used_at = now
        user.password_hash = new_hash
        user.password_changed_at = now
        user.failed_login_attempts = 0
        user.locked_until = None
        user.token_version += 1
        await self._session_repo.revoke_all_for_user(db_session, user.id, reason="password_reset")
        await db_session.flush()

        await self._audit.record_event(
            db_session,
            event_type="auth.password_reset_completed",
            resource_type="user",
            resource_id=user.id,
            actor_user_id=user.id,
        )
        await db_session.commit()

    async def change_password(
        self,
        db_session: AsyncSession,
        *,
        user: User,
        current_password: str,
        new_password: str,
        current_session_id: UUID | None,
    ) -> None:
        """Verify current password, set new Argon2id hash, and revoke all existing sessions."""
        if not self._passwords.verify_password(current_password, user.password_hash):
            await self._audit.record_event(
                db_session,
                event_type="auth.password_change_failed",
                resource_type="user",
                resource_id=user.id,
                actor_user_id=user.id,
                metadata={"reason": "incorrect_current_password"},
            )
            await db_session.commit()
            raise AuthenticationError("Current password is incorrect.")

        new_hash = self._passwords.hash_password(new_password)
        now = datetime.now(tz=UTC)
        user.password_hash = new_hash
        user.password_changed_at = now
        user.token_version += 1
        revoked_count = await self._session_repo.revoke_all_for_user(
            db_session, user.id, reason="password_changed"
        )
        await db_session.flush()
        if current_session_id is not None:
            await self._session_service.mark_session_revoked_in_cache(current_session_id)

        await self._audit.record_event(
            db_session,
            event_type="auth.password_changed",
            resource_type="user",
            resource_id=user.id,
            actor_user_id=user.id,
            metadata={"revoked_sessions": revoked_count},
        )
        await db_session.commit()
