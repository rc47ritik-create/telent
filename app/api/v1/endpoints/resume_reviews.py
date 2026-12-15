"""Recruiter/HR resume review queue and candidate profile change history endpoints."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth_dependencies import TenantContext, require_org_permission
from app.api.v1.dependencies import get_db_session, get_resume_processing_service
from app.modules.resume_processing.models import (
    ReviewTaskPriority,
    ReviewTaskStatus,
    ReviewTaskType,
)
from app.modules.resume_processing.schemas import (
    CandidateProfileChangeHistoryListResponse,
    ResumeFieldCorrectionRequest,
    ResumeReviewActionRequest,
    ResumeReviewListResponse,
    ResumeReviewTaskRead,
)
from app.modules.resume_processing.service import ResumeProcessingService

router = APIRouter(prefix="/resume-reviews", tags=["Resume Reviews"])
candidate_history_router = APIRouter(prefix="/candidates", tags=["Candidates"])


@router.get(
    "",
    response_model=ResumeReviewListResponse,
    status_code=status.HTTP_200_OK,
    summary="List resume review tasks (duplicate conflicts, low confidence, missing job links)",
)
async def list_resume_reviews(
    tenant: Annotated[TenantContext, Depends(require_org_permission("resume_reviews.read"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    resume_service: Annotated[ResumeProcessingService, Depends(get_resume_processing_service)],
    review_status: Annotated[ReviewTaskStatus | None, Query(alias="status")] = None,
    task_type: ReviewTaskType | None = None,
    priority: ReviewTaskPriority | None = None,
    resume_document_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ResumeReviewListResponse:
    return await resume_service.list_review_tasks(
        db_session,
        organization_id=tenant.organization_id,
        status=review_status,
        task_type=task_type,
        priority=priority,
        resume_document_id=resume_document_id,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{task_id}",
    response_model=ResumeReviewTaskRead,
    status_code=status.HTTP_200_OK,
    summary="Get details for a resume review task",
)
async def get_resume_review(
    task_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("resume_reviews.read"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    resume_service: Annotated[ResumeProcessingService, Depends(get_resume_processing_service)],
) -> ResumeReviewTaskRead:
    return await resume_service.get_review_task(
        db_session,
        organization_id=tenant.organization_id,
        task_id=task_id,
    )


@router.post(
    "/{task_id}/approve",
    response_model=ResumeReviewTaskRead,
    status_code=status.HTTP_200_OK,
    summary="Approve a resume review task and optionally link candidate/job/application",
)
async def approve_resume_review(
    task_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("resume_reviews.approve"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    resume_service: Annotated[ResumeProcessingService, Depends(get_resume_processing_service)],
    payload: ResumeReviewActionRequest | None = None,
) -> ResumeReviewTaskRead:
    req = payload or ResumeReviewActionRequest()
    task = await resume_service.approve_review_task(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        task_id=task_id,
        payload=req,
    )
    await db_session.commit()
    return task


@router.post(
    "/{task_id}/reject",
    response_model=ResumeReviewTaskRead,
    status_code=status.HTTP_200_OK,
    summary="Reject a resume review task with recruiter notes",
)
async def reject_resume_review(
    task_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("resume_reviews.reject"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    resume_service: Annotated[ResumeProcessingService, Depends(get_resume_processing_service)],
    payload: ResumeReviewActionRequest | None = None,
) -> ResumeReviewTaskRead:
    req = payload or ResumeReviewActionRequest()
    task = await resume_service.reject_review_task(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        task_id=task_id,
        payload=req,
    )
    await db_session.commit()
    return task


@router.patch(
    "/{task_id}/corrections",
    response_model=ResumeReviewTaskRead,
    status_code=status.HTTP_200_OK,
    summary="Apply manual corrections to extracted fields and reconcile candidate/application",
)
async def apply_resume_review_corrections(
    task_id: UUID,
    payload: ResumeFieldCorrectionRequest,
    tenant: Annotated[TenantContext, Depends(require_org_permission("resume_reviews.edit"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    resume_service: Annotated[ResumeProcessingService, Depends(get_resume_processing_service)],
) -> ResumeReviewTaskRead:
    task = await resume_service.apply_manual_corrections(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        task_id=task_id,
        payload=payload,
    )
    await db_session.commit()
    return task


@candidate_history_router.get(
    "/{candidate_id}/profile-history",
    response_model=CandidateProfileChangeHistoryListResponse,
    status_code=status.HTTP_200_OK,
    summary="Get automated resume enrichment and manual edit provenance history for a candidate",
)
async def list_candidate_profile_change_history(
    candidate_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("candidates.view_history"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    resume_service: Annotated[ResumeProcessingService, Depends(get_resume_processing_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> CandidateProfileChangeHistoryListResponse:
    return await resume_service.list_candidate_profile_history(
        db_session,
        organization_id=tenant.organization_id,
        candidate_id=candidate_id,
        limit=limit,
        offset=offset,
    )
