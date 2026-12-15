"""Tenant-scoped SQLAlchemy repository for job applications and status history."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import asc, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.applications.filters import (
    ApplicationFilterParams,
    ApplicationSortField,
    ApplicationSortOrder,
)
from app.modules.applications.models import (
    Application,
    ApplicationStatus,
    ApplicationStatusHistory,
)


class ApplicationRepository:
    """Persistence layer enforcing strict organization scoping for Applications."""

    async def get_by_id(
        self, session: AsyncSession, *, organization_id: UUID, application_id: UUID
    ) -> Application | None:
        stmt = select(Application).where(
            Application.id == application_id,
            Application.organization_id == organization_id,
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_by_id_for_update(
        self, session: AsyncSession, *, organization_id: UUID, application_id: UUID
    ) -> Application | None:
        stmt = (
            select(Application)
            .where(
                Application.id == application_id,
                Application.organization_id == organization_id,
            )
            .with_for_update()
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def find_for_job_and_candidate(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        job_id: UUID,
        candidate_id: UUID,
    ) -> list[Application]:
        stmt = (
            select(Application)
            .where(
                Application.organization_id == organization_id,
                Application.job_id == job_id,
                Application.candidate_id == candidate_id,
            )
            .order_by(Application.created_at.desc())
        )
        return list((await session.execute(stmt)).scalars().all())

    async def count_for_candidate(
        self, session: AsyncSession, *, organization_id: UUID, candidate_id: UUID
    ) -> int:
        stmt = select(func.count(Application.id)).where(
            Application.organization_id == organization_id,
            Application.candidate_id == candidate_id,
        )
        return int((await session.execute(stmt)).scalar_one())

    async def create(self, session: AsyncSession, application: Application) -> Application:
        session.add(application)
        await session.flush()
        return application

    async def add_history_entry(
        self, session: AsyncSession, entry: ApplicationStatusHistory
    ) -> ApplicationStatusHistory:
        session.add(entry)
        await session.flush()
        return entry

    async def list_history(
        self, session: AsyncSession, *, organization_id: UUID, application_id: UUID
    ) -> list[ApplicationStatusHistory]:
        stmt = (
            select(ApplicationStatusHistory)
            .where(
                ApplicationStatusHistory.organization_id == organization_id,
                ApplicationStatusHistory.application_id == application_id,
            )
            .order_by(
                ApplicationStatusHistory.changed_at.asc(),
                ApplicationStatusHistory.id.asc(),
            )
        )
        return list((await session.execute(stmt)).scalars().all())

    async def list_history_for_applications(
        self, session: AsyncSession, *, organization_id: UUID, application_ids: list[UUID]
    ) -> dict[UUID, list[ApplicationStatusHistory]]:
        if not application_ids:
            return {}
        stmt = (
            select(ApplicationStatusHistory)
            .where(
                ApplicationStatusHistory.organization_id == organization_id,
                ApplicationStatusHistory.application_id.in_(application_ids),
            )
            .order_by(
                ApplicationStatusHistory.changed_at.asc(),
                ApplicationStatusHistory.id.asc(),
            )
        )
        grouped: dict[UUID, list[ApplicationStatusHistory]] = {aid: [] for aid in application_ids}
        for entry in (await session.execute(stmt)).scalars().all():
            grouped.setdefault(entry.application_id, []).append(entry)
        return grouped

    async def list_applications(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        filters: ApplicationFilterParams,
    ) -> tuple[list[Application], int]:
        conditions: list[Any] = [Application.organization_id == organization_id]

        if filters.job_id is not None:
            conditions.append(Application.job_id == filters.job_id)
        if filters.candidate_id is not None:
            conditions.append(Application.candidate_id == filters.candidate_id)
        if filters.status is not None:
            conditions.append(Application.status == filters.status.value)
        if filters.assigned_recruiter_id is not None:
            conditions.append(Application.assigned_recruiter_id == filters.assigned_recruiter_id)
        if filters.assigned_hr_id is not None:
            conditions.append(Application.assigned_hr_id == filters.assigned_hr_id)
        if filters.source is not None:
            conditions.append(Application.source == filters.source.value)
        if filters.reference_number:
            conditions.append(
                func.upper(Application.reference_number) == filters.reference_number.strip().upper()
            )
        if filters.applied_from is not None:
            conditions.append(Application.applied_at >= filters.applied_from)
        if filters.applied_to is not None:
            conditions.append(Application.applied_at <= filters.applied_to)
        if filters.updated_from is not None:
            conditions.append(Application.updated_at >= filters.updated_from)
        if filters.updated_to is not None:
            conditions.append(Application.updated_at <= filters.updated_to)

        sort_columns = {
            ApplicationSortField.APPLIED_AT: Application.applied_at,
            ApplicationSortField.LAST_STATUS_CHANGED_AT: Application.last_status_changed_at,
            ApplicationSortField.CREATED_AT: Application.created_at,
            ApplicationSortField.UPDATED_AT: Application.updated_at,
            ApplicationSortField.STATUS: Application.status,
            ApplicationSortField.REFERENCE_NUMBER: Application.reference_number,
        }
        sort_col = sort_columns[filters.sort_by]
        order_expr = (
            asc(sort_col) if filters.sort_order == ApplicationSortOrder.ASC else desc(sort_col)
        )

        stmt = (
            select(Application)
            .where(*conditions)
            .order_by(order_expr, Application.id.asc())
            .limit(filters.limit)
            .offset(filters.offset)
        )
        count_stmt = select(func.count(Application.id)).where(*conditions)

        items = list((await session.execute(stmt)).scalars().all())
        total = int((await session.execute(count_stmt)).scalar_one())
        return items, total

    async def aggregate_job_statistics(
        self, session: AsyncSession, *, organization_id: UUID, job_id: UUID
    ) -> tuple[dict[str, int], int, int, int, datetime | None]:
        """Return (status_counts, total, assigned_count, unassigned_count, last_application_at)."""
        status_stmt = (
            select(Application.status, func.count(Application.id))
            .where(
                Application.organization_id == organization_id,
                Application.job_id == job_id,
            )
            .group_by(Application.status)
        )
        status_counts = {s.value: 0 for s in ApplicationStatus}
        total = 0
        for status_val, count in (await session.execute(status_stmt)).all():
            cnt = int(count)
            status_counts[str(status_val)] = cnt
            total += cnt

        assigned_stmt = select(func.count(Application.id)).where(
            Application.organization_id == organization_id,
            Application.job_id == job_id,
            (Application.assigned_recruiter_id.is_not(None))
            | (Application.assigned_hr_id.is_not(None)),
        )
        assigned_count = int((await session.execute(assigned_stmt)).scalar_one())
        unassigned_count = max(0, total - assigned_count)

        last_stmt = select(func.max(Application.applied_at)).where(
            Application.organization_id == organization_id,
            Application.job_id == job_id,
        )
        last_applied = (await session.execute(last_stmt)).scalar_one_or_none()
        return status_counts, total, assigned_count, unassigned_count, last_applied

    async def count_applications_by_status(
        self, session: AsyncSession, *, organization_id: UUID
    ) -> tuple[dict[str, int], int]:
        stmt = (
            select(Application.status, func.count(Application.id))
            .where(Application.organization_id == organization_id)
            .group_by(Application.status)
        )
        counts = {s.value: 0 for s in ApplicationStatus}
        total = 0
        for status_val, count in (await session.execute(stmt)).all():
            cnt = int(count)
            counts[str(status_val)] = cnt
            total += cnt
        return counts, total
