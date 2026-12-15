"""ORM models for resume documents, pipeline jobs, extractions, evidence, history, and reviews."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class ResumeSourceType(StrEnum):
    """Origin of a resume document."""

    MANUAL_UPLOAD = "manual_upload"
    EMAIL_ATTACHMENT = "email_attachment"


class ResumeProcessingStatus(StrEnum):
    """Centralized resume processing pipeline states."""

    RECEIVED = "received"
    PENDING = "pending"
    FILE_VALIDATION = "file_validation"
    SECURITY_SCAN = "security_scan"
    TEXT_EXTRACTION = "text_extraction"
    OCR_IF_REQUIRED = "ocr_if_required"
    STRUCTURED_PARSING = "structured_parsing"
    DUPLICATE_CHECK = "duplicate_check"
    CANDIDATE_RECONCILIATION = "candidate_reconciliation"
    JOB_ASSOCIATION = "job_association"
    APPLICATION_CREATION = "application_creation"
    COMPLETED = "completed"
    QUARANTINED = "quarantined"
    UNSUPPORTED_FORMAT = "unsupported_format"
    INVALID_FILE = "invalid_file"
    EXTRACTION_FAILED = "extraction_failed"
    PARSING_FAILED = "parsing_failed"
    DUPLICATE_REVIEW = "duplicate_review"
    MANUAL_REVIEW = "manual_review"
    RETRY_PENDING = "retry_pending"
    FAILED = "failed"


class MalwareScanStatus(StrEnum):
    """Result of antivirus / malware security scanning."""

    PENDING = "pending"
    CLEAN = "clean"
    INFECTED = "infected"
    QUARANTINED = "quarantined"
    ERROR = "error"


class ExtractionMethod(StrEnum):
    """Text extraction strategy executed for the document."""

    PDF_TEXT = "pdf_text"
    DOCX_XML = "docx_xml"
    DOC_CONVERTED = "doc_converted"
    RTF_TEXT = "rtf_text"
    PLAIN_TEXT = "plain_text"
    OCR_TESSERACT = "ocr_tesseract"
    OCR_EXTERNAL = "ocr_external"
    FAILED = "failed"


class ParserMethod(StrEnum):
    """Structured resume parser mode used."""

    RULE_BASED = "rule_based"
    NVIDIA_LLM = "nvidia_llm"
    HYBRID = "hybrid"


class ReviewTaskType(StrEnum):
    """Categories of recruiter/HR review tasks created by M4 pipeline."""

    DUPLICATE_CONFLICT = "duplicate_conflict"
    LOW_CONFIDENCE_EXTRACTION = "low_confidence_extraction"
    MISSING_JOB_ASSOCIATION = "missing_job_association"
    UNSUPPORTED_OR_DAMAGED_FILE = "unsupported_or_damaged_file"
    QUARANTINED_FILE = "quarantined_file"
    MANUAL_CORRECTION = "manual_correction"


class ReviewTaskStatus(StrEnum):
    """Lifecycle states of a resume review task."""

    PENDING = "pending"
    IN_REVIEW = "in_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    RESOLVED = "resolved"


class ReviewTaskPriority(StrEnum):
    """Review urgency level."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ChangeHistorySource(StrEnum):
    """Provenance of a candidate profile field change."""

    RESUME_INGESTION = "resume_ingestion"
    RECRUITER_REVIEW = "recruiter_review"
    MANUAL_EDIT = "manual_edit"


class ResumeDocument(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Tenant-scoped uploaded or ingested resume file record with storage & security metadata."""

    __tablename__ = "resume_documents"
    __table_args__ = (
        CheckConstraint(
            "source_type IN ('manual_upload', 'email_attachment')",
            name="valid_resume_source_type",
        ),
        CheckConstraint(
            "storage_backend IN ('local', 's3')",
            name="valid_resume_storage_backend",
        ),
        CheckConstraint(
            "malware_scan_status IN ('pending', 'clean', 'infected', 'quarantined', 'error')",
            name="valid_resume_malware_status",
        ),
        CheckConstraint(
            "processing_status IN ("
            "'received', 'pending', 'file_validation', 'security_scan', "
            "'text_extraction', 'ocr_if_required', 'structured_parsing', "
            "'duplicate_check', 'candidate_reconciliation', 'job_association', "
            "'application_creation', 'completed', 'quarantined', 'unsupported_format', "
            "'invalid_file', 'extraction_failed', 'parsing_failed', 'duplicate_review', "
            "'manual_review', 'retry_pending', 'failed'"
            ")",
            name="valid_resume_processing_status",
        ),
        CheckConstraint("file_size_bytes >= 0", name="non_negative_resume_size"),
        Index("ix_resume_documents_org_checksum", "organization_id", "checksum_sha256"),
        Index("ix_resume_documents_org_status", "organization_id", "processing_status"),
        Index("ix_resume_documents_org_candidate", "organization_id", "candidate_id"),
        Index("ix_resume_documents_org_job", "organization_id", "target_job_id"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    uploaded_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    email_account_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("email_accounts.id", ondelete="SET NULL"),
        nullable=True,
    )
    ingested_email_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("ingested_emails.id", ondelete="SET NULL"),
        nullable=True,
    )
    email_attachment_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("email_attachments.id", ondelete="SET NULL"),
        nullable=True,
    )
    target_job_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("jobs.id", ondelete="SET NULL"),
        nullable=True,
    )
    candidate_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("candidates.id", ondelete="SET NULL"),
        nullable=True,
    )
    application_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("applications.id", ondelete="SET NULL"),
        nullable=True,
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    sanitized_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_extension: Mapped[str] = mapped_column(String(16), nullable=False)
    declared_mime_type: Mapped[str] = mapped_column(String(255), nullable=False)
    detected_mime_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_backend: Mapped[str] = mapped_column(String(16), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    is_encrypted_at_rest: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    malware_scan_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=MalwareScanStatus.PENDING.value,
        server_default=text("'pending'"),
    )
    malware_scan_detail: Mapped[str | None] = mapped_column(String(500), nullable=True)
    malware_scanned_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    processing_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ResumeProcessingStatus.RECEIVED.value,
        server_default=text("'received'"),
    )
    is_duplicate_file: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    duplicate_of_document_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("resume_documents.id", ondelete="SET NULL"),
        nullable=True,
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ResumeProcessingJob(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Durable background job tracking stage transitions, retries, and crash recovery."""

    __tablename__ = "resume_processing_jobs"
    __table_args__ = (
        CheckConstraint("attempt_count >= 0", name="non_negative_attempt_count"),
        CheckConstraint("max_attempts >= 1", name="positive_max_attempts"),
        Index(
            "ix_resume_jobs_org_status_retry",
            "organization_id",
            "status",
            "next_retry_at",
        ),
        Index("ix_resume_jobs_doc_created", "resume_document_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    resume_document_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("resume_documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    current_stage: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ResumeProcessingStatus.PENDING.value,
        server_default=text("'pending'"),
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ResumeProcessingStatus.PENDING.value,
        server_default=text("'pending'"),
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    max_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=3, server_default=text("3")
    )
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_by_worker: Mapped[str | None] = mapped_column(String(128), nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    stage_history: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    correlation_id: Mapped[str | None] = mapped_column(String(128), nullable=True)


class ResumeExtraction(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Extracted document text, OCR metadata, and structured candidate JSON."""

    __tablename__ = "resume_extractions"
    __table_args__ = (
        UniqueConstraint("resume_document_id", name="uq_resume_extractions_doc_id"),
        CheckConstraint(
            "extraction_method IN ("
            "'pdf_text', 'docx_xml', 'doc_converted', 'rtf_text', "
            "'plain_text', 'ocr_tesseract', 'ocr_external', 'failed'"
            ")",
            name="valid_extraction_method",
        ),
        CheckConstraint(
            "parser_method IN ('rule_based', 'nvidia_llm', 'hybrid')",
            name="valid_parser_method",
        ),
        CheckConstraint(
            "extraction_confidence >= 0.0 AND extraction_confidence <= 1.0",
            name="valid_extraction_confidence",
        ),
        Index("ix_resume_extractions_org_review", "organization_id", "requires_review"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    resume_document_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("resume_documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    extraction_method: Mapped[str] = mapped_column(String(32), nullable=False)
    parser_method: Mapped[str] = mapped_column(String(32), nullable=False)
    parser_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    detected_language: Mapped[str | None] = mapped_column(String(32), nullable=True)
    page_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    raw_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    text_length: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    ocr_used: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    ocr_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    extraction_confidence: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default=text("0.0")
    )
    requires_review: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    review_reasons: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    structured_data: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    unmatched_sections: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    extracted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ResumeExtractionEvidence(UUIDPrimaryKeyMixin, Base):
    """Field-level provenance tracing extracted values back to document text & page."""

    __tablename__ = "resume_extraction_evidence"
    __table_args__ = (
        CheckConstraint(
            "confidence >= 0.0 AND confidence <= 1.0",
            name="valid_evidence_confidence",
        ),
        Index(
            "ix_resume_evidence_extraction_field",
            "resume_extraction_id",
            "field_name",
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    resume_extraction_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("resume_extractions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    field_name: Mapped[str] = mapped_column(String(100), nullable=False)
    extracted_value: Mapped[str] = mapped_column(Text, nullable=False)
    source_page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    text_evidence: Mapped[str] = mapped_column(Text, nullable=False)
    extraction_method: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    requires_review: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class CandidateProfileChangeHistory(UUIDPrimaryKeyMixin, Base):
    """Audit trail of automated resume updates vs preserved manual candidate fields."""

    __tablename__ = "candidate_profile_change_history"
    __table_args__ = (
        CheckConstraint(
            "change_source IN ('resume_ingestion', 'recruiter_review', 'manual_edit')",
            name="valid_candidate_change_source",
        ),
        Index(
            "ix_cand_change_hist_org_cand_changed",
            "organization_id",
            "candidate_id",
            "changed_at",
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    candidate_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("candidates.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    resume_document_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("resume_documents.id", ondelete="SET NULL"),
        nullable=True,
    )
    changed_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    change_source: Mapped[str] = mapped_column(String(32), nullable=False)
    field_name: Mapped[str] = mapped_column(String(100), nullable=False)
    previous_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    was_preserved_manual_edit: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    reason: Mapped[str] = mapped_column(String(300), nullable=False)
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ResumeReviewTask(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Recruiter/HR review task for ambiguous duplicates, low confidence, or missing job links."""

    __tablename__ = "resume_review_tasks"
    __table_args__ = (
        CheckConstraint(
            "task_type IN ("
            "'duplicate_conflict', 'low_confidence_extraction', 'missing_job_association', "
            "'unsupported_or_damaged_file', 'quarantined_file', 'manual_correction'"
            ")",
            name="valid_review_task_type",
        ),
        CheckConstraint(
            "status IN ('pending', 'in_review', 'approved', 'rejected', 'resolved')",
            name="valid_review_task_status",
        ),
        CheckConstraint(
            "priority IN ('low', 'medium', 'high')",
            name="valid_review_task_priority",
        ),
        Index("ix_resume_reviews_org_status_priority", "organization_id", "status", "priority"),
        Index("ix_resume_reviews_doc_id", "resume_document_id"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    resume_document_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("resume_documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    candidate_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("candidates.id", ondelete="SET NULL"),
        nullable=True,
    )
    suggested_job_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("jobs.id", ondelete="SET NULL"),
        nullable=True,
    )
    assigned_to_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    reviewed_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    task_type: Mapped[str] = mapped_column(String(48), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ReviewTaskStatus.PENDING.value,
        server_default=text("'pending'"),
    )
    priority: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=ReviewTaskPriority.MEDIUM.value,
        server_default=text("'medium'"),
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    conflict_details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    resolution_action: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resolution_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
