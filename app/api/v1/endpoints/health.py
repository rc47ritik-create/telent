"""Health and readiness API endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi.responses import ORJSONResponse

from app.api.v1.dependencies import get_health_service
from app.schemas.health import LivenessResponse, ReadinessResponse
from app.services.health_service import HealthService

router = APIRouter(prefix="/health", tags=["Health"])


@router.get(
    "/live",
    response_model=LivenessResponse,
    status_code=status.HTTP_200_OK,
    summary="Process liveness probe",
    description="Indicates whether the FastAPI application process is responsive.",
)
async def liveness_probe(
    health_service: Annotated[HealthService, Depends(get_health_service)],
) -> LivenessResponse:
    """Return process liveness status."""
    return health_service.check_liveness()


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    status_code=status.HTTP_200_OK,
    responses={
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ReadinessResponse,
            "description": "One or more required dependencies are unavailable.",
        }
    },
    summary="Application readiness probe",
    description=(
        "Verifies PostgreSQL (including pgvector) and Redis connectivity "
        "within bounded timeouts."
    ),
)
async def readiness_probe(
    health_service: Annotated[HealthService, Depends(get_health_service)],
) -> ORJSONResponse:
    """Return aggregated dependency readiness with 200 or 503 status."""
    payload, is_healthy = await health_service.check_readiness()
    http_status = status.HTTP_200_OK if is_healthy else status.HTTP_503_SERVICE_UNAVAILABLE
    return ORJSONResponse(
        status_code=http_status,
        content=payload.model_dump(mode="json"),
    )
