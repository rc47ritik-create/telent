"""Tenant-isolated job application workflow, team assignment, history, and notes endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth_dependencies import TenantContext, require_org_permission
from app.api.v1.dependencies import get_application_service, get_db_session, get_note_service
from app.modules.applications.filters import (
    ApplicationFilterParams,
    ApplicationSortField,
    ApplicationSortOrder,
)
from app.modules.applications.models import ApplicationStatus
from app.modules.applications.schemas import (
    ApplicationCreate,
    ApplicationListResponse,
    ApplicationRead,
    ApplicationStatusChangeRequest,
    ApplicationStatusHistoryRead,
    ApplicationUpdate,
    AssignUserRequest,
)
from app.modules.applications.service import ApplicationService
from app.modules.authentication.schemas import MessageResponse
from app.modules.candidates.models import CandidateSource
from app.modules.notes.schemas import (
    NoteCreate,
    NoteListResponse,
    NoteUpdate,
    RecruitmentNoteRead,
)
from app.modules.notes.service import NoteService

router = APIRouter(prefix="/applications", tags=["Applications"])


@router.post(
    "",
    response_model=ApplicationRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a job application linking a candidate to an open job",
)
async def create_application(
    payload: ApplicationCreate,
    tenant: Annotated[TenantContext, Depends(require_org_permission("applications.create"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    application_service: Annotated[ApplicationService, Depends(get_application_service)],
) -> ApplicationRead:
    application = await application_service.create_application(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        payload=payload,
    )
    await db_session.commit()
    return application


@router.get(
    "",
    response_model=ApplicationListResponse,
    status_code=status.HTTP_200_OK,
    summary="Filter, sort, and paginate job applications",
)
async def list_applications(
    tenant: Annotated[TenantContext, Depends(require_org_permission("applications.read"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    application_service: Annotated[ApplicationService, Depends(get_application_service)],
    job_id: UUID | None = None,
    candidate_id: UUID | None = None,
    app_status: Annotated[ApplicationStatus | None, Query(alias="status")] = None,
    assigned_recruiter_id: UUID | None = None,
    assigned_hr_id: UUID | None = None,
    source: CandidateSource | None = None,
    reference_number: Annotated[str | None, Query(max_length=40)] = None,
    applied_from: datetime | None = None,
    applied_to: datetime | None = None,
    updated_from: datetime | None = None,
    updated_to: datetime | None = None,
    sort_by: ApplicationSortField = ApplicationSortField.APPLIED_AT,
    sort_order: ApplicationSortOrder = ApplicationSortOrder.DESC,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApplicationListResponse:
    filters = ApplicationFilterParams(
        job_id=job_id,
        candidate_id=candidate_id,
        status=app_status,
        assigned_recruiter_id=assigned_recruiter_id,
        assigned_hr_id=assigned_hr_id,
        source=source,
        reference_number=reference_number,
        applied_from=applied_from,
        applied_to=applied_to,
        updated_from=updated_from,
        updated_to=updated_to,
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
    "/{application_id}",
    response_model=ApplicationRead,
    status_code=status.HTTP_200_OK,
    summary="Get a job application by ID",
)
async def get_application(
    application_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("applications.read"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    application_service: Annotated[ApplicationService, Depends(get_application_service)],
) -> ApplicationRead:
    return await application_service.get_application(
        db_session,
        organization_id=tenant.organization_id,
        application_id=application_id,
    )


@router.patch(
    "/{application_id}",
    response_model=ApplicationRead,
    status_code=status.HTTP_200_OK,
    summary="Update non-workflow application metadata",
)
async def update_application(
    application_id: UUID,
    payload: ApplicationUpdate,
    tenant: Annotated[TenantContext, Depends(require_org_permission("applications.update"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    application_service: Annotated[ApplicationService, Depends(get_application_service)],
) -> ApplicationRead:
    app = await application_service.update_application(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        application_id=application_id,
        payload=payload,
    )
    await db_session.commit()
    return app


@router.post(
    "/{application_id}/status",
    response_model=ApplicationRead,
    status_code=status.HTTP_200_OK,
    summary="Transition application status and record immutable status history",
)
async def transition_application_status(
    application_id: UUID,
    payload: ApplicationStatusChangeRequest,
    tenant: Annotated[TenantContext, Depends(require_org_permission("applications.change_status"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    application_service: Annotated[ApplicationService, Depends(get_application_service)],
) -> ApplicationRead:
    app = await application_service.transition_status(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        application_id=application_id,
        payload=payload,
    )
    await db_session.commit()
    return app


@router.post(
    "/{application_id}/assign-recruiter",
    response_model=ApplicationRead,
    status_code=status.HTTP_200_OK,
    summary="Assign or unassign an authorized recruiter to the application",
)
async def assign_recruiter(
    application_id: UUID,
    payload: AssignUserRequest,
    tenant: Annotated[
        TenantContext, Depends(require_org_permission("applications.assign_recruiter"))
    ],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    application_service: Annotated[ApplicationService, Depends(get_application_service)],
) -> ApplicationRead:
    app = await application_service.assign_recruiter(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        application_id=application_id,
        target_user_id=payload.user_id,
    )
    await db_session.commit()
    return app


@router.post(
    "/{application_id}/assign-hr",
    response_model=ApplicationRead,
    status_code=status.HTTP_200_OK,
    summary="Assign or unassign an authorized HR manager to the application",
)
async def assign_hr(
    application_id: UUID,
    payload: AssignUserRequest,
    tenant: Annotated[TenantContext, Depends(require_org_permission("applications.assign_hr"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    application_service: Annotated[ApplicationService, Depends(get_application_service)],
) -> ApplicationRead:
    app = await application_service.assign_hr(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        application_id=application_id,
        target_user_id=payload.user_id,
    )
    await db_session.commit()
    return app


@router.get(
    "/{application_id}/history",
    response_model=list[ApplicationStatusHistoryRead],
    status_code=status.HTTP_200_OK,
    summary="List immutable chronological status history for an application",
)
async def list_application_history(
    application_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("applications.view_history"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    application_service: Annotated[ApplicationService, Depends(get_application_service)],
) -> list[ApplicationStatusHistoryRead]:
    return await application_service.list_history(
        db_session,
        organization_id=tenant.organization_id,
        application_id=application_id,
    )


@router.post(
    "/{application_id}/notes",
    response_model=RecruitmentNoteRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a private internal note on an application",
)
async def create_application_note(
    application_id: UUID,
    payload: NoteCreate,
    tenant: Annotated[TenantContext, Depends(require_org_permission("applications.manage_notes"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    note_service: Annotated[NoteService, Depends(get_note_service)],
) -> RecruitmentNoteRead:
    note = await note_service.create_application_note(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        application_id=application_id,
        payload=payload,
    )
    await db_session.commit()
    return note


@router.get(
    "/{application_id}/notes",
    response_model=NoteListResponse,
    status_code=status.HTTP_200_OK,
    summary="List private internal notes on an application",
)
async def list_application_notes(
    application_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("applications.read"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    note_service: Annotated[NoteService, Depends(get_note_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> NoteListResponse:
    return await note_service.list_application_notes(
        db_session,
        organization_id=tenant.organization_id,
        application_id=application_id,
        limit=limit,
        offset=offset,
    )


@router.patch(
    "/{application_id}/notes/{note_id}",
    response_model=RecruitmentNoteRead,
    status_code=status.HTTP_200_OK,
    summary="Edit an internal application note (author or organization_admin)",
)
async def update_application_note(
    application_id: UUID,
    note_id: UUID,
    payload: NoteUpdate,
    tenant: Annotated[TenantContext, Depends(require_org_permission("applications.manage_notes"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    note_service: Annotated[NoteService, Depends(get_note_service)],
) -> RecruitmentNoteRead:
    note = await note_service.update_application_note(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        application_id=application_id,
        note_id=note_id,
        payload=payload,
    )
    await db_session.commit()
    return note


@router.delete(
    "/{application_id}/notes/{note_id}",
    response_model=MessageResponse,
    status_code=status.HTTP_200_OK,
    summary="Soft-delete an internal application note (author or organization_admin)",
)
async def delete_application_note(
    application_id: UUID,
    note_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("applications.manage_notes"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    note_service: Annotated[NoteService, Depends(get_note_service)],
) -> MessageResponse:
    await note_service.delete_application_note(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        application_id=application_id,
        note_id=note_id,
    )
    await db_session.commit()
    return MessageResponse(message="Application note deleted.")
