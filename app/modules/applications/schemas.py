"""Pydantic v2 schemas for job applications, status transitions, and team assignments."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.common.pagination import PageMeta
from app.modules.applications.models import ApplicationStatus
from app.modules.candidates.models import CandidateSource


class ApplicationCreate(BaseModel):
    """Validated payload for creating a job application linking a candidate to a job."""

    model_config = ConfigDict(extra="forbid")

    job_id: UUID
    candidate_id: UUID
    source: CandidateSource = CandidateSource.MANUAL_ENTRY
    internal_remarks: str | None = Field(default=None, max_length=5000)
    assigned_recruiter_id: UUID | None = None
    assigned_hr_id: UUID | None = None
    allow_reapplication: bool = False

    @field_validator("internal_remarks")
    @classmethod
    def normalize_remarks(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class ApplicationUpdate(BaseModel):
    """Partial update payload for non-workflow metadata on an application."""

    model_config = ConfigDict(extra="forbid")

    source: CandidateSource | None = None
    internal_remarks: str | None = Field(default=None, max_length=5000)

    @field_validator("internal_remarks")
    @classmethod
    def normalize_remarks(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class ApplicationStatusChangeRequest(BaseModel):
    """Workflow status transition payload requiring an explicit audit reason."""

    model_config = ConfigDict(extra="forbid")

    status: ApplicationStatus
    reason: str = Field(min_length=3, max_length=300)
    comment: str | None = Field(default=None, max_length=5000)
    reopen: bool = False

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("Reason must contain at least 3 non-whitespace characters.")
        return cleaned

    @field_validator("comment")
    @classmethod
    def normalize_comment(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class AssignUserRequest(BaseModel):
    """Assign or unassign an organization member to an application."""

    model_config = ConfigDict(extra="forbid")

    user_id: UUID | None = None


class ApplicationStatusHistoryRead(BaseModel):
    """Serialized immutable application status transition entry."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    application_id: UUID
    previous_status: ApplicationStatus | None
    new_status: ApplicationStatus
    changed_by_user_id: UUID | None
    changed_at: datetime
    reason: str
    comment: str | None
    is_reopen: bool


class ApplicationRead(BaseModel):
    """Serialized job application representation."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    job_id: UUID
    candidate_id: UUID
    reference_number: str
    source: CandidateSource
    status: ApplicationStatus
    assigned_recruiter_id: UUID | None
    assigned_hr_id: UUID | None
    applied_at: datetime
    last_status_changed_at: datetime
    internal_remarks: str | None
    created_by_user_id: UUID | None
    created_at: datetime
    updated_at: datetime


class ApplicationListResponse(BaseModel):
    """Paginated application listing envelope."""

    items: list[ApplicationRead]
    meta: PageMeta


class OrganizationRecruitmentStatisticsResponse(BaseModel):
    """Organization-wide M3 recruitment pipeline dashboard summary."""

    organization_id: UUID
    total_jobs: int
    jobs_by_status: dict[str, int]
    total_candidates: int
    active_candidates: int
    total_applications: int
    applications_by_status: dict[str, int]
