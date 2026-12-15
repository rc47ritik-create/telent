"""Job Application and immutable Status History ORM models."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class ApplicationStatus(StrEnum):
    """Initial M3 recruitment workflow stages (extensible for M7 interviews)."""

    RECEIVED = "received"
    UNDER_REVIEW = "under_review"
    SHORTLISTED = "shortlisted"
    ON_HOLD = "on_hold"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"
    HIRED = "hired"


class Application(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Connects a Candidate profile to a Job within a single Organization."""

    __tablename__ = "applications"
    __table_args__ = (
        UniqueConstraint("organization_id", "reference_number", name="uq_applications_org_ref"),
        CheckConstraint(
            "status IN ("
            "'received', 'under_review', 'shortlisted', "
            "'on_hold', 'rejected', 'withdrawn', 'hired'"
            ")",
            name="valid_application_status",
        ),
        CheckConstraint(
            "source IN ("
            "'manual_entry', 'referral', 'company_website', "
            "'job_portal', 'email', 'import', 'other'"
            ")",
            name="valid_application_source",
        ),
        Index(
            "uq_applications_active_job_candidate",
            "organization_id",
            "job_id",
            "candidate_id",
            unique=True,
            postgresql_where=text("status NOT IN ('withdrawn', 'rejected')"),
        ),
        Index("ix_applications_org_job_status", "organization_id", "job_id", "status"),
        Index("ix_applications_org_candidate", "organization_id", "candidate_id"),
        Index("ix_applications_org_recruiter", "organization_id", "assigned_recruiter_id"),
        Index("ix_applications_org_hr", "organization_id", "assigned_hr_id"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    job_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("jobs.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    candidate_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("candidates.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    reference_number: Mapped[str] = mapped_column(String(40), nullable=False)
    source: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="manual_entry",
        server_default=text("'manual_entry'"),
        index=True,
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ApplicationStatus.RECEIVED.value,
        server_default=text("'received'"),
        index=True,
    )
    assigned_recruiter_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    assigned_hr_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    applied_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )
    last_status_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )
    internal_remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class ApplicationStatusHistory(UUIDPrimaryKeyMixin, Base):
    """Immutable audit timeline of every application status transition."""

    __tablename__ = "application_status_history"
    __table_args__ = (
        Index("ix_app_history_org_app_changed", "organization_id", "application_id", "changed_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    application_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("applications.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    previous_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    new_status: Mapped[str] = mapped_column(String(32), nullable=False)
    changed_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )
    reason: Mapped[str] = mapped_column(String(300), nullable=False)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_reopen: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
