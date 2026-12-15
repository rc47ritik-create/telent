"""Tenant-scoped persistence repository for M4 resume processing entities."""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import asc, delete, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.resume_processing.models import (
    CandidateProfileChangeHistory,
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

TERMINAL_OR_PAUSED_JOB_STATUSES: frozenset[str] = frozenset(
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
        ResumeProcessingStatus.RETRY_PENDING.value,
    }
)


class ResumeProcessingRepository:
    """Async SQLAlchemy repository enforcing strict organization_id filtering."""

    async def create_document(
        self, session: AsyncSession, document: ResumeDocument
    ) -> ResumeDocument:
        session.add(document)
        await session.flush()
        await session.refresh(document)
        return document

    async def get_document_by_id(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        document_id: UUID,
        include_deleted: bool = False,
    ) -> ResumeDocument | None:
        stmt = select(ResumeDocument).where(
            ResumeDocument.organization_id == organization_id,
            ResumeDocument.id == document_id,
        )
        if not include_deleted:
            stmt = stmt.where(ResumeDocument.deleted_at.is_(None))
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_document_by_id_for_update(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        document_id: UUID,
        include_deleted: bool = False,
    ) -> ResumeDocument | None:
        stmt = (
            select(ResumeDocument)
            .where(
                ResumeDocument.organization_id == organization_id,
                ResumeDocument.id == document_id,
            )
            .with_for_update()
        )
        if not include_deleted:
            stmt = stmt.where(ResumeDocument.deleted_at.is_(None))
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_document_by_id_internal(
        self, session: AsyncSession, *, document_id: UUID
    ) -> ResumeDocument | None:
        stmt = select(ResumeDocument).where(ResumeDocument.id == document_id)
        return (await session.execute(stmt)).scalar_one_or_none()

    async def find_non_deleted_by_checksum(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        checksum_sha256: str,
        exclude_document_id: UUID | None = None,
    ) -> ResumeDocument | None:
        stmt = (
            select(ResumeDocument)
            .where(
                ResumeDocument.organization_id == organization_id,
                ResumeDocument.checksum_sha256 == checksum_sha256,
                ResumeDocument.deleted_at.is_(None),
            )
            .order_by(asc(ResumeDocument.created_at))
            .limit(1)
        )
        if exclude_document_id is not None:
            stmt = stmt.where(ResumeDocument.id != exclude_document_id)
        return (await session.execute(stmt)).scalar_one_or_none()

    async def list_documents(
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
    ) -> tuple[list[ResumeDocument], int]:
        filters = [ResumeDocument.organization_id == organization_id]
        if not include_deleted:
            filters.append(ResumeDocument.deleted_at.is_(None))
        if processing_status is not None:
            filters.append(ResumeDocument.processing_status == processing_status.value)
        if source_type is not None:
            filters.append(ResumeDocument.source_type == source_type.value)
        if target_job_id is not None:
            filters.append(ResumeDocument.target_job_id == target_job_id)
        if candidate_id is not None:
            filters.append(ResumeDocument.candidate_id == candidate_id)
        if search and search.strip():
            term = f"%{search.strip()}%"
            filters.append(
                or_(
                    ResumeDocument.original_filename.ilike(term),
                    ResumeDocument.sanitized_filename.ilike(term),
                )
            )

        total = int(
            await session.scalar(
                select(func.count()).select_from(ResumeDocument).where(*filters)
            )
            or 0
        )
        rows = list(
            (
                await session.scalars(
                    select(ResumeDocument)
                    .where(*filters)
                    .order_by(desc(ResumeDocument.created_at))
                    .limit(limit)
                    .offset(offset)
                )
            ).all()
        )
        return rows, total

    async def create_job(
        self, session: AsyncSession, job: ResumeProcessingJob
    ) -> ResumeProcessingJob:
        session.add(job)
        await session.flush()
        await session.refresh(job)
        return job

    async def get_job_by_id_for_update(
        self, session: AsyncSession, *, job_id: UUID
    ) -> ResumeProcessingJob | None:
        stmt = (
            select(ResumeProcessingJob)
            .where(ResumeProcessingJob.id == job_id)
            .with_for_update()
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_latest_job_for_document(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        document_id: UUID,
    ) -> ResumeProcessingJob | None:
        stmt = (
            select(ResumeProcessingJob)
            .where(
                ResumeProcessingJob.organization_id == organization_id,
                ResumeProcessingJob.resume_document_id == document_id,
            )
            .order_by(desc(ResumeProcessingJob.created_at))
            .limit(1)
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def list_due_or_stale_job_ids(
        self,
        session: AsyncSession,
        *,
        now: datetime,
        stale_lock_seconds: int = 180,
        limit: int = 10,
    ) -> list[UUID]:
        """Select pending, retry-due, or crash-orphaned processing job IDs cleanly."""
        stale_cutoff = now - timedelta(seconds=stale_lock_seconds)
        due_pending = or_(
            ResumeProcessingJob.status == ResumeProcessingStatus.PENDING.value,
            ResumeProcessingJob.status == ResumeProcessingStatus.RETRY_PENDING.value,
        )
        retry_ready = or_(
            ResumeProcessingJob.next_retry_at.is_(None),
            ResumeProcessingJob.next_retry_at <= now,
        )
        stale_locked = (
            ~ResumeProcessingJob.status.in_(TERMINAL_OR_PAUSED_JOB_STATUSES)
        ) & (
            ResumeProcessingJob.locked_at.is_not(None)
            & (ResumeProcessingJob.locked_at < stale_cutoff)
        )
        stmt = (
            select(ResumeProcessingJob.id)
            .where(
                or_(
                    due_pending & retry_ready & ResumeProcessingJob.locked_at.is_(None),
                    stale_locked,
                )
            )
            .order_by(asc(ResumeProcessingJob.created_at))
            .limit(limit)
        )
        return list((await session.scalars(stmt)).all())

    async def upsert_extraction(
        self,
        session: AsyncSession,
        *,
        document_id: UUID,
        extraction: ResumeExtraction,
        evidence_items: list[ResumeExtractionEvidence],
    ) -> ResumeExtraction:
        await session.execute(
            delete(ResumeExtraction).where(ResumeExtraction.resume_document_id == document_id)
        )
        await session.flush()
        session.add(extraction)
        await session.flush()
        for item in evidence_items:
            item.resume_extraction_id = extraction.id
            session.add(item)
        await session.flush()
        await session.refresh(extraction)
        return extraction

    async def get_extraction_with_evidence(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        document_id: UUID,
    ) -> tuple[ResumeExtraction | None, list[ResumeExtractionEvidence]]:
        extraction = await session.scalar(
            select(ResumeExtraction).where(
                ResumeExtraction.organization_id == organization_id,
                ResumeExtraction.resume_document_id == document_id,
            )
        )
        if extraction is None:
            return None, []
        evidence = list(
            (
                await session.scalars(
                    select(ResumeExtractionEvidence)
                    .where(
                        ResumeExtractionEvidence.organization_id == organization_id,
                        ResumeExtractionEvidence.resume_extraction_id == extraction.id,
                    )
                    .order_by(asc(ResumeExtractionEvidence.created_at))
                )
            ).all()
        )
        return extraction, evidence

    async def create_review_task(
        self, session: AsyncSession, task: ResumeReviewTask
    ) -> ResumeReviewTask:
        session.add(task)
        await session.flush()
        await session.refresh(task)
        return task

    async def get_review_task_by_id(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        task_id: UUID,
    ) -> ResumeReviewTask | None:
        stmt = select(ResumeReviewTask).where(
            ResumeReviewTask.organization_id == organization_id,
            ResumeReviewTask.id == task_id,
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_review_task_for_update(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        task_id: UUID,
    ) -> ResumeReviewTask | None:
        stmt = (
            select(ResumeReviewTask)
            .where(
                ResumeReviewTask.organization_id == organization_id,
                ResumeReviewTask.id == task_id,
            )
            .with_for_update()
        )
        return (await session.execute(stmt)).scalar_one_or_none()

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
    ) -> tuple[list[ResumeReviewTask], int]:
        filters = [ResumeReviewTask.organization_id == organization_id]
        if status is not None:
            filters.append(ResumeReviewTask.status == status.value)
        if task_type is not None:
            filters.append(ResumeReviewTask.task_type == task_type.value)
        if priority is not None:
            filters.append(ResumeReviewTask.priority == priority.value)
        if resume_document_id is not None:
            filters.append(ResumeReviewTask.resume_document_id == resume_document_id)

        total = int(
            await session.scalar(
                select(func.count()).select_from(ResumeReviewTask).where(*filters)
            )
            or 0
        )
        rows = list(
            (
                await session.scalars(
                    select(ResumeReviewTask)
                    .where(*filters)
                    .order_by(desc(ResumeReviewTask.created_at))
                    .limit(limit)
                    .offset(offset)
                )
            ).all()
        )
        return rows, total

    async def count_open_review_tasks_for_document(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        document_id: UUID,
        exclude_task_id: UUID | None = None,
    ) -> int:
        filters = [
            ResumeReviewTask.organization_id == organization_id,
            ResumeReviewTask.resume_document_id == document_id,
            ResumeReviewTask.status.in_(
                [ReviewTaskStatus.PENDING.value, ReviewTaskStatus.IN_REVIEW.value]
            ),
        ]
        if exclude_task_id is not None:
            filters.append(ResumeReviewTask.id != exclude_task_id)
        return int(
            await session.scalar(
                select(func.count()).select_from(ResumeReviewTask).where(*filters)
            )
            or 0
        )

    async def list_candidate_change_history(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        candidate_id: UUID,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[CandidateProfileChangeHistory], int]:
        filters = [
            CandidateProfileChangeHistory.organization_id == organization_id,
            CandidateProfileChangeHistory.candidate_id == candidate_id,
        ]
        total = int(
            await session.scalar(
                select(func.count())
                .select_from(CandidateProfileChangeHistory)
                .where(*filters)
            )
            or 0
        )
        rows = list(
            (
                await session.scalars(
                    select(CandidateProfileChangeHistory)
                    .where(*filters)
                    .order_by(desc(CandidateProfileChangeHistory.changed_at))
                    .limit(limit)
                    .offset(offset)
                )
            ).all()
        )
        return rows, total
