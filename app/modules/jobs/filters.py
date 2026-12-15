"""Validated filter, sort, and pagination contracts for job queries."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from app.modules.jobs.models import EmploymentType, JobPriority, JobStatus, WorkArrangement


class JobSortField(StrEnum):
    """Strict whitelist of sortable job columns."""

    CREATED_AT = "created_at"
    UPDATED_AT = "updated_at"
    TITLE = "title"
    PRIORITY = "priority"
    APPLICATION_DEADLINE = "application_deadline"
    OPENINGS_COUNT = "openings_count"
    STATUS = "status"


class SortOrder(StrEnum):
    """Sort direction."""

    ASC = "asc"
    DESC = "desc"


class JobFilterParams(BaseModel):
    """Query parameters for searching, filtering, sorting, and paginating jobs."""

    model_config = ConfigDict(extra="forbid")

    search: str | None = Field(default=None, max_length=200)
    department: str | None = Field(default=None, max_length=120)
    category: str | None = Field(default=None, max_length=120)
    status: JobStatus | None = None
    include_archived: bool = False
    employment_type: EmploymentType | None = None
    work_arrangement: WorkArrangement | None = None
    location: str | None = Field(default=None, max_length=200)
    priority: JobPriority | None = None
    min_experience_lte: Decimal | None = Field(default=None, ge=Decimal("0"))
    max_experience_gte: Decimal | None = Field(default=None, ge=Decimal("0"))
    created_from: datetime | None = None
    created_to: datetime | None = None
    deadline_from: datetime | None = None
    deadline_to: datetime | None = None
    sort_by: JobSortField = JobSortField.CREATED_AT
    sort_order: SortOrder = SortOrder.DESC
    limit: int = Field(default=25, ge=1, le=100)
    offset: int = Field(default=0, ge=0)
