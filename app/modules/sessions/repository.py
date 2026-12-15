"""Session repository for hashed refresh tokens, locking, and revocation."""

from __future__ import annotations

import ipaddress
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.sessions.models import AuthSession


def minimize_ip_address(raw_ip: str | None) -> str | None:
    """Truncate IP addresses to network prefixes to minimize stored PII."""
    if not raw_ip:
        return None
    candidate = raw_ip.strip()
    try:
        addr = ipaddress.ip_address(candidate)
    except ValueError:
        return None
    if isinstance(addr, ipaddress.IPv4Address):
        net4 = ipaddress.ip_network(f"{addr}/24", strict=False)
        return str(net4)
    net6 = ipaddress.ip_network(f"{addr}/48", strict=False)
    return str(net6)


def summarize_user_agent(raw_ua: str | None) -> str | None:
    """Truncate and normalize User-Agent metadata safely."""
    if not raw_ua:
        return None
    cleaned = " ".join(raw_ua.strip().split())
    if not cleaned:
        return None
    return cleaned[:120]


class SessionRepository:
    """Persistence operations for AuthSession records."""

    async def create_session(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        token_hash: str,
        family_id: UUID,
        expires_at: datetime,
        ip_prefix: str | None,
        user_agent_summary: str | None,
    ) -> AuthSession:
        record = AuthSession(
            user_id=user_id,
            token_hash=token_hash,
            family_id=family_id,
            expires_at=expires_at,
            ip_prefix=ip_prefix,
            user_agent_summary=user_agent_summary,
        )
        session.add(record)
        await session.flush()
        return record

    async def get_by_id(self, session: AsyncSession, session_id: UUID) -> AuthSession | None:
        stmt = select(AuthSession).where(AuthSession.id == session_id)
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_by_token_hash_for_update(
        self, session: AsyncSession, token_hash: str
    ) -> AuthSession | None:
        stmt = select(AuthSession).where(AuthSession.token_hash == token_hash).with_for_update()
        return (await session.execute(stmt)).scalar_one_or_none()

    async def list_for_user(
        self, session: AsyncSession, user_id: UUID, *, include_revoked: bool = False
    ) -> list[AuthSession]:
        filters = [AuthSession.user_id == user_id]
        if not include_revoked:
            filters.append(AuthSession.revoked_at.is_(None))
            filters.append(AuthSession.expires_at > datetime.now(tz=UTC))
        stmt = select(AuthSession).where(*filters).order_by(AuthSession.created_at.desc())
        return list((await session.execute(stmt)).scalars().all())

    async def revoke_family(self, session: AsyncSession, family_id: UUID, *, reason: str) -> int:
        now = datetime.now(tz=UTC)
        stmt = (
            update(AuthSession)
            .where(AuthSession.family_id == family_id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=now, revoked_reason=reason)
        )
        result = await session.execute(stmt)
        return int(result.rowcount or 0)

    async def revoke_all_for_user(
        self, session: AsyncSession, user_id: UUID, *, reason: str
    ) -> int:
        now = datetime.now(tz=UTC)
        stmt = (
            update(AuthSession)
            .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=now, revoked_reason=reason)
        )
        result = await session.execute(stmt)
        return int(result.rowcount or 0)

    async def revoke_single_for_user(
        self,
        session: AsyncSession,
        *,
        session_id: UUID,
        user_id: UUID,
        reason: str,
    ) -> AuthSession | None:
        stmt = select(AuthSession).where(
            AuthSession.id == session_id,
            AuthSession.user_id == user_id,
        )
        record = (await session.execute(stmt)).scalar_one_or_none()
        if record is None:
            return None
        if record.revoked_at is None:
            record.revoked_at = datetime.now(tz=UTC)
            record.revoked_reason = reason
            await session.flush()
        return record
