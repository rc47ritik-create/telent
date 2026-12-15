"""Tenant-isolated organization recruitment statistics endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth_dependencies import TenantContext, require_org_permission
from app.api.v1.dependencies import get_db_session, get_recruitment_stats_service
from app.modules.applications.schemas import OrganizationRecruitmentStatisticsResponse
from app.services.recruitment_service import RecruitmentStatisticsService

router = APIRouter(prefix="/statistics", tags=["Statistics"])


@router.get(
    "/recruitment",
    response_model=OrganizationRecruitmentStatisticsResponse,
    status_code=status.HTTP_200_OK,
    summary="Get organization-wide job, candidate, and application pipeline statistics",
)
async def get_organization_recruitment_statistics(
    tenant: Annotated[TenantContext, Depends(require_org_permission("jobs.view_statistics"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    stats_service: Annotated[RecruitmentStatisticsService, Depends(get_recruitment_stats_service)],
) -> OrganizationRecruitmentStatisticsResponse:
    return await stats_service.get_organization_statistics(
        db_session,
        organization_id=tenant.organization_id,
    )
