"""Candidate profile ORM model with duplicate detection and soft-delete/anonymization."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class CandidateSource(StrEnum):
    """Acquisition channels for candidate profiles and applications."""

    MANUAL_ENTRY = "manual_entry"
    REFERRAL = "referral"
    COMPANY_WEBSITE = "company_website"
    JOB_PORTAL = "job_portal"
    EMAIL = "email"
    IMPORT = "import"
    OTHER = "other"


class CandidateProfileStatus(StrEnum):
    """Lifecycle states for candidate profiles."""

    ACTIVE = "active"
    ARCHIVED = "archived"
    ANONYMIZED = "anonymized"


class Candidate(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Organization-scoped reusable candidate profile independent of applications."""

    __tablename__ = "candidates"
    __table_args__ = (
        CheckConstraint("email = lower(btrim(email))", name="candidate_email_normalized"),
        CheckConstraint(
            "source IN ("
            "'manual_entry', 'referral', 'company_website', "
            "'job_portal', 'email', 'import', 'other'"
            ")",
            name="valid_candidate_source",
        ),
        CheckConstraint(
            "profile_status IN ('active', 'archived', 'anonymized')",
            name="valid_candidate_profile_status",
        ),
        CheckConstraint(
            "total_experience_months IS NULL OR total_experience_months >= 0",
            name="non_negative_candidate_exp",
        ),
        Index(
            "uq_candidates_org_email_active",
            "organization_id",
            text("lower(email)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL AND anonymized_at IS NULL"),
        ),
        Index("ix_candidates_org_phone", "organization_id", "normalized_phone"),
        Index(
            "ix_candidates_org_status_created",
            "organization_id",
            "profile_status",
            "created_at",
        ),
        Index("ix_candidates_org_name", "organization_id", "last_name", "first_name"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    first_name: Mapped[str] = mapped_column(String(100), nullable=False)
    last_name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    phone_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    normalized_phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    current_location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    state: Mapped[str | None] = mapped_column(String(100), nullable=True)
    country: Mapped[str | None] = mapped_column(String(100), nullable=True)
    headline: Mapped[str | None] = mapped_column(String(250), nullable=True)
    current_title: Mapped[str | None] = mapped_column(String(160), nullable=True)
    current_employer: Mapped[str | None] = mapped_column(String(160), nullable=True)
    total_experience_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    highest_education: Mapped[str | None] = mapped_column(String(160), nullable=True)
    primary_skills: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    secondary_skills: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    certifications: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    portfolio_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    linkedin_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    github_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    source: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=CandidateSource.MANUAL_ENTRY.value,
        server_default=text("'manual_entry'"),
        index=True,
    )
    profile_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=CandidateProfileStatus.ACTIVE.value,
        server_default=text("'active'"),
        index=True,
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    anonymized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
