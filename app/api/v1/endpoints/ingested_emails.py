"""Tenant-scoped ingested email inspection and reprocessing endpoints."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth_dependencies import TenantContext, require_org_permission
from app.api.v1.dependencies import get_db_session, get_email_ingestion_service
from app.modules.email_ingestion.models import IngestedEmailStatus
from app.modules.email_ingestion.schemas import (
    EmailSyncTriggerResponse,
    IngestedEmailListResponse,
    IngestedEmailRead,
)
from app.modules.email_ingestion.service import EmailIngestionService

router = APIRouter(prefix="/ingested-emails", tags=["Email Ingestion"])


@router.get(
    "",
    response_model=IngestedEmailListResponse,
    status_code=status.HTTP_200_OK,
    summary="List ingested recruitment emails and attachment processing summaries",
)
async def list_ingested_emails(
    tenant: Annotated[TenantContext, Depends(require_org_permission("email_ingestion.read"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    email_service: Annotated[EmailIngestionService, Depends(get_email_ingestion_service)],
    email_account_id: UUID | None = None,
    email_status: Annotated[IngestedEmailStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> IngestedEmailListResponse:
    return await email_service.list_ingested_emails(
        db_session,
        organization_id=tenant.organization_id,
        email_account_id=email_account_id,
        status=email_status,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{email_id}",
    response_model=IngestedEmailRead,
    status_code=status.HTTP_200_OK,
    summary="Inspect an ingested email and its extracted attachment metadata",
)
async def get_ingested_email(
    email_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("email_ingestion.read"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    email_service: Annotated[EmailIngestionService, Depends(get_email_ingestion_service)],
) -> IngestedEmailRead:
    return await email_service.get_ingested_email(
        db_session,
        organization_id=tenant.organization_id,
        email_id=email_id,
    )


@router.post(
    "/{email_id}/reprocess",
    response_model=EmailSyncTriggerResponse,
    status_code=status.HTTP_200_OK,
    summary="Reprocess resume attachments for an ingested email",
)
async def reprocess_ingested_email(
    email_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_org_permission("email_ingestion.reprocess"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    email_service: Annotated[EmailIngestionService, Depends(get_email_ingestion_service)],
) -> EmailSyncTriggerResponse:
    result = await email_service.reprocess_ingested_email(
        db_session,
        actor=tenant.principal,
        organization_id=tenant.organization_id,
        email_id=email_id,
    )
    await db_session.commit()
    return result
