"""Identity repository for normalized user queries and updates."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity.models import User


def normalize_email(email: str) -> str:
    """Normalize email addresses consistently for case-insensitive uniqueness."""
    return email.strip().lower()


class IdentityRepository:
    """Persistence operations for User records."""

    async def get_by_id(self, session: AsyncSession, user_id: UUID) -> User | None:
        stmt = select(User).where(User.id == user_id, User.deleted_at.is_(None))
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_by_email(self, session: AsyncSession, email: str) -> User | None:
        normalized = normalize_email(email)
        stmt = select(User).where(
            func.lower(User.email) == normalized,
            User.deleted_at.is_(None),
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def create(
        self,
        session: AsyncSession,
        *,
        email: str,
        password_hash: str,
        first_name: str,
        last_name: str,
        phone_number: str | None,
        status: str,
    ) -> User:
        user = User(
            email=normalize_email(email),
            password_hash=password_hash,
            first_name=first_name.strip(),
            last_name=last_name.strip(),
            phone_number=phone_number.strip() if phone_number else None,
            status=status,
        )
        session.add(user)
        await session.flush()
        return user
