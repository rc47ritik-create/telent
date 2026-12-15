"""Validated filter, sort, and pagination contracts for candidate queries."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from app.modules.candidates.models import CandidateProfileStatus, CandidateSource


class CandidateSortField(StrEnum):
    """Strict whitelist of sortable candidate columns."""

    CREATED_AT = "created_at"
    UPDATED_AT = "updated_at"
    LAST_NAME = "last_name"
    FIRST_NAME = "first_name"
    TOTAL_EXPERIENCE_MONTHS = "total_experience_months"
    PROFILE_STATUS = "profile_status"


class CandidateSortOrder(StrEnum):
    """Sort direction."""

    ASC = "asc"
    DESC = "desc"


class CandidateFilterParams(BaseModel):
    """Query parameters for searching, filtering, sorting, and paginating candidates."""

    model_config = ConfigDict(extra="forbid")

    search: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=320)
    location: str | None = Field(default=None, max_length=200)
    skill: str | None = Field(default=None, max_length=120)
    min_experience_months: int | None = Field(default=None, ge=0, le=960)
    max_experience_months: int | None = Field(default=None, ge=0, le=960)
    highest_education: str | None = Field(default=None, max_length=160)
    source: CandidateSource | None = None
    profile_status: CandidateProfileStatus | None = None
    include_deleted: bool = False
    created_from: datetime | None = None
    created_to: datetime | None = None
    sort_by: CandidateSortField = CandidateSortField.CREATED_AT
    sort_order: CandidateSortOrder = CandidateSortOrder.DESC
    limit: int = Field(default=25, ge=1, le=100)
    offset: int = Field(default=0, ge=0)
