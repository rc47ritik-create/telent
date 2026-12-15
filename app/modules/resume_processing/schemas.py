"""Pydantic v2 schemas for resume uploads, extractions, evidence, history, and review workflows."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.common.pagination import PageMeta
from app.modules.resume_processing.models import (
    ChangeHistorySource,
    ExtractionMethod,
    MalwareScanStatus,
    ParserMethod,
    ResumeProcessingStatus,
    ResumeSourceType,
    ReviewTaskPriority,
    ReviewTaskStatus,
    ReviewTaskType,
)


class ParsedIdentity(BaseModel):
    """Structured candidate identity fields extracted from a resume."""

    model_config = ConfigDict(extra="ignore")

    full_name: str | None = Field(default=None, max_length=200)
    first_name: str | None = Field(default=None, max_length=100)
    last_name: str | None = Field(default=None, max_length=100)
    email: str | None = Field(default=None, max_length=320)
    phone_number: str | None = Field(default=None, max_length=32)
    current_location: str | None = Field(default=None, max_length=200)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    country: str | None = Field(default=None, max_length=100)
    headline: str | None = Field(default=None, max_length=250)
    current_title: str | None = Field(default=None, max_length=160)
    current_employer: str | None = Field(default=None, max_length=160)


class ParsedEmploymentItem(BaseModel):
    """Structured work experience entry."""

    model_config = ConfigDict(extra="ignore")

    title: str | None = Field(default=None, max_length=160)
    company: str | None = Field(default=None, max_length=160)
    location: str | None = Field(default=None, max_length=160)
    start_date: str | None = Field(default=None, max_length=32)
    end_date: str | None = Field(default=None, max_length=32)
    is_current: bool = False
    duration_months: int | None = Field(default=None, ge=0, le=600)
    highlights: list[str] = Field(default_factory=list)


class ParsedEducationItem(BaseModel):
    """Structured education entry."""

    model_config = ConfigDict(extra="ignore")

    degree: str | None = Field(default=None, max_length=160)
    field_of_study: str | None = Field(default=None, max_length=160)
    institution: str | None = Field(default=None, max_length=200)
    graduation_year: int | None = Field(default=None, ge=1950, le=2040)


class ParsedSkillGroup(BaseModel):
    """Normalized skill buckets extracted from resume content."""

    model_config = ConfigDict(extra="ignore")

    programming_languages: list[str] = Field(default_factory=list)
    frameworks_libraries: list[str] = Field(default_factory=list)
    databases: list[str] = Field(default_factory=list)
    cloud_devops: list[str] = Field(default_factory=list)
    tools_platforms: list[str] = Field(default_factory=list)
    soft_skills: list[str] = Field(default_factory=list)
    other: list[str] = Field(default_factory=list)
    all_skills: list[str] = Field(default_factory=list)


class ParsedProjectItem(BaseModel):
    """Structured candidate project entry."""

    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    technologies: list[str] = Field(default_factory=list)


class ParsedLinkItem(BaseModel):
    """External profile/portfolio link extracted from resume."""

    model_config = ConfigDict(extra="ignore")

    kind: Literal["linkedin", "github", "portfolio", "other"] = "other"
    url: str = Field(max_length=500)


class ParsedResumePayload(BaseModel):
    """Canonical structured output produced by deterministic or NVIDIA LLM parsers."""

    model_config = ConfigDict(extra="ignore")

    identity: ParsedIdentity = Field(default_factory=ParsedIdentity)
    summary: str | None = Field(default=None, max_length=3000)
    total_experience_months: int | None = Field(default=None, ge=0, le=960)
    highest_education: str | None = Field(default=None, max_length=160)
    employment_history: list[ParsedEmploymentItem] = Field(default_factory=list)
    education: list[ParsedEducationItem] = Field(default_factory=list)
    skills: ParsedSkillGroup = Field(default_factory=ParsedSkillGroup)
    certifications: list[str] = Field(default_factory=list)
    projects: list[ParsedProjectItem] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)
    links: list[ParsedLinkItem] = Field(default_factory=list)
    job_code_references: list[str] = Field(default_factory=list)


class ExtractionFieldEvidenceItem(BaseModel):
    """Provenance record connecting a parsed value to its source page and snippet."""

    field_name: str = Field(min_length=1, max_length=100)
    extracted_value: str
    source_page: int | None = Field(default=1, ge=1)
    text_evidence: str = Field(min_length=1)
    extraction_method: str
    confidence: float = Field(ge=0.0, le=1.0)
    requires_review: bool = False


class ResumeParseResult(BaseModel):
    """Parser output combining validated structured payload, confidence, and evidence."""

    parser_method: ParserMethod
    parser_model: str | None = None
    structured_data: ParsedResumePayload
    evidence: list[ExtractionFieldEvidenceItem] = Field(default_factory=list)
    unmatched_sections: dict[str, str] = Field(default_factory=dict)
    overall_confidence: float = Field(ge=0.0, le=1.0)
    requires_review: bool = False
    review_reasons: list[str] = Field(default_factory=list)


class ResumeDocumentRead(BaseModel):
    """Serialized resume document record excluding internal storage keys."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    uploaded_by_user_id: UUID | None
    source_type: ResumeSourceType
    email_account_id: UUID | None
    ingested_email_id: UUID | None
    email_attachment_id: UUID | None
    target_job_id: UUID | None
    candidate_id: UUID | None
    application_id: UUID | None
    original_filename: str
    sanitized_filename: str
    file_extension: str
    declared_mime_type: str
    detected_mime_type: str | None
    file_size_bytes: int
    checksum_sha256: str
    storage_backend: str
    is_encrypted_at_rest: bool
    malware_scan_status: MalwareScanStatus
    malware_scan_detail: str | None
    malware_scanned_at: datetime | None
    processing_status: ResumeProcessingStatus
    is_duplicate_file: bool
    duplicate_of_document_id: UUID | None
    deleted_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ResumeUploadItemResult(BaseModel):
    """Outcome for a single file inside a manual batch upload request."""

    filename: str
    accepted: bool
    resume_document: ResumeDocumentRead | None = None
    error_code: str | None = None
    error_message: str | None = None
    is_duplicate_file: bool = False


class ResumeBatchUploadResponse(BaseModel):
    """Batch upload summary containing per-file results."""

    total_files: int
    accepted_count: int
    rejected_count: int
    items: list[ResumeUploadItemResult]


class ResumeListResponse(BaseModel):
    """Paginated resume document listing."""

    items: list[ResumeDocumentRead]
    meta: PageMeta


class ResumeExtractionEvidenceRead(BaseModel):
    """Serialized field-level extraction provenance."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    field_name: str
    extracted_value: str
    source_page: int | None
    text_evidence: str
    extraction_method: str
    confidence: float
    requires_review: bool
    created_at: datetime


class ResumeExtractionRead(BaseModel):
    """Serialized extraction and structured parsing output for a resume document."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    resume_document_id: UUID
    extraction_method: ExtractionMethod
    parser_method: ParserMethod
    parser_model: str | None
    detected_language: str | None
    page_count: int
    text_length: int
    ocr_used: bool
    ocr_confidence: float | None
    extraction_confidence: float
    requires_review: bool
    review_reasons: list[str]
    structured_data: ParsedResumePayload
    unmatched_sections: dict[str, str]
    extracted_at: datetime
    evidence: list[ResumeExtractionEvidenceRead] = Field(default_factory=list)


class ResumeProcessingJobRead(BaseModel):
    """Serialized pipeline execution job state."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    resume_document_id: UUID
    current_stage: str
    status: str
    attempt_count: int
    max_attempts: int
    next_retry_at: datetime | None
    started_at: datetime | None
    completed_at: datetime | None
    error_code: str | None
    error_message: str | None
    stage_history: list[dict[str, object]]
    created_at: datetime
    updated_at: datetime


class ResumeDetailResponse(BaseModel):
    """Composite resume detail including document, latest processing job, and extraction."""

    document: ResumeDocumentRead
    latest_job: ResumeProcessingJobRead | None = None
    extraction: ResumeExtractionRead | None = None


class ResumeReprocessRequest(BaseModel):
    """Request payload to reprocess a resume document."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(default="Manual reprocess requested", min_length=3, max_length=300)
    force_ocr: bool = False


class ResumeReviewTaskRead(BaseModel):
    """Serialized recruiter/HR review task."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    resume_document_id: UUID
    candidate_id: UUID | None
    suggested_job_id: UUID | None
    assigned_to_user_id: UUID | None
    reviewed_by_user_id: UUID | None
    task_type: ReviewTaskType
    status: ReviewTaskStatus
    priority: ReviewTaskPriority
    title: str
    description: str
    conflict_details: dict[str, object]
    resolution_action: str | None
    resolution_notes: str | None
    reviewed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ResumeReviewListResponse(BaseModel):
    """Paginated resume review task list."""

    items: list[ResumeReviewTaskRead]
    meta: PageMeta


class ResumeReviewActionRequest(BaseModel):
    """Approve or reject a resume review task."""

    model_config = ConfigDict(extra="forbid")

    notes: str | None = Field(default=None, max_length=2000)
    target_candidate_id: UUID | None = None
    target_job_id: UUID | None = None
    create_application: bool = True

    @field_validator("notes")
    @classmethod
    def clean_notes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class ResumeFieldCorrectionRequest(BaseModel):
    """Recruiter manual correction to extracted candidate data / profile reconciliation."""

    model_config = ConfigDict(extra="forbid")

    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    last_name: str | None = Field(default=None, min_length=1, max_length=100)
    email: str | None = Field(default=None, max_length=320)
    phone_number: str | None = Field(default=None, max_length=32)
    current_location: str | None = Field(default=None, max_length=200)
    current_title: str | None = Field(default=None, max_length=160)
    current_employer: str | None = Field(default=None, max_length=160)
    total_experience_months: int | None = Field(default=None, ge=0, le=960)
    highest_education: str | None = Field(default=None, max_length=160)
    primary_skills: list[str] | None = None
    secondary_skills: list[str] | None = None
    certifications: list[str] | None = None
    target_job_id: UUID | None = None
    notes: str | None = Field(default=None, max_length=2000)


class CandidateProfileChangeHistoryRead(BaseModel):
    """Serialized candidate field change provenance entry."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    candidate_id: UUID
    resume_document_id: UUID | None
    changed_by_user_id: UUID | None
    change_source: ChangeHistorySource
    field_name: str
    previous_value: str | None
    new_value: str | None
    was_preserved_manual_edit: bool
    reason: str
    changed_at: datetime


class CandidateProfileChangeHistoryListResponse(BaseModel):
    """Paginated candidate profile change history."""

    items: list[CandidateProfileChangeHistoryRead]
    meta: PageMeta
