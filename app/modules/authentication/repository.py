"""Authentication token repository for email verification and password reset."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.authentication.models import EmailVerificationToken, PasswordResetToken


class AuthTokenRepository:
    """Persistence for hashed single-use verification and recovery tokens."""

    async def invalidate_unused_verification_tokens(
        self, session: AsyncSession, user_id: UUID
    ) -> None:
        now = datetime.now(tz=UTC)
        stmt = (
            update(EmailVerificationToken)
            .where(
                EmailVerificationToken.user_id == user_id,
                EmailVerificationToken.used_at.is_(None),
            )
            .values(used_at=now)
        )
        await session.execute(stmt)

    async def create_verification_token(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        token_hash: str,
        expires_at: datetime,
    ) -> EmailVerificationToken:
        record = EmailVerificationToken(
            user_id=user_id,
            token_hash=token_hash,
            expires_at=expires_at,
        )
        session.add(record)
        await session.flush()
        return record

    async def get_verification_token_for_update(
        self, session: AsyncSession, token_hash: str
    ) -> EmailVerificationToken | None:
        stmt = (
            select(EmailVerificationToken)
            .where(EmailVerificationToken.token_hash == token_hash)
            .with_for_update()
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def invalidate_unused_reset_tokens(self, session: AsyncSession, user_id: UUID) -> None:
        now = datetime.now(tz=UTC)
        stmt = (
            update(PasswordResetToken)
            .where(
                PasswordResetToken.user_id == user_id,
                PasswordResetToken.used_at.is_(None),
            )
            .values(used_at=now)
        )
        await session.execute(stmt)

    async def create_reset_token(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        token_hash: str,
        expires_at: datetime,
    ) -> PasswordResetToken:
        record = PasswordResetToken(
            user_id=user_id,
            token_hash=token_hash,
            expires_at=expires_at,
        )
        session.add(record)
        await session.flush()
        return record

    async def get_reset_token_for_update(
        self, session: AsyncSession, token_hash: str
    ) -> PasswordResetToken | None:
        stmt = (
            select(PasswordResetToken)
            .where(PasswordResetToken.token_hash == token_hash)
            .with_for_update()
        )
        return (await session.execute(stmt)).scalar_one_or_none()
