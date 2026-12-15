"""Centralized M4 resume processing state machine and multi-stage execution pipeline."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import ConflictError
from app.modules.audit.service import AuditService
from app.modules.authorization.service import AuthorizationService, PrincipalContext
from app.modules.candidates.models import CandidateSource
from app.modules.resume_processing.deduplication import CandidateReconciler
from app.modules.resume_processing.extraction import (
    DocumentExtractor,
    ExtractionFailedError,
    ManualReviewExtractionError,
)
from app.modules.resume_processing.file_storage import (
    MalwareScannerProvider,
    ObjectStorageProvider,
)
from app.modules.resume_processing.models import (
    ExtractionMethod,
    MalwareScanStatus,
    ParserMethod,
    ResumeDocument,
    ResumeExtraction,
    ResumeExtractionEvidence,
    ResumeProcessingJob,
    ResumeProcessingStatus,
    ResumeReviewTask,
    ResumeSourceType,
    ReviewTaskPriority,
    ReviewTaskStatus,
    ReviewTaskType,
)
from app.modules.resume_processing.parsing import ResumeParser
from app.modules.resume_processing.repository import ResumeProcessingRepository
from app.modules.resume_processing.validation import FileValidationError, validate_resume_bytes

logger = logging.getLogger("app.resume_processing.pipeline")

ALLOWED_PROCESSING_TRANSITIONS: dict[ResumeProcessingStatus, frozenset[ResumeProcessingStatus]] = {
    ResumeProcessingStatus.RECEIVED: frozenset(
        {
            ResumeProcessingStatus.PENDING,
            ResumeProcessingStatus.FILE_VALIDATION,
            ResumeProcessingStatus.INVALID_FILE,
            ResumeProcessingStatus.UNSUPPORTED_FORMAT,
        }
    ),
    ResumeProcessingStatus.PENDING: frozenset(
        {
            ResumeProcessingStatus.FILE_VALIDATION,
            ResumeProcessingStatus.RETRY_PENDING,
            ResumeProcessingStatus.FAILED,
        }
    ),
    ResumeProcessingStatus.FILE_VALIDATION: frozenset(
        {
            ResumeProcessingStatus.SECURITY_SCAN,
            ResumeProcessingStatus.INVALID_FILE,
            ResumeProcessingStatus.UNSUPPORTED_FORMAT,
            ResumeProcessingStatus.RETRY_PENDING,
            ResumeProcessingStatus.FAILED,
        }
    ),
    ResumeProcessingStatus.SECURITY_SCAN: frozenset(
        {
            ResumeProcessingStatus.TEXT_EXTRACTION,
            ResumeProcessingStatus.QUARANTINED,
            ResumeProcessingStatus.RETRY_PENDING,
            ResumeProcessingStatus.FAILED,
        }
    ),
    ResumeProcessingStatus.TEXT_EXTRACTION: frozenset(
        {
            ResumeProcessingStatus.OCR_IF_REQUIRED,
            ResumeProcessingStatus.STRUCTURED_PARSING,
            ResumeProcessingStatus.EXTRACTION_FAILED,
            ResumeProcessingStatus.MANUAL_REVIEW,
            ResumeProcessingStatus.RETRY_PENDING,
            ResumeProcessingStatus.FAILED,
        }
    ),
    ResumeProcessingStatus.OCR_IF_REQUIRED: frozenset(
        {
            ResumeProcessingStatus.STRUCTURED_PARSING,
            ResumeProcessingStatus.EXTRACTION_FAILED,
            ResumeProcessingStatus.MANUAL_REVIEW,
            ResumeProcessingStatus.RETRY_PENDING,
            ResumeProcessingStatus.FAILED,
        }
    ),
    ResumeProcessingStatus.STRUCTURED_PARSING: frozenset(
        {
            ResumeProcessingStatus.DUPLICATE_CHECK,
            ResumeProcessingStatus.PARSING_FAILED,
            ResumeProcessingStatus.MANUAL_REVIEW,
            ResumeProcessingStatus.RETRY_PENDING,
            ResumeProcessingStatus.FAILED,
        }
    ),
    ResumeProcessingStatus.DUPLICATE_CHECK: frozenset(
        {
            ResumeProcessingStatus.CANDIDATE_RECONCILIATION,
            ResumeProcessingStatus.DUPLICATE_REVIEW,
            ResumeProcessingStatus.MANUAL_REVIEW,
            ResumeProcessingStatus.RETRY_PENDING,
            ResumeProcessingStatus.FAILED,
        }
    ),
    ResumeProcessingStatus.CANDIDATE_RECONCILIATION: frozenset(
        {
            ResumeProcessingStatus.JOB_ASSOCIATION,
            ResumeProcessingStatus.DUPLICATE_REVIEW,
            ResumeProcessingStatus.MANUAL_REVIEW,
            ResumeProcessingStatus.RETRY_PENDING,
            ResumeProcessingStatus.FAILED,
        }
    ),
    ResumeProcessingStatus.JOB_ASSOCIATION: frozenset(
        {
            ResumeProcessingStatus.APPLICATION_CREATION,
            ResumeProcessingStatus.COMPLETED,
            ResumeProcessingStatus.MANUAL_REVIEW,
            ResumeProcessingStatus.RETRY_PENDING,
            ResumeProcessingStatus.FAILED,
        }
    ),
    ResumeProcessingStatus.APPLICATION_CREATION: frozenset(
        {
            ResumeProcessingStatus.COMPLETED,
            ResumeProcessingStatus.MANUAL_REVIEW,
            ResumeProcessingStatus.RETRY_PENDING,
            ResumeProcessingStatus.FAILED,
        }
    ),
    ResumeProcessingStatus.RETRY_PENDING: frozenset(
        {
            ResumeProcessingStatus.PENDING,
            ResumeProcessingStatus.FILE_VALIDATION,
            ResumeProcessingStatus.FAILED,
        }
    ),
    ResumeProcessingStatus.COMPLETED: frozenset(),
    ResumeProcessingStatus.QUARANTINED: frozenset(),
    ResumeProcessingStatus.UNSUPPORTED_FORMAT: frozenset(),
    ResumeProcessingStatus.INVALID_FILE: frozenset(),
    ResumeProcessingStatus.EXTRACTION_FAILED: frozenset(),
    ResumeProcessingStatus.PARSING_FAILED: frozenset(),
    ResumeProcessingStatus.DUPLICATE_REVIEW: frozenset(),
    ResumeProcessingStatus.MANUAL_REVIEW: frozenset(),
    ResumeProcessingStatus.FAILED: frozenset(),
}

TERMINAL_PIPELINE_STATUSES: frozenset[str] = frozenset(
    {
        ResumeProcessingStatus.COMPLETED.value,
        ResumeProcessingStatus.QUARANTINED.value,
        ResumeProcessingStatus.UNSUPPORTED_FORMAT.value,
        ResumeProcessingStatus.INVALID_FILE.value,
        ResumeProcessingStatus.EXTRACTION_FAILED.value,
        ResumeProcessingStatus.PARSING_FAILED.value,
        ResumeProcessingStatus.DUPLICATE_REVIEW.value,
        ResumeProcessingStatus.MANUAL_REVIEW.value,
        ResumeProcessingStatus.FAILED.value,
    }
)


def validate_processing_transition(
    current: ResumeProcessingStatus,
    target: ResumeProcessingStatus,
    *,
    is_reprocess: bool = False,
) -> None:
    """Enforce centralized processing pipeline state machine transitions."""
    if is_reprocess and target == ResumeProcessingStatus.PENDING:
        return
    if current == target:
        return
    allowed = ALLOWED_PROCESSING_TRANSITIONS.get(current, frozenset())
    if target not in allowed:
        raise ConflictError(
            f"Invalid resume processing transition from '{current.value}' to '{target.value}'."
        )


class ResumeProcessingPipeline:
    """Executes deterministic multi-stage resume processing with retries and provenance."""

    def __init__(
        self,
        *,
        settings: Settings,
        repo: ResumeProcessingRepository,
        storage: ObjectStorageProvider,
        scanner: MalwareScannerProvider,
        extractor: DocumentExtractor,
        parser: ResumeParser,
        reconciler: CandidateReconciler,
        authz_service: AuthorizationService,
        audit_service: AuditService,
    ) -> None:
        self._settings = settings
        self._repo = repo
        self._storage = storage
        self._scanner = scanner
        self._extractor = extractor
        self._parser = parser
        self._reconciler = reconciler
        self._authz = authz_service
        self._audit = audit_service

    async def execute_job(
        self,
        session: AsyncSession,
        *,
        job_id: UUID,
        worker_id: str = "inline",
        force_ocr: bool = False,
    ) -> ResumeProcessingStatus:
        """Run or resume a single ResumeProcessingJob idempotently."""
        job = await self._repo.get_job_by_id_for_update(session, job_id=job_id)
        if job is None:
            return ResumeProcessingStatus.FAILED

        if job.status in TERMINAL_PIPELINE_STATUSES:
            return ResumeProcessingStatus(job.status)

        doc = await self._repo.get_document_by_id_for_update(
            session,
            organization_id=job.organization_id,
            document_id=job.resume_document_id,
            include_deleted=True,
        )
        if doc is None or doc.deleted_at is not None:
            job.status = ResumeProcessingStatus.FAILED.value
            job.error_code = "DOCUMENT_DELETED"
            job.error_message = "Resume document was deleted before processing completed."
            job.completed_at = datetime.now(tz=UTC)
            job.locked_by_worker = None
            job.locked_at = None
            await session.flush()
            return ResumeProcessingStatus.FAILED

        now = datetime.now(tz=UTC)
        job.locked_by_worker = worker_id
        job.locked_at = now
        job.started_at = job.started_at or now
        job.attempt_count += 1
        job.error_code = None
        job.error_message = None

        # Recover cleanly if restarting after a stale lock or backoff retry
        if job.status not in {
            ResumeProcessingStatus.PENDING.value,
            ResumeProcessingStatus.RETRY_PENDING.value,
            ResumeProcessingStatus.RECEIVED.value,
        }:
            job.status = ResumeProcessingStatus.PENDING.value
            doc.processing_status = ResumeProcessingStatus.PENDING.value

        def _transition(target: ResumeProcessingStatus, note: str) -> None:
            current = ResumeProcessingStatus(doc.processing_status)
            validate_processing_transition(current, target)
            doc.processing_status = target.value
            job.current_stage = target.value
            job.status = target.value
            history = list(job.stage_history or [])
            history.append(
                {
                    "stage": target.value,
                    "at": datetime.now(tz=UTC).isoformat(),
                    "note": note,
                    "attempt": job.attempt_count,
                }
            )
            job.stage_history = history

        intake_ctx = self._extract_intake_context(job)

        try:
            # --- Stage 1: File Validation -----------------------------------
            _transition(ResumeProcessingStatus.FILE_VALIDATION, "Validating stored resume bytes")
            await session.flush()

            content_bytes = await self._storage.get_bytes(
                storage_key=doc.storage_key,
                is_encrypted=doc.is_encrypted_at_rest,
            )
            try:
                validated = validate_resume_bytes(
                    filename=doc.original_filename,
                    declared_mime_type=doc.declared_mime_type,
                    content_bytes=content_bytes,
                    max_file_size_bytes=self._settings.RESUME_MAX_FILE_SIZE_BYTES,
                )
                doc.detected_mime_type = validated.detected_mime_type
            except FileValidationError as exc:
                terminal = (
                    ResumeProcessingStatus.UNSUPPORTED_FORMAT
                    if exc.unsupported_format
                    else ResumeProcessingStatus.INVALID_FILE
                )
                _transition(terminal, exc.message)
                job.error_code = exc.code
                job.error_message = exc.message
                await self._create_review_task(
                    session,
                    doc=doc,
                    task_type=ReviewTaskType.UNSUPPORTED_OR_DAMAGED_FILE,
                    priority=ReviewTaskPriority.HIGH,
                    title="Uploaded resume failed validation",
                    description=exc.message,
                    conflict_details={"error_code": exc.code, "filename": doc.sanitized_filename},
                    suggested_job_id=doc.target_job_id,
                )
                await self._finish_job(job)
                await self._audit.record_event(
                    session,
                    event_type="resume.validation_failed",
                    resource_type="resume_document",
                    resource_id=doc.id,
                    actor_user_id=doc.uploaded_by_user_id,
                    organization_id=doc.organization_id,
                    metadata={"error_code": exc.code, "status": terminal.value},
                )
                await session.flush()
                return terminal

            # --- Stage 2: Security / Malware Scan ---------------------------
            _transition(ResumeProcessingStatus.SECURITY_SCAN, "Running malware policy scan")
            await session.flush()

            scan_result = await self._scanner.scan_bytes(
                data=content_bytes, filename=doc.sanitized_filename
            )
            doc.malware_scan_status = scan_result.status.value
            doc.malware_scan_detail = scan_result.detail[:500]
            doc.malware_scanned_at = scan_result.scanned_at

            if scan_result.status != MalwareScanStatus.CLEAN:
                _transition(ResumeProcessingStatus.QUARANTINED, scan_result.detail)
                job.error_code = f"MALWARE_{scan_result.status.value.upper()}"
                job.error_message = scan_result.detail[:1000]
                await self._create_review_task(
                    session,
                    doc=doc,
                    task_type=ReviewTaskType.QUARANTINED_FILE,
                    priority=ReviewTaskPriority.HIGH,
                    title="Resume quarantined by security scanner",
                    description=scan_result.detail,
                    conflict_details={"scan_status": scan_result.status.value},
                    suggested_job_id=doc.target_job_id,
                )
                await self._finish_job(job)
                await self._audit.record_event(
                    session,
                    event_type="resume.quarantined",
                    resource_type="resume_document",
                    resource_id=doc.id,
                    actor_user_id=doc.uploaded_by_user_id,
                    organization_id=doc.organization_id,
                    metadata={"scan_status": scan_result.status.value},
                )
                await session.flush()
                return ResumeProcessingStatus.QUARANTINED

            # --- Stage 3: Text Extraction & OCR -----------------------------
            _transition(ResumeProcessingStatus.TEXT_EXTRACTION, "Extracting document text")
            await session.flush()

            try:
                ext_result = await self._extractor.extract(
                    file_extension=doc.file_extension,
                    content_bytes=content_bytes,
                    force_ocr=force_ocr,
                )
            except ManualReviewExtractionError as exc:
                await self._record_failed_extraction(
                    session, doc=doc, reason=str(exc), method=ExtractionMethod.FAILED
                )
                _transition(ResumeProcessingStatus.MANUAL_REVIEW, str(exc))
                job.error_code = "EXTRACTION_MANUAL_REVIEW"
                job.error_message = str(exc)[:1000]
                await self._create_review_task(
                    session,
                    doc=doc,
                    task_type=ReviewTaskType.UNSUPPORTED_OR_DAMAGED_FILE,
                    priority=ReviewTaskPriority.HIGH,
                    title="Resume requires manual text review or OCR",
                    description=str(exc),
                    conflict_details={"file_extension": doc.file_extension},
                    suggested_job_id=doc.target_job_id,
                )
                await self._finish_job(job)
                await session.flush()
                return ResumeProcessingStatus.MANUAL_REVIEW
            except ExtractionFailedError as exc:
                await self._record_failed_extraction(
                    session, doc=doc, reason=str(exc), method=ExtractionMethod.FAILED
                )
                _transition(ResumeProcessingStatus.EXTRACTION_FAILED, str(exc))
                job.error_code = "EXTRACTION_FAILED"
                job.error_message = str(exc)[:1000]
                await self._create_review_task(
                    session,
                    doc=doc,
                    task_type=ReviewTaskType.UNSUPPORTED_OR_DAMAGED_FILE,
                    priority=ReviewTaskPriority.HIGH,
                    title="Resume text extraction failed",
                    description=str(exc),
                    conflict_details={"file_extension": doc.file_extension},
                    suggested_job_id=doc.target_job_id,
                )
                await self._finish_job(job)
                await session.flush()
                return ResumeProcessingStatus.EXTRACTION_FAILED

            if ext_result.ocr_used:
                _transition(
                    ResumeProcessingStatus.OCR_IF_REQUIRED,
                    f"OCR executed across {len(ext_result.pages)} page(s)",
                )

            # --- Stage 4: Structured Parsing --------------------------------
            _transition(
                ResumeProcessingStatus.STRUCTURED_PARSING,
                "Parsing structured candidate data",
            )
            await session.flush()

            parse_result = await self._parser.parse(
                raw_text=ext_result.full_text,
                extraction_method=ext_result.method.value,
                page_count=len(ext_result.pages),
                email_subject=intake_ctx.get("email_subject"),
                email_body_preview=intake_ctx.get("email_body_preview"),
                sender_name=intake_ctx.get("sender_name"),
                sender_email=intake_ctx.get("sender_email"),
            )

            combined_confidence = round(
                min(
                    1.0,
                    (parse_result.overall_confidence * 0.75 + ext_result.quality_score * 0.25),
                ),
                3,
            )
            review_reasons = list(
                dict.fromkeys([*ext_result.warnings, *parse_result.review_reasons])
            )
            requires_review = parse_result.requires_review or combined_confidence < 0.70

            extraction_row = ResumeExtraction(
                organization_id=doc.organization_id,
                resume_document_id=doc.id,
                extraction_method=ext_result.method.value,
                parser_method=parse_result.parser_method.value,
                parser_model=parse_result.parser_model,
                detected_language=ext_result.detected_language,
                page_count=len(ext_result.pages),
                raw_text=ext_result.full_text,
                text_length=len(ext_result.full_text),
                ocr_used=ext_result.ocr_used,
                ocr_confidence=ext_result.ocr_confidence,
                extraction_confidence=combined_confidence,
                requires_review=requires_review,
                review_reasons=review_reasons,
                structured_data=parse_result.structured_data.model_dump(mode="json"),
                unmatched_sections=parse_result.unmatched_sections,
            )
            evidence_rows = [
                ResumeExtractionEvidence(
                    organization_id=doc.organization_id,
                    field_name=ev.field_name,
                    extracted_value=ev.extracted_value,
                    source_page=ev.source_page,
                    text_evidence=ev.text_evidence,
                    extraction_method=ev.extraction_method,
                    confidence=ev.confidence,
                    requires_review=ev.requires_review,
                )
                for ev in parse_result.evidence
            ]
            await self._repo.upsert_extraction(
                session,
                document_id=doc.id,
                extraction=extraction_row,
                evidence_items=evidence_rows,
            )

            # --- Stage 5-8: Deduplication, Reconciliation & Job Association ---
            _transition(ResumeProcessingStatus.DUPLICATE_CHECK, "Checking candidate duplicates")
            actor = await self._resolve_actor(session, doc=doc)
            candidate_source = (
                CandidateSource.EMAIL
                if doc.source_type == ResumeSourceType.EMAIL_ATTACHMENT.value
                else CandidateSource.IMPORT
            )

            _transition(
                ResumeProcessingStatus.CANDIDATE_RECONCILIATION,
                "Reconciling candidate profile safely",
            )
            reconciliation = await self._reconciler.reconcile_and_associate(
                session,
                actor=actor,
                organization_id=doc.organization_id,
                document=doc,
                parsed=parse_result.structured_data,
                source=candidate_source,
            )

            for (
                t_type,
                t_prio,
                t_title,
                t_desc,
                t_details,
                t_job_id,
            ) in reconciliation.review_tasks:
                await self._create_review_task(
                    session,
                    doc=doc,
                    candidate_id=(
                        reconciliation.candidate.id if reconciliation.candidate else None
                    ),
                    task_type=t_type,
                    priority=t_prio,
                    title=t_title,
                    description=t_desc,
                    conflict_details=t_details,
                    suggested_job_id=t_job_id,
                )

            # Add low-confidence review task if candidate was reconciled but fields were uncertain
            if (
                requires_review
                and not reconciliation.requires_duplicate_review
                and not reconciliation.requires_manual_review
            ):
                await self._create_review_task(
                    session,
                    doc=doc,
                    candidate_id=(
                        reconciliation.candidate.id if reconciliation.candidate else None
                    ),
                    task_type=ReviewTaskType.LOW_CONFIDENCE_EXTRACTION,
                    priority=ReviewTaskPriority.LOW,
                    title="Low-confidence extraction fields flagged for verification",
                    description="; ".join(review_reasons) or "Confidence below threshold.",
                    conflict_details={
                        "confidence": combined_confidence,
                        "review_reasons": review_reasons,
                    },
                    suggested_job_id=doc.target_job_id,
                )

            if reconciliation.requires_duplicate_review:
                _transition(
                    ResumeProcessingStatus.DUPLICATE_REVIEW,
                    "Ambiguous candidate match routed to duplicate review queue",
                )
                terminal_status = ResumeProcessingStatus.DUPLICATE_REVIEW
            elif reconciliation.requires_manual_review:
                _transition(
                    ResumeProcessingStatus.MANUAL_REVIEW,
                    "Resume processed with missing job association or missing identity",
                )
                terminal_status = ResumeProcessingStatus.MANUAL_REVIEW
            else:
                _transition(
                    ResumeProcessingStatus.JOB_ASSOCIATION,
                    "Verified job association evidence",
                )
                if reconciliation.application is not None:
                    _transition(
                        ResumeProcessingStatus.APPLICATION_CREATION,
                        f"Linked M3 application {reconciliation.application.reference_number}",
                    )
                if requires_review:
                    _transition(
                        ResumeProcessingStatus.MANUAL_REVIEW,
                        "Profile reconciled; low-confidence fields awaiting recruiter review",
                    )
                    terminal_status = ResumeProcessingStatus.MANUAL_REVIEW
                else:
                    _transition(
                        ResumeProcessingStatus.COMPLETED,
                        "Resume processing pipeline completed",
                    )
                    terminal_status = ResumeProcessingStatus.COMPLETED

            await self._finish_job(job)
            await self._audit.record_event(
                session,
                event_type="resume.processed",
                resource_type="resume_document",
                resource_id=doc.id,
                actor_user_id=doc.uploaded_by_user_id,
                organization_id=doc.organization_id,
                metadata={
                    "status": terminal_status.value,
                    "candidate_id": str(doc.candidate_id) if doc.candidate_id else None,
                    "application_id": str(doc.application_id) if doc.application_id else None,
                    "ocr_used": ext_result.ocr_used,
                    "confidence": combined_confidence,
                },
            )
            await session.flush()
            return terminal_status

        except (OSError, httpx.HTTPError, RuntimeError) as exc:
            return await self._handle_transient_error(session, doc=doc, job=job, exc=exc)
        except Exception as exc:
            logger.exception(
                "resume_processing.pipeline.unexpected_error",
                extra={"job_id": str(job.id), "resume_document_id": str(doc.id)},
            )
            return await self._handle_transient_error(session, doc=doc, job=job, exc=exc)

    async def _handle_transient_error(
        self,
        session: AsyncSession,
        *,
        doc: ResumeDocument,
        job: ResumeProcessingJob,
        exc: Exception,
    ) -> ResumeProcessingStatus:
        now = datetime.now(tz=UTC)
        job.locked_by_worker = None
        job.locked_at = None
        job.error_code = type(exc).__name__[:64]
        job.error_message = str(exc)[:1000]

        if job.attempt_count < job.max_attempts:
            delay_seconds = self._settings.RESUME_PIPELINE_RETRY_BASE_SECONDS * (
                2 ** max(0, job.attempt_count - 1)
            )
            job.next_retry_at = now + timedelta(seconds=delay_seconds)
            job.status = ResumeProcessingStatus.RETRY_PENDING.value
            doc.processing_status = ResumeProcessingStatus.RETRY_PENDING.value
            history = list(job.stage_history or [])
            history.append(
                {
                    "stage": ResumeProcessingStatus.RETRY_PENDING.value,
                    "at": now.isoformat(),
                    "note": f"Scheduled retry #{job.attempt_count + 1} in {delay_seconds}s",
                    "error": type(exc).__name__,
                }
            )
            job.stage_history = history
            await session.flush()
            return ResumeProcessingStatus.RETRY_PENDING

        job.status = ResumeProcessingStatus.FAILED.value
        doc.processing_status = ResumeProcessingStatus.FAILED.value
        job.completed_at = now
        history = list(job.stage_history or [])
        history.append(
            {
                "stage": ResumeProcessingStatus.FAILED.value,
                "at": now.isoformat(),
                "note": f"Exhausted max attempts ({job.max_attempts})",
                "error": type(exc).__name__,
            }
        )
        job.stage_history = history
        await self._create_review_task(
            session,
            doc=doc,
            task_type=ReviewTaskType.MANUAL_CORRECTION,
            priority=ReviewTaskPriority.HIGH,
            title="Resume pipeline failed after maximum retries",
            description=f"{type(exc).__name__}: {str(exc)[:300]}",
            conflict_details={"attempt_count": job.attempt_count, "error_code": job.error_code},
            suggested_job_id=doc.target_job_id,
        )
        await self._audit.record_event(
            session,
            event_type="resume.processing_failed",
            resource_type="resume_document",
            resource_id=doc.id,
            actor_user_id=doc.uploaded_by_user_id,
            organization_id=doc.organization_id,
            metadata={"error_code": job.error_code, "attempts": job.attempt_count},
        )
        await session.flush()
        return ResumeProcessingStatus.FAILED

    async def _resolve_actor(
        self, session: AsyncSession, *, doc: ResumeDocument
    ) -> PrincipalContext:
        if doc.uploaded_by_user_id is not None:
            try:
                return await self._authz.get_active_principal_by_user_id(
                    session, user_id=doc.uploaded_by_user_id, label="uploader"
                )
            except Exception:
                logger.debug(
                    "resume_processing.actor_fallback_to_system",
                    extra={"resume_document_id": str(doc.id)},
                )
        return self._authz.build_system_actor(
            organization_id=doc.organization_id,
            actor_user_id=doc.uploaded_by_user_id,
        )

    async def _create_review_task(
        self,
        session: AsyncSession,
        *,
        doc: ResumeDocument,
        task_type: ReviewTaskType,
        priority: ReviewTaskPriority,
        title: str,
        description: str,
        conflict_details: dict[str, Any],
        suggested_job_id: UUID | None = None,
        candidate_id: UUID | None = None,
    ) -> ResumeReviewTask:
        task = ResumeReviewTask(
            organization_id=doc.organization_id,
            resume_document_id=doc.id,
            candidate_id=candidate_id,
            suggested_job_id=suggested_job_id,
            task_type=task_type.value,
            status=ReviewTaskStatus.PENDING.value,
            priority=priority.value,
            title=title[:200],
            description=description,
            conflict_details=conflict_details,
        )
        return await self._repo.create_review_task(session, task)

    async def _record_failed_extraction(
        self,
        session: AsyncSession,
        *,
        doc: ResumeDocument,
        reason: str,
        method: ExtractionMethod,
    ) -> None:
        extraction = ResumeExtraction(
            organization_id=doc.organization_id,
            resume_document_id=doc.id,
            extraction_method=method.value,
            parser_method=ParserMethod.RULE_BASED.value,
            page_count=1,
            raw_text=None,
            text_length=0,
            ocr_used=False,
            extraction_confidence=0.0,
            requires_review=True,
            review_reasons=[reason[:200]],
            structured_data={},
            unmatched_sections={},
        )
        await self._repo.upsert_extraction(
            session, document_id=doc.id, extraction=extraction, evidence_items=[]
        )

    @staticmethod
    async def _finish_job(job: ResumeProcessingJob) -> None:
        job.completed_at = datetime.now(tz=UTC)
        job.locked_by_worker = None
        job.locked_at = None

    @staticmethod
    def _extract_intake_context(job: ResumeProcessingJob) -> dict[str, str]:
        for entry in job.stage_history or []:
            ctx = entry.get("intake_context")
            if isinstance(ctx, dict):
                return {str(k): str(v) for k, v in ctx.items() if v is not None}
        return {}
