"""Schemas for health and readiness endpoints."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class HealthStatus(StrEnum):
    """Service and dependency health states."""

    HEALTHY = "healthy"
    UNHEALTHY = "unhealthy"


class LivenessResponse(BaseModel):
    """Process liveness response."""

    status: HealthStatus
    service: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(tz=UTC))


class DependencyCheckResult(BaseModel):
    """Individual dependency readiness status without leaking internal connection details."""

    status: HealthStatus
    latency_ms: float = Field(ge=0.0)
    detail: str | None = None


class ReadinessResponse(BaseModel):
    """Application readiness response aggregating core infrastructure checks."""

    status: HealthStatus
    service: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(tz=UTC))
    checks: dict[str, DependencyCheckResult]
