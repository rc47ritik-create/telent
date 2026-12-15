"""Validated filter, sort, and pagination contracts for application queries."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.modules.applications.models import ApplicationStatus
from app.modules.candidates.models import CandidateSource


class ApplicationSortField(StrEnum):
    """Strict whitelist of sortable application columns."""

    APPLIED_AT = "applied_at"
    LAST_STATUS_CHANGED_AT = "last_status_changed_at"
    CREATED_AT = "created_at"
    UPDATED_AT = "updated_at"
    STATUS = "status"
    REFERENCE_NUMBER = "reference_number"


class ApplicationSortOrder(StrEnum):
    """Sort direction."""

    ASC = "asc"
    DESC = "desc"


class ApplicationFilterParams(BaseModel):
    """Query parameters for filtering, sorting, and paginating applications."""

    model_config = ConfigDict(extra="forbid")

    job_id: UUID | None = None
    candidate_id: UUID | None = None
    status: ApplicationStatus | None = None
    assigned_recruiter_id: UUID | None = None
    assigned_hr_id: UUID | None = None
    source: CandidateSource | None = None
    reference_number: str | None = Field(default=None, max_length=40)
    applied_from: datetime | None = None
    applied_to: datetime | None = None
    updated_from: datetime | None = None
    updated_to: datetime | None = None
    sort_by: ApplicationSortField = ApplicationSortField.APPLIED_AT
    sort_order: ApplicationSortOrder = ApplicationSortOrder.DESC
    limit: int = Field(default=25, ge=1, le=100)
    offset: int = Field(default=0, ge=0)
