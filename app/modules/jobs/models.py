"""Jobs and structured job requirements ORM models."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class JobStatus(StrEnum):
    """Job opening lifecycle states."""

    DRAFT = "draft"
    OPEN = "open"
    PAUSED = "paused"
    CLOSED = "closed"
    ARCHIVED = "archived"


class EmploymentType(StrEnum):
    """Supported employment contract types."""

    FULL_TIME = "full_time"
    PART_TIME = "part_time"
    CONTRACT = "contract"
    INTERNSHIP = "internship"
    TEMPORARY = "temporary"
    FREELANCE = "freelance"


class WorkArrangement(StrEnum):
    """Supported workplace modes."""

    ONSITE = "onsite"
    REMOTE = "remote"
    HYBRID = "hybrid"


class JobPriority(StrEnum):
    """Hiring priority levels."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


class RequirementCategory(StrEnum):
    """Structured competency categories for M5/M6 compatibility."""

    TECHNICAL_SKILL = "technical_skill"
    SOFT_SKILL = "soft_skill"
    EDUCATION = "education"
    CERTIFICATION = "certification"
    EXPERIENCE = "experience"
    TOOL_TECHNOLOGY = "tool_technology"
    ADDITIONAL = "additional"


class RequirementLevel(StrEnum):
    """Whether a job requirement is mandatory or preferred."""

    REQUIRED = "required"
    PREFERRED = "preferred"


class ImportanceLevel(StrEnum):
    """Relative competency importance."""

    MUST_HAVE = "must_have"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Job(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Tenant-scoped job opening with structured requirements and lifecycle controls."""

    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("organization_id", "job_code", name="uq_jobs_org_job_code"),
        CheckConstraint(
            "status IN ('draft', 'open', 'paused', 'closed', 'archived')",
            name="valid_job_status",
        ),
        CheckConstraint(
            "employment_type IN ("
            "'full_time', 'part_time', 'contract', 'internship', 'temporary', 'freelance'"
            ")",
            name="valid_job_employment_type",
        ),
        CheckConstraint(
            "work_arrangement IN ('onsite', 'remote', 'hybrid')",
            name="valid_job_work_arrangement",
        ),
        CheckConstraint(
            "priority IN ('low', 'medium', 'high', 'urgent')",
            name="valid_job_priority",
        ),
        CheckConstraint("min_experience_years >= 0", name="non_negative_min_exp"),
        CheckConstraint(
            "max_experience_years IS NULL OR max_experience_years >= min_experience_years",
            name="valid_experience_range",
        ),
        CheckConstraint("openings_count >= 1", name="positive_openings_count"),
        CheckConstraint(
            "salary_min IS NULL OR salary_min >= 0",
            name="non_negative_salary_min",
        ),
        CheckConstraint(
            "salary_max IS NULL OR salary_min IS NULL OR salary_max >= salary_min",
            name="valid_salary_range",
        ),
        Index("ix_jobs_org_status_created", "organization_id", "status", "created_at"),
        Index("ix_jobs_org_dept_status", "organization_id", "department", "status"),
        Index("ix_jobs_org_category_status", "organization_id", "category", "status"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    job_code: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    department: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    responsibilities: Mapped[str] = mapped_column(Text, nullable=False)
    required_skills: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    preferred_skills: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    required_qualifications: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    preferred_qualifications: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    min_experience_years: Mapped[Decimal] = mapped_column(
        Numeric(4, 1), nullable=False, default=Decimal("0.0"), server_default=text("0.0")
    )
    max_experience_years: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    employment_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    work_arrangement: Mapped[str] = mapped_column(String(32), nullable=False)
    location: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    openings_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    salary_min: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    salary_max: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    salary_currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    application_deadline: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    priority: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=JobPriority.MEDIUM.value,
        server_default=text("'medium'"),
    )
    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=JobStatus.DRAFT.value,
        server_default=text("'draft'"),
        index=True,
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    updated_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class JobRequirement(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Structured competency/requirement entry attached to a Job (for M5/M6 readiness)."""

    __tablename__ = "job_requirements"
    __table_args__ = (
        UniqueConstraint("job_id", "category", "name", name="uq_job_req_job_cat_name"),
        CheckConstraint(
            "category IN ("
            "'technical_skill', 'soft_skill', 'education', 'certification', "
            "'experience', 'tool_technology', 'additional'"
            ")",
            name="valid_requirement_category",
        ),
        CheckConstraint(
            "requirement_level IN ('required', 'preferred')",
            name="valid_requirement_level",
        ),
        CheckConstraint(
            "importance IN ('must_have', 'high', 'medium', 'low')",
            name="valid_requirement_importance",
        ),
        CheckConstraint("min_years IS NULL OR min_years >= 0", name="non_negative_req_min_years"),
        CheckConstraint(
            "weight IS NULL OR (weight >= 0 AND weight <= 100)",
            name="valid_req_weight",
        ),
        Index("ix_job_requirements_org_job_cat", "organization_id", "job_id", "category"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    job_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    requirement_level: Mapped[str] = mapped_column(
        String(16), nullable=False, default=RequirementLevel.REQUIRED.value
    )
    importance: Mapped[str] = mapped_column(
        String(16), nullable=False, default=ImportanceLevel.MEDIUM.value
    )
    min_years: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    weight: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    display_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
