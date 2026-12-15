"""Tenant-scoped SQLAlchemy repository for jobs and structured requirements."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import asc, delete, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.jobs.filters import JobFilterParams, JobSortField, SortOrder
from app.modules.jobs.models import Job, JobRequirement, JobStatus
from app.modules.jobs.schemas import JobRequirementItem


def escape_like_pattern(value: str) -> str:
    """Escape LIKE/ILIKE wildcard characters to treat user input literally."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class JobRepository:
    """Persistence layer enforcing strict organization scoping for Jobs."""

    async def get_by_id(
        self, session: AsyncSession, *, organization_id: UUID, job_id: UUID
    ) -> Job | None:
        stmt = select(Job).where(Job.id == job_id, Job.organization_id == organization_id)
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_by_id_for_update(
        self, session: AsyncSession, *, organization_id: UUID, job_id: UUID
    ) -> Job | None:
        stmt = (
            select(Job)
            .where(Job.id == job_id, Job.organization_id == organization_id)
            .with_for_update()
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_by_job_code(
        self, session: AsyncSession, *, organization_id: UUID, job_code: str
    ) -> Job | None:
        stmt = select(Job).where(
            Job.organization_id == organization_id,
            func.lower(Job.job_code) == job_code.strip().lower(),
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def create(self, session: AsyncSession, job: Job) -> Job:
        session.add(job)
        await session.flush()
        return job

    async def list_requirements(
        self, session: AsyncSession, *, organization_id: UUID, job_id: UUID
    ) -> list[JobRequirement]:
        stmt = (
            select(JobRequirement)
            .where(
                JobRequirement.organization_id == organization_id,
                JobRequirement.job_id == job_id,
            )
            .order_by(JobRequirement.display_order.asc(), JobRequirement.created_at.asc())
        )
        return list((await session.execute(stmt)).scalars().all())

    async def list_requirements_for_jobs(
        self, session: AsyncSession, *, organization_id: UUID, job_ids: list[UUID]
    ) -> dict[UUID, list[JobRequirement]]:
        if not job_ids:
            return {}
        stmt = (
            select(JobRequirement)
            .where(
                JobRequirement.organization_id == organization_id,
                JobRequirement.job_id.in_(job_ids),
            )
            .order_by(JobRequirement.display_order.asc(), JobRequirement.created_at.asc())
        )
        grouped: dict[UUID, list[JobRequirement]] = {jid: [] for jid in job_ids}
        for req in (await session.execute(stmt)).scalars().all():
            grouped.setdefault(req.job_id, []).append(req)
        return grouped

    async def replace_requirements(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        job_id: UUID,
        items: list[JobRequirementItem],
    ) -> list[JobRequirement]:
        await session.execute(
            delete(JobRequirement).where(
                JobRequirement.organization_id == organization_id,
                JobRequirement.job_id == job_id,
            )
        )
        created: list[JobRequirement] = []
        for idx, item in enumerate(items):
            req = JobRequirement(
                organization_id=organization_id,
                job_id=job_id,
                category=item.category.value,
                name=item.name,
                requirement_level=item.requirement_level.value,
                importance=item.importance.value,
                min_years=item.min_years,
                weight=item.weight,
                description=item.description,
                display_order=item.display_order if item.display_order != 0 else idx,
            )
            session.add(req)
            created.append(req)
        await session.flush()
        return created

    async def list_jobs(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        filters: JobFilterParams,
    ) -> tuple[list[Job], int]:
        conditions: list[Any] = [Job.organization_id == organization_id]

        if filters.status is not None:
            conditions.append(Job.status == filters.status.value)
        elif not filters.include_archived:
            conditions.append(Job.status != JobStatus.ARCHIVED.value)

        if filters.department:
            conditions.append(func.lower(Job.department) == filters.department.strip().lower())
        if filters.category:
            conditions.append(func.lower(Job.category) == filters.category.strip().lower())
        if filters.employment_type is not None:
            conditions.append(Job.employment_type == filters.employment_type.value)
        if filters.work_arrangement is not None:
            conditions.append(Job.work_arrangement == filters.work_arrangement.value)
        if filters.priority is not None:
            conditions.append(Job.priority == filters.priority.value)
        if filters.location:
            escaped_loc = f"%{escape_like_pattern(filters.location.strip())}%"
            conditions.append(Job.location.ilike(escaped_loc, escape="\\"))
        if filters.min_experience_lte is not None:
            conditions.append(Job.min_experience_years <= filters.min_experience_lte)
        if filters.max_experience_gte is not None:
            conditions.append(
                or_(
                    Job.max_experience_years.is_(None),
                    Job.max_experience_years >= filters.max_experience_gte,
                )
            )
        if filters.created_from is not None:
            conditions.append(Job.created_at >= filters.created_from)
        if filters.created_to is not None:
            conditions.append(Job.created_at <= filters.created_to)
        if filters.deadline_from is not None:
            conditions.append(Job.application_deadline >= filters.deadline_from)
        if filters.deadline_to is not None:
            conditions.append(Job.application_deadline <= filters.deadline_to)
        if filters.search:
            escaped = f"%{escape_like_pattern(filters.search.strip())}%"
            conditions.append(
                or_(
                    Job.title.ilike(escaped, escape="\\"),
                    Job.job_code.ilike(escaped, escape="\\"),
                    Job.department.ilike(escaped, escape="\\"),
                    Job.category.ilike(escaped, escape="\\"),
                    Job.location.ilike(escaped, escape="\\"),
                    Job.description.ilike(escaped, escape="\\"),
                )
            )

        sort_columns = {
            JobSortField.CREATED_AT: Job.created_at,
            JobSortField.UPDATED_AT: Job.updated_at,
            JobSortField.TITLE: Job.title,
            JobSortField.PRIORITY: Job.priority,
            JobSortField.APPLICATION_DEADLINE: Job.application_deadline,
            JobSortField.OPENINGS_COUNT: Job.openings_count,
            JobSortField.STATUS: Job.status,
        }
        sort_col = sort_columns[filters.sort_by]
        order_expr = asc(sort_col) if filters.sort_order == SortOrder.ASC else desc(sort_col)

        stmt = (
            select(Job)
            .where(*conditions)
            .order_by(order_expr, Job.id.asc())
            .limit(filters.limit)
            .offset(filters.offset)
        )
        count_stmt = select(func.count(Job.id)).where(*conditions)

        items = list((await session.execute(stmt)).scalars().all())
        total = int((await session.execute(count_stmt)).scalar_one())
        return items, total

    async def count_jobs_by_status(
        self, session: AsyncSession, *, organization_id: UUID
    ) -> dict[str, int]:
        stmt = (
            select(Job.status, func.count(Job.id))
            .where(Job.organization_id == organization_id)
            .group_by(Job.status)
        )
        counts = {status.value: 0 for status in JobStatus}
        for status_val, count in (await session.execute(stmt)).all():
            counts[str(status_val)] = int(count)
        return counts
