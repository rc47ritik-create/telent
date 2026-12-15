"""Enterprise Job Management domain module."""

from app.modules.jobs.filters import JobFilterParams, JobSortField, SortOrder
from app.modules.jobs.models import (
    EmploymentType,
    ImportanceLevel,
    Job,
    JobPriority,
    JobRequirement,
    JobStatus,
    RequirementCategory,
    RequirementLevel,
)
from app.modules.jobs.repository import JobRepository
from app.modules.jobs.schemas import (
    JobCreate,
    JobListResponse,
    JobRead,
    JobRequirementItem,
    JobRequirementRead,
    JobRequirementsPutRequest,
    JobStatisticsResponse,
    JobStatusTransitionRequest,
    JobUpdate,
)
from app.modules.jobs.service import (
    ALLOWED_JOB_TRANSITIONS,
    JobService,
    validate_job_status_transition,
)

__all__ = [
    "ALLOWED_JOB_TRANSITIONS",
    "EmploymentType",
    "ImportanceLevel",
    "Job",
    "JobCreate",
    "JobFilterParams",
    "JobListResponse",
    "JobPriority",
    "JobRead",
    "JobRepository",
    "JobRequirement",
    "JobRequirementItem",
    "JobRequirementRead",
    "JobRequirementsPutRequest",
    "JobService",
    "JobSortField",
    "JobStatisticsResponse",
    "JobStatus",
    "JobStatusTransitionRequest",
    "JobUpdate",
    "RequirementCategory",
    "RequirementLevel",
    "SortOrder",
    "validate_job_status_transition",
]
