"""Session management service with Redis fast-path denylist + DB authority."""

from __future__ import annotations

import logging
from uuid import UUID

from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import ResourceNotFoundError
from app.integrations.redis.client import RedisManager
from app.modules.audit.service import AuditService
from app.modules.sessions.models import AuthSession
from app.modules.sessions.repository import SessionRepository

logger = logging.getLogger("app.sessions")


class SessionService:
    """Manages active session listing, single-session revocation, and denylist propagation."""

    def __init__(
        self,
        *,
        settings: Settings,
        redis_manager: RedisManager,
        repo: SessionRepository | None = None,
        audit_service: AuditService | None = None,
    ) -> None:
        self._settings = settings
        self._redis = redis_manager
        self._repo = repo or SessionRepository()
        self._audit = audit_service or AuditService()

    async def mark_session_revoked_in_cache(self, session_id: UUID) -> None:
        """Record revoked session ID in Redis for fast access-token rejection."""
        key = f"{self._settings.REDIS_KEY_PREFIX}:revoked_sid:{session_id}"
        ttl = self._settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60 + 60
        try:
            await self._redis.client.set(key, "1", ex=ttl)
        except (RedisError, OSError, RuntimeError) as exc:
            # DB auth_sessions.revoked_at remains authoritative even when Redis is offline.
            logger.warning(
                "session.denylist.redis_unavailable",
                extra={"error_type": type(exc).__name__},
            )

    async def is_session_revoked(self, db_session: AsyncSession, session_id: UUID) -> bool:
        """Check Redis denylist and authoritative PostgreSQL session revocation state."""
        key = f"{self._settings.REDIS_KEY_PREFIX}:revoked_sid:{session_id}"
        try:
            if await self._redis.client.exists(key):
                return True
        except (RedisError, OSError, RuntimeError):
            pass

        record = await self._repo.get_by_id(db_session, session_id)
        return record is None or record.revoked_at is not None

    async def list_user_sessions(
        self, db_session: AsyncSession, *, user_id: UUID
    ) -> list[AuthSession]:
        """List active non-revoked sessions owned by the caller."""
        return await self._repo.list_for_user(db_session, user_id, include_revoked=False)

    async def revoke_own_session(
        self,
        db_session: AsyncSession,
        *,
        user_id: UUID,
        target_session_id: UUID,
    ) -> AuthSession:
        """Revoke one session belonging strictly to the authenticated user."""
        record = await self._repo.revoke_single_for_user(
            db_session,
            session_id=target_session_id,
            user_id=user_id,
            reason="user_revoked_session",
        )
        if record is None:
            raise ResourceNotFoundError("Session not found.")

        await self.mark_session_revoked_in_cache(record.id)
        await self._audit.record_event(
            db_session,
            event_type="auth.session_revoked",
            resource_type="auth_session",
            resource_id=record.id,
            actor_user_id=user_id,
            metadata={"family_id": str(record.family_id)},
        )
        return record
