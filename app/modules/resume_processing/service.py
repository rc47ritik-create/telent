"""Domain service for manual resume uploads, email intake, downloads, reviews, and history."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import PurePosixPath
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.ids import generate_uuid
from app.common.pagination import PageMeta
from app.core.config import Settings
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ConflictError,
    ResourceNotFoundError,
)
from app.core.logging import correlation_id_ctx
from app.modules.applications.schemas import ApplicationCreate
from app.modules.applications.service import ApplicationService
from app.modules.audit.service import AuditService
from app.modules.authorization.service import AuthorizationService, PrincipalContext
from app.modules.candidates.models import CandidateSource
from app.modules.candidates.schemas import (
    CandidateCreate,
    CandidateRead,
    CandidateUpdate,
    normalize_candidate_email,
)
from app.modules.candidates.service import CandidateService
from app.modules.jobs.models import JobStatus
from app.modules.jobs.service import JobService
from app.modules.resume_processing.deduplication import CandidateReconciler
from app.modules.resume_processing.extraction import DocumentExtractor
from app.modules.resume_processing.file_storage import (
    MalwareScannerProvider,
    ObjectStorageProvider,
    build_resume_storage_key,
)
from app.modules.resume_processing.models import (
    CandidateProfileChangeHistory,
    ChangeHistorySource,
    MalwareScanStatus,
    ResumeDocument,
    ResumeProcessingJob,
    ResumeProcessingStatus,
    ResumeSourceType,
    ReviewTaskPriority,
    ReviewTaskStatus,
    ReviewTaskType,
)
from app.modules.resume_processing.parsing import ResumeParser
from app.modules.resume_processing.pipeline import (
    ResumeProcessingPipeline,
    validate_processing_transition,
)
from app.modules.resume_processing.repository import ResumeProcessingRepository
from app.modules.resume_processing.schemas import (
    CandidateProfileChangeHistoryListResponse,
    CandidateProfileChangeHistoryRead,
    ParsedResumePayload,
    ResumeBatchUploadResponse,
    ResumeDetailResponse,
    ResumeDocumentRead,
    ResumeExtractionEvidenceRead,
    ResumeExtractionRead,
    ResumeFieldCorrectionRequest,
    ResumeListResponse,
    ResumeProcessingJobRead,
    ResumeReprocessRequest,
    ResumeReviewActionRequest,
    ResumeReviewListResponse,
    ResumeReviewTaskRead,
    ResumeUploadItemResult,
)
from app.modules.resume_processing.validation import (
    EXTENSION_TO_MIME,
    FileValidationError,
    sanitize_filename,
    validate_resume_bytes,
)
from app.workers.contracts import BackgroundTaskDispatcher, QueueNamespace, TaskEnvelope

logger = logging.getLogger("app.resume_processing.service")


class ResumeProcessingService:
    """Orchestrates M4 resume storage, queue dispatch, pipeline execution, and review workflows."""

    def __init__(
        self,
        *,
        settings: Settings,
        storage: ObjectStorageProvider,
        scanner: MalwareScannerProvider,
        extractor: DocumentExtractor,
        parser: ResumeParser,
        candidate_service: CandidateService,
        job_service: JobService,
        application_service: ApplicationService,
        authz_service: AuthorizationService,
        audit_service: AuditService,
        dispatcher: BackgroundTaskDispatcher | None = None,
        repo: ResumeProcessingRepository | None = None,
    ) -> None:
        self._settings = settings
        self._storage = storage
        self._scanner = scanner
        self._extractor = extractor
        self._parser = parser
        self._candidates = candidate_service
        self._jobs = job_service
        self._applications = application_service
        self._authz = authz_service
        self._audit = audit_service
        self._dispatcher = dispatcher
        self._repo = repo or ResumeProcessingRepository()
        self._reconciler = CandidateReconciler(
            candidate_service=candidate_service,
            job_service=job_service,
            application_service=application_service,
        )
        self._pipeline = ResumeProcessingPipeline(
            settings=settings,
            repo=self._repo,
            storage=storage,
            scanner=scanner,
            extractor=extractor,
            parser=parser,
            reconciler=self._reconciler,
            authz_service=authz_service,
            audit_service=audit_service,
        )

    @property
    def pipeline(self) -> ResumeProcessingPipeline:
        """Expose pipeline instance for background worker execution."""
        return self._pipeline

    async def _dispatch_job(
        self,
        *,
        organization_id: UUID,
        document_id: UUID,
        job_id: UUID,
        force_ocr: bool = False,
    ) -> None:
        if self._dispatcher is None:
            return
        try:
            await self._dispatcher.dispatch(
                TaskEnvelope(
                    task_name="process_resume",
                    queue=QueueNamespace.RESUME_PARSING,
                    organization_id=organization_id,
                    correlation_id=correlation_id_ctx.get(),
                    payload={
                        "resume_document_id": str(document_id),
                        "job_id": str(job_id),
                        "force_ocr": force_ocr,
                    },
                )
            )
        except Exception:
            # Durable ResumeProcessingJob row remains PENDING in PostgreSQL for worker recovery.
            logger.warning(
                "resume_processing.dispatch.redis_unavailable",
                extra={"resume_document_id": str(document_id), "job_id": str(job_id)},
            )

    async def intake_email_attachment(
        self,
        session: AsyncSession,
        *,
        actor_user_id: UUID | None,
        organization_id: UUID,
        email_account_id: UUID,
        ingested_email_id: UUID,
        email_attachment_id: UUID,
        target_job_id: UUID | None,
        filename: str,
        content_type: str,
        content_bytes: bytes,
        sender_name: str | None,
        sender_email: str,
        email_subject: str,
        email_body_preview: str | None,
    ) -> tuple[UUID, bool]:
        """Implements EmailIngestionService's ResumeIntakePort for incoming email attachments."""
        sanitized = sanitize_filename(filename)
        ext = PurePosixPath(sanitized).suffix.lstrip(".").lower() or "bin"
        digest = hashlib.sha256(content_bytes).hexdigest()
        existing_dup = await self._repo.find_non_deleted_by_checksum(
            session, organization_id=organization_id, checksum_sha256=digest
        )

        doc_id = generate_uuid()
        storage_key = build_resume_storage_key(
            organization_id=organization_id,
            document_id=doc_id,
            sanitized_filename=sanitized,
        )
        descriptor = await self._storage.put_bytes(
            storage_key=storage_key,
            data=content_bytes,
            content_type=content_type or "application/octet-stream",
        )

        doc = ResumeDocument(
            id=doc_id,
            organization_id=organization_id,
            uploaded_by_user_id=actor_user_id,
            source_type=ResumeSourceType.EMAIL_ATTACHMENT.value,
            email_account_id=email_account_id,
            ingested_email_id=ingested_email_id,
            email_attachment_id=email_attachment_id,
            target_job_id=target_job_id,
            original_filename=(filename or sanitized)[:255],
            sanitized_filename=sanitized,
            file_extension=ext[:16],
            declared_mime_type=(content_type or "application/octet-stream")[:255],
            detected_mime_type=EXTENSION_TO_MIME.get(ext),
            file_size_bytes=len(content_bytes),
            checksum_sha256=digest,
            storage_backend=descriptor.backend,
            storage_key=descriptor.storage_key,
            is_encrypted_at_rest=descriptor.is_encrypted_at_rest,
            malware_scan_status=MalwareScanStatus.PENDING.value,
            processing_status=ResumeProcessingStatus.PENDING.value,
            is_duplicate_file=existing_dup is not None,
            duplicate_of_document_id=existing_dup.id if existing_dup else None,
        )
        await self._repo.create_document(session, doc)

        job = ResumeProcessingJob(
            organization_id=organization_id,
            resume_document_id=doc.id,
            current_stage=ResumeProcessingStatus.PENDING.value,
            status=ResumeProcessingStatus.PENDING.value,
            max_attempts=self._settings.RESUME_PIPELINE_MAX_RETRIES + 1,
            correlation_id=correlation_id_ctx.get(),
            stage_history=[
                {
                    "stage": ResumeProcessingStatus.PENDING.value,
                    "at": datetime.now(tz=UTC).isoformat(),
                    "note": "Enqueued from email attachment intake",
                    "intake_context": {
                        "email_subject": email_subject[:300],
                        "email_body_preview": (email_body_preview or "")[:1000],
                        "sender_name": (sender_name or "")[:200],
                        "sender_email": sender_email[:320],
                    },
                }
            ],
        )
        await self._repo.create_job(session, job)
        await self._dispatch_job(
            organization_id=organization_id,
            document_id=doc.id,
            job_id=job.id,
        )
        return doc.id, existing_dup is not None

    async def upload_resumes(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        files: list[tuple[str, str, bytes]],
        target_job_id: UUID | None = None,
        process_immediately: bool = False,
    ) -> ResumeBatchUploadResponse:
        """Validate, store, audit, and enqueue single or multi-file manual resume uploads."""
        if not files:
            raise BadRequestError("At least one resume file must be uploaded.")
        if len(files) > self._settings.RESUME_MAX_FILES_PER_UPLOAD:
            max_files = self._settings.RESUME_MAX_FILES_PER_UPLOAD
            raise BadRequestError(
                f"Maximum {max_files} files allowed per upload request."
            )

        if target_job_id is not None:
            await self._jobs.get_job_entity_in_org(
                session, organization_id=organization_id, job_id=target_job_id
            )

        results: list[ResumeUploadItemResult] = []
        accepted_count = 0
        rejected_count = 0

        for filename, content_type, content_bytes in files:
            try:
                validated = validate_resume_bytes(
                    filename=filename,
                    declared_mime_type=content_type,
                    content_bytes=content_bytes,
                    max_file_size_bytes=self._settings.RESUME_MAX_FILE_SIZE_BYTES,
                )
            except FileValidationError as exc:
                rejected_count += 1
                results.append(
                    ResumeUploadItemResult(
                        filename=(filename or "unknown")[:255],
                        accepted=False,
                        error_code=exc.code,
                        error_message=exc.message,
                    )
                )
                continue

            existing_dup = await self._repo.find_non_deleted_by_checksum(
                session,
                organization_id=organization_id,
                checksum_sha256=validated.checksum_sha256,
            )
            doc_id = generate_uuid()
            storage_key = build_resume_storage_key(
                organization_id=organization_id,
                document_id=doc_id,
                sanitized_filename=validated.sanitized_filename,
            )
            descriptor = await self._storage.put_bytes(
                storage_key=storage_key,
                data=content_bytes,
                content_type=validated.detected_mime_type,
            )

            doc = ResumeDocument(
                id=doc_id,
                organization_id=organization_id,
                uploaded_by_user_id=actor.user_id,
                source_type=ResumeSourceType.MANUAL_UPLOAD.value,
                target_job_id=target_job_id,
                original_filename=validated.original_filename,
                sanitized_filename=validated.sanitized_filename,
                file_extension=validated.file_extension,
                declared_mime_type=validated.declared_mime_type,
                detected_mime_type=validated.detected_mime_type,
                file_size_bytes=validated.file_size_bytes,
                checksum_sha256=validated.checksum_sha256,
                storage_backend=descriptor.backend,
                storage_key=descriptor.storage_key,
                is_encrypted_at_rest=descriptor.is_encrypted_at_rest,
                malware_scan_status=MalwareScanStatus.PENDING.value,
                processing_status=ResumeProcessingStatus.PENDING.value,
                is_duplicate_file=existing_dup is not None,
                duplicate_of_document_id=existing_dup.id if existing_dup else None,
            )
            await self._repo.create_document(session, doc)

            job = ResumeProcessingJob(
                organization_id=organization_id,
                resume_document_id=doc.id,
                current_stage=ResumeProcessingStatus.PENDING.value,
                status=ResumeProcessingStatus.PENDING.value,
                max_attempts=self._settings.RESUME_PIPELINE_MAX_RETRIES + 1,
                correlation_id=correlation_id_ctx.get(),
                stage_history=[
                    {
                        "stage": ResumeProcessingStatus.PENDING.value,
                        "at": datetime.now(tz=UTC).isoformat(),
                        "note": "Manual resume upload queued",
                    }
                ],
            )
            await self._repo.create_job(session, job)

            await self._audit.record_event(
                session,
                event_type="resume.uploaded",
                resource_type="resume_document",
                resource_id=doc.id,
                actor_user_id=actor.user_id,
                organization_id=organization_id,
                metadata={
                    "filename": doc.sanitized_filename,
                    "size_bytes": doc.file_size_bytes,
                    "is_duplicate_file": doc.is_duplicate_file,
                    "target_job_id": str(target_job_id) if target_job_id else None,
                },
            )

            if process_immediately:
                await self._pipeline.execute_job(session, job_id=job.id, worker_id="api-inline")
                await session.refresh(doc)
            else:
                await self._dispatch_job(
                    organization_id=organization_id,
                    document_id=doc.id,
                    job_id=job.id,
                )

            accepted_count += 1
            results.append(
                ResumeUploadItemResult(
                    filename=doc.original_filename,
                    accepted=True,
                    resume_document=ResumeDocumentRead.model_validate(doc),
                    is_duplicate_file=doc.is_duplicate_file,
                )
            )

        return ResumeBatchUploadResponse(
            total_files=len(files),
            accepted_count=accepted_count,
            rejected_count=rejected_count,
            items=results,
        )

    async def list_resumes(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        processing_status: ResumeProcessingStatus | None = None,
        source_type: ResumeSourceType | None = None,
        target_job_id: UUID | None = None,
        candidate_id: UUID | None = None,
        search: str | None = None,
        include_deleted: bool = False,
        limit: int = 20,
        offset: int = 0,
    ) -> ResumeListResponse:
        rows, total = await self._repo.list_documents(
            session,
            organization_id=organization_id,
            processing_status=processing_status,
            source_type=source_type,
            target_job_id=target_job_id,
            candidate_id=candidate_id,
            search=search,
            include_deleted=include_deleted,
            limit=limit,
            offset=offset,
        )
        reads = [ResumeDocumentRead.model_validate(item) for item in rows]
        return ResumeListResponse(
            items=reads,
            meta=PageMeta(
                total=total,
                limit=limit,
                offset=offset,
                has_more=(offset + len(reads)) < total,
            ),
        )

    async def get_resume_detail(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        document_id: UUID,
    ) -> ResumeDetailResponse:
        doc = await self._repo.get_document_by_id(
            session, organization_id=organization_id, document_id=document_id
        )
        if doc is None:
            raise ResourceNotFoundError("Resume document not found.")
        latest_job = await self._repo.get_latest_job_for_document(
            session, organization_id=organization_id, document_id=doc.id
        )
        extraction, evidence = await self._repo.get_extraction_with_evidence(
            session, organization_id=organization_id, document_id=doc.id
        )
        return ResumeDetailResponse(
            document=ResumeDocumentRead.model_validate(doc),
            latest_job=(
                ResumeProcessingJobRead.model_validate(latest_job) if latest_job else None
            ),
            extraction=(
                self._to_extraction_read(extraction, evidence) if extraction else None
            ),
        )

    async def get_resume_extraction(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        document_id: UUID,
    ) -> ResumeExtractionRead:
        doc = await self._repo.get_document_by_id(
            session, organization_id=organization_id, document_id=document_id
        )
        if doc is None:
            raise ResourceNotFoundError("Resume document not found.")
        extraction, evidence = await self._repo.get_extraction_with_evidence(
            session, organization_id=organization_id, document_id=doc.id
        )
        if extraction is None:
            raise ResourceNotFoundError("Resume extraction is not yet available.")
        return self._to_extraction_read(extraction, evidence)

    async def download_resume(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        document_id: UUID,
    ) -> tuple[bytes, str, str]:
        doc = await self._repo.get_document_by_id(
            session, organization_id=organization_id, document_id=document_id
        )
        if doc is None:
            raise ResourceNotFoundError("Resume document not found.")
        if doc.malware_scan_status in {
            MalwareScanStatus.INFECTED.value,
            MalwareScanStatus.QUARANTINED.value,
            MalwareScanStatus.ERROR.value,
        }:
            await self._audit.record_event(
                session,
                event_type="resume.download_blocked",
                resource_type="resume_document",
                resource_id=doc.id,
                actor_user_id=actor.user_id,
                organization_id=organization_id,
                metadata={"malware_scan_status": doc.malware_scan_status},
            )
            raise AuthorizationError(
                "Resume file cannot be downloaded until malware scanning passes cleanly."
            )

        data = await self._storage.get_bytes(
            storage_key=doc.storage_key,
            is_encrypted=doc.is_encrypted_at_rest,
        )
        await self._audit.record_event(
            session,
            event_type="resume.downloaded",
            resource_type="resume_document",
            resource_id=doc.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={"filename": doc.sanitized_filename},
        )
        return (
            data,
            doc.sanitized_filename,
            doc.detected_mime_type or doc.declared_mime_type or "application/octet-stream",
        )

    async def reprocess_resume(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        document_id: UUID,
        payload: ResumeReprocessRequest,
        process_immediately: bool = False,
    ) -> ResumeDetailResponse:
        doc = await self._repo.get_document_by_id_for_update(
            session, organization_id=organization_id, document_id=document_id
        )
        if doc is None:
            raise ResourceNotFoundError("Resume document not found.")

        validate_processing_transition(
            ResumeProcessingStatus(doc.processing_status),
            ResumeProcessingStatus.PENDING,
            is_reprocess=True,
        )
        doc.processing_status = ResumeProcessingStatus.PENDING.value
        job = ResumeProcessingJob(
            organization_id=organization_id,
            resume_document_id=doc.id,
            current_stage=ResumeProcessingStatus.PENDING.value,
            status=ResumeProcessingStatus.PENDING.value,
            max_attempts=self._settings.RESUME_PIPELINE_MAX_RETRIES + 1,
            correlation_id=correlation_id_ctx.get(),
            stage_history=[
                {
                    "stage": ResumeProcessingStatus.PENDING.value,
                    "at": datetime.now(tz=UTC).isoformat(),
                    "note": payload.reason,
                    "force_ocr": payload.force_ocr,
                }
            ],
        )
        await self._repo.create_job(session, job)
        await self._audit.record_event(
            session,
            event_type="resume.reprocess_requested",
            resource_type="resume_document",
            resource_id=doc.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={"reason": payload.reason, "force_ocr": payload.force_ocr},
        )
        if process_immediately:
            await self._pipeline.execute_job(
                session,
                job_id=job.id,
                worker_id="api-inline",
                force_ocr=payload.force_ocr,
            )
            await session.refresh(doc)
        else:
            await self._dispatch_job(
                organization_id=organization_id,
                document_id=doc.id,
                job_id=job.id,
                force_ocr=payload.force_ocr,
            )
        return await self.get_resume_detail(
            session, organization_id=organization_id, document_id=doc.id
        )

    async def delete_resume(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        document_id: UUID,
    ) -> ResumeDocumentRead:
        doc = await self._repo.get_document_by_id_for_update(
            session, organization_id=organization_id, document_id=document_id
        )
        if doc is None:
            raise ResourceNotFoundError("Resume document not found.")
        doc.deleted_at = datetime.now(tz=UTC)
        await session.flush()
        await session.refresh(doc)
        await self._storage.delete_bytes(storage_key=doc.storage_key)
        await self._audit.record_event(
            session,
            event_type="resume.deleted",
            resource_type="resume_document",
            resource_id=doc.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
        )
        return ResumeDocumentRead.model_validate(doc)

    # --- Review Queue & Manual Corrections ---------------------------------

    async def list_review_tasks(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        status: ReviewTaskStatus | None = None,
        task_type: ReviewTaskType | None = None,
        priority: ReviewTaskPriority | None = None,
        resume_document_id: UUID | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> ResumeReviewListResponse:
        rows, total = await self._repo.list_review_tasks(
            session,
            organization_id=organization_id,
            status=status,
            task_type=task_type,
            priority=priority,
            resume_document_id=resume_document_id,
            limit=limit,
            offset=offset,
        )
        reads = [ResumeReviewTaskRead.model_validate(r) for r in rows]
        return ResumeReviewListResponse(
            items=reads,
            meta=PageMeta(
                total=total,
                limit=limit,
                offset=offset,
                has_more=(offset + len(reads)) < total,
            ),
        )

    async def get_review_task(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        task_id: UUID,
    ) -> ResumeReviewTaskRead:
        task = await self._repo.get_review_task_by_id(
            session, organization_id=organization_id, task_id=task_id
        )
        if task is None:
            raise ResourceNotFoundError("Resume review task not found.")
        return ResumeReviewTaskRead.model_validate(task)

    async def approve_review_task(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        task_id: UUID,
        payload: ResumeReviewActionRequest,
    ) -> ResumeReviewTaskRead:
        task = await self._repo.get_review_task_for_update(
            session, organization_id=organization_id, task_id=task_id
        )
        if task is None:
            raise ResourceNotFoundError("Resume review task not found.")
        if task.status not in {
            ReviewTaskStatus.PENDING.value,
            ReviewTaskStatus.IN_REVIEW.value,
        }:
            raise ConflictError(f"Review task is already in '{task.status}' status.")

        doc = await self._repo.get_document_by_id_for_update(
            session, organization_id=organization_id, document_id=task.resume_document_id
        )
        if doc is None:
            raise ResourceNotFoundError("Associated resume document not found.")

        extraction, _ = await self._repo.get_extraction_with_evidence(
            session, organization_id=organization_id, document_id=doc.id
        )
        parsed = (
            ParsedResumePayload.model_validate(extraction.structured_data)
            if extraction and extraction.structured_data
            else ParsedResumePayload()
        )
        source = (
            CandidateSource.EMAIL
            if doc.source_type == ResumeSourceType.EMAIL_ATTACHMENT.value
            else CandidateSource.IMPORT
        )

        # Resolve candidate association if duplicate conflict or missing candidate
        chosen_candidate_id = payload.target_candidate_id or task.candidate_id or doc.candidate_id
        if chosen_candidate_id is not None:
            existing_cand = await self._candidates.get_candidate(
                session, organization_id=organization_id, candidate_id=chosen_candidate_id
            )
            doc.candidate_id = existing_cand.id
            task.candidate_id = existing_cand.id
            session.add(
                CandidateProfileChangeHistory(
                    organization_id=organization_id,
                    candidate_id=existing_cand.id,
                    resume_document_id=doc.id,
                    changed_by_user_id=actor.user_id,
                    change_source=ChangeHistorySource.RECRUITER_REVIEW.value,
                    field_name="resume_link",
                    previous_value=None,
                    new_value=str(doc.id),
                    was_preserved_manual_edit=False,
                    reason=payload.notes or "Recruiter approved resume association",
                )
            )
        elif parsed.identity.email:
            first, last = self._reconciler._split_name(parsed)
            linkedin, github, portfolio = self._reconciler._extract_links(parsed)
            created_cand = await self._candidates.create_candidate(
                session,
                actor=actor,
                organization_id=organization_id,
                payload=CandidateCreate(
                    first_name=first,
                    last_name=last,
                    email=normalize_candidate_email(parsed.identity.email),
                    phone_number=self._reconciler._safe_phone(parsed.identity.phone_number),
                    current_location=parsed.identity.current_location,
                    current_title=parsed.identity.current_title,
                    current_employer=parsed.identity.current_employer,
                    total_experience_months=parsed.total_experience_months,
                    highest_education=parsed.highest_education,
                    primary_skills=parsed.skills.all_skills[:15],
                    secondary_skills=parsed.skills.all_skills[15:40],
                    certifications=parsed.certifications[:25],
                    linkedin_url=linkedin,
                    github_url=github,
                    portfolio_url=portfolio,
                    source=source,
                ),
            )
            doc.candidate_id = created_cand.id
            task.candidate_id = created_cand.id

        chosen_job_id = payload.target_job_id or task.suggested_job_id or doc.target_job_id
        if (
            chosen_job_id is not None
            and doc.candidate_id is not None
            and payload.create_application
        ):
            job = await self._jobs.get_job_entity_in_org(
                session, organization_id=organization_id, job_id=chosen_job_id
            )
            if job.status != JobStatus.OPEN.value:
                raise BadRequestError(
                    f"Target job '{job.job_code}' must be open to create an application."
                )
            doc.target_job_id = job.id
            if doc.application_id is None:
                try:
                    app_read = await self._applications.create_application(
                        session,
                        actor=actor,
                        organization_id=organization_id,
                        payload=ApplicationCreate(
                            job_id=job.id,
                            candidate_id=doc.candidate_id,
                            source=source,
                            internal_remarks=payload.notes
                            or "Approved via M4 resume review queue",
                        ),
                    )
                    doc.application_id = app_read.id
                except ConflictError:
                    pass

        task.status = ReviewTaskStatus.APPROVED.value
        task.reviewed_by_user_id = actor.user_id
        task.reviewed_at = datetime.now(tz=UTC)
        task.resolution_action = "approved"
        task.resolution_notes = payload.notes

        remaining_open = await self._repo.count_open_review_tasks_for_document(
            session,
            organization_id=organization_id,
            document_id=doc.id,
            exclude_task_id=task.id,
        )
        if remaining_open == 0 and doc.candidate_id is not None:
            doc.processing_status = ResumeProcessingStatus.COMPLETED.value

        await session.flush()
        await session.refresh(task)
        await self._audit.record_event(
            session,
            event_type="resume_review.approved",
            resource_type="resume_review_task",
            resource_id=task.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={
                "resume_document_id": str(doc.id),
                "candidate_id": str(doc.candidate_id) if doc.candidate_id else None,
                "application_id": str(doc.application_id) if doc.application_id else None,
            },
        )
        return ResumeReviewTaskRead.model_validate(task)

    async def reject_review_task(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        task_id: UUID,
        payload: ResumeReviewActionRequest,
    ) -> ResumeReviewTaskRead:
        task = await self._repo.get_review_task_for_update(
            session, organization_id=organization_id, task_id=task_id
        )
        if task is None:
            raise ResourceNotFoundError("Resume review task not found.")
        if task.status not in {
            ReviewTaskStatus.PENDING.value,
            ReviewTaskStatus.IN_REVIEW.value,
        }:
            raise ConflictError(f"Review task is already in '{task.status}' status.")

        task.status = ReviewTaskStatus.REJECTED.value
        task.reviewed_by_user_id = actor.user_id
        task.reviewed_at = datetime.now(tz=UTC)
        task.resolution_action = "rejected"
        task.resolution_notes = payload.notes
        await session.flush()
        await session.refresh(task)
        await self._audit.record_event(
            session,
            event_type="resume_review.rejected",
            resource_type="resume_review_task",
            resource_id=task.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={"resume_document_id": str(task.resume_document_id)},
        )
        return ResumeReviewTaskRead.model_validate(task)

    async def apply_manual_corrections(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        task_id: UUID,
        payload: ResumeFieldCorrectionRequest,
    ) -> ResumeReviewTaskRead:
        task = await self._repo.get_review_task_for_update(
            session, organization_id=organization_id, task_id=task_id
        )
        if task is None:
            raise ResourceNotFoundError("Resume review task not found.")
        if task.status not in {
            ReviewTaskStatus.PENDING.value,
            ReviewTaskStatus.IN_REVIEW.value,
        }:
            raise ConflictError(f"Review task is already in '{task.status}' status.")

        doc = await self._repo.get_document_by_id_for_update(
            session, organization_id=organization_id, document_id=task.resume_document_id
        )
        if doc is None:
            raise ResourceNotFoundError("Associated resume document not found.")

        extraction, _ = await self._repo.get_extraction_with_evidence(
            session, organization_id=organization_id, document_id=doc.id
        )
        parsed = (
            ParsedResumePayload.model_validate(extraction.structured_data)
            if extraction and extraction.structured_data
            else ParsedResumePayload()
        )
        reason = payload.notes or "Manual correction applied by recruiter"

        # Apply corrections to structured extraction snapshot
        if payload.first_name is not None:
            parsed.identity.first_name = payload.first_name
        if payload.last_name is not None:
            parsed.identity.last_name = payload.last_name
        if payload.first_name is not None or payload.last_name is not None:
            parsed.identity.full_name = (
                f"{parsed.identity.first_name or ''} {parsed.identity.last_name or ''}".strip()
                or parsed.identity.full_name
            )
        if payload.email is not None:
            parsed.identity.email = normalize_candidate_email(payload.email)
        if payload.phone_number is not None:
            parsed.identity.phone_number = payload.phone_number
        if payload.current_location is not None:
            parsed.identity.current_location = payload.current_location
        if payload.current_title is not None:
            parsed.identity.current_title = payload.current_title
        if payload.current_employer is not None:
            parsed.identity.current_employer = payload.current_employer
        if payload.total_experience_months is not None:
            parsed.total_experience_months = payload.total_experience_months
        if payload.highest_education is not None:
            parsed.highest_education = payload.highest_education
        if payload.primary_skills is not None:
            parsed.skills.all_skills = list(
                dict.fromkeys([*payload.primary_skills, *(payload.secondary_skills or [])])
            )
        if payload.certifications is not None:
            parsed.certifications = payload.certifications

        if extraction is not None:
            extraction.structured_data = parsed.model_dump(mode="json")
            extraction.requires_review = False
            await session.flush()

        candidate_updates: dict[str, object] = {}
        for field_name in (
            "first_name",
            "last_name",
            "email",
            "phone_number",
            "current_location",
            "current_title",
            "current_employer",
            "total_experience_months",
            "highest_education",
            "primary_skills",
            "secondary_skills",
            "certifications",
        ):
            val = getattr(payload, field_name)
            if val is not None:
                candidate_updates[field_name] = val

        source = (
            CandidateSource.EMAIL
            if doc.source_type == ResumeSourceType.EMAIL_ATTACHMENT.value
            else CandidateSource.IMPORT
        )

        if doc.candidate_id is not None and candidate_updates:
            current_cand: CandidateRead = await self._candidates.get_candidate(
                session, organization_id=organization_id, candidate_id=doc.candidate_id
            )
            updated_cand = await self._candidates.update_candidate(
                session,
                actor=actor,
                organization_id=organization_id,
                candidate_id=doc.candidate_id,
                payload=CandidateUpdate(**candidate_updates),
            )
            for field_name, new_val in candidate_updates.items():
                prev_val = getattr(current_cand, field_name)
                session.add(
                    CandidateProfileChangeHistory(
                        organization_id=organization_id,
                        candidate_id=updated_cand.id,
                        resume_document_id=doc.id,
                        changed_by_user_id=actor.user_id,
                        change_source=ChangeHistorySource.RECRUITER_REVIEW.value,
                        field_name=field_name,
                        previous_value=str(prev_val) if prev_val is not None else None,
                        new_value=str(new_val),
                        was_preserved_manual_edit=False,
                        reason=reason[:300],
                    )
                )
        elif doc.candidate_id is None and parsed.identity.email:
            first, last = self._reconciler._split_name(parsed)
            created = await self._candidates.create_candidate(
                session,
                actor=actor,
                organization_id=organization_id,
                payload=CandidateCreate(
                    first_name=payload.first_name or first,
                    last_name=payload.last_name or last,
                    email=normalize_candidate_email(parsed.identity.email),
                    phone_number=self._reconciler._safe_phone(parsed.identity.phone_number),
                    current_location=parsed.identity.current_location,
                    current_title=parsed.identity.current_title,
                    current_employer=parsed.identity.current_employer,
                    total_experience_months=parsed.total_experience_months,
                    highest_education=parsed.highest_education,
                    primary_skills=payload.primary_skills or parsed.skills.all_skills[:15],
                    secondary_skills=payload.secondary_skills or parsed.skills.all_skills[15:40],
                    certifications=parsed.certifications[:25],
                    source=source,
                ),
            )
            doc.candidate_id = created.id
            task.candidate_id = created.id
            session.add(
                CandidateProfileChangeHistory(
                    organization_id=organization_id,
                    candidate_id=created.id,
                    resume_document_id=doc.id,
                    changed_by_user_id=actor.user_id,
                    change_source=ChangeHistorySource.RECRUITER_REVIEW.value,
                    field_name="profile",
                    previous_value=None,
                    new_value=f"Created candidate {created.email} after manual corrections",
                    was_preserved_manual_edit=False,
                    reason=reason[:300],
                )
            )

        target_job_id = payload.target_job_id or doc.target_job_id or task.suggested_job_id
        if (
            target_job_id is not None
            and doc.candidate_id is not None
            and doc.application_id is None
        ):
            job = await self._jobs.get_job_entity_in_org(
                session, organization_id=organization_id, job_id=target_job_id
            )
            if job.status != JobStatus.OPEN.value:
                raise BadRequestError(
                    f"Target job '{job.job_code}' must be open to create an application."
                )
            doc.target_job_id = job.id
            try:
                app_read = await self._applications.create_application(
                    session,
                    actor=actor,
                    organization_id=organization_id,
                    payload=ApplicationCreate(
                        job_id=job.id,
                        candidate_id=doc.candidate_id,
                        source=source,
                        internal_remarks=reason,
                    ),
                )
                doc.application_id = app_read.id
            except ConflictError:
                pass

        task.status = ReviewTaskStatus.RESOLVED.value
        task.reviewed_by_user_id = actor.user_id
        task.reviewed_at = datetime.now(tz=UTC)
        task.resolution_action = "manual_corrections_applied"
        task.resolution_notes = payload.notes

        remaining_open = await self._repo.count_open_review_tasks_for_document(
            session,
            organization_id=organization_id,
            document_id=doc.id,
            exclude_task_id=task.id,
        )
        if remaining_open == 0 and doc.candidate_id is not None:
            doc.processing_status = ResumeProcessingStatus.COMPLETED.value

        await session.flush()
        await session.refresh(task)
        await self._audit.record_event(
            session,
            event_type="resume_review.corrections_applied",
            resource_type="resume_review_task",
            resource_id=task.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={
                "resume_document_id": str(doc.id),
                "updated_fields": list(candidate_updates.keys()),
            },
        )
        return ResumeReviewTaskRead.model_validate(task)

    async def list_candidate_profile_history(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        candidate_id: UUID,
        limit: int = 50,
        offset: int = 0,
    ) -> CandidateProfileChangeHistoryListResponse:
        await self._candidates.get_candidate_entity_in_org(
            session,
            organization_id=organization_id,
            candidate_id=candidate_id,
            include_deleted=True,
        )
        rows, total = await self._repo.list_candidate_change_history(
            session,
            organization_id=organization_id,
            candidate_id=candidate_id,
            limit=limit,
            offset=offset,
        )
        reads = [CandidateProfileChangeHistoryRead.model_validate(r) for r in rows]
        return CandidateProfileChangeHistoryListResponse(
            items=reads,
            meta=PageMeta(
                total=total,
                limit=limit,
                offset=offset,
                has_more=(offset + len(reads)) < total,
            ),
        )

    @staticmethod
    def _to_extraction_read(
        extraction: object, evidence: Sequence[object]
    ) -> ResumeExtractionRead:
        base = ResumeExtractionRead.model_validate(extraction)
        ev_reads = [ResumeExtractionEvidenceRead.model_validate(e) for e in evidence]
        return base.model_copy(update={"evidence": ev_reads})
