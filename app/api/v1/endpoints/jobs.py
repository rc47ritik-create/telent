"""Tenant-isolated job opening, requirements, and job pipeline statistics endpoints."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth_dependencies import TenantContext, require_org_permission
from app.api.v1.dependencies import (
    get_application_service,
    get_db_session,
    get_job_service,
    get_recruitment_stats_service,
)
from app.modules.applications.filters import (
    ApplicationFilterParams,
    ApplicationSortField,
    ApplicationSortOrder,
)
from app.modules.applications.models import ApplicationStatus
from app.modules.applications.schemas import ApplicationListResponse
from app.modules.applications.service import ApplicationService
from app.modules.candidates.models import CandidateSource
from app.modules.jobs.filters import JobFilterParams, JobSortField, SortOrder
from app.modules.jobs.models import EmploymentType, JobPriority, JobStatus, WorkArrangement
from app.modules.jobs.schemas import (
    JobCreate,
    JobListResponse,
    JobRead,
    JobRequirementRead,
    JobRequirementsPutRequest,
    JobStatisticsResponse,
    JobStatusTransitionRequest,
    JobUpdate,
)
from app.modules.jobs.service import JobService
from app.services.recruitment_service import RecruitmentStatisticsService

router = APIRouter(prefix="/jobs", tags=["Jobs"])


@router.post(
    "",
    response_model=JobRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new draft job opening",
)
async def create_job(
    payload: JobCreate,
    tenant: Annotated[TenantContext, Depends(require_org_permission("jobs.create"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    job_service: Annotated[JobService, Depends(get_job_service)],
) -> JobRead:
    job = await job_service.create_job(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        payload=payload,
    )
    await db_session.commit()
    return job


@router.get(
    "",
    response_model=JobListResponse,
    status_code=status.HTTP_200_OK,
    summary="Search, filter, sort, and paginate job openings",
)
async def list_jobs(
    tenant: Annotated[TenantContext, Depends(require_org_permission("jobs.read"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    job_service: Annotated[JobService, Depends(get_job_service)],
    search: Annotated[str | None, Query(max_length=200)] = None,
    department: Annotated[str | None, Query(max_length=120)] = None,
    category: Annotated[str | None, Query(max_length=120)] = None,
    job_status: Annotated[JobStatus | None, Query(alias="status")] = None,
    include_archived: bool = False,
    employment_type: EmploymentType | None = None,
    work_arrangement: WorkArrangement | None = None,
    location: Annotated[str | None, Query(max_length=200)] = None,
    priority: JobPriority | None = None,
    min_experience_lte: Annotated[Decimal | None, Query(ge=Decimal("0"))] = None,
    max_experience_gte: Annotated[Decimal | None, Query(ge=Decimal("0"))] = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    deadline_from: datetime | None = None,
    deadline_to: datetime | None = None,
    sort_by: JobSortField = JobSortField.CREATED_AT,
    sort_order: SortOrder = SortOrder.DESC,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> JobListResponse:
    filters = JobFilterParams(
        search=search,
        department=department,
        category=category,
        status=job_status,
        include_archived=include_archived,
        employment_type=employment_type,
        work_arrangement=work_arrangement,
        location=location,
        priority=priority,
        min_experience_lte=min_experience_lte,
        max_experience_gte=max_experience_gte,
        created_from=created_from,
        created_to=created_to,
        deadline_from=deadline_from,
        deadline_to=deadline_to,
        sort_by=sort_by,
        sort_order=sort_order,
        limit=limit,
        offset=offset,
    )
    return await job_service.list_jobs(
        db_session,
        organization_id=tenant.organization_id,
        filters=filters,
    )


@router.get(
    "/{job_id}",
    response_model=JobRead,
    status_code=status.HTTP_200_OK,
    summary="Get a job opening by ID",
)
async def get_job(
    job_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("jobs.read"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    job_service: Annotated[JobService, Depends(get_job_service)],
) -> JobRead:
    return await job_service.get_job(
        db_session,
        organization_id=tenant.organization_id,
        job_id=job_id,
    )


@router.patch(
    "/{job_id}",
    response_model=JobRead,
    status_code=status.HTTP_200_OK,
    summary="Update a job opening",
)
async def update_job(
    job_id: UUID,
    payload: JobUpdate,
    tenant: Annotated[TenantContext, Depends(require_org_permission("jobs.update"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    job_service: Annotated[JobService, Depends(get_job_service)],
) -> JobRead:
    job = await job_service.update_job(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        job_id=job_id,
        payload=payload,
    )
    await db_session.commit()
    return job


@router.post(
    "/{job_id}/publish",
    response_model=JobRead,
    status_code=status.HTTP_200_OK,
    summary="Publish a draft job opening",
)
async def publish_job(
    job_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("jobs.publish"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    job_service: Annotated[JobService, Depends(get_job_service)],
    payload: JobStatusTransitionRequest | None = Body(default=None),
) -> JobRead:
    job = await job_service.transition_status(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        job_id=job_id,
        target_status=JobStatus.OPEN,
        reason=payload.reason if payload else None,
    )
    await db_session.commit()
    return job


@router.post(
    "/{job_id}/pause",
    response_model=JobRead,
    status_code=status.HTTP_200_OK,
    summary="Pause an open job opening",
)
async def pause_job(
    job_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("jobs.pause"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    job_service: Annotated[JobService, Depends(get_job_service)],
    payload: JobStatusTransitionRequest | None = Body(default=None),
) -> JobRead:
    job = await job_service.transition_status(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        job_id=job_id,
        target_status=JobStatus.PAUSED,
        reason=payload.reason if payload else None,
    )
    await db_session.commit()
    return job


@router.post(
    "/{job_id}/reopen",
    response_model=JobRead,
    status_code=status.HTTP_200_OK,
    summary="Reopen a paused or closed job opening",
)
async def reopen_job(
    job_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("jobs.publish"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    job_service: Annotated[JobService, Depends(get_job_service)],
    payload: JobStatusTransitionRequest | None = Body(default=None),
) -> JobRead:
    job = await job_service.transition_status(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        job_id=job_id,
        target_status=JobStatus.OPEN,
        reason=payload.reason if payload else None,
    )
    await db_session.commit()
    return job


@router.post(
    "/{job_id}/close",
    response_model=JobRead,
    status_code=status.HTTP_200_OK,
    summary="Close an open or paused job opening",
)
async def close_job(
    job_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("jobs.close"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    job_service: Annotated[JobService, Depends(get_job_service)],
    payload: JobStatusTransitionRequest | None = Body(default=None),
) -> JobRead:
    job = await job_service.transition_status(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        job_id=job_id,
        target_status=JobStatus.CLOSED,
        reason=payload.reason if payload else None,
    )
    await db_session.commit()
    return job


@router.post(
    "/{job_id}/archive",
    response_model=JobRead,
    status_code=status.HTTP_200_OK,
    summary="Archive a job opening (terminal state)",
)
async def archive_job(
    job_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("jobs.archive"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    job_service: Annotated[JobService, Depends(get_job_service)],
    payload: JobStatusTransitionRequest | None = Body(default=None),
) -> JobRead:
    job = await job_service.transition_status(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        job_id=job_id,
        target_status=JobStatus.ARCHIVED,
        reason=payload.reason if payload else None,
    )
    await db_session.commit()
    return job


@router.put(
    "/{job_id}/requirements",
    response_model=list[JobRequirementRead],
    status_code=status.HTTP_200_OK,
    summary="Replace structured requirements for a job opening",
)
async def replace_job_requirements(
    job_id: UUID,
    payload: JobRequirementsPutRequest,
    tenant: Annotated[TenantContext, Depends(require_org_permission("jobs.manage_requirements"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    job_service: Annotated[JobService, Depends(get_job_service)],
) -> list[JobRequirementRead]:
    reqs = await job_service.replace_requirements(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        job_id=job_id,
        items=payload.requirements,
    )
    await db_session.commit()
    return reqs


@router.get(
    "/{job_id}/requirements",
    response_model=list[JobRequirementRead],
    status_code=status.HTTP_200_OK,
    summary="List structured requirements for a job opening",
)
async def list_job_requirements(
    job_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("jobs.read"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    job_service: Annotated[JobService, Depends(get_job_service)],
) -> list[JobRequirementRead]:
    return await job_service.list_requirements(
        db_session,
        organization_id=tenant.organization_id,
        job_id=job_id,
    )


@router.get(
    "/{job_id}/statistics",
    response_model=JobStatisticsResponse,
    status_code=status.HTTP_200_OK,
    summary="Get aggregated application pipeline statistics for a job",
)
async def get_job_statistics(
    job_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("jobs.view_statistics"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    stats_service: Annotated[RecruitmentStatisticsService, Depends(get_recruitment_stats_service)],
) -> JobStatisticsResponse:
    return await stats_service.get_job_statistics(
        db_session,
        organization_id=tenant.organization_id,
        job_id=job_id,
    )


@router.get(
    "/{job_id}/applications",
    response_model=ApplicationListResponse,
    status_code=status.HTTP_200_OK,
    summary="List and filter applications for a specific job opening",
)
async def list_job_applications(
    job_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("applications.read"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    job_service: Annotated[JobService, Depends(get_job_service)],
    application_service: Annotated[ApplicationService, Depends(get_application_service)],
    app_status: Annotated[ApplicationStatus | None, Query(alias="status")] = None,
    assigned_recruiter_id: UUID | None = None,
    assigned_hr_id: UUID | None = None,
    source: CandidateSource | None = None,
    sort_by: ApplicationSortField = ApplicationSortField.APPLIED_AT,
    sort_order: ApplicationSortOrder = ApplicationSortOrder.DESC,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApplicationListResponse:
    await job_service.get_job_entity_in_org(
        db_session, organization_id=tenant.organization_id, job_id=job_id
    )
    filters = ApplicationFilterParams(
        job_id=job_id,
        status=app_status,
        assigned_recruiter_id=assigned_recruiter_id,
        assigned_hr_id=assigned_hr_id,
        source=source,
        sort_by=sort_by,
        sort_order=sort_order,
        limit=limit,
        offset=offset,
    )
    return await application_service.list_applications(
        db_session,
        organization_id=tenant.organization_id,
        filters=filters,
    )
