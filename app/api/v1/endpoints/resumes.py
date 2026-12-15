"""Tenant-scoped manual resume upload, tracking, download, extraction, and deletion endpoints."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth_dependencies import TenantContext, require_org_permission
from app.api.v1.dependencies import get_db_session, get_resume_processing_service
from app.modules.resume_processing.models import ResumeProcessingStatus, ResumeSourceType
from app.modules.resume_processing.schemas import (
    ResumeBatchUploadResponse,
    ResumeDetailResponse,
    ResumeDocumentRead,
    ResumeExtractionRead,
    ResumeListResponse,
    ResumeReprocessRequest,
)
from app.modules.resume_processing.service import ResumeProcessingService

router = APIRouter(prefix="/resumes", tags=["Resume Processing"])


@router.post(
    "/upload",
    response_model=ResumeBatchUploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload one or more resume files (PDF, DOCX, DOC, TXT, RTF) for processing",
)
async def upload_resumes(
    files: Annotated[list[UploadFile], File(...)],
    tenant: Annotated[TenantContext, Depends(require_org_permission("resumes.upload"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    resume_service: Annotated[ResumeProcessingService, Depends(get_resume_processing_service)],
    target_job_id: Annotated[UUID | None, Form()] = None,
    process_immediately: Annotated[bool, Query()] = False,
) -> ResumeBatchUploadResponse:
    payload_files: list[tuple[str, str, bytes]] = []
    for upload in files:
        raw_bytes = await upload.read()
        payload_files.append(
            (
                upload.filename or "resume",
                upload.content_type or "application/octet-stream",
                raw_bytes,
            )
        )

    result = await resume_service.upload_resumes(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        files=payload_files,
        target_job_id=target_job_id,
        process_immediately=process_immediately,
    )
    await db_session.commit()
    return result


@router.get(
    "",
    response_model=ResumeListResponse,
    status_code=status.HTTP_200_OK,
    summary="List and filter resume documents in organization scope",
)
async def list_resumes(
    tenant: Annotated[TenantContext, Depends(require_org_permission("resumes.read"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    resume_service: Annotated[ResumeProcessingService, Depends(get_resume_processing_service)],
    processing_status: ResumeProcessingStatus | None = None,
    source_type: ResumeSourceType | None = None,
    target_job_id: UUID | None = None,
    candidate_id: UUID | None = None,
    search: Annotated[str | None, Query(max_length=200)] = None,
    include_deleted: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ResumeListResponse:
    return await resume_service.list_resumes(
        db_session,
        organization_id=tenant.organization_id,
        processing_status=processing_status,
        source_type=source_type,
        target_job_id=target_job_id,
        candidate_id=candidate_id,
        search=search,
        include_deleted=include_deleted,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{resume_id}",
    response_model=ResumeDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Get resume document metadata, latest job execution stages, and extraction details",
)
async def get_resume_detail(
    resume_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("resumes.read"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    resume_service: Annotated[ResumeProcessingService, Depends(get_resume_processing_service)],
) -> ResumeDetailResponse:
    return await resume_service.get_resume_detail(
        db_session,
        organization_id=tenant.organization_id,
        document_id=resume_id,
    )


@router.get(
    "/{resume_id}/download",
    status_code=status.HTTP_200_OK,
    summary="Securely download original resume file with quarantine and tenant enforcement",
)
async def download_resume(
    resume_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("resumes.download"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    resume_service: Annotated[ResumeProcessingService, Depends(get_resume_processing_service)],
) -> Response:
    data, filename, media_type = await resume_service.download_resume(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        document_id=resume_id,
    )
    await db_session.commit()
    return Response(
        content=data,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.get(
    "/{resume_id}/extraction",
    response_model=ResumeExtractionRead,
    status_code=status.HTTP_200_OK,
    summary="Retrieve extracted text metadata, structured fields, and field-level evidence",
)
async def get_resume_extraction(
    resume_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("resumes.read"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    resume_service: Annotated[ResumeProcessingService, Depends(get_resume_processing_service)],
) -> ResumeExtractionRead:
    return await resume_service.get_resume_extraction(
        db_session,
        organization_id=tenant.organization_id,
        document_id=resume_id,
    )


@router.post(
    "/{resume_id}/reprocess",
    response_model=ResumeDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Enqueue resume document for reprocessing (optionally forcing OCR)",
)
async def reprocess_resume(
    resume_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("resumes.reprocess"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    resume_service: Annotated[ResumeProcessingService, Depends(get_resume_processing_service)],
    payload: ResumeReprocessRequest | None = None,
    process_immediately: Annotated[bool, Query()] = False,
) -> ResumeDetailResponse:
    req = payload or ResumeReprocessRequest()
    detail = await resume_service.reprocess_resume(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        document_id=resume_id,
        payload=req,
        process_immediately=process_immediately,
    )
    await db_session.commit()
    return detail


@router.delete(
    "/{resume_id}",
    response_model=ResumeDocumentRead,
    status_code=status.HTTP_200_OK,
    summary="Soft-delete a resume document and purge stored file bytes",
)
async def delete_resume(
    resume_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("resumes.delete"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    resume_service: Annotated[ResumeProcessingService, Depends(get_resume_processing_service)],
) -> ResumeDocumentRead:
    deleted = await resume_service.delete_resume(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        document_id=resume_id,
    )
    await db_session.commit()
    return deleted
