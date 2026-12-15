"""Job requisition domain service and centralized status lifecycle workflow."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.pagination import PageMeta
from app.core.exceptions import ConflictError, ResourceNotFoundError
from app.modules.audit.service import AuditService
from app.modules.authorization.service import PrincipalContext
from app.modules.jobs.filters import JobFilterParams
from app.modules.jobs.models import Job, JobRequirement, JobStatus
from app.modules.jobs.repository import JobRepository
from app.modules.jobs.schemas import (
    JobCreate,
    JobListResponse,
    JobRead,
    JobRequirementItem,
    JobRequirementRead,
    JobUpdate,
)

ALLOWED_JOB_TRANSITIONS: dict[JobStatus, frozenset[JobStatus]] = {
    JobStatus.DRAFT: frozenset({JobStatus.OPEN, JobStatus.ARCHIVED}),
    JobStatus.OPEN: frozenset({JobStatus.PAUSED, JobStatus.CLOSED}),
    JobStatus.PAUSED: frozenset({JobStatus.OPEN, JobStatus.CLOSED, JobStatus.ARCHIVED}),
    JobStatus.CLOSED: frozenset({JobStatus.OPEN, JobStatus.ARCHIVED}),
    JobStatus.ARCHIVED: frozenset(),
}

JOB_STATUS_EVENT_TYPES: dict[tuple[JobStatus, JobStatus], str] = {
    (JobStatus.DRAFT, JobStatus.OPEN): "job.published",
    (JobStatus.DRAFT, JobStatus.ARCHIVED): "job.archived",
    (JobStatus.OPEN, JobStatus.PAUSED): "job.paused",
    (JobStatus.OPEN, JobStatus.CLOSED): "job.closed",
    (JobStatus.PAUSED, JobStatus.OPEN): "job.reopened",
    (JobStatus.PAUSED, JobStatus.CLOSED): "job.closed",
    (JobStatus.PAUSED, JobStatus.ARCHIVED): "job.archived",
    (JobStatus.CLOSED, JobStatus.OPEN): "job.reopened",
    (JobStatus.CLOSED, JobStatus.ARCHIVED): "job.archived",
}


def validate_job_status_transition(current: JobStatus, target: JobStatus) -> None:
    """Validate centralized job opening status workflow transitions."""
    if current == target:
        raise ConflictError(f"Job is already in '{current.value}' status.")
    allowed = ALLOWED_JOB_TRANSITIONS.get(current, frozenset())
    if target not in allowed:
        raise ConflictError(
            f"Cannot transition job status from '{current.value}' to '{target.value}'."
        )


def _to_job_read(job: Job, requirements: list[JobRequirement]) -> JobRead:
    req_reads = [JobRequirementRead.model_validate(req) for req in requirements]
    base = JobRead.model_validate(job)
    return base.model_copy(update={"requirements": req_reads})


class JobService:
    """Business logic for tenant-scoped job requisitions, requirements, and lifecycles."""

    def __init__(
        self,
        *,
        job_repo: JobRepository | None = None,
        audit_service: AuditService | None = None,
    ) -> None:
        self._repo = job_repo or JobRepository()
        self._audit = audit_service or AuditService()

    async def create_job(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        payload: JobCreate,
    ) -> JobRead:
        """Create a new draft job requisition and optional structured requirements."""
        existing = await self._repo.get_by_job_code(
            session, organization_id=organization_id, job_code=payload.job_code
        )
        if existing is not None:
            raise ConflictError("A job with this job_code already exists in the organization.")

        job = Job(
            organization_id=organization_id,
            job_code=payload.job_code,
            title=payload.title,
            department=payload.department,
            category=payload.category,
            description=payload.description,
            responsibilities=payload.responsibilities,
            required_skills=payload.required_skills,
            preferred_skills=payload.preferred_skills,
            required_qualifications=payload.required_qualifications,
            preferred_qualifications=payload.preferred_qualifications,
            min_experience_years=payload.min_experience_years,
            max_experience_years=payload.max_experience_years,
            employment_type=payload.employment_type.value,
            work_arrangement=payload.work_arrangement.value,
            location=payload.location,
            openings_count=payload.openings_count,
            salary_min=payload.salary_min,
            salary_max=payload.salary_max,
            salary_currency=payload.salary_currency,
            application_deadline=payload.application_deadline,
            priority=payload.priority.value,
            status=JobStatus.DRAFT.value,
            created_by_user_id=actor.user_id,
            updated_by_user_id=actor.user_id,
        )
        try:
            await self._repo.create(session, job)
        except IntegrityError as exc:
            raise ConflictError(
                "A job with this job_code already exists in the organization."
            ) from exc

        requirements: list[JobRequirement] = []
        if payload.requirements:
            requirements = await self._repo.replace_requirements(
                session,
                organization_id=organization_id,
                job_id=job.id,
                items=payload.requirements,
            )

        await self._audit.record_event(
            session,
            event_type="job.created",
            resource_type="job",
            resource_id=job.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={"job_code": job.job_code, "status": job.status},
        )
        return _to_job_read(job, requirements)

    async def get_job(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        job_id: UUID,
    ) -> JobRead:
        """Retrieve a single job requisition and its structured requirements in org scope."""
        job = await self._repo.get_by_id(session, organization_id=organization_id, job_id=job_id)
        if job is None:
            raise ResourceNotFoundError("Job not found.")
        requirements = await self._repo.list_requirements(
            session, organization_id=organization_id, job_id=job.id
        )
        return _to_job_read(job, requirements)

    async def get_job_entity_in_org(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        job_id: UUID,
    ) -> Job:
        """Public cross-module accessor returning verified Job entity within tenant scope."""
        job = await self._repo.get_by_id(session, organization_id=organization_id, job_id=job_id)
        if job is None:
            raise ResourceNotFoundError("Job not found.")
        return job

    async def list_jobs(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        filters: JobFilterParams,
    ) -> JobListResponse:
        """Search, filter, sort, and paginate jobs within the authorized organization."""
        items, total = await self._repo.list_jobs(
            session, organization_id=organization_id, filters=filters
        )
        req_map = await self._repo.list_requirements_for_jobs(
            session, organization_id=organization_id, job_ids=[j.id for j in items]
        )
        reads = [_to_job_read(j, req_map.get(j.id, [])) for j in items]
        meta = PageMeta(
            total=total,
            limit=filters.limit,
            offset=filters.offset,
            has_more=(filters.offset + len(reads)) < total,
        )
        return JobListResponse(items=reads, meta=meta)

    async def update_job(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        job_id: UUID,
        payload: JobUpdate,
    ) -> JobRead:
        """Update mutable job attributes while preserving status workflow integrity."""
        job = await self._repo.get_by_id_for_update(
            session, organization_id=organization_id, job_id=job_id
        )
        if job is None:
            raise ResourceNotFoundError("Job not found.")
        if job.status == JobStatus.ARCHIVED.value:
            raise ConflictError("Archived jobs cannot be modified.")

        updates = payload.model_dump(exclude_unset=True)
        if not updates:
            requirements = await self._repo.list_requirements(
                session, organization_id=organization_id, job_id=job.id
            )
            return _to_job_read(job, requirements)

        non_nullable = {
            "job_code",
            "title",
            "department",
            "category",
            "description",
            "responsibilities",
            "required_skills",
            "preferred_skills",
            "required_qualifications",
            "preferred_qualifications",
            "min_experience_years",
            "employment_type",
            "work_arrangement",
            "location",
            "openings_count",
            "priority",
        }
        for field_name in non_nullable:
            if field_name in updates and updates[field_name] is None:
                raise ConflictError(f"Field '{field_name}' cannot be null.")

        if "job_code" in updates and updates["job_code"].lower() != job.job_code.lower():
            duplicate = await self._repo.get_by_job_code(
                session, organization_id=organization_id, job_code=updates["job_code"]
            )
            if duplicate is not None and duplicate.id != job.id:
                raise ConflictError("A job with this job_code already exists in the organization.")

        merged_min_exp = updates.get("min_experience_years", job.min_experience_years)
        merged_max_exp = updates.get("max_experience_years", job.max_experience_years)
        if merged_max_exp is not None and merged_max_exp < merged_min_exp:
            raise ConflictError("max_experience_years must be >= min_experience_years.")

        merged_salary_min = updates.get("salary_min", job.salary_min)
        merged_salary_max = updates.get("salary_max", job.salary_max)
        if (
            merged_salary_min is not None
            and merged_salary_max is not None
            and merged_salary_max < merged_salary_min
        ):
            raise ConflictError("salary_max must be >= salary_min.")

        changed_fields: list[str] = []
        for field_name, val in updates.items():
            serialized_val = val.value if hasattr(val, "value") else val
            setattr(job, field_name, serialized_val)
            changed_fields.append(field_name)

        job.updated_by_user_id = actor.user_id
        try:
            await session.flush()
            await session.refresh(job)
        except IntegrityError as exc:
            raise ConflictError(
                "Job update conflicts with existing organization constraints."
            ) from exc

        await self._audit.record_event(
            session,
            event_type="job.updated",
            resource_type="job",
            resource_id=job.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={"changed_fields": changed_fields},
        )
        requirements = await self._repo.list_requirements(
            session, organization_id=organization_id, job_id=job.id
        )
        return _to_job_read(job, requirements)

    async def transition_status(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        job_id: UUID,
        target_status: JobStatus,
        reason: str | None = None,
    ) -> JobRead:
        """Transition a job opening through the centralized lifecycle state machine."""
        job = await self._repo.get_by_id_for_update(
            session, organization_id=organization_id, job_id=job_id
        )
        if job is None:
            raise ResourceNotFoundError("Job not found.")

        current_status = JobStatus(job.status)
        validate_job_status_transition(current_status, target_status)

        now = datetime.now(tz=UTC)
        job.status = target_status.value
        job.updated_by_user_id = actor.user_id
        if target_status == JobStatus.OPEN:
            job.published_at = job.published_at or now
            job.closed_at = None
        elif target_status == JobStatus.CLOSED:
            job.closed_at = now
        elif target_status == JobStatus.ARCHIVED:
            job.archived_at = now

        await session.flush()
        await session.refresh(job)

        event_type = JOB_STATUS_EVENT_TYPES.get(
            (current_status, target_status), "job.status_changed"
        )
        await self._audit.record_event(
            session,
            event_type=event_type,
            resource_type="job",
            resource_id=job.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={
                "previous_status": current_status.value,
                "new_status": target_status.value,
                "reason": reason,
            },
        )
        requirements = await self._repo.list_requirements(
            session, organization_id=organization_id, job_id=job.id
        )
        return _to_job_read(job, requirements)

    async def list_requirements(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        job_id: UUID,
    ) -> list[JobRequirementRead]:
        """List structured requirements for a job inside organization scope."""
        job = await self._repo.get_by_id(session, organization_id=organization_id, job_id=job_id)
        if job is None:
            raise ResourceNotFoundError("Job not found.")
        reqs = await self._repo.list_requirements(
            session, organization_id=organization_id, job_id=job.id
        )
        return [JobRequirementRead.model_validate(r) for r in reqs]

    async def replace_requirements(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        job_id: UUID,
        items: list[JobRequirementItem],
    ) -> list[JobRequirementRead]:
        """Replace structured requirements for a non-archived job opening."""
        job = await self._repo.get_by_id_for_update(
            session, organization_id=organization_id, job_id=job_id
        )
        if job is None:
            raise ResourceNotFoundError("Job not found.")
        if job.status == JobStatus.ARCHIVED.value:
            raise ConflictError("Requirements cannot be modified on an archived job.")

        reqs = await self._repo.replace_requirements(
            session, organization_id=organization_id, job_id=job.id, items=items
        )
        job.updated_by_user_id = actor.user_id
        await session.flush()

        await self._audit.record_event(
            session,
            event_type="job.requirements_updated",
            resource_type="job",
            resource_id=job.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={"requirements_count": len(reqs)},
        )
        return [JobRequirementRead.model_validate(r) for r in reqs]

    async def count_jobs_by_status(
        self, session: AsyncSession, *, organization_id: UUID
    ) -> dict[str, int]:
        """Return organization job counts aggregated by status."""
        return await self._repo.count_jobs_by_status(session, organization_id=organization_id)
