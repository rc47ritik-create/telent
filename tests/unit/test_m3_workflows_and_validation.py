"""Unit tests for M3 state machines, validation, normalization, RBAC matrix, and boundaries."""

from __future__ import annotations

import ast
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from app.core.exceptions import AuthorizationError, ConflictError
from app.modules.applications.models import ApplicationStatus
from app.modules.applications.schemas import ApplicationCreate
from app.modules.applications.service import validate_application_transition
from app.modules.authorization.constants import ROLE_PERMISSION_MATRIX, SystemRole
from app.modules.candidates.schemas import (
    CandidateCreate,
    normalize_candidate_email,
    normalize_phone_number,
)
from app.modules.jobs.models import (
    EmploymentType,
    JobStatus,
    RequirementCategory,
    WorkArrangement,
)
from app.modules.jobs.schemas import JobCreate, JobRequirementItem, JobRequirementsPutRequest
from app.modules.jobs.service import validate_job_status_transition
from pydantic import ValidationError


@pytest.mark.unit
def test_job_status_transition_state_machine() -> None:
    validate_job_status_transition(JobStatus.DRAFT, JobStatus.OPEN)
    validate_job_status_transition(JobStatus.DRAFT, JobStatus.ARCHIVED)
    validate_job_status_transition(JobStatus.OPEN, JobStatus.PAUSED)
    validate_job_status_transition(JobStatus.OPEN, JobStatus.CLOSED)
    validate_job_status_transition(JobStatus.PAUSED, JobStatus.OPEN)
    validate_job_status_transition(JobStatus.CLOSED, JobStatus.OPEN)
    validate_job_status_transition(JobStatus.CLOSED, JobStatus.ARCHIVED)

    with pytest.raises(ConflictError):
        validate_job_status_transition(JobStatus.DRAFT, JobStatus.PAUSED)
    with pytest.raises(ConflictError):
        validate_job_status_transition(JobStatus.OPEN, JobStatus.ARCHIVED)
    with pytest.raises(ConflictError):
        validate_job_status_transition(JobStatus.ARCHIVED, JobStatus.OPEN)
    with pytest.raises(ConflictError):
        validate_job_status_transition(JobStatus.OPEN, JobStatus.OPEN)


@pytest.mark.unit
def test_application_status_transition_state_machine() -> None:
    assert (
        validate_application_transition(ApplicationStatus.RECEIVED, ApplicationStatus.UNDER_REVIEW)
        is False
    )
    assert (
        validate_application_transition(
            ApplicationStatus.UNDER_REVIEW, ApplicationStatus.SHORTLISTED
        )
        is False
    )
    assert (
        validate_application_transition(ApplicationStatus.SHORTLISTED, ApplicationStatus.HIRED)
        is False
    )

    # Skipping screening/shortlisting stages is forbidden
    with pytest.raises(ConflictError):
        validate_application_transition(ApplicationStatus.RECEIVED, ApplicationStatus.HIRED)
    with pytest.raises(ConflictError):
        validate_application_transition(ApplicationStatus.RECEIVED, ApplicationStatus.SHORTLISTED)

    # HIRED is strictly terminal
    with pytest.raises(ConflictError):
        validate_application_transition(
            ApplicationStatus.HIRED,
            ApplicationStatus.UNDER_REVIEW,
            reopen=True,
            can_reopen=True,
        )

    # Reopening REJECTED/WITHDRAWN requires reopen=True AND admin privilege
    with pytest.raises(ConflictError):
        validate_application_transition(
            ApplicationStatus.REJECTED,
            ApplicationStatus.UNDER_REVIEW,
            reopen=False,
            can_reopen=True,
        )
    with pytest.raises(AuthorizationError):
        validate_application_transition(
            ApplicationStatus.REJECTED,
            ApplicationStatus.UNDER_REVIEW,
            reopen=True,
            can_reopen=False,
        )
    assert (
        validate_application_transition(
            ApplicationStatus.REJECTED,
            ApplicationStatus.UNDER_REVIEW,
            reopen=True,
            can_reopen=True,
        )
        is True
    )


@pytest.mark.unit
def test_candidate_normalization_and_validation() -> None:
    assert normalize_candidate_email("  Alice.DOE@Example.COM  ") == "alice.doe@example.com"
    display, normalized = normalize_phone_number(" +1 (415) 555-0199 ")
    assert display == "+1 (415) 555-0199"
    assert normalized == "+14155550199"
    assert normalize_phone_number("   ") == (None, None)

    with pytest.raises(ValueError, match="7-15 digits"):
        normalize_phone_number("123")
    with pytest.raises(ValueError, match="digits"):
        normalize_phone_number("not-a-phone")

    # Mass-assignment & unsafe URL rejection
    with pytest.raises(ValidationError):
        CandidateCreate(
            first_name="Alice",
            last_name="Smith",
            email="alice@example.com",
            organization_id=uuid4(),  # type: ignore[call-arg]
        )
    with pytest.raises(ValidationError):
        CandidateCreate(
            first_name="Alice",
            last_name="Smith",
            email="alice@example.com",
            portfolio_url="javascript:alert(1)",
        )


@pytest.mark.unit
def test_job_and_application_schema_guards() -> None:
    with pytest.raises(ValidationError):
        JobCreate(
            job_code="ENG-101",
            title="Senior Backend Engineer",
            department="Engineering",
            category="Backend",
            description="Build enterprise recruitment APIs with Python and FastAPI.",
            responsibilities="Design and maintain distributed backend systems.",
            min_experience_years=Decimal("5.0"),
            max_experience_years=Decimal("2.0"),
            employment_type=EmploymentType.FULL_TIME,
            work_arrangement=WorkArrangement.HYBRID,
            location="San Francisco, CA",
        )

    with pytest.raises(ValidationError):
        JobCreate(
            job_code="ENG-102",
            title="Senior Backend Engineer",
            department="Engineering",
            category="Backend",
            description="Build enterprise recruitment APIs with Python and FastAPI.",
            responsibilities="Design and maintain distributed backend systems.",
            salary_min=Decimal("150000"),
            salary_max=Decimal("100000"),
            employment_type=EmploymentType.FULL_TIME,
            work_arrangement=WorkArrangement.REMOTE,
            location="Remote",
        )

    with pytest.raises(ValidationError):
        JobRequirementsPutRequest(
            requirements=[
                JobRequirementItem(category=RequirementCategory.TECHNICAL_SKILL, name="Python"),
                JobRequirementItem(category=RequirementCategory.TECHNICAL_SKILL, name="python"),
            ]
        )

    with pytest.raises(ValidationError):
        ApplicationCreate(
            job_id=uuid4(),
            candidate_id=uuid4(),
            organization_id=uuid4(),  # type: ignore[call-arg]
        )


@pytest.mark.unit
def test_m3_rbac_permission_matrix_invariants() -> None:
    assert ROLE_PERMISSION_MATRIX[SystemRole.CANDIDATE] == frozenset()
    assert "jobs.archive" not in ROLE_PERMISSION_MATRIX[SystemRole.RECRUITER]
    assert "candidates.delete" not in ROLE_PERMISSION_MATRIX[SystemRole.RECRUITER]
    assert "jobs.create" in ROLE_PERMISSION_MATRIX[SystemRole.RECRUITER]
    assert "applications.change_status" in ROLE_PERMISSION_MATRIX[SystemRole.HR_MANAGER]
    assert "jobs.create" not in ROLE_PERMISSION_MATRIX[SystemRole.HR_MANAGER]
    assert "candidates.create" not in ROLE_PERMISSION_MATRIX[SystemRole.HR_MANAGER]
    assert "jobs.archive" in ROLE_PERMISSION_MATRIX[SystemRole.ORGANIZATION_ADMIN]
    assert "candidates.delete" in ROLE_PERMISSION_MATRIX[SystemRole.ORGANIZATION_ADMIN]


@pytest.mark.unit
def test_m3_module_boundaries_do_not_leak_across_domain_repos_or_api() -> None:
    domain_repos = {
        "jobs": ("app.modules.candidates", "app.modules.applications", "app.modules.notes"),
        "candidates": ("app.modules.jobs", "app.modules.applications", "app.modules.notes"),
        "applications": ("app.modules.notes",),
        "notes": ("app.modules.jobs",),
    }
    for domain, forbidden_cross in domain_repos.items():
        for py_file in Path("app", "modules", domain).rglob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                mod_names: list[str] = []
                if isinstance(node, ast.Import):
                    mod_names.extend(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    mod_names.append(node.module)
                for mod in mod_names:
                    assert not mod.startswith(
                        "app.api"
                    ), f"Domain file {py_file} must not import app.api ({mod})"
                    for forbidden in forbidden_cross:
                        assert not mod.startswith(
                            forbidden
                        ), f"Boundary violation in {py_file}: imports {mod}"
                    # Even allowed cross-module service calls must never import ORM models/repos
                    if mod.startswith("app.modules.") and not mod.startswith(
                        f"app.modules.{domain}"
                    ):
                        assert not mod.endswith(
                            ".repository"
                        ), f"Domain file {py_file} must not import external repository ({mod})"
