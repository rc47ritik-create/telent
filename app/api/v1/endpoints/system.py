"""System metadata endpoint."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.v1.dependencies import get_system_service
from app.schemas.system import SystemInfoResponse
from app.services.system_service import SystemService

router = APIRouter(prefix="/system", tags=["System"])


@router.get(
    "",
    response_model=SystemInfoResponse,
    status_code=status.HTTP_200_OK,
    summary="Safe system metadata",
    description="Returns non-sensitive application version, environment, and capability metadata.",
)
async def get_system_info(
    system_service: Annotated[SystemService, Depends(get_system_service)],
) -> SystemInfoResponse:
    """Return sanitized application metadata."""
    return system_service.get_system_info()
