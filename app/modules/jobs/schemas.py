"""Pydantic v2 schemas for job requisitions, requirements, and job pipeline statistics."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.common.pagination import PageMeta
from app.modules.jobs.models import (
    EmploymentType,
    ImportanceLevel,
    JobPriority,
    JobStatus,
    RequirementCategory,
    RequirementLevel,
    WorkArrangement,
)


def _clean_str_list(values: list[str]) -> list[str]:
    """Strip whitespace, remove blanks, and deduplicate preserving first-seen order."""
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in values:
        item = raw.strip()
        if not item:
            continue
        key = item.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(item)
    return cleaned


class JobRequirementItem(BaseModel):
    """Structured skill, qualification, or competency requirement attached to a job."""

    model_config = ConfigDict(extra="forbid")

    category: RequirementCategory
    name: str = Field(min_length=1, max_length=160)
    requirement_level: RequirementLevel = RequirementLevel.REQUIRED
    importance: ImportanceLevel = ImportanceLevel.MEDIUM
    min_years: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("70"))
    weight: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("100"))
    description: str | None = Field(default=None, max_length=2000)
    display_order: int = Field(default=0, ge=0, le=1000)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Requirement name cannot be blank.")
        return cleaned

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class JobRequirementsPutRequest(BaseModel):
    """Replace the structured requirement set for a job opening."""

    model_config = ConfigDict(extra="forbid")

    requirements: list[JobRequirementItem] = Field(max_length=100)

    @model_validator(mode="after")
    def validate_unique_requirements(self) -> JobRequirementsPutRequest:
        seen: set[tuple[str, str]] = set()
        for item in self.requirements:
            key = (item.category.value, item.name.lower())
            if key in seen:
                raise ValueError(
                    f"Duplicate requirement '{item.name}' in category '{item.category.value}'."
                )
            seen.add(key)
        return self


class JobRequirementRead(BaseModel):
    """Serialized structured job requirement."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    job_id: UUID
    category: RequirementCategory
    name: str
    requirement_level: RequirementLevel
    importance: ImportanceLevel
    min_years: Decimal | None
    weight: Decimal | None
    description: str | None
    display_order: int
    created_at: datetime
    updated_at: datetime


class JobCreate(BaseModel):
    """Validated payload for creating a job opening (organization resolved from auth context)."""

    model_config = ConfigDict(extra="forbid")

    job_code: str = Field(min_length=2, max_length=64)
    title: str = Field(min_length=2, max_length=200)
    department: str = Field(min_length=1, max_length=120)
    category: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=10, max_length=20000)
    responsibilities: str = Field(min_length=5, max_length=20000)
    required_skills: list[str] = Field(default_factory=list, max_length=100)
    preferred_skills: list[str] = Field(default_factory=list, max_length=100)
    required_qualifications: list[str] = Field(default_factory=list, max_length=100)
    preferred_qualifications: list[str] = Field(default_factory=list, max_length=100)
    min_experience_years: Decimal = Field(default=Decimal("0.0"), ge=Decimal("0"), le=Decimal("70"))
    max_experience_years: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("70"))
    employment_type: EmploymentType
    work_arrangement: WorkArrangement
    location: str = Field(min_length=2, max_length=200)
    openings_count: int = Field(default=1, ge=1, le=10000)
    salary_min: Decimal | None = Field(default=None, ge=Decimal("0"))
    salary_max: Decimal | None = Field(default=None, ge=Decimal("0"))
    salary_currency: str | None = Field(default=None, min_length=3, max_length=8)
    application_deadline: datetime | None = None
    priority: JobPriority = JobPriority.MEDIUM
    requirements: list[JobRequirementItem] = Field(default_factory=list, max_length=100)

    @field_validator("job_code", "title", "department", "category", "location")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned

    @field_validator("description", "responsibilities")
    @classmethod
    def strip_body_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned

    @field_validator(
        "required_skills",
        "preferred_skills",
        "required_qualifications",
        "preferred_qualifications",
    )
    @classmethod
    def normalize_string_lists(cls, value: list[str]) -> list[str]:
        return _clean_str_list(value)

    @field_validator("salary_currency")
    @classmethod
    def normalize_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        if not cleaned.isalpha():
            raise ValueError("Currency code must contain only alphabetic characters.")
        return cleaned

    @model_validator(mode="after")
    def validate_ranges_and_requirements(self) -> JobCreate:
        if (
            self.max_experience_years is not None
            and self.max_experience_years < self.min_experience_years
        ):
            raise ValueError("max_experience_years must be >= min_experience_years.")
        if (
            self.salary_min is not None
            and self.salary_max is not None
            and self.salary_max < self.salary_min
        ):
            raise ValueError("salary_max must be >= salary_min.")
        seen: set[tuple[str, str]] = set()
        for item in self.requirements:
            key = (item.category.value, item.name.lower())
            if key in seen:
                raise ValueError(
                    f"Duplicate requirement '{item.name}' in category '{item.category.value}'."
                )
            seen.add(key)
        return self


class JobUpdate(BaseModel):
    """Partial update payload for a job opening."""

    model_config = ConfigDict(extra="forbid")

    job_code: str | None = Field(default=None, min_length=2, max_length=64)
    title: str | None = Field(default=None, min_length=2, max_length=200)
    department: str | None = Field(default=None, min_length=1, max_length=120)
    category: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, min_length=10, max_length=20000)
    responsibilities: str | None = Field(default=None, min_length=5, max_length=20000)
    required_skills: list[str] | None = Field(default=None, max_length=100)
    preferred_skills: list[str] | None = Field(default=None, max_length=100)
    required_qualifications: list[str] | None = Field(default=None, max_length=100)
    preferred_qualifications: list[str] | None = Field(default=None, max_length=100)
    min_experience_years: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("70"))
    max_experience_years: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("70"))
    employment_type: EmploymentType | None = None
    work_arrangement: WorkArrangement | None = None
    location: str | None = Field(default=None, min_length=2, max_length=200)
    openings_count: int | None = Field(default=None, ge=1, le=10000)
    salary_min: Decimal | None = Field(default=None, ge=Decimal("0"))
    salary_max: Decimal | None = Field(default=None, ge=Decimal("0"))
    salary_currency: str | None = Field(default=None, min_length=3, max_length=8)
    application_deadline: datetime | None = None
    priority: JobPriority | None = None

    @field_validator(
        "job_code",
        "title",
        "department",
        "category",
        "location",
        "description",
        "responsibilities",
    )
    @classmethod
    def strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned

    @field_validator(
        "required_skills",
        "preferred_skills",
        "required_qualifications",
        "preferred_qualifications",
    )
    @classmethod
    def normalize_optional_lists(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return _clean_str_list(value)

    @field_validator("salary_currency")
    @classmethod
    def normalize_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        if not cleaned.isalpha():
            raise ValueError("Currency code must contain only alphabetic characters.")
        return cleaned


class JobStatusTransitionRequest(BaseModel):
    """Optional rationale accompanying a job lifecycle transition."""

    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=300)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class JobRead(BaseModel):
    """Serialized job opening representation."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    job_code: str
    title: str
    department: str
    category: str
    description: str
    responsibilities: str
    required_skills: list[str]
    preferred_skills: list[str]
    required_qualifications: list[str]
    preferred_qualifications: list[str]
    min_experience_years: Decimal
    max_experience_years: Decimal | None
    employment_type: EmploymentType
    work_arrangement: WorkArrangement
    location: str
    openings_count: int
    salary_min: Decimal | None
    salary_max: Decimal | None
    salary_currency: str | None
    application_deadline: datetime | None
    priority: JobPriority
    status: JobStatus
    published_at: datetime | None
    closed_at: datetime | None
    archived_at: datetime | None
    created_by_user_id: UUID | None
    updated_by_user_id: UUID | None
    created_at: datetime
    updated_at: datetime
    requirements: list[JobRequirementRead] = Field(default_factory=list)


class JobListResponse(BaseModel):
    """Paginated job listing envelope."""

    items: list[JobRead]
    meta: PageMeta


class JobStatisticsResponse(BaseModel):
    """Aggregated application pipeline metrics for a specific job."""

    job_id: UUID
    organization_id: UUID
    job_code: str
    title: str
    status: JobStatus
    openings_count: int
    total_applications: int
    status_counts: dict[str, int]
    assigned_applications: int
    unassigned_applications: int
    last_application_at: datetime | None
