"""Tenant-scoped SQLAlchemy repository for internal recruitment notes."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notes.models import RecruitmentNote


class NoteRepository:
    """Persistence layer enforcing strict organization scoping for RecruitmentNote."""

    async def get_by_id_for_candidate(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        candidate_id: UUID,
        note_id: UUID,
    ) -> RecruitmentNote | None:
        stmt = (
            select(RecruitmentNote)
            .where(
                RecruitmentNote.id == note_id,
                RecruitmentNote.organization_id == organization_id,
                RecruitmentNote.candidate_id == candidate_id,
                RecruitmentNote.deleted_at.is_(None),
            )
            .with_for_update()
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_by_id_for_application(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        application_id: UUID,
        note_id: UUID,
    ) -> RecruitmentNote | None:
        stmt = (
            select(RecruitmentNote)
            .where(
                RecruitmentNote.id == note_id,
                RecruitmentNote.organization_id == organization_id,
                RecruitmentNote.application_id == application_id,
                RecruitmentNote.deleted_at.is_(None),
            )
            .with_for_update()
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def create(self, session: AsyncSession, note: RecruitmentNote) -> RecruitmentNote:
        session.add(note)
        await session.flush()
        return note

    async def list_for_candidate(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        candidate_id: UUID,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[RecruitmentNote], int]:
        conditions = (
            RecruitmentNote.organization_id == organization_id,
            RecruitmentNote.candidate_id == candidate_id,
            RecruitmentNote.deleted_at.is_(None),
        )
        stmt = (
            select(RecruitmentNote)
            .where(*conditions)
            .order_by(RecruitmentNote.created_at.desc(), RecruitmentNote.id.asc())
            .limit(limit)
            .offset(offset)
        )
        count_stmt = select(func.count(RecruitmentNote.id)).where(*conditions)
        items = list((await session.execute(stmt)).scalars().all())
        total = int((await session.execute(count_stmt)).scalar_one())
        return items, total

    async def list_for_application(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        application_id: UUID,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[RecruitmentNote], int]:
        conditions = (
            RecruitmentNote.organization_id == organization_id,
            RecruitmentNote.application_id == application_id,
            RecruitmentNote.deleted_at.is_(None),
        )
        stmt = (
            select(RecruitmentNote)
            .where(*conditions)
            .order_by(RecruitmentNote.created_at.desc(), RecruitmentNote.id.asc())
            .limit(limit)
            .offset(offset)
        )
        count_stmt = select(func.count(RecruitmentNote.id)).where(*conditions)
        items = list((await session.execute(stmt)).scalars().all())
        total = int((await session.execute(count_stmt)).scalar_one())
        return items, total
