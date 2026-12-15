"""Tenant-isolated candidate management, duplicate review, history, and notes endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth_dependencies import TenantContext, require_org_permission
from app.api.v1.dependencies import (
    get_application_service,
    get_candidate_service,
    get_db_session,
    get_note_service,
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
from app.modules.authentication.schemas import MessageResponse
from app.modules.candidates.filters import (
    CandidateFilterParams,
    CandidateSortField,
    CandidateSortOrder,
)
from app.modules.candidates.models import CandidateProfileStatus, CandidateSource
from app.modules.candidates.schemas import (
    CandidateCreate,
    CandidateDeleteResponse,
    CandidateDuplicateCheckResponse,
    CandidateHistoryResponse,
    CandidateListResponse,
    CandidateRead,
    CandidateUpdate,
)
from app.modules.candidates.service import CandidateService
from app.modules.notes.schemas import (
    NoteCreate,
    NoteListResponse,
    NoteUpdate,
    RecruitmentNoteRead,
)
from app.modules.notes.service import NoteService
from app.services.recruitment_service import RecruitmentStatisticsService

router = APIRouter(prefix="/candidates", tags=["Candidates"])


@router.post(
    "",
    response_model=CandidateRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a candidate profile in organization scope",
)
async def create_candidate(
    payload: CandidateCreate,
    tenant: Annotated[TenantContext, Depends(require_org_permission("candidates.create"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    candidate_service: Annotated[CandidateService, Depends(get_candidate_service)],
) -> CandidateRead:
    candidate = await candidate_service.create_candidate(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        payload=payload,
    )
    await db_session.commit()
    return candidate


@router.get(
    "",
    response_model=CandidateListResponse,
    status_code=status.HTTP_200_OK,
    summary="Search, filter, sort, and paginate candidate profiles",
)
async def list_candidates(
    tenant: Annotated[TenantContext, Depends(require_org_permission("candidates.read"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    candidate_service: Annotated[CandidateService, Depends(get_candidate_service)],
    search: Annotated[str | None, Query(max_length=200)] = None,
    email: Annotated[str | None, Query(max_length=320)] = None,
    location: Annotated[str | None, Query(max_length=200)] = None,
    skill: Annotated[str | None, Query(max_length=120)] = None,
    min_experience_months: Annotated[int | None, Query(ge=0, le=960)] = None,
    max_experience_months: Annotated[int | None, Query(ge=0, le=960)] = None,
    highest_education: Annotated[str | None, Query(max_length=160)] = None,
    source: CandidateSource | None = None,
    profile_status: CandidateProfileStatus | None = None,
    include_deleted: bool = False,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    sort_by: CandidateSortField = CandidateSortField.CREATED_AT,
    sort_order: CandidateSortOrder = CandidateSortOrder.DESC,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> CandidateListResponse:
    filters = CandidateFilterParams(
        search=search,
        email=email,
        location=location,
        skill=skill,
        min_experience_months=min_experience_months,
        max_experience_months=max_experience_months,
        highest_education=highest_education,
        source=source,
        profile_status=profile_status,
        include_deleted=include_deleted,
        created_from=created_from,
        created_to=created_to,
        sort_by=sort_by,
        sort_order=sort_order,
        limit=limit,
        offset=offset,
    )
    return await candidate_service.list_candidates(
        db_session,
        organization_id=tenant.organization_id,
        filters=filters,
    )


@router.get(
    "/duplicates",
    response_model=CandidateDuplicateCheckResponse,
    status_code=status.HTTP_200_OK,
    summary="Detect potential duplicate candidate profiles within the organization",
)
async def check_candidate_duplicates(
    tenant: Annotated[TenantContext, Depends(require_org_permission("candidates.read"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    candidate_service: Annotated[CandidateService, Depends(get_candidate_service)],
    email: Annotated[str | None, Query(max_length=320)] = None,
    phone_number: Annotated[str | None, Query(max_length=32)] = None,
) -> CandidateDuplicateCheckResponse:
    return await candidate_service.find_potential_duplicates(
        db_session,
        organization_id=tenant.organization_id,
        email=email,
        phone_number=phone_number,
    )


@router.get(
    "/{candidate_id}",
    response_model=CandidateRead,
    status_code=status.HTTP_200_OK,
    summary="Get a candidate profile by ID",
)
async def get_candidate(
    candidate_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("candidates.read"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    candidate_service: Annotated[CandidateService, Depends(get_candidate_service)],
    include_deleted: bool = False,
) -> CandidateRead:
    return await candidate_service.get_candidate(
        db_session,
        organization_id=tenant.organization_id,
        candidate_id=candidate_id,
        include_deleted=include_deleted,
    )


@router.patch(
    "/{candidate_id}",
    response_model=CandidateRead,
    status_code=status.HTTP_200_OK,
    summary="Update a candidate profile",
)
async def update_candidate(
    candidate_id: UUID,
    payload: CandidateUpdate,
    tenant: Annotated[TenantContext, Depends(require_org_permission("candidates.update"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    candidate_service: Annotated[CandidateService, Depends(get_candidate_service)],
) -> CandidateRead:
    candidate = await candidate_service.update_candidate(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        candidate_id=candidate_id,
        payload=payload,
    )
    await db_session.commit()
    return candidate


@router.delete(
    "/{candidate_id}",
    response_model=CandidateDeleteResponse,
    status_code=status.HTTP_200_OK,
    summary="Soft-delete or anonymize a candidate profile",
)
async def delete_candidate(
    candidate_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("candidates.delete"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    candidate_service: Annotated[CandidateService, Depends(get_candidate_service)],
) -> CandidateDeleteResponse:
    result = await candidate_service.delete_or_anonymize_candidate(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        candidate_id=candidate_id,
    )
    await db_session.commit()
    return result


@router.get(
    "/{candidate_id}/applications",
    response_model=ApplicationListResponse,
    status_code=status.HTTP_200_OK,
    summary="List applications associated with a candidate",
)
async def list_candidate_applications(
    candidate_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("applications.read"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    candidate_service: Annotated[CandidateService, Depends(get_candidate_service)],
    application_service: Annotated[ApplicationService, Depends(get_application_service)],
    app_status: Annotated[ApplicationStatus | None, Query(alias="status")] = None,
    sort_by: ApplicationSortField = ApplicationSortField.APPLIED_AT,
    sort_order: ApplicationSortOrder = ApplicationSortOrder.DESC,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApplicationListResponse:
    await candidate_service.get_candidate_entity_in_org(
        db_session,
        organization_id=tenant.organization_id,
        candidate_id=candidate_id,
        include_deleted=True,
    )
    filters = ApplicationFilterParams(
        candidate_id=candidate_id,
        status=app_status,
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


@router.get(
    "/{candidate_id}/history",
    response_model=CandidateHistoryResponse,
    status_code=status.HTTP_200_OK,
    summary="Get complete candidate profile and application transition history",
)
async def get_candidate_history(
    candidate_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("candidates.view_history"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    stats_service: Annotated[RecruitmentStatisticsService, Depends(get_recruitment_stats_service)],
) -> CandidateHistoryResponse:
    return await stats_service.get_candidate_history(
        db_session,
        organization_id=tenant.organization_id,
        candidate_id=candidate_id,
    )


@router.post(
    "/{candidate_id}/notes",
    response_model=RecruitmentNoteRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a private internal note on a candidate profile",
)
async def create_candidate_note(
    candidate_id: UUID,
    payload: NoteCreate,
    tenant: Annotated[TenantContext, Depends(require_org_permission("candidates.manage_notes"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    note_service: Annotated[NoteService, Depends(get_note_service)],
) -> RecruitmentNoteRead:
    note = await note_service.create_candidate_note(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        candidate_id=candidate_id,
        payload=payload,
    )
    await db_session.commit()
    return note


@router.get(
    "/{candidate_id}/notes",
    response_model=NoteListResponse,
    status_code=status.HTTP_200_OK,
    summary="List private internal notes for a candidate profile",
)
async def list_candidate_notes(
    candidate_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("candidates.read"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    note_service: Annotated[NoteService, Depends(get_note_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> NoteListResponse:
    return await note_service.list_candidate_notes(
        db_session,
        organization_id=tenant.organization_id,
        candidate_id=candidate_id,
        limit=limit,
        offset=offset,
    )


@router.patch(
    "/{candidate_id}/notes/{note_id}",
    response_model=RecruitmentNoteRead,
    status_code=status.HTTP_200_OK,
    summary="Edit an internal candidate note (author or organization_admin)",
)
async def update_candidate_note(
    candidate_id: UUID,
    note_id: UUID,
    payload: NoteUpdate,
    tenant: Annotated[TenantContext, Depends(require_org_permission("candidates.manage_notes"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    note_service: Annotated[NoteService, Depends(get_note_service)],
) -> RecruitmentNoteRead:
    note = await note_service.update_candidate_note(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        candidate_id=candidate_id,
        note_id=note_id,
        payload=payload,
    )
    await db_session.commit()
    return note


@router.delete(
    "/{candidate_id}/notes/{note_id}",
    response_model=MessageResponse,
    status_code=status.HTTP_200_OK,
    summary="Soft-delete an internal candidate note (author or organization_admin)",
)
async def delete_candidate_note(
    candidate_id: UUID,
    note_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("candidates.manage_notes"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    note_service: Annotated[NoteService, Depends(get_note_service)],
) -> MessageResponse:
    await note_service.delete_candidate_note(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        candidate_id=candidate_id,
        note_id=note_id,
    )
    await db_session.commit()
    return MessageResponse(message="Candidate note deleted.")
