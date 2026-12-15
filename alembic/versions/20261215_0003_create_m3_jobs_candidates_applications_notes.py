"""Create M3 jobs, job_requirements, candidates, applications, history, notes & RBAC permissions.

Revision ID: 20261215_0003
Revises: 20261215_0002
Create Date: 2026-12-15 10:00:00+00:00
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261215_0003"
down_revision: str | None = "20261215_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NEW_M3_PERMISSIONS: tuple[tuple[str, str, str, str], ...] = (
    (
        "jobs.publish",
        "jobs",
        "publish",
        "Publish or reopen job requisitions within authorized organization.",
    ),
    (
        "jobs.pause",
        "jobs",
        "pause",
        "Pause open job requisitions within authorized organization.",
    ),
    (
        "jobs.close",
        "jobs",
        "close",
        "Close job requisitions within authorized organization.",
    ),
    (
        "jobs.archive",
        "jobs",
        "archive",
        "Archive closed or draft job requisitions within authorized organization.",
    ),
    (
        "jobs.manage_requirements",
        "jobs",
        "manage_requirements",
        "Create or replace structured requirements for job requisitions.",
    ),
    (
        "jobs.view_statistics",
        "jobs",
        "view_statistics",
        "View application pipeline statistics for jobs and organization.",
    ),
    (
        "candidates.delete",
        "candidates",
        "delete",
        "Soft-delete or anonymize candidate profiles within authorized organization.",
    ),
    (
        "candidates.view_history",
        "candidates",
        "view_history",
        "View candidate profile and application timeline history.",
    ),
    (
        "candidates.manage_notes",
        "candidates",
        "manage_notes",
        "Create, edit, or delete internal recruitment notes on candidate profiles.",
    ),
    (
        "applications.create",
        "applications",
        "create",
        "Create job applications linking candidates to open jobs.",
    ),
    (
        "applications.read",
        "applications",
        "read",
        "View job applications within authorized organization.",
    ),
    (
        "applications.update",
        "applications",
        "update",
        "Update application remarks or source metadata.",
    ),
    (
        "applications.change_status",
        "applications",
        "change_status",
        "Transition job application workflow statuses.",
    ),
    (
        "applications.assign_recruiter",
        "applications",
        "assign_recruiter",
        "Assign an authorized recruiter to an application.",
    ),
    (
        "applications.assign_hr",
        "applications",
        "assign_hr",
        "Assign an authorized HR manager to an application.",
    ),
    (
        "applications.view_history",
        "applications",
        "view_history",
        "View immutable application status transition history.",
    ),
    (
        "applications.manage_notes",
        "applications",
        "manage_notes",
        "Create, edit, or delete internal recruitment notes on applications.",
    ),
)

_ALL_M3_PERM_KEYS: tuple[str, ...] = tuple(p[0] for p in _NEW_M3_PERMISSIONS)

_ROLE_TO_M3_PERMS: dict[str, tuple[str, ...]] = {
    "platform_admin": _ALL_M3_PERM_KEYS,
    "organization_admin": _ALL_M3_PERM_KEYS,
    "recruiter": (
        "jobs.publish",
        "jobs.pause",
        "jobs.close",
        "jobs.manage_requirements",
        "jobs.view_statistics",
        "candidates.view_history",
        "candidates.manage_notes",
        "applications.create",
        "applications.read",
        "applications.update",
        "applications.change_status",
        "applications.assign_recruiter",
        "applications.assign_hr",
        "applications.view_history",
        "applications.manage_notes",
    ),
    "hr_manager": (
        "jobs.view_statistics",
        "candidates.view_history",
        "candidates.manage_notes",
        "applications.read",
        "applications.change_status",
        "applications.assign_hr",
        "applications.view_history",
        "applications.manage_notes",
    ),
}


def upgrade() -> None:
    """Create M3 recruitment tables and seed M3 granular RBAC permissions."""
    # 1. jobs
    op.create_table(
        "jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("job_code", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("department", sa.String(length=120), nullable=False),
        sa.Column("category", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("responsibilities", sa.Text(), nullable=False),
        sa.Column(
            "required_skills",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "preferred_skills",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "required_qualifications",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "preferred_qualifications",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "min_experience_years",
            sa.Numeric(precision=4, scale=1),
            server_default=sa.text("0.0"),
            nullable=False,
        ),
        sa.Column("max_experience_years", sa.Numeric(precision=4, scale=1), nullable=True),
        sa.Column("employment_type", sa.String(length=32), nullable=False),
        sa.Column("work_arrangement", sa.String(length=32), nullable=False),
        sa.Column("location", sa.String(length=200), nullable=False),
        sa.Column(
            "openings_count",
            sa.Integer(),
            server_default=sa.text("1"),
            nullable=False,
        ),
        sa.Column("salary_min", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("salary_max", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("salary_currency", sa.String(length=8), nullable=True),
        sa.Column("application_deadline", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "priority",
            sa.String(length=16),
            server_default=sa.text("'medium'"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=16),
            server_default=sa.text("'draft'"),
            nullable=False,
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'open', 'paused', 'closed', 'archived')",
            name=op.f("ck_jobs_valid_job_status"),
        ),
        sa.CheckConstraint(
            "employment_type IN ("
            "'full_time', 'part_time', 'contract', 'internship', 'temporary', 'freelance'"
            ")",
            name=op.f("ck_jobs_valid_job_employment_type"),
        ),
        sa.CheckConstraint(
            "work_arrangement IN ('onsite', 'remote', 'hybrid')",
            name=op.f("ck_jobs_valid_job_work_arrangement"),
        ),
        sa.CheckConstraint(
            "priority IN ('low', 'medium', 'high', 'urgent')",
            name=op.f("ck_jobs_valid_job_priority"),
        ),
        sa.CheckConstraint("min_experience_years >= 0", name=op.f("ck_jobs_non_negative_min_exp")),
        sa.CheckConstraint(
            "max_experience_years IS NULL OR max_experience_years >= min_experience_years",
            name=op.f("ck_jobs_valid_experience_range"),
        ),
        sa.CheckConstraint("openings_count >= 1", name=op.f("ck_jobs_positive_openings_count")),
        sa.CheckConstraint(
            "salary_min IS NULL OR salary_min >= 0",
            name=op.f("ck_jobs_non_negative_salary_min"),
        ),
        sa.CheckConstraint(
            "salary_max IS NULL OR salary_min IS NULL OR salary_max >= salary_min",
            name=op.f("ck_jobs_valid_salary_range"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_jobs_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_jobs_created_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_user_id"],
            ["users.id"],
            name=op.f("fk_jobs_updated_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_jobs")),
        sa.UniqueConstraint("organization_id", "job_code", name="uq_jobs_org_job_code"),
    )
    op.create_index(op.f("ix_jobs_organization_id"), "jobs", ["organization_id"], unique=False)
    op.create_index(op.f("ix_jobs_title"), "jobs", ["title"], unique=False)
    op.create_index(op.f("ix_jobs_department"), "jobs", ["department"], unique=False)
    op.create_index(op.f("ix_jobs_category"), "jobs", ["category"], unique=False)
    op.create_index(op.f("ix_jobs_employment_type"), "jobs", ["employment_type"], unique=False)
    op.create_index(op.f("ix_jobs_location"), "jobs", ["location"], unique=False)
    op.create_index(
        op.f("ix_jobs_application_deadline"), "jobs", ["application_deadline"], unique=False
    )
    op.create_index(op.f("ix_jobs_status"), "jobs", ["status"], unique=False)
    op.create_index(
        "ix_jobs_org_status_created", "jobs", ["organization_id", "status", "created_at"]
    )
    op.create_index("ix_jobs_org_dept_status", "jobs", ["organization_id", "department", "status"])
    op.create_index(
        "ix_jobs_org_category_status", "jobs", ["organization_id", "category", "status"]
    )

    # 2. job_requirements
    op.create_table(
        "job_requirements",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("requirement_level", sa.String(length=16), nullable=False),
        sa.Column("importance", sa.String(length=16), nullable=False),
        sa.Column("min_years", sa.Numeric(precision=4, scale=1), nullable=True),
        sa.Column("weight", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("display_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "category IN ("
            "'technical_skill', 'soft_skill', 'education', 'certification', "
            "'experience', 'tool_technology', 'additional'"
            ")",
            name=op.f("ck_job_requirements_valid_requirement_category"),
        ),
        sa.CheckConstraint(
            "requirement_level IN ('required', 'preferred')",
            name=op.f("ck_job_requirements_valid_requirement_level"),
        ),
        sa.CheckConstraint(
            "importance IN ('must_have', 'high', 'medium', 'low')",
            name=op.f("ck_job_requirements_valid_requirement_importance"),
        ),
        sa.CheckConstraint(
            "min_years IS NULL OR min_years >= 0",
            name=op.f("ck_job_requirements_non_negative_req_min_years"),
        ),
        sa.CheckConstraint(
            "weight IS NULL OR (weight >= 0 AND weight <= 100)",
            name=op.f("ck_job_requirements_valid_req_weight"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_job_requirements_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name=op.f("fk_job_requirements_job_id_jobs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job_requirements")),
        sa.UniqueConstraint("job_id", "category", "name", name="uq_job_req_job_cat_name"),
    )
    op.create_index(
        op.f("ix_job_requirements_organization_id"),
        "job_requirements",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_job_requirements_job_id"), "job_requirements", ["job_id"], unique=False
    )
    op.create_index(
        "ix_job_requirements_org_job_cat",
        "job_requirements",
        ["organization_id", "job_id", "category"],
    )

    # 3. candidates
    op.create_table(
        "candidates",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("first_name", sa.String(length=100), nullable=False),
        sa.Column("last_name", sa.String(length=100), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("phone_number", sa.String(length=32), nullable=True),
        sa.Column("normalized_phone", sa.String(length=32), nullable=True),
        sa.Column("current_location", sa.String(length=200), nullable=True),
        sa.Column("city", sa.String(length=100), nullable=True),
        sa.Column("state", sa.String(length=100), nullable=True),
        sa.Column("country", sa.String(length=100), nullable=True),
        sa.Column("headline", sa.String(length=250), nullable=True),
        sa.Column("current_title", sa.String(length=160), nullable=True),
        sa.Column("current_employer", sa.String(length=160), nullable=True),
        sa.Column("total_experience_months", sa.Integer(), nullable=True),
        sa.Column("highest_education", sa.String(length=160), nullable=True),
        sa.Column(
            "primary_skills",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "secondary_skills",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "certifications",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("portfolio_url", sa.String(length=500), nullable=True),
        sa.Column("linkedin_url", sa.String(length=500), nullable=True),
        sa.Column("github_url", sa.String(length=500), nullable=True),
        sa.Column(
            "source",
            sa.String(length=32),
            server_default=sa.text("'manual_entry'"),
            nullable=False,
        ),
        sa.Column(
            "profile_status",
            sa.String(length=32),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("anonymized_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "email = lower(btrim(email))",
            name=op.f("ck_candidates_candidate_email_normalized"),
        ),
        sa.CheckConstraint(
            "source IN ("
            "'manual_entry', 'referral', 'company_website', "
            "'job_portal', 'email', 'import', 'other'"
            ")",
            name=op.f("ck_candidates_valid_candidate_source"),
        ),
        sa.CheckConstraint(
            "profile_status IN ('active', 'archived', 'anonymized')",
            name=op.f("ck_candidates_valid_candidate_profile_status"),
        ),
        sa.CheckConstraint(
            "total_experience_months IS NULL OR total_experience_months >= 0",
            name=op.f("ck_candidates_non_negative_candidate_exp"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_candidates_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_candidates_created_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_candidates")),
    )
    op.create_index(
        op.f("ix_candidates_organization_id"), "candidates", ["organization_id"], unique=False
    )
    op.create_index(op.f("ix_candidates_source"), "candidates", ["source"], unique=False)
    op.create_index(
        op.f("ix_candidates_profile_status"), "candidates", ["profile_status"], unique=False
    )
    op.create_index(
        "uq_candidates_org_email_active",
        "candidates",
        ["organization_id", sa.text("lower(email)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL AND anonymized_at IS NULL"),
    )
    op.create_index(
        "ix_candidates_org_phone", "candidates", ["organization_id", "normalized_phone"]
    )
    op.create_index(
        "ix_candidates_org_status_created",
        "candidates",
        ["organization_id", "profile_status", "created_at"],
    )
    op.create_index(
        "ix_candidates_org_name", "candidates", ["organization_id", "last_name", "first_name"]
    )

    # 4. applications
    op.create_table(
        "applications",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("candidate_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("reference_number", sa.String(length=40), nullable=False),
        sa.Column(
            "source",
            sa.String(length=32),
            server_default=sa.text("'manual_entry'"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'received'"),
            nullable=False,
        ),
        sa.Column("assigned_recruiter_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("assigned_hr_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "applied_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "last_status_changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("internal_remarks", sa.Text(), nullable=True),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ("
            "'received', 'under_review', 'shortlisted', "
            "'on_hold', 'rejected', 'withdrawn', 'hired'"
            ")",
            name=op.f("ck_applications_valid_application_status"),
        ),
        sa.CheckConstraint(
            "source IN ("
            "'manual_entry', 'referral', 'company_website', "
            "'job_portal', 'email', 'import', 'other'"
            ")",
            name=op.f("ck_applications_valid_application_source"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_applications_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name=op.f("fk_applications_job_id_jobs"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["candidates.id"],
            name=op.f("fk_applications_candidate_id_candidates"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["assigned_recruiter_id"],
            ["users.id"],
            name=op.f("fk_applications_assigned_recruiter_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["assigned_hr_id"],
            ["users.id"],
            name=op.f("fk_applications_assigned_hr_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_applications_created_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_applications")),
        sa.UniqueConstraint("organization_id", "reference_number", name="uq_applications_org_ref"),
    )
    op.create_index(
        op.f("ix_applications_organization_id"), "applications", ["organization_id"], unique=False
    )
    op.create_index(op.f("ix_applications_job_id"), "applications", ["job_id"], unique=False)
    op.create_index(
        op.f("ix_applications_candidate_id"), "applications", ["candidate_id"], unique=False
    )
    op.create_index(op.f("ix_applications_source"), "applications", ["source"], unique=False)
    op.create_index(op.f("ix_applications_status"), "applications", ["status"], unique=False)
    op.create_index(
        op.f("ix_applications_assigned_recruiter_id"),
        "applications",
        ["assigned_recruiter_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_applications_assigned_hr_id"), "applications", ["assigned_hr_id"], unique=False
    )
    op.create_index(
        op.f("ix_applications_applied_at"), "applications", ["applied_at"], unique=False
    )
    op.create_index(
        op.f("ix_applications_last_status_changed_at"),
        "applications",
        ["last_status_changed_at"],
        unique=False,
    )
    op.create_index(
        "uq_applications_active_job_candidate",
        "applications",
        ["organization_id", "job_id", "candidate_id"],
        unique=True,
        postgresql_where=sa.text("status NOT IN ('withdrawn', 'rejected')"),
    )
    op.create_index(
        "ix_applications_org_job_status",
        "applications",
        ["organization_id", "job_id", "status"],
    )
    op.create_index(
        "ix_applications_org_candidate",
        "applications",
        ["organization_id", "candidate_id"],
    )
    op.create_index(
        "ix_applications_org_recruiter",
        "applications",
        ["organization_id", "assigned_recruiter_id"],
    )
    op.create_index("ix_applications_org_hr", "applications", ["organization_id", "assigned_hr_id"])

    # 5. application_status_history
    op.create_table(
        "application_status_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("application_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("previous_status", sa.String(length=32), nullable=True),
        sa.Column("new_status", sa.String(length=32), nullable=False),
        sa.Column("changed_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("reason", sa.String(length=300), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("is_reopen", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_application_status_history_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["applications.id"],
            name=op.f("fk_application_status_history_application_id_applications"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["changed_by_user_id"],
            ["users.id"],
            name=op.f("fk_application_status_history_changed_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_application_status_history")),
    )
    op.create_index(
        op.f("ix_application_status_history_organization_id"),
        "application_status_history",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_application_status_history_application_id"),
        "application_status_history",
        ["application_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_application_status_history_changed_at"),
        "application_status_history",
        ["changed_at"],
        unique=False,
    )
    op.create_index(
        "ix_app_history_org_app_changed",
        "application_status_history",
        ["organization_id", "application_id", "changed_at"],
    )

    # 6. recruitment_notes
    op.create_table(
        "recruitment_notes",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("candidate_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("application_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("author_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "candidate_id IS NOT NULL OR application_id IS NOT NULL",
            name=op.f("ck_recruitment_notes_note_has_target"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_recruitment_notes_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["candidates.id"],
            name=op.f("fk_recruitment_notes_candidate_id_candidates"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["applications.id"],
            name=op.f("fk_recruitment_notes_application_id_applications"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["author_user_id"],
            ["users.id"],
            name=op.f("fk_recruitment_notes_author_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recruitment_notes")),
    )
    op.create_index(
        op.f("ix_recruitment_notes_organization_id"),
        "recruitment_notes",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_recruitment_notes_candidate_id"),
        "recruitment_notes",
        ["candidate_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_recruitment_notes_application_id"),
        "recruitment_notes",
        ["application_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_recruitment_notes_author_user_id"),
        "recruitment_notes",
        ["author_user_id"],
        unique=False,
    )
    op.create_index(
        "ix_notes_org_candidate_created",
        "recruitment_notes",
        ["organization_id", "candidate_id", "created_at"],
    )
    op.create_index(
        "ix_notes_org_app_created",
        "recruitment_notes",
        ["organization_id", "application_id", "created_at"],
    )

    # 7. Seed 17 new M3 permissions and associate with existing system roles idempotently
    conn = op.get_bind()
    for perm_key, resource, action, description in _NEW_M3_PERMISSIONS:
        conn.execute(
            sa.text(
                "INSERT INTO permissions (id, permission_key, resource, action, description) "
                "VALUES (:pid, :pkey, :res, :act, :desc) "
                "ON CONFLICT (permission_key) DO NOTHING"
            ),
            {
                "pid": uuid.uuid4(),
                "pkey": perm_key,
                "res": resource,
                "act": action,
                "desc": description,
            },
        )

    for role_name, perm_keys in _ROLE_TO_M3_PERMS.items():
        for perm_key in perm_keys:
            conn.execute(
                sa.text(
                    "INSERT INTO role_permissions (role_id, permission_id) "
                    "SELECT r.id, p.id FROM roles r, permissions p "
                    "WHERE r.name = :role_name AND r.organization_id IS NULL "
                    "AND p.permission_key = :perm_key "
                    "ON CONFLICT (role_id, permission_id) DO NOTHING"
                ),
                {"role_name": role_name, "perm_key": perm_key},
            )


def downgrade() -> None:
    """Remove M3 permissions and drop M3 tables safely."""
    conn = op.get_bind()
    conn.execute(
        sa.text("DELETE FROM permissions WHERE permission_key = ANY(:keys)"),
        {"keys": list(_ALL_M3_PERM_KEYS)},
    )

    op.drop_table("recruitment_notes")
    op.drop_table("application_status_history")
    op.drop_table("applications")
    op.drop_table("candidates")
    op.drop_table("job_requirements")
    op.drop_table("jobs")
