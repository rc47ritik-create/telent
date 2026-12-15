"""Consistent error and shared envelope schemas."""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, Field

from app.core.exceptions import ErrorCode


class ErrorDetail(BaseModel):
    """Structured detail for field-level or dependency-level errors."""

    loc: str | None = Field(default=None, description="Field or dependency path.")
    message: str = Field(description="Human-readable safe description.")
    type: str | None = Field(default=None, description="Machine-readable sub-error type.")


class ErrorResponse(BaseModel):
    """Standardized API error payload."""

    error_code: ErrorCode = Field(description="Stable machine-readable error code.")
    message: str = Field(description="Safe client-facing summary.")
    request_id: str | None = Field(default=None, description="Request trace identifier.")
    correlation_id: str | None = Field(default=None, description="Correlation trace identifier.")
    timestamp: datetime = Field(default_factory=lambda: datetime.now(tz=UTC))
    details: list[ErrorDetail] | None = Field(default=None)
